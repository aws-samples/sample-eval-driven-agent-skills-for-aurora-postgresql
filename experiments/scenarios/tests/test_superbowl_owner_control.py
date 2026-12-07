"""An owner's loopback control acts only for the run's key and only for the current run."""

import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
from superbowl_owner import Owner, Refused, control_server, read_private  # noqa: E402

KEY = "k" * 40
RUN = "superbowl-20260926T201500Z-1a2b3c4d"


class Probe(Owner):
    owner = "kitchen"


@pytest.fixture
def served(tmp_path):
    folder = tmp_path / RUN
    folder.mkdir()
    (tmp_path / "current.txt").write_text(RUN + "\n")
    probe = Probe(
        {
            "run_id": RUN,
            "worker_run": "kitchen-0a1b2c3d",
            "folder": str(folder),
            "state": str(folder / "state.json"),
            "port": 0,
            "launch": "x",
        },
        KEY,
        connection=None,
    )
    calls = []

    def resume():
        calls.append("resume")
        return {"status": "RESUMED"}

    def refuse():
        raise Refused("no consumed resume_kitchen authorization names this kitchen binding")

    def explode():
        raise RuntimeError("lost")

    server = control_server(probe, {"resume": resume, "refuse": refuse, "explode": explode})
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield probe, server.server_address[1], calls, tmp_path
    server.shutdown()
    server.server_close()


def call(port, path, key=KEY, method="POST"):
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=b"{}" if method == "POST" else None,
        method=method,
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310 - loopback
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def test_the_run_key_can_act_and_read_status(served):
    _, port, calls, _ = served
    assert call(port, "/resume") == (200, {"run_id": RUN, "status": "RESUMED"})
    status, body = call(port, "/status", method="GET")
    assert status == 200 and body["worker_run"] == "kitchen-0a1b2c3d"
    assert calls == ["resume"]


def test_a_wrong_key_does_nothing(served):
    _, port, calls, _ = served
    assert call(port, "/resume", key="x" * 40)[0] == 403
    assert calls == []


def test_a_newer_run_ends_the_old_owners_authority(served):
    _, port, calls, root = served
    (root / "current.txt").write_text("superbowl-20260926T203000Z-00000000\n")
    assert call(port, "/resume")[0] == 409
    assert calls == []


def test_refusals_and_uncertain_outcomes_are_distinct(served):
    probe, port, _, _ = served
    status, body = call(port, "/refuse")
    assert status == 409 and "no consumed" in body["error"]
    assert call(port, "/explode") == (
        503,
        {"run_id": RUN, "error": "Outcome uncertain: RuntimeError"},
    )
    assert probe.state["last_error"] == "RuntimeError"
    assert call(port, "/unknown")[0] == 404


def private(**values):
    """The lane's private startup input for an owner, as ``launch_owner`` writes it."""
    import io

    import lane

    return io.StringIO(lane.properties(values))


def test_a_short_or_missing_key_is_refused():
    with pytest.raises(ValueError, match="32 characters"):
        read_private(private(controlKey="short", password="p"))
    with pytest.raises(ValueError, match="lacks controlKey"):
        read_private(private(password="p"))
    assert read_private(private(controlKey=KEY, password="p")) == (KEY, "p")


@pytest.mark.parametrize(
    "password",
    [" spaced ", "\ttabbed\t", "two\nlines", "back\\slash\\", "sep=a:r"],
    ids=["spaces", "tabs", "newline", "backslash", "separators"],
)
def test_the_whole_password_arrives_unchanged(password):
    assert read_private(private(controlKey=KEY, password=password)) == (KEY, password)


def test_a_payload_without_a_password_line_is_refused_not_guessed():
    import io

    with pytest.raises(ValueError, match="lacks password"):
        read_private(private(controlKey=KEY))
    with pytest.raises(ValueError, match="lacks"):
        read_private(io.StringIO(KEY + "\nowner-secret\n"))


CHILD = """
import sys, threading
sys.path.insert(0, {live!r})
from superbowl_owner import Owner, control_server, run_until_stopped

class Busy(Owner):
    owner = "kitchen"

folder = {folder!r}
owner = Busy({{"run_id": {run!r}, "worker_run": "kitchen-0a1b2c3d", "folder": folder,
               "state": folder + "/state-{n}.json", "port": 0, "launch": "x"}}, "k" * 40, None)

def loop():
    while not owner.done.is_set():
        owner.record(status="IDLE")
        owner.done.wait(0.01)

owner.record(status="STARTING")
raise SystemExit(run_until_stopped(owner, control_server(owner, {{}}), loop))
"""


def looping(path):
    """The owner's loop runs, so its signal handlers are installed."""
    try:
        return json.loads(path.read_text()).get("status") == "IDLE"
    except (OSError, ValueError):
        return False


TIMEOUT = Path("/usr/bin/timeout")


@pytest.mark.skipif(not TIMEOUT.exists(), reason="the lane's worker wrapper is Linux-only")
def test_owners_stop_when_the_lane_signals_their_process_group(tmp_path):
    """Exactly the lane's path: ``timeout`` wraps the owner in its own session and
    ``stop_worker`` signals the whole group, so the owner gets SIGTERM from the group and
    again from ``timeout``. A handler that takes a lock can deadlock on the second.
    """
    import os
    import signal
    import subprocess
    import time

    folder = tmp_path / RUN
    folder.mkdir()
    (tmp_path / "current.txt").write_text(RUN + "\n")
    children = []
    try:
        for n in range(12):
            source = CHILD.format(
                live=str(ROOT / "workshop/live"), folder=str(folder), run=RUN, n=n
            )
            children.append(
                subprocess.Popen(  # noqa: S603 - the lane's own wrapper and interpreter
                    [str(TIMEOUT), "--signal=TERM", "600", sys.executable, "-c", source],
                    start_new_session=True,
                )
            )
        for n, child in enumerate(children):
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and not looping(folder / f"state-{n}.json"):
                time.sleep(0.05)
            os.killpg(child.pid, signal.SIGTERM)
        codes = [child.wait(timeout=45) for child in children]
    finally:
        for child in children:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGKILL)
    assert codes == [0] * len(children)
    for n in range(len(children)):
        state = json.loads((folder / f"state-{n}.json").read_text())
        assert state["stopped_at"] and state["drained"] is True


def test_an_owner_reads_its_whole_private_input_and_adopts_its_password(monkeypatch, tmp_path):
    import json
    import sys

    import superbowl_owner
    import week_host

    config = tmp_path / "owner.json"
    config.write_text(json.dumps({"run_id": "r"}))
    monkeypatch.setattr(sys, "argv", ["superbowl_churn.py", str(config)])
    monkeypatch.setattr(week_host, "_WORKER_PASSWORD", None)
    monkeypatch.setattr(sys, "stdin", private(controlKey=KEY, password=" owner secret\n"))
    assert superbowl_owner.entry("superbowl_churn.py") == ({"run_id": "r"}, KEY)
    assert week_host._WORKER_PASSWORD == " owner secret\n"
    monkeypatch.setattr(sys, "stdin", private(controlKey=KEY, password=""))
    superbowl_owner.entry("superbowl_churn.py")
    assert week_host._WORKER_PASSWORD is None
