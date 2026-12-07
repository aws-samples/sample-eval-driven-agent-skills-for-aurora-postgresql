"""A Sunday owner left faulted after its one authorized resume cannot earn RECOVERED.

One rule (``superbowl_evidence.owner_faulted``) decides which owner states after a resume are a
fault. These tests run the real ``finish``, the real checks, the frozen reference recovery
check and the real receipt writer; only the drain's observations are simulated.
"""

# ruff: noqa: F811  (a test parameter named like an imported fixture is the pytest idiom)
import copy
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
from test_superbowl_runtime import gateway, run  # noqa: E402, F401  (imported fixtures)

KITCHEN_AUTHORIZATION = {
    "tool": "resume_kitchen",
    "owner": "kitchen",
    "authorization_id": "c" * 32,
    "decision": "ALLOW",
    "consumed": True,
}


def kitchen_variant(observations, status):
    """A kitchen the incident stopped, resumed once under its permit, now in ``status``."""
    observations["kitchen"] = {
        "status": status,
        "stopped_by_inject": True,
        "resumed_at": evidence_tests.at(24),
        "restart_count": 2,
        "authorization_id": "c" * 32,
    }
    observations["authorizations"].append(dict(KITCHEN_AUTHORIZATION))
    return observations


def observations_for(variant, status):
    observations = copy.deepcopy(evidence_tests.sample())
    if variant == "consumer":
        observations["consumer"]["status"] = status
    elif variant == "kitchen":
        kitchen_variant(observations, status)
    return observations


def write_owner_states(run, observations):
    """What each owner's state file says after the drain, which the controls read."""
    for name in ("consumer", "kitchen"):
        state = {k: observations[name].get(k) for k in ("status", "resumed_at")}
        (run.folder / f"{name}-state.json").write_text(json.dumps(state))


def finish_for(run, monkeypatch, observations):
    """Finish a run through the real checks, evaluator and receipt writer."""
    write_owner_states(run, observations)
    run.state["incident"]["kitchen_stopped"] = observations["kitchen"]["stopped_by_inject"]
    sunday_tests.finishing(run, monkeypatch, frozen=True)
    monkeypatch.setattr(runtime, "assess", superbowl_evidence.assess)
    monkeypatch.setattr(run, "observations", lambda drain: observations)
    code = run.finish()
    path = run.workspace / "03-super-bowl-sunday/live-receipt.json"
    return code, json.loads(path.read_text())


def failed_checks(receipt):
    return {check["id"]: check for check in receipt["mechanical"]["checks"] if not check["passed"]}


@pytest.mark.parametrize("variant", ["consumer", "kitchen"])
def test_a_healthy_owner_after_its_resume_is_still_recovered(
    run, gateway, monkeypatch, capsys, variant
):
    status = {"consumer": "ADVANCED", "kitchen": "DELIVERING"}[variant]
    code, receipt = finish_for(run, monkeypatch, observations_for(variant, status))
    out = capsys.readouterr().out
    assert code == 0 and receipt["recovered"] is True, out
    assert failed_checks(receipt) == {}
    assert "faulted again" not in out


@pytest.mark.parametrize(
    "variant,status,check",
    [
        ("consumer", "UNCERTAIN", "consumer_repaired"),
        ("consumer", "RECONCILIATION_REQUIRED", "consumer_repaired"),
        ("consumer", "UNAVAILABLE", "consumer_repaired"),
        ("kitchen", "UNAVAILABLE", "kitchen_delivering"),
        ("kitchen", "STOPPED", "kitchen_delivering"),
    ],
)
def test_a_faulted_owner_after_its_resume_ends_not_proven_and_sends_nothing(
    run, gateway, monkeypatch, capsys, variant, status, check
):
    code, receipt = finish_for(run, monkeypatch, observations_for(variant, status))
    out = capsys.readouterr().out
    assert code == 1 and receipt["recovered"] is False, out
    assert "NOT PROVEN" in out
    failed = failed_checks(receipt)
    assert check in failed, sorted(failed)
    pretty = status.lower().replace("_", " ")
    assert status in failed[check]["detail"] or pretty in failed[check]["detail"]
    assert f"The {variant} faulted again after its one authorized resume" in out
    assert "no second resume was sent" in out and "start-over sunday" in out
    retry = run.repair_consumer if variant == "consumer" else run.resume_kitchen
    with pytest.raises(ValueError, match="faulted again after its one authorized resume"):
        retry()
    assert gateway == [] and run.controls == [], "no authorization asked, nothing sent"


def test_every_state_an_owner_can_report_is_classified():
    delivering = {"IDLE", "ADVANCED", "DELIVERING", "RESUMED"}
    faulted = {
        "SCHEMA_MISMATCH",
        "RECONCILIATION_REQUIRED",
        "UNAVAILABLE",
        "STOPPED",
        "UNCERTAIN",
    }
    rule = superbowl_evidence.owner_faulted
    assert not any(rule({"status": status}) for status in delivering)
    assert all(rule({"status": status}) for status in faulted)
    assert rule({}) and rule({"status": None}), "an unreadable state is never healthy"
    assert superbowl_evidence.STUCK <= faulted


def test_the_drain_stops_waiting_for_a_paused_consumer_after_its_resume(run, monkeypatch):
    monkeypatch.setattr(runtime, "stop_workers", lambda sunday: [])
    monkeypatch.setattr(runtime.observe, "committed_orders", lambda *a: [{"order_id": "o-9"}])
    monkeypatch.setattr(run, "ticketed", lambda: set())
    monkeypatch.setattr(run, "stop_worker", lambda name: None)
    monkeypatch.setattr(run, "_checkout_drained", lambda: True)
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: pytest.fail("kept waiting"))
    path = run.folder / "consumer-state.json"
    path.write_text(json.dumps({"status": "UNCERTAIN", "resumed_at": "2026-09-26T20:24:00+00:00"}))
    drained = run.drain()
    assert drained["consumer_caught_up"] is False and drained["workers_stopped"] is True
