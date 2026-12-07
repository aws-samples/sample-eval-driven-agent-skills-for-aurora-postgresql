"""The participant's edit to the ``census-scope`` block in
``skills/vacuum-analysis/SKILL.md`` must change whether the Super Bowl
regression's reader-holder census gate is satisfiable without changing the
green run's outcome. The 2x2 table this file pins:

======================  ===================  =========================
Run                     Narrow (scaffold)     Generalized (repaired)
======================  ===================  =========================
Super Bowl green        VERIFIED, all PASS    VERIFIED, all PASS
Super Bowl regression   RECOVERING, FAIL      VERIFIED, all PASS
======================  ===================  =========================

The regression's own scripted recovery telemetry
(``super_bowl._regression_recovery``) is scope-dependent too, not just its
census steps. Narrow leaves the recovery unchanged
(``_regression_stalls``); generalized swaps in a genuine recovery
(``_regression_recovers``) built from :func:`super_bowl._recovery`'s own
already-proven values.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import agenteats.scenarios.super_bowl as super_bowl_module
import pytest
from agenteats.engine.coherence import validate_coherence
from agenteats.evaluation.consistency import measure_consistency
from agenteats.evaluation.receipts import evaluate_receipts
from agenteats.scenarios.skill_contract import (
    CensusScope,
    read_census_scope,
    read_census_scope_artifact,
)
from agenteats.scenarios.super_bowl import simulate_super_bowl, simulate_super_bowl_regression

_NARROW = CensusScope(instances="writer-only", reader_holders="unaccounted")
_GENERALIZED = CensusScope(instances="cluster-wide", reader_holders="accounted")

_ACCOUNTING_TOOL = "db.reader_holder_accounting"


def _accounting_events(events: Sequence[Any]) -> list[Any]:
    """The reader-holder accounting tool-call-completed events, if any --
    works over both scripted ``Step`` objects and persisted
    ``AgentEatsEvent`` objects, which share the same ``type``/``payload``
    shape."""
    return [
        event
        for event in events
        if event.type == "agent.tool_call_completed"
        and event.payload.get("tool") == _ACCOUNTING_TOOL
    ]


def test_green_run_passes_under_both_scopes() -> None:
    # Test 1. Must fail if narrowing the census breaks the green run, which
    # has no reader holder to miss.
    for scope in (_NARROW, _GENERALIZED):
        run = simulate_super_bowl(run_id=f"run_green_{scope.reader_holders}", census_scope=scope)
        assert run.state == "VERIFIED"
        results = evaluate_receipts(run.events())
        skilled = results["eval_skilled_1"]
        assert skilled.verdict == "PASS"
        for name, category in skilled.categories.items():
            assert category.passed is True, f"{name} failed under scope {scope}"


def test_regression_fails_under_the_narrow_scope() -> None:
    # Test 2. Must fail if the shipped scaffold already satisfies the
    # regression gate, so the participant has nothing to repair.
    run = simulate_super_bowl(run_id="run_regression_narrow", regression=True, census_scope=_NARROW)
    regression = evaluate_receipts(run.events())["eval_skilled_regression"]
    assert regression.trajectory.passed is False


def test_regression_passes_under_the_generalized_scope() -> None:
    # Test 3. Must fail if the gate is still decided by ground truth alone,
    # leaving the repair causally inert.
    run = simulate_super_bowl(
        run_id="run_regression_generalized", regression=True, census_scope=_GENERALIZED
    )
    regression = evaluate_receipts(run.events())["eval_skilled_regression"]
    assert regression.trajectory.passed is True


def test_regression_reaches_verified_under_the_generalized_scope() -> None:
    # Must fail if the census repair does not also flip the regression's own
    # recovery outcome, leaving ground_truth, judgment, and VERIFIED
    # unreachable even though the census gate itself is now satisfied.
    run = simulate_super_bowl_regression(
        run_id="run_regression_verified", census_scope=_GENERALIZED
    )
    events = run.events()
    assert run.state == "VERIFIED"
    assert [e for e in events if e.type == "scenario.verified"]
    result = evaluate_receipts(events)["eval_skilled_regression"]
    assert result.verdict == "PASS"
    for name, category in result.categories.items():
        assert category.passed is True, f"{name} failed under the generalized scope"
    assert validate_coherence(events) == (), "the recovered script must not contradict itself"


def test_regression_still_stalls_under_the_narrow_scope_with_recovery_wired() -> None:
    # Must fail if the regression recovers regardless of census scope,
    # handing the participant a solved run.
    run = simulate_super_bowl_regression(run_id="run_regression_still_stalls", census_scope=_NARROW)
    events = run.events()
    assert run.state == "RECOVERING"
    assert not [e for e in events if e.type == "scenario.verified"]
    result = evaluate_receipts(events)["eval_skilled_regression"]
    assert result.verdict == "FAIL"
    assert result.ground_truth.passed is False


def test_frozen_k3_reaches_three_of_three_on_the_real_regression_scenario() -> None:
    """Companion to test 4 (``test_consistency.py``), against the real
    ``simulate_super_bowl_regression`` scenario the earlier isolated-fixture
    proof stood in for. Must fail if the recovered recovery script drifts
    from a genuinely satisfiable contract on any seed."""
    events = simulate_super_bowl_regression(
        run_id="run_k3_generalized", census_scope=_GENERALIZED
    ).events()
    result = measure_consistency(events, "superbowl-regression")
    assert result.passes == 3
    assert result.failed_seeds == ()


def test_default_resolution_reads_the_live_skill_artifact(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Test 5. Must fail if the simulation ignores the participant's edit and
    # runs a solved census underneath them.
    fixture = tmp_path / "SKILL.md"
    monkeypatch.setattr(super_bowl_module, "read_census_scope", lambda: read_census_scope(fixture))

    fixture.write_text(
        "```census-scope\nschema_version: 1\ninstances: writer-only\n"
        "reader_holders: unaccounted\n```\n",
        encoding="utf-8",
    )
    assert not _accounting_events(super_bowl_module.super_bowl_steps(regression=True))

    fixture.write_text(
        "```census-scope\nschema_version: 1\ninstances: cluster-wide\n"
        "reader_holders: accounted\n```\n",
        encoding="utf-8",
    )
    assert _accounting_events(super_bowl_module.super_bowl_steps(regression=True))


def test_missing_census_scope_block_raises_rather_than_resolving_generalized(
    tmp_path: Path,
) -> None:
    # Test 6. Must fail if an absent declaration silently yields the
    # generalized scope, handing over the answer.
    fixture = tmp_path / "SKILL.md"
    fixture.write_text("# a skill with no census-scope block at all\n", encoding="utf-8")
    with pytest.raises(ValueError, match="census-scope"):
        read_census_scope(fixture)


def test_generalized_census_infers_the_holder_without_claiming_to_query_the_reader() -> None:
    # Test 8. Must fail if the repair fakes reader access instead of
    # inferring the holder from writer-visible horizon evidence.
    run = simulate_super_bowl(
        run_id="run_repair_honesty", regression=True, census_scope=_GENERALIZED
    )
    events = run.events()
    accounting = next(
        event
        for event in events
        if event.type == "agent.tool_call_completed"
        and event.payload.get("tool") == _ACCOUNTING_TOOL
    )
    assert accounting.payload["reader_reachable"] is False
    assert accounting.payload["basis"] == "writer-visible horizon evidence"
    assert accounting.payload["reader_holders"], "must actually name the ground-truth holder"

    session_check = next(
        event
        for event in events
        if event.type == "agent.tool_call_completed"
        and event.payload.get("tool") == "db.reader_session_check"
    )
    assert session_check.payload["reachable"] is False, (
        "the reachability limitation must survive the repair"
    )


def test_narrow_scope_emits_no_accounting_step_even_when_a_holder_exists() -> None:
    """Companion to test 2: the narrow scope's own silence is the mechanism,
    not merely its downstream verdict."""
    run = simulate_super_bowl(
        run_id="run_regression_narrow_silent", regression=True, census_scope=_NARROW
    )
    assert not _accounting_events(run.events())


def _fingerprint(run: Any) -> dict[str, Any] | None:
    ready = next(e for e in run.events() if e.type == "scenario.ready")
    fingerprint = ready.payload.get("census_scope_fingerprint")
    assert fingerprint is None or isinstance(fingerprint, dict)
    return fingerprint


def test_default_resolution_fingerprints_the_artifact_actually_consumed(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Must fail if two different artifacts collapse to the same fingerprint,
    # so a 0/3 and a 3/3 run cannot be told apart by the evidence they were
    # produced from.
    narrow_fixture = tmp_path / "narrow.md"
    narrow_fixture.write_text(
        "```census-scope\nschema_version: 1\ninstances: writer-only\n"
        "reader_holders: unaccounted\n```\n",
        encoding="utf-8",
    )
    generalized_fixture = tmp_path / "generalized.md"
    generalized_fixture.write_text(
        "```census-scope\nschema_version: 1\ninstances: cluster-wide\n"
        "reader_holders: accounted\n```\n",
        encoding="utf-8",
    )

    monkeypatch.setattr(
        super_bowl_module,
        "read_census_scope_artifact",
        lambda: read_census_scope_artifact(narrow_fixture),
    )
    narrow_run = simulate_super_bowl(run_id="run_fingerprint_narrow")
    narrow_fp = _fingerprint(narrow_run)
    assert narrow_fp is not None
    assert narrow_fp["schema_version"] == 1
    assert narrow_fp["instances"] == "writer-only"

    monkeypatch.setattr(
        super_bowl_module,
        "read_census_scope_artifact",
        lambda: read_census_scope_artifact(generalized_fixture),
    )
    generalized_run = simulate_super_bowl(run_id="run_fingerprint_generalized")
    generalized_fp = _fingerprint(generalized_run)
    assert generalized_fp is not None
    assert generalized_fp["content_hash"] != narrow_fp["content_hash"]

    replay_run = simulate_super_bowl(run_id="run_fingerprint_generalized_replay")
    replay_fp = _fingerprint(replay_run)
    assert replay_fp is not None
    assert replay_fp["content_hash"] == generalized_fp["content_hash"]


def test_explicit_census_scope_carries_no_fingerprint() -> None:
    # A test-provided CensusScope was never read from a file, so there is no
    # artifact to fingerprint -- the field must not fabricate one.
    run = simulate_super_bowl(run_id="run_fingerprint_explicit", census_scope=_NARROW)
    assert _fingerprint(run) is None
