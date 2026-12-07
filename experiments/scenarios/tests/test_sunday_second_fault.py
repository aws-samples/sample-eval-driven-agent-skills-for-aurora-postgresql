"""A Sunday owner that faults after its one authorized resume ends the run NOT PROVEN.

A second fault authorizes nothing: no second resume, no second authorization, no second
kitchen effect. Mitigation: a repair that survives a second fault needs a new authorization
contract (``docs/build-reference.md``, Open items).
"""

# ruff: noqa: F811  (a test parameter named like an imported fixture is the pytest idiom)
import hashlib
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
import test_superbowl_evidence as evidence_tests  # noqa: E402
import test_superbowl_runtime as sunday_tests  # noqa: E402
from test_run_journal_cli import cli  # noqa: E402
from test_superbowl_runtime import gateway, run  # noqa: E402, F401  (imported fixtures)

RESUMED = "2026-09-26T20:24:00+00:00"
ALLOWED = {
    "tool": "resume_consumer",
    "owner": "orders_cdc",
    "decision": "ALLOW",
    "consumed": True,
    "authorization_id": "a" * 32,
}


def owner_state(sunday, name, status):
    path = sunday.folder / f"{name}-state.json"
    path.write_text(
        json.dumps({"status": status, "resumed_at": RESUMED, "authorization_id": "a" * 32})
    )
    return path


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("status", ["RECONCILIATION_REQUIRED", "SCHEMA_MISMATCH", "UNCERTAIN"])
def test_a_second_consumer_fault_refuses_a_second_resume_and_names_what_to_do(run, gateway, status):
    run.state["authorizations"] = [dict(ALLOWED)]
    state = owner_state(run, "consumer", status)
    before = (digest(state), json.dumps(run.state, sort_keys=True))
    with pytest.raises(ValueError) as refused:
        run.repair_consumer()
    message = str(refused.value)
    assert (
        f"The consumer faulted again after its one authorized resume (status {status})" in message
    )
    assert "cannot be used again" in message and "ends NOT PROVEN" in message
    assert "live sunday finish" in message and "start-over sunday" in message
    assert message.endswith("deletes nothing). Nothing was sent.")
    assert gateway == [] and run.controls == [], "no authorization asked, nothing sent"
    assert (digest(state), json.dumps(run.state, sort_keys=True)) == before


def test_a_second_kitchen_fault_cannot_authorize_a_second_kitchen_effect(run, gateway):
    run.state["incident"]["kitchen_stopped"] = True
    owner_state(run, "kitchen", "UNAVAILABLE")
    with pytest.raises(ValueError, match="The kitchen faulted again after its one authorized"):
        run.resume_kitchen()
    assert gateway == [] and run.controls == []


@pytest.mark.parametrize("status", ["ADVANCED", "IDLE", "RESUMED"])
def test_a_consumer_that_is_delivering_keeps_the_ordinary_refusal(run, gateway, status):
    owner_state(run, "consumer", status)
    with pytest.raises(ValueError, match="already resumed; repeating it") as refused:
        run.repair_consumer()
    assert "faulted" not in str(refused.value)
    assert gateway == [] and run.controls == []


def test_the_first_resume_is_unchanged(run, gateway, capsys):
    run.repair_consumer()
    assert gateway == [("resume_consumer", "orders_cdc", "orders_cdc-0a1b2c3d")]
    assert "Consumer repaired" in capsys.readouterr().out


def finish_with(sunday, monkeypatch, status, *, repaired):
    """A run ready to finish whose consumer ends in ``status`` and whose one check is ``repaired``."""
    sunday_tests.finishing(sunday, monkeypatch, frozen=True)
    consumer = {"status": status, "resumed_at": RESUMED}
    monkeypatch.setattr(sunday, "observations", lambda drain: {"consumer": consumer})
    verdict = runtime.assess({})
    monkeypatch.setattr(
        runtime,
        "assess",
        lambda observations: {
            **verdict,
            "checks": {"consumer_repaired": repaired},
            "details": {"consumer_repaired": "detail"},
        },
    )


def test_finish_after_a_second_fault_is_not_proven_and_says_what_to_do(run, monkeypatch, capsys):
    finish_with(run, monkeypatch, "RECONCILIATION_REQUIRED", repaired=False)
    assert run.finish() == 1
    out = capsys.readouterr().out
    assert "NOT PROVEN: mechanical checks failed: consumer_repaired" in out
    assert "no second resume was sent" in out and "start-over sunday" in out
    assert run.controls == [] and not list(run.folder.glob("*repaired*"))


def test_a_healthy_finish_prints_no_fault_instruction(run, monkeypatch, capsys):
    finish_with(run, monkeypatch, "ADVANCED", repaired=True)
    assert run.finish() == 0
    out = capsys.readouterr().out
    assert "RECOVERED" in out and "faulted again" not in out


def test_the_check_detail_names_the_second_fault():
    observations = evidence_tests.sample()
    observations["consumer"]["status"] = "RECONCILIATION_REQUIRED"
    passed, detail = superbowl_evidence._consumer_repaired(observations)
    assert passed is False
    assert detail.endswith("faulted again after its one resume (status RECONCILIATION_REQUIRED)")
    healthy, detail = superbowl_evidence._consumer_repaired(evidence_tests.sample())
    assert healthy is True and "faulted" not in detail


def test_the_named_command_keeps_the_run(tmp_path):
    """``start-over sunday`` runs on a run stopped after a second fault and moves its records."""
    folder = tmp_path / "03-super-bowl-sunday"
    cli(tmp_path, "init", "sunday")
    run_id = "superbowl-20260926T201500Z-1a2b3c4d"
    live = folder / "live"
    (live / run_id).mkdir(parents=True)
    (live / "current.txt").write_text(run_id + "\n")
    (live / run_id / "state.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "started_at": "2026-09-26T20:15:00+00:00",
                "pids": {},
                "incident_established": True,
                "probes": [],
            }
        )
    )
    (live / run_id / "consumer-state.json").write_text(
        json.dumps({"status": "RECONCILIATION_REQUIRED", "resumed_at": RESUMED})
    )
    before = {p.name: digest(p) for p in (live / run_id).iterdir()}
    result = cli(tmp_path, "start-over", "sunday")
    assert result.returncode == 0, result.stderr
    (archive,) = (tmp_path / ".archive").iterdir()
    assert {p.name: digest(p) for p in (archive / "live" / run_id).iterdir()} == before
    assert runtime.parser(tmp_path).parse_args(["superbowl", "finish"]).action == "finish"
