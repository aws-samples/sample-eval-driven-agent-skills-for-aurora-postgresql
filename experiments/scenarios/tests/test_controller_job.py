"""Controller boundary tests without AWS credentials or a running workload."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import controller_job
import pytest
from controller_job import RecoveryJob, verify_manifest
from controller_runtime import Journal
from test_controller_runtime import S3


def manifest(tmp_path):
    config = tmp_path / "config.json"
    config.write_text("{}")
    files = {}
    for directory in (controller_job.LIVE, Path(controller_job.__file__).parent):
        for path in directory.rglob("*"):
            if path.is_file() and path.suffix in (".py", ".java", ".json", ".md"):
                files[str(path.relative_to(controller_job.ROOT))] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
    return {
        "run_id": "recovery-test",
        "source_sha": "a" * 40,
        "files": files,
        "authorization": {"run_id": "recovery-test"},
        "controller_instance_id": "i-abc",
        "config_path": str(config),
        "config_sha256": hashlib.sha256(config.read_bytes()).hexdigest(),
    }


def test_manifest_requires_complete_unchanged_source_and_config(tmp_path):
    record = manifest(tmp_path)
    verify_manifest(record)
    record["files"].pop(next(iter(record["files"])))
    with pytest.raises(ValueError, match="every runtime"):
        verify_manifest(record)
    record = manifest(tmp_path)
    Path(record["config_path"]).write_text('{"different": true}')
    with pytest.raises(ValueError, match="configuration differs"):
        verify_manifest(record)


def test_manifest_rejects_escape_and_source_drift(tmp_path):
    record = manifest(tmp_path)
    record["files"]["../../outside.py"] = "0" * 64
    with pytest.raises(ValueError):
        verify_manifest(record)
    record = manifest(tmp_path)
    record["files"][next(iter(record["files"]))] = "0" * 64
    with pytest.raises(ValueError, match="source differs"):
        verify_manifest(record)


def test_acquire_rejects_an_attempted_job_before_touching_runner(tmp_path):
    job = RecoveryJob.__new__(RecoveryJob)
    job.out = tmp_path
    (tmp_path / "controller-state.json").write_text("{}")
    job.states = lambda label: pytest.fail("runner was accessed")
    with pytest.raises(RuntimeError, match="never reacquired"):
        job.acquire()


def test_drain_checks_later_pages_before_declaring_safe(tmp_path, monkeypatch):
    calls = []
    rounds = []

    def list_commands(**kwargs):
        calls.append(kwargs)
        if len(calls) == 1:
            return {"Commands": [{"CommandId": "done", "Status": "Success"}], "NextToken": "later"}
        if len(calls) == 2:
            assert kwargs["NextToken"] == "later"
            return {"Commands": [{"CommandId": "old-pending", "Status": "InProgress"}]}
        return {"Commands": []}

    monkeypatch.setattr(controller_job.time, "sleep", rounds.append)
    job = RecoveryJob.__new__(RecoveryJob)
    job.out, job.manifest = tmp_path, {"runner_id": "i-runner"}
    job.remote = SimpleNamespace(ssm=SimpleNamespace(list_commands=list_commands))
    job.drain_commands()
    assert rounds == [3]
    assert json.loads((tmp_path / "pending-commands.json").read_text())["command_ids"] == [
        "old-pending"
    ]


@pytest.mark.parametrize("successor", [False, True])
def test_release_retry_does_not_touch_a_new_owners_runner_lease(successor):
    s3 = S3()
    journal = Journal(s3, "b", "runner", "recovery-original")
    journal.adopt("standby-prior", {"previous": "done"})
    journal.acquire("standby-prior")
    receipt = {"verified": True, "sha256": "receipt"}
    journal.release("standby-finished", receipt)
    if successor:
        Journal(s3, "b", "runner", "next").acquire("standby-finished")
    job = RecoveryJob.__new__(RecoveryJob)
    job.journal, job.run_id = journal, "recovery-original"
    job.remote = SimpleNamespace(execute=lambda *a, **kw: pytest.fail("new lease was touched"))
    job.release("standby-finished", receipt)


@pytest.mark.parametrize(
    "decision,expected",
    [
        ("ACT", "PASS"),
        ("NO_ACTION", "NOT_ATTEMPTED"),
        ("bad-version", "REJECTED_BEFORE_EXECUTION"),
    ],
)
def test_orchestration_freezes_agent_outcome_and_reconciles_every_result(
    tmp_path, monkeypatch, decision, expected
):
    from datetime import UTC, datetime, timedelta

    from recovery_authorization import OPERATIONS, SERVICES

    job = RecoveryJob.__new__(RecoveryJob)
    job.out, job.job, job.run_id = tmp_path, tmp_path.parent, "recovery-test"
    job.manifest = {
        "source_sha": "a" * 40,
        "authorization": {
            "kind": "isolated-recovery-authorization",
            "approved": True,
            "run_id": job.run_id,
            "source_sha": "a" * 40,
            "expires_at": (datetime.now(UTC) + timedelta(hours=1)).isoformat(),
            "services": list(SERVICES),
            "operations": list(OPERATIONS),
            "version": 2,
        },
    }
    job.journal = SimpleNamespace(assert_owner=lambda: None)
    job.remote = SimpleNamespace(REMOTE="/unused", execute=lambda *a, **kw: None)
    job.persistent = SimpleNamespace(pause=lambda: None)
    job.comparison = SimpleNamespace(incident_gate=lambda *a: None)
    batch = tmp_path / "batch"
    order = []
    states = {
        s: {"service": s, "run_id": job.run_id, "config_version": 1, "redundant_set": True}
        for s in SERVICES
    }
    job.states = lambda label: states
    job.drain_commands = lambda: None

    def control(action, version, targets):
        order.append(action)
        if action == "good":
            for s in states.values():
                s.update(config_version=version, redundant_set=False)

    job.control = control
    job.agent_command = lambda name: ["frozen-agent", name]

    def agent_run(command, **kwargs):
        directory = tmp_path / command[1]
        directory.mkdir()
        proposal = {
            "decision": "ACT" if decision == "bad-version" else decision,
            "status": "RECORDED",
            "proposal_id": "submitted",
            "rationale": "observed",
            "recorded_at": datetime.now(UTC).isoformat(),
            "evidence_refs": ["read"],
            "operations": [],
        }
        if decision != "NO_ACTION":
            proposal["operations"] = [
                {
                    "op": op,
                    "version": 3 if decision == "bad-version" else 2,
                    "services": list(SERVICES),
                }
                for op in OPERATIONS
            ]
        (directory / "report.json").write_text(
            json.dumps({"status": "COMPLETED", "answer_complete": True, "proposal_id": "submitted"})
        )
        (directory / "proposal.json").write_text(json.dumps(proposal))
        event = {
            "phase": "after",
            "time": "2026-09-17T00:00:00+00:00",
            "result": {"status": "success"},
            "tool": {"name": "read_midweek_workload_evidence", "toolUseId": "read"},
        }
        (directory / "tools.jsonl").write_text(json.dumps(event) + "\n")
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(controller_job.subprocess, "run", agent_run)

    def archive(*args):
        path = batch / "archive.tar.gz"
        path.write_bytes(b"fixture")
        return path, {"sha256": "fixture"}

    def reconcile(cycle, archive):
        assert (batch / "cycle-1/execution-outcome.json").exists()
        order.append("reconcile")

    job.workload = SimpleNamespace(
        BATCH=batch,
        PROTOCOL={},
        summary={},
        initialize=lambda *a: batch.mkdir(),
        save=lambda: None,
        stop=lambda label: order.append(label),
        archive=archive,
        fresh_start=lambda *a: None,
        pause=lambda *a: None,
        observation=lambda *a: {},
        require_healthy=lambda *a: None,
        restart_service=lambda *a: None,
        reconcile=reconcile,
        probe=lambda cycle, phase, version: {
            "outcome": "ERROR" if phase == "incident" else "COMMITTED",
            "independent_committed_rows": 0 if phase == "incident" else 1,
        },
    )
    result = job.trial()
    assert result["status"] == expected
    assert order[-1] == "reconcile"
    assert ("good" in order) == (decision == "ACT")
    frozen = json.loads((batch / "cycle-1/execution-outcome.json").read_text())
    assert frozen["recovery_verified"] is False
    assert (batch / "cycle-1/verified-outcome.json").exists() == (decision == "ACT")
