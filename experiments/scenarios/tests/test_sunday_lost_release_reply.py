# ruff: noqa: F811  (a test parameter named like an imported fixture is the pytest idiom)
"""A Sunday release whose reply is lost is evidence of an owner action, never a reply.

When the export's owner may have released but never answered, the run records what its own
registry row and the holder census show, never a ``released_at`` and never a second release,
and ends NOT PROVEN. Mitigation: timing the VACUUM checks after a release needs a release time
written by the producer (``docs/build-reference.md``, Open items).
"""

import hashlib
import io
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import superbowl_evidence  # noqa: E402
import superbowl_runtime as runtime  # noqa: E402
import test_superbowl_evidence as evidence_tests  # noqa: E402
from test_run_journal_cli import cli  # noqa: E402
from test_superbowl_runtime import census, fake_observe, gateway, holder, run  # noqa: E402, F401

ALLOW = {
    "tool": "release_horizon",
    "owner": "reporting",
    "decision": "ALLOW",
    "consumed": True,
    "authorization_id": "b" * 32,
}


def registry(monkeypatch, *readings):
    """The export's registry row, read once before the release and once after it.

    A reading is a lifecycle, or ``(lifecycle, backend_pid)`` for another session's row.
    """
    remaining = iter(readings)

    def rows(*_args):
        reading = next(remaining)
        lifecycle, pid = reading if isinstance(reading, tuple) else (reading, 11)
        return [
            {
                "worker_run": "reporting-0a1b2c3d",
                "owner": "reporting",
                "lifecycle": lifecycle,
                "registry_version": 2,
                "restart_count": 1,
                "backend_pid": pid,
                "backend_start": "2026-09-26 20:16:00+00",
            }
        ]

    monkeypatch.setattr(runtime.observe, "registry", rows)


def losing_reply(run, monkeypatch, *, uncertain=True):
    """The owner is asked once and the answer never arrives."""

    def control(name, action):
        run.controls.append((name, action))
        raise runtime.ControlFailed(
            "the owner is not answering (TimeoutError)", uncertain=uncertain
        )

    monkeypatch.setattr(run, "control", control)
    run.state["authorizations"] = [dict(ALLOW)]


def release_attempt(run):
    with pytest.raises(ValueError) as stopped:
        run.release_horizon()
    return str(stopped.value)


def kept(run):
    return json.dumps(run.state, sort_keys=True, default=str)


def test_an_owner_record_of_a_release_is_shown_as_evidence_never_as_a_reply(
    run, gateway, monkeypatch
):
    losing_reply(run, monkeypatch)
    fake_observe(monkeypatch, [census(holder()), census(None, present=False)])
    registry(monkeypatch, "active", "released")
    message = release_attempt(run)
    assert "evidence of an owner action, not a reply" in message
    assert "under the consumed authorization" not in message, "nothing ties the row to it"
    assert "the holder session is gone" in message
    assert "Nothing was sent again and no second release will be asked for" in message
    assert "ends NOT PROVEN" in message and "start-over sunday" in message
    release = run.state["release"]
    assert release["released_at"] is None, "no timestamp is synthesized"
    assert release["outcome"] == "reply_not_received"
    assert release["owner_record"] == {
        "source": "worker_registry",
        "worker_run": "reporting-0a1b2c3d",
        "lifecycle": "released",
        "same_holder": True,
    }
    assert release["authorization_id"] == "b" * 32
    assert release["holder_pid_present_after"] is False
    assert (release["dead_at_release"], release["vacuum_count_at_release"]) == (40000, 3)
    assert run.controls == [("export", "release")], "one release was sent, none after"
    assert list(run.folder.glob("horizon-release-unanswered-*.json"))


def test_no_owner_record_of_a_release_says_so_and_still_sends_nothing_more(
    run, gateway, monkeypatch
):
    losing_reply(run, monkeypatch)
    fake_observe(monkeypatch, [census(holder())] + [census(holder(), present=True)] * 50)
    monkeypatch.setattr(runtime, "RELEASE_DEADLINE_SECONDS", 0.01)
    registry(monkeypatch, "active", "active")
    message = release_attempt(run)
    assert "No owner record shows a release (the holder session is still connected)" in message
    assert "evidence of an owner action" not in message
    assert run.state["release"]["released_at"] is None
    assert run.state["release"]["owner_record"]["lifecycle"] == "active"
    assert run.controls == [("export", "release")]


def test_a_record_for_another_holder_is_not_this_runs_release(run, gateway, monkeypatch):
    losing_reply(run, monkeypatch)
    fake_observe(monkeypatch, [census(holder()), census(None, present=False)])
    registry(monkeypatch, "active", ("released", 99))
    message = release_attempt(run)
    assert "evidence of an owner action" not in message
    assert run.state["release"]["owner_record"]["same_holder"] is False


def test_a_record_with_no_backend_pid_is_never_this_runs_holder(run, gateway, monkeypatch):
    """Two missing pids are not a match: nothing then ties the row to this run's holder."""
    losing_reply(run, monkeypatch)
    run.state["incident"]["export"]["pid"] = None
    fake_observe(monkeypatch, [census(holder()), census(None, present=False)])
    registry(monkeypatch, "active", ("released", None))
    message = release_attempt(run)
    assert "evidence of an owner action" not in message
    assert run.state["release"]["owner_record"]["same_holder"] is False


def test_a_second_release_is_refused_and_the_first_record_is_kept(run, gateway, monkeypatch):
    losing_reply(run, monkeypatch)
    fake_observe(monkeypatch, [census(holder()), census(None, present=False)])
    registry(monkeypatch, "active", "released")
    release_attempt(run)
    before = kept(run)
    monkeypatch.setattr(
        runtime.observe, "census", lambda *a, **k: pytest.fail("read the census again")
    )
    message = release_attempt(run)
    assert "couldn't confirm whether the export released its transaction" in message
    assert "start-over sunday" in message
    assert "never answered" not in message, "the marker cannot show the request was sent"
    assert kept(run) == before, "no attempt row was added and nothing was overwritten"
    assert run.controls == [("export", "release")] and len(gateway) == 1


def test_an_owner_that_refused_is_not_a_lost_reply(run, gateway, monkeypatch):
    losing_reply(run, monkeypatch, uncertain=False)
    fake_observe(monkeypatch, [census(holder())])
    with pytest.raises(runtime.ControlFailed):
        run.release_horizon()
    assert "outcome" not in run.state["release"] and run.state["release"]["released_at"] is None


def test_a_healthy_release_is_unchanged(run, gateway, monkeypatch, capsys):
    fake_observe(monkeypatch, [census(holder()), census(None, present=False)])
    assert run.release_horizon() == 0
    release = run.state["release"]
    assert release["released_at"] and "outcome" not in release
    assert "The export ended its own open transaction" in capsys.readouterr().out


def refusal(code):
    body = io.BytesIO(json.dumps({"error": f"HTTP {code}"}).encode())
    return urllib.error.HTTPError("http://127.0.0.1", code, "x", None, body)


@pytest.mark.parametrize(
    ("make", "uncertain"),
    [
        (lambda: OSError("timed out"), True),
        (lambda: refusal(503), True),
        (lambda: refusal(409), False),
        # A refused connection never reached the owner, so it cannot have acted: retry is safe.
        (lambda: ConnectionRefusedError(61, "Connection refused"), False),
        (lambda: urllib.error.URLError(ConnectionRefusedError(61, "Connection refused")), False),
    ],
    ids=["timeout", "http-503", "http-409", "refused", "urlopen-refused"],
)
def test_only_an_unanswered_or_uncertain_request_is_a_possible_action(monkeypatch, make, uncertain):
    class Opener:
        def open(self, request, timeout):
            raise make()

    monkeypatch.setattr(runtime.urllib.request, "build_opener", lambda *a: Opener())
    with pytest.raises(runtime.ControlFailed) as raised:
        runtime._post(1, "/release", "k", "run")
    assert raised.value.uncertain is uncertain


def lost_observations():
    observations = evidence_tests.sample()
    observations["release"] = {
        "released_at": None,
        "holder_kind": "idle_backend",
        "outcome": "reply_not_received",
        "owner_record": {"lifecycle": "released", "same_holder": True},
        "holder_pid_present_after": False,
        "dead_at_release": 40000,
    }
    return observations


def test_finish_names_the_lost_reply_instead_of_saying_the_owner_did_not_release():
    observations = lost_observations()
    passed, detail = superbowl_evidence._released(observations)
    assert passed is False
    assert (
        "couldn't confirm whether the export released its transaction" in detail
        and "registry record says released" in detail
    )
    assert "never answered" not in detail
    assert "did not end its open transaction" not in detail
    assert superbowl_evidence.assess(observations)["checks"]["holder_released"] is False
    (note,) = runtime.unproven_notes(observations)
    assert "no second release was sent" in note and "start-over sunday" in note


def test_a_recovered_run_gets_no_note():
    assert runtime.unproven_notes(evidence_tests.sample()) == []


def test_the_named_command_keeps_the_run(tmp_path):
    cli(tmp_path, "init", "sunday")
    run_id = "superbowl-20260926T201500Z-1a2b3c4d"
    live = tmp_path / "03-super-bowl-sunday" / "live"
    (live / run_id).mkdir(parents=True)
    (live / "current.txt").write_text(run_id + "\n")
    state = {
        "run_id": run_id,
        "started_at": "2026-09-26T20:15:00+00:00",
        "pids": {},
        "incident_established": True,
        "probes": [],
        "release": {"released_at": None, "outcome": "reply_not_received"},
    }
    (live / run_id / "state.json").write_text(json.dumps(state))
    (live / run_id / "horizon-release-unanswered-0123456789ab.json").write_text("{}")
    digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()  # noqa: E731
    before = {p.name: digest(p) for p in (live / run_id).iterdir()}
    result = cli(tmp_path, "start-over", "sunday")
    assert result.returncode == 0, result.stderr
    (archive,) = (tmp_path / ".archive").iterdir()
    assert {p.name: digest(p) for p in (archive / "live" / run_id).iterdir()} == before
    assert runtime.parser(tmp_path).parse_args(["superbowl", "finish"]).action == "finish"
