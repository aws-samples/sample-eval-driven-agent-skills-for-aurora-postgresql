"""Midweek's and Friday's Finish run again after an earlier Finish drained and failed.

The services' status, the provider's ledger and a fresh checkout window died with the
workers, and ``raw-recovery-observations`` is a file the participant can write. A second
Finish therefore reports NOT PROVEN, names what to do next and sends, measures and reads
nothing from a service. Mitigation: a resumable Finish needs a producer-written, run-bound
record of those observations (``docs/build-reference.md``, Open items).
"""

import hashlib
import json
import sys
import urllib.error
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import friday_runtime  # noqa: E402
import lane  # noqa: E402
import midweek_runtime  # noqa: E402
import test_friday_live_runtime as friday_tests  # noqa: E402
import test_participant_midweek_live_runtime as midweek_tests  # noqa: E402
from test_run_journal_cli import cli  # noqa: E402

GONE = urllib.error.URLError(ConnectionRefusedError(111, "Connection refused"))


def midweek_run(tmp_path, monkeypatch):
    # The fixture's clock, twice over: the window's two stamps, then the receipt's.
    midweek_tests.fake_clock(
        monkeypatch, *(["2026-09-24T21:05:00Z", "2026-09-24T21:06:00Z", "2026-09-24T21:09:00Z"] * 2)
    )
    run = midweek_tests.finishing_run(tmp_path, midweek_tests.relabeled(midweek_tests.sample()))
    run.lab = "midweek"
    run.persist = lambda: save_state(run)
    return run


def friday_run(tmp_path, monkeypatch):
    run = friday_tests.finishing_run(
        tmp_path, monkeypatch, friday_tests.sample(), friday_tests.REFERENCE
    )
    friday_tests.fake_clock(monkeypatch, *([friday_tests.at(190), friday_tests.at(250)] * 2))
    run.persist = lambda: save_state(run)
    return run


def save_state(run):
    (run.folder / "state.json").write_text(json.dumps(run.state, default=str))


def drain_then_fail(run, failing):
    """Make ``finish`` fail on its first read after the drain."""

    def fail(*_args, **_kwargs):
        raise OSError("connection reset by peer")

    setattr(run, failing, fail)
    with pytest.raises(OSError, match="connection reset"):
        run.finish()
    assert run.state["finish_drained_at"]


def fingerprints(folder):
    return {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(folder.iterdir())
        if path.is_file()
    }


def forbid_everything(run, monkeypatch, names):
    """Any contact with a service, the database, the clock window or a stop fails the test."""

    def refuse(name):
        def called(*_args, **_kwargs):
            pytest.fail(f"a retried Finish called {name}")

        return called

    for name in names:
        monkeypatch.setattr(run, name, refuse(name))
    monkeypatch.setattr(lane, "measure_window", refuse("measure_window"))


MIDWEEK_CONTACTS = ("worker", "control", "probe", "sql", "events", "stop", "launch")
FRIDAY_CONTACTS = (
    "provider_ledger",
    "independent_reads",
    "observe_release",
    "owner_events",
    "launches",
    "stop",
    "probe_checkout",
    "terminate",
    "checkpoint",
    "contain",
)


@pytest.mark.parametrize("lab", ["midweek", "friday"])
def test_a_retried_finish_is_not_proven_and_sends_nothing(tmp_path, monkeypatch, capsys, lab):
    if lab == "midweek":
        run, failing, contacts = midweek_run(tmp_path, monkeypatch), "sql", MIDWEEK_CONTACTS
    else:
        run, failing, contacts = (
            friday_run(tmp_path, monkeypatch),
            "independent_reads",
            FRIDAY_CONTACTS,
        )
    drain_then_fail(run, failing)
    capsys.readouterr()
    # A participant-writable observation that would pass is planted; it must not be used.
    planted = run.folder / "raw-recovery-observations-deadbeef0000.json"
    planted.write_text(json.dumps({"run_id": run.state["run_id"], "forged": "recovered"}))
    before = fingerprints(run.folder)
    forbid_everything(run, monkeypatch, contacts)

    assert run.finish() == 1

    out = capsys.readouterr().out
    assert out.startswith("NOT PROVEN: Finish stopped this run's services and then failed.")
    assert "no receipt is built from them" in out
    assert "Nothing was sent again: no checkout" in out
    assert f"live {lab} start" in out and f"start-over {lab}" in out
    assert "deletes nothing" in out
    assert not (run.workspace / run.folder.parents[1].name / "live-receipt.json").exists()
    after = fingerprints(run.folder)
    added = set(after) - set(before)
    assert len(added) == 1 and next(iter(added)).startswith("finish-unproven-")
    assert {name: after[name] for name in before} == before, "no record was changed or removed"
    record = json.loads((run.folder / next(iter(added))).read_text())
    assert record["result"] == "NOT PROVEN" and planted.name in record["kept"]
    assert run.finish() == 1, "asking again gives the same answer and still contacts nothing"


@pytest.mark.parametrize("lab", ["midweek", "friday"])
def test_a_healthy_finish_is_unchanged(tmp_path, monkeypatch, capsys, lab):
    run = (
        midweek_run(tmp_path, monkeypatch)
        if lab == "midweek"
        else friday_run(tmp_path, monkeypatch)
    )
    assert run.finish() == 0
    out = capsys.readouterr().out
    assert "RECOVERED" in out and "NOT PROVEN" not in out
    assert "Your recovery check: PASS" in out
    assert not list(run.folder.glob("finish-unproven-*.json"))


def test_a_finish_that_failed_before_the_drain_still_measures_again(tmp_path, monkeypatch):
    run = midweek_run(tmp_path, monkeypatch)
    run.state["pids"] = {}

    def refuse_to_stop():
        raise ValueError("a did not stop; every other worker did")

    run.stop = refuse_to_stop
    with pytest.raises(ValueError, match="did not stop"):
        run.finish()
    assert "finish_drained_at" not in run.state
    run.stop = lambda: None
    midweek_tests.fake_clock(
        monkeypatch, "2026-09-24T21:05:00Z", "2026-09-24T21:06:00Z", "2026-09-24T21:09:00Z"
    )
    assert run.finish() == 0, "a Finish that never drained can still run"


def test_a_retry_after_the_receipt_was_written_reports_that_receipt(tmp_path, monkeypatch, capsys):
    run = midweek_run(tmp_path, monkeypatch)
    assert run.finish() == 0
    capsys.readouterr()
    forbid_everything(run, monkeypatch, MIDWEEK_CONTACTS)
    assert run.finish() == 0
    out = capsys.readouterr().out
    assert "already wrote its receipt" in out and "RECOVERED" in out
    assert "live midweek start" not in out, "a recovered run needs no next step"
    assert len(list(run.folder.glob("live-recovery-*.json"))) == 1


def test_a_retry_after_a_not_proven_receipt_says_what_to_do_next(tmp_path, monkeypatch, capsys):
    """The Incident Lab leaves Finish open after NOT PROVEN, so a second press is likely: it
    reports the receipt, sends nothing, and names the commands that start again."""
    midweek_tests.fake_clock(
        monkeypatch, *(["2026-09-24T21:05:00Z", "2026-09-24T21:06:00Z", "2026-09-24T21:09:00Z"] * 2)
    )
    observations = midweek_tests.relabeled(midweek_tests.sample())
    observations["database_rows"].pop()
    run = midweek_tests.finishing_run(tmp_path, observations)
    run.lab = "midweek"
    run.persist = lambda: save_state(run)
    assert run.finish() == 1
    capsys.readouterr()
    forbid_everything(run, monkeypatch, MIDWEEK_CONTACTS)
    assert run.finish() == 1
    out = capsys.readouterr().out
    assert "already wrote its receipt" in out and "NOT PROVEN" in out
    assert "live midweek start" in out and "start-over midweek" in out
    assert len(list(run.folder.glob("live-recovery-*.json"))) == 1


@pytest.mark.parametrize("lab", ["midweek", "friday"])
def test_the_named_commands_exist_and_keep_the_run(tmp_path, monkeypatch, capsys, lab):
    """``start-over`` is the command the message names: it runs on this state and moves, never
    deletes, the run's records. ``live <lab> start`` parses in the lab's own parser."""
    if lab == "midweek":
        run, failing, runtime = midweek_run(tmp_path, monkeypatch), "sql", midweek_runtime
        folder = "01-midweek-munch"
    else:
        run, failing, runtime = (
            friday_run(tmp_path, monkeypatch),
            "independent_reads",
            friday_runtime,
        )
        folder = "02-friday-frenzy"
    drain_then_fail(run, failing)
    assert run.finish() == 1
    run_id = run.state["run_id"]
    saved = {
        "run_id": run_id,
        "started_at": run.state["started_at"],
        "pids": {},
        "incident_established": True,
        "probes": [],
        "finish_drained_at": run.state["finish_drained_at"],
    }
    (run.folder / "state.json").write_text(json.dumps(saved))
    (run.base if hasattr(run, "base") else run.folder.parent).joinpath("current.txt").write_text(
        run_id + "\n"
    )
    before = fingerprints(run.folder)
    assert runtime.arguments([lab, "start"], run.workspace).action == "start"

    result = cli(run.workspace, "start-over", lab)

    assert result.returncode == 0, result.stderr
    (archive,) = (run.workspace / ".archive").iterdir()
    assert archive.name.startswith(folder)
    assert fingerprints(archive / "live" / run_id) == before, "every record moved, byte for byte"
    assert not (run.workspace / folder / "live" / run_id).exists()


@pytest.mark.parametrize("lab", ["midweek", "friday"])
def test_live_start_may_begin_a_new_run_after_the_unproven_finish(tmp_path, monkeypatch, lab):
    """The message's ``live <lab> start``: its gate (``require_no_active_run``) refuses only a
    run whose workers still run, and the drained Finish stopped them, so a new run may begin."""
    if lab == "midweek":
        run, failing = midweek_run(tmp_path, monkeypatch), "sql"
    else:
        run, failing = friday_run(tmp_path, monkeypatch), "independent_reads"
    drain_then_fail(run, failing)
    assert run.finish() == 1
    run.base = run.folder.parent
    (run.base / "current.txt").write_text(run.state["run_id"] + "\n")
    stopped = []
    monkeypatch.setattr(run, "_require_account", lambda: None)
    monkeypatch.setattr(lane, "stop_other_labs", lambda *_: stopped.append(True) or [])
    monkeypatch.setattr(run, "load", lambda: run)
    monkeypatch.setattr(lane, "_running_among", lambda folder, pids: [])
    run.require_no_active_run()
    assert stopped == [True]
    monkeypatch.setattr(lane, "_running_among", lambda folder, pids: list(pids) or ["worker"])
    with pytest.raises(ValueError, match="still active"):
        run.require_no_active_run()
