# ruff: noqa: F811  (a test parameter named like an imported fixture is the pytest idiom)
"""Retrying an unanswered Sunday release never asks for or sends a second one.

The owner's reply is lost and the reads that would show what happened fail too. The run still
records that a release was sent and never answered, before any read, so a retry (in the same
process or after reopening the run) is read-only and the run ends NOT PROVEN.
"""

import http.client
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import superbowl_evidence  # noqa: E402
import superbowl_runtime as runtime  # noqa: E402
from test_sunday_lost_release_reply import losing_reply, registry  # noqa: E402
from test_superbowl_runtime import census, fake_observe, gateway, holder, run  # noqa: E402, F401


def reopened(run):
    """The same run loaded again from ``state.json``, as a later command sees it."""
    fresh = object.__new__(type(run))
    fresh.__dict__.update(run.__dict__)
    fresh.state = json.loads((run.folder / "state.json").read_text())
    return fresh


def attempt(run):
    with pytest.raises(ValueError) as stopped:
        run.release_horizon()
    return str(stopped.value)


def census_fails_after(monkeypatch, healthy_reads):
    """The census answers ``healthy_reads`` times, then fails until ``recover`` is called."""
    state = {"reads": 0, "healthy": healthy_reads}

    def read(*_args, **_kwargs):
        state["reads"] += 1
        if state["reads"] > state["healthy"]:
            raise RuntimeError("census unavailable")
        return census(holder())

    monkeypatch.setattr(runtime.observe, "census", read)
    monkeypatch.setattr(
        runtime.observe, "session_stats", lambda *a, **k: {"n_dead_tup": 40000, "vacuum_count": 3}
    )
    monkeypatch.setattr(runtime, "RELEASE_DEADLINE_SECONDS", 0.01)
    return state


def assert_one_release_and_not_proven(run, gateway):
    release = run.state["release"]
    assert len(gateway) == 1, "one authorization was asked for"
    assert run.controls == [("export", "release")], "one release was sent"
    assert release["outcome"] == "reply_not_received" and release["released_at"] is None
    assert release["authorization_id"] == "b" * 32
    assert "reply" not in {k for k in release if k.endswith("_reply")}, "no reply is invented"
    assert len(run.state["release_attempts"]) == 1
    (note,) = runtime.unproven_notes({"release": release})
    assert "no second release was sent" in note and "start-over sunday" in note
    assert superbowl_evidence._released({"release": release})[0] is False


def test_a_census_that_cannot_be_read_after_a_timeout_still_records_the_unanswered_release(
    run, gateway, monkeypatch
):
    losing_reply(run, monkeypatch)
    reads = census_fails_after(monkeypatch, 1)
    registry(monkeypatch, *["active"] * 6)
    first = attempt(run)
    assert "ends NOT PROVEN" in first and "start-over sunday" in first
    assert "could not be read" in first
    assert run.state["release"]["outcome"] == "reply_not_received"
    for _ in range(2):
        retry = attempt(run)
        assert "ends NOT PROVEN" in retry and "start-over sunday" in retry
    reads["healthy"] = 10**6
    attempt(run)
    assert_one_release_and_not_proven(run, gateway)
    assert run.state["release"]["owner_record"]["lifecycle"] == "active"


def test_a_registry_that_cannot_be_read_after_a_timeout_still_records_the_unanswered_release(
    run, gateway, monkeypatch
):
    losing_reply(run, monkeypatch)
    fake_observe(monkeypatch, [census(holder())] + [census(holder(), present=True)] * 50)
    monkeypatch.setattr(runtime, "RELEASE_DEADLINE_SECONDS", 0.01)
    reads = iter(["ok", "fail", "fail", "ok", "ok"])

    def rows(*_args):
        if next(reads) == "fail":
            raise RuntimeError("registry unavailable")
        return [
            {
                "worker_run": "reporting-0a1b2c3d",
                "owner": "reporting",
                "lifecycle": "active",
                "backend_pid": 11,
                "backend_start": "2026-09-26 20:16:00+00",
            }
        ]

    monkeypatch.setattr(runtime.observe, "registry", rows)
    assert "ends NOT PROVEN" in attempt(run)
    assert run.state["release"]["outcome"] == "reply_not_received"
    assert "ends NOT PROVEN" in attempt(run)
    attempt(run)
    assert_one_release_and_not_proven(run, gateway)


def test_a_retry_after_reopening_the_run_sends_nothing(run, gateway, monkeypatch):
    losing_reply(run, monkeypatch)
    reads = census_fails_after(monkeypatch, 1)
    registry(monkeypatch, *["active"] * 6)
    attempt(run)
    later = reopened(run)
    assert later.state["release"]["outcome"] == "reply_not_received"
    assert "ends NOT PROVEN" in attempt(later)
    reads["healthy"] = 10**6
    attempt(reopened(later))
    assert_one_release_and_not_proven(later, gateway)


class Truncated:
    """A reply whose body ends before the JSON does."""

    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, *_args):
        if isinstance(self.body, Exception):
            raise self.body
        return self.body


@pytest.mark.parametrize(
    "body",
    [b'{"run_id": "superbowl-2026', b"", b"null", http.client.IncompleteRead(b'{"run', 40)],
    ids=["truncated-json", "empty", "not-an-object", "incomplete-read"],
)
def test_a_reply_that_cannot_be_read_is_an_unknown_outcome(monkeypatch, body):
    class Opener:
        def open(self, request, timeout):
            return Truncated(body)

    monkeypatch.setattr(runtime.urllib.request, "build_opener", lambda *a: Opener())
    with pytest.raises(runtime.ControlFailed) as raised:
        runtime._post(1, "/release", "k", "run")
    assert raised.value.uncertain is True
    assert "could not be read" in str(raised.value)


def test_a_truncated_reply_to_the_release_ends_not_proven_and_a_retry_sends_nothing(
    run, gateway, monkeypatch
):
    class Opener:
        def open(self, request, timeout):
            run.controls.append(("export", "release"))
            return Truncated(b'{"run_id": "superbowl-2026')

    monkeypatch.setattr(runtime.urllib.request, "build_opener", lambda *a: Opener())
    # The real control and its real post, put back through monkeypatch so its undo still works.
    monkeypatch.setattr(run, "control", runtime.SundayRun.control.__get__(run))
    run.controls = []
    run.state["authorizations"] = [
        {
            "tool": "release_horizon",
            "owner": "reporting",
            "decision": "ALLOW",
            "consumed": True,
            "authorization_id": "b" * 32,
        }
    ]
    fake_observe(monkeypatch, [census(holder()), census(None, present=False)])
    registry(monkeypatch, "active", "released", "released")
    first = attempt(run)
    assert "couldn't confirm whether the export released its transaction" in first
    assert "did not answer" not in first
    assert "never answered" not in attempt(reopened(run))
    assert "ends NOT PROVEN" in attempt(reopened(run))
    assert_one_release_and_not_proven(run, gateway)


def test_a_refused_connection_stays_retryable_and_leaves_no_marker(run, gateway, monkeypatch):
    losing_reply(run, monkeypatch, uncertain=False)
    fake_observe(monkeypatch, [census(holder())])
    with pytest.raises(runtime.ControlFailed):
        run.release_horizon()
    release = run.state["release"]
    assert "outcome" not in release and "dispatched_at" not in release
    assert release["released_at"] is None


def test_a_release_answered_before_a_census_failure_is_never_sent_again(run, gateway, monkeypatch):
    """The owner answered, then the census read that follows failed. The answer's time is saved
    with the cleared marker, so a reopened run refuses a second release and asks for nothing."""
    census_fails_after(monkeypatch, healthy_reads=1)
    registry(monkeypatch, *["active"] * 4)
    with pytest.raises(RuntimeError, match="census unavailable"):
        run.release_horizon()
    saved = json.loads((run.folder / "state.json").read_text())["release"]
    assert saved["released_at"], "the answer's time was saved before the census read"
    assert "outcome" not in saved and "dispatched_at" not in saved
    with pytest.raises(ValueError):
        reopened(run).release_horizon()
    assert len(gateway) == 1, "one authorization was asked for"
    assert run.controls == [("export", "release")], "one release was sent"
