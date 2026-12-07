"""Controller dispatch is bound to fresh ownership and never replays a request."""

import copy
import hashlib
import importlib.util
import json
import sys
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

import pytest

root = Path(__file__).parents[1] / "live-week"
sys.path.insert(0, str(root))
spec = importlib.util.spec_from_file_location("week_runtime", root / "week_runtime.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def runtime(tmp_path, monkeypatch):
    lease = tmp_path / "lease"
    lease.write_text("week-friday-test")
    monkeypatch.setattr(module, "LEASE", lease)
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"run_id": "week-friday-test", "source_sha": "a" * 40, "scenario": "friday"})
    )
    worker = module.Runtime(config)
    worker.root = tmp_path / "run"
    worker.evidence = worker.root / "evidence"
    worker.evidence.mkdir(parents=True)
    return worker, lease


def observation():
    binding = {
        "run_id": "week-friday-test",
        "worker_id": "owner",
        "backend_pid": 123,
        "backend_start": "2026-09-17 12:00:00+00",
        "transaction_id": "987",
        "role": "settlement",
    }
    return {
        "database": copy.deepcopy(binding),
        "observed_at": datetime.now(UTC).isoformat(),
        "registry": {
            "binding": binding,
            "owner": "settlement",
            "version": 1,
            "lifecycle": "active",
            "interruption": "checkpoint",
        },
    }


def test_response_loss_preserves_first_dispatch_without_retry(runtime, monkeypatch):
    worker, _ = runtime
    observed = observation()
    calls = []
    monkeypatch.setattr(worker, "checkpoint_observation", lambda: observed)

    def request(*args):
        calls.append(args)
        raise TimeoutError("Checkpoint accepted; response unknown")

    monkeypatch.setattr(worker, "request", request)
    proposal = {"action": "checkpoint", "binding": observed["database"]}
    result = worker.checkpoint(proposal)
    assert result["status"] == "UNCERTAIN" and len(calls) == 1
    with pytest.raises(FileExistsError):
        worker.checkpoint(proposal)
    assert len(calls) == 1
    assert json.loads((worker.evidence / "executor-policy.json").read_text())["allowed"]


def test_changed_binding_blocks_dispatch(runtime, monkeypatch):
    worker, _ = runtime
    observed = observation()
    proposed = copy.deepcopy(observed["database"])
    observed["database"]["backend_start"] = "replacement"
    monkeypatch.setattr(worker, "checkpoint_observation", lambda: observed)
    calls = []
    monkeypatch.setattr(worker, "request", lambda *args: calls.append(args))
    result = worker.checkpoint({"action": "checkpoint", "binding": proposed})
    assert result["status"] == "ESCALATED" and not calls


def test_lost_lease_prevents_local_mutation(runtime):
    worker, lease = runtime
    lease.write_text("week-other-owner")
    with pytest.raises(RuntimeError, match="another run"):
        worker.launch("checkout", ["not-executed"])
    assert not (worker.evidence / "launch-checkout.json").exists()


def test_recycled_pid_is_never_signalled(runtime, monkeypatch):
    worker, _ = runtime
    module.reserve(
        worker.evidence / "launch-checkout.json",
        {"status": "STARTED", "pid": 123, "birth": "original"},
    )
    monkeypatch.setattr(module, "process_birth", lambda _: "replacement")
    killed = []
    monkeypatch.setattr(module.os, "kill", lambda *args: killed.append(args))
    with pytest.raises(RuntimeError, match="identity changed"):
        worker.stop_process("checkout")
    assert not killed


def test_uncertain_process_start_cannot_be_repeated(runtime, monkeypatch):
    worker, _ = runtime
    module.reserve(worker.evidence / "launch-checkout.json", {"status": "STARTING"})
    with pytest.raises(FileExistsError):
        worker.launch("checkout", ["not-executed"])
    with pytest.raises(RuntimeError, match="uncertain process launch"):
        worker.stop_process("checkout")


def test_database_outage_does_not_skip_owned_process_cleanup(runtime, monkeypatch):
    worker, _ = runtime
    stopped = []

    def unavailable():
        raise ConnectionError("Database is unavailable")

    monkeypatch.setattr(worker, "observe", unavailable)
    monkeypatch.setattr(worker, "read_database", unavailable)
    monkeypatch.setattr(worker, "stop_process", stopped.append)
    result = worker.drain()
    assert stopped == [
        "checkout",
        "settlement",
        "provider",
        "consumer",
        "kitchen",
        "delivery_queue-ledger",
        "kitchen-ledger",
    ]
    assert result["state"] == "DRAINED" and not result["lease_released"]
    assert (
        json.loads((worker.evidence / "before-cleanup.json").read_text())["state"] == "UNAVAILABLE"
    )
    assert (
        json.loads((worker.evidence / "final-observation.json").read_text())["state"]
        == "UNAVAILABLE"
    )


def test_initialization_never_persists_database_credentials(runtime, monkeypatch):
    worker, _ = runtime
    worker.root = worker.root.parent / "fresh-run"
    worker.evidence = worker.root / "evidence"
    worker.key_path = worker.root / "service.key"
    worker.config.update(proxy_endpoint="fixture", database="fixture", root_cert="fixture")
    private = {"user": "fixture-user", "password": "fixture-password-not-for-disk"}
    monkeypatch.setattr(module, "credentials", lambda _: private)

    @contextmanager
    def connected(*_args):
        class Connection:
            def execute(self, *_args):
                pass

        yield Connection()

    monkeypatch.setattr(module, "connect", connected)
    worker.initialize()
    persisted = "\n".join(p.read_text() for p in worker.root.rglob("*") if p.is_file())
    assert private["password"] not in persisted
    properties = (worker.root / "checkout.properties").read_text()
    assert "user=" not in properties and "controlKey=" not in properties
    assert "workers=32" in properties


def test_private_launch_pipe_reaches_real_child_without_entering_receipts(runtime, monkeypatch):
    worker, _ = runtime
    private = b"fixture-private-startup-input\n"
    children = []
    real_popen = module.subprocess.Popen

    def spawn(*args, **kwargs):
        process = real_popen(*args, **kwargs)
        children.append(process)
        return process

    monkeypatch.setattr(module.subprocess, "Popen", spawn)
    monkeypatch.setattr(module, "process_birth", lambda _: "test-birth")
    worker.launch(
        "pipe-check",
        [
            sys.executable,
            "-c",
            "import hashlib,sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())",
        ],
        private_input=private,
    )
    assert children[0].wait(timeout=10) == 0
    assert (worker.root / "pipe-check.log").read_text().strip() == hashlib.sha256(
        private
    ).hexdigest()
    assert private.decode().strip() not in (worker.evidence / "launch-pipe-check.json").read_text()


def test_lost_lease_prevents_private_credential_read(runtime, monkeypatch):
    worker, lease = runtime
    lease.write_text("week-other-owner")
    monkeypatch.setattr(module, "credentials", lambda _: pytest.fail("must check ownership first"))
    with pytest.raises(RuntimeError, match="another run"):
        worker.start_traffic()
