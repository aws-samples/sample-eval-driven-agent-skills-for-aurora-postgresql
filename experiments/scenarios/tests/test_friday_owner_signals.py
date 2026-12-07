"""The Friday owner processes stop on SIGTERM whichever thread the kernel delivers it to."""

import signal
import subprocess
import sys
from pathlib import Path

LIVE_DIR = Path(__file__).resolve().parents[3] / "workshop/live"

STOP_PROBE = """
import signal, sys, threading, time
sys.path.insert(0, sys.argv[1])
import friday_owner

stop = friday_owner.install_stop()

def signal_this_thread():
    time.sleep(0.5)
    signal.pthread_kill(threading.get_ident(), signal.SIGTERM)

threading.Thread(target=signal_this_thread, daemon=True).start()
friday_owner.wait_for_stop(stop)
print("stopped", flush=True)
"""


def test_a_stop_signal_delivered_to_another_thread_still_stops_the_owner():
    """The kernel may hand SIGTERM to any thread; only the main thread runs the handler."""
    result = subprocess.run(  # noqa: S603 - this interpreter and a fixed probe script
        [sys.executable, "-c", STOP_PROBE, str(LIVE_DIR)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert result.stdout.strip() == "stopped", result.stderr


STORM_PROBE = """
import os, random, signal, subprocess, sys, threading, time
sys.path.insert(0, sys.argv[1])
import friday_owner

# The lane signals the group and GNU timeout forwards it: several TERMs from other
# processes within microseconds, which can land while the handler for the first still runs.
SENDER = "import os, signal, sys; [os.kill(int(sys.argv[1]), signal.SIGTERM) for _ in range(50)]"
for attempt in range(100):
    stop = friday_owner.install_stop()

    def burst():
        time.sleep(random.uniform(0, 0.1))
        subprocess.run([sys.executable, "-c", SENDER, str(os.getpid())], check=True)

    threading.Thread(target=burst, daemon=True).start()
    friday_owner.wait_for_stop(stop)
    time.sleep(0.05)
print("stopped every time", flush=True)
"""


def test_a_stop_signal_never_deadlocks_the_waiting_main_thread():
    """The handler may run inside any lock the main thread holds, so it must take none."""
    result = subprocess.run(  # noqa: S603 - this interpreter and a fixed probe script
        [sys.executable, "-c", STORM_PROBE, str(LIVE_DIR)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.stdout.strip() == "stopped every time", result.stderr


def test_an_owner_adopts_the_database_password_it_reads_on_stdin(monkeypatch):
    import io

    sys.path.insert(0, str(LIVE_DIR))
    import friday_owner
    import week_host

    monkeypatch.setattr(week_host, "_WORKER_PASSWORD", None)
    private = friday_owner.read_private(io.StringIO('{"database_password": "owner-secret"}'))
    assert private == {"database_password": "owner-secret"}
    assert week_host._WORKER_PASSWORD == "owner-secret"
    assert friday_owner.read_private(io.StringIO("")) == {}
    assert week_host._WORKER_PASSWORD is None


def test_both_database_owners_read_their_password_before_connecting(monkeypatch, tmp_path):
    import io
    import json

    sys.path.insert(0, str(LIVE_DIR))
    import friday_eta
    import friday_settlement
    import week_host

    config = tmp_path / "owner.json"
    config.write_text(
        json.dumps(
            {
                "state": str(tmp_path / "s.json"),
                "events": str(tmp_path / "e.jsonl"),
                "run_id": "r",
                "worker_run": "w",
            }
        )
    )
    seen = []

    class Stop(Exception):
        pass

    def capture(*_args, **_kwargs):
        seen.append(week_host._WORKER_PASSWORD)
        raise Stop

    monkeypatch.setattr(friday_eta, "recompute", capture)
    monkeypatch.setattr(friday_settlement, "PayoutOwner", capture)
    # Each main installs the owner's stop handlers in this process; put pytest's back after.
    saved = {signum: signal.getsignal(signum) for signum in (signal.SIGTERM, signal.SIGINT)}
    for module, private in (
        (friday_eta, {"database_password": "eta-secret"}),
        (
            friday_settlement,
            {
                "database_password": "payout-secret",
                "control_key": "c" * 32,
                "provider_key": "p" * 32,
            },
        ),
    ):
        monkeypatch.setattr(week_host, "_WORKER_PASSWORD", None)
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(private)))
        try:
            module.main([str(config)])
        except Stop:
            pass
        finally:
            for signum, handler in saved.items():
                signal.signal(signum, handler)
    assert seen == ["eta-secret", "payout-secret"]


def lifecycle_log(tmp_path):
    sys.path.insert(0, str(LIVE_DIR))
    import friday_owner

    config = {"state": str(tmp_path / "s.json"), "events": str(tmp_path / "e.jsonl")}
    return friday_owner, friday_owner.OwnerLog(config, run_id="r", worker_run="eta-1")


def test_a_lifecycle_change_re_registers_the_same_backend_at_the_next_version(
    monkeypatch, tmp_path
):
    import json

    friday_owner, log = lifecycle_log(tmp_path)
    opened, written = [], []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    def writer_connection(application, *, autocommit=True):
        opened.append((application, autocommit))
        return Connection()

    monkeypatch.setattr(friday_owner.week_host, "writer_connection", writer_connection)
    monkeypatch.setattr(
        friday_owner, "register_worker", lambda _connection, **fields: written.append(fields)
    )
    fields = {
        "worker_run": "eta-1",
        "lifecycle": "active",
        "registry_version": 1,
        "restart_count": 1,
    }
    assert friday_owner.mark_lifecycle(log, fields, lifecycle="terminated", version=2) is True
    assert opened == [(friday_owner.REGISTRY_APPLICATION, True)]
    assert written == [{**fields, "lifecycle": "terminated", "registry_version": 2}]
    (event,) = [json.loads(line) for line in (tmp_path / "e.jsonl").read_text().splitlines()]
    assert (event["type"], event["lifecycle"], event["registry_version"]) == (
        "lifecycle",
        "terminated",
        2,
    )


def test_a_lifecycle_change_that_cannot_be_written_is_recorded_not_raised(monkeypatch, tmp_path):
    import json

    import psycopg

    friday_owner, log = lifecycle_log(tmp_path)

    def unreachable(*_args, **_kwargs):
        raise psycopg.OperationalError("connection refused")

    monkeypatch.setattr(friday_owner.week_host, "writer_connection", unreachable)
    fields = {"worker_run": "eta-1", "restart_count": 1}
    assert friday_owner.mark_lifecycle(log, fields, lifecycle="stopped", version=2) is False
    (event,) = [json.loads(line) for line in (tmp_path / "e.jsonl").read_text().splitlines()]
    assert event["type"] == "lifecycle_not_recorded" and event["lifecycle"] == "stopped"
    assert event["error"] == "OperationalError"
