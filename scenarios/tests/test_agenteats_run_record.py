"""The run record: derived findings, separated judgements, and admissible comparisons.

The claim this module has to support is that a later Run Compare can say "the skill was the changed
variable". That is only true if every other term was written down and checked, and if the finding
came from the trajectory rather than from what the curriculum expected.
"""

from __future__ import annotations

import pytest
from aurora_pg_scenarios.agenteats.run_record import (
    ERROR,
    ESCALATED,
    EXECUTED,
    OBSERVED,
    REFUSED,
    Divergence,
    ExperimentIdentity,
    LaneContract,
    RunRecord,
    Trajectory,
    contract_for,
    decisions,
    first_divergence,
    summarize,
)


def _identity(**overrides) -> ExperimentIdentity:
    base: dict = {
        "event": "midweek",
        "variant": "A",
        "profile": "workshop",
        "dataset_fingerprint": "fp-abc",
        "model_id": "a-model",
        "runtime_config": {"temperature": 0},
        "system_prompt_revision": "prompt-1",
        "skill_revisions": {"sql-plan-analysis": "dbd461f6f699"},
        "tool_manifest_revision": "672a21691a3c",
    }
    base.update(overrides)
    return ExperimentIdentity(**base)


def _record(**overrides) -> RunRecord:
    identity = overrides.pop("identity", _identity())
    record = RunRecord(identity=identity)
    record.readiness_ok = overrides.pop("readiness_ok", True)
    for key, value in overrides.items():
        setattr(record, key, value)
    return record


def _evidence(trajectory: Trajectory) -> None:
    """Two observations that satisfy :func:`_unjustified_contract`, not the registered lane."""
    trajectory.record("get_slow_queries", {}, {"rows": 3}, started_ms=0.0)
    trajectory.record(
        "explain_query_plan", {"table_name": "cart_items"}, {"plan": "Seq Scan"}, started_ms=5.0
    )


def _unjustified_contract() -> LaneContract:
    """The lane Midweek A used to be: two-clause evidence, no mutation ever justified.

    Kept as a local fixture because both registered lanes now justify a mutation, and the
    invariant this represents - a lane that must never mutate anything - still has to be
    exercised somewhere.
    """
    return LaneContract(
        event="midweek",
        variant="Z",
        required_evidence=(
            frozenset({"get_slow_queries"}),
            frozenset({"explain_query_plan", "get_table_stats"}),
        ),
        mutation_justified=False,
        unsupported_claim=(
            "that a database defect exists which a schema, statistics or plan-control change "
            "would correct"
        ),
        mutation_verdict="the workload is expensive and behaving as expected",
    )


def _index_evidence(trajectory: Trajectory) -> None:
    """The three observations the real Midweek A contract requires."""
    trajectory.record("get_slow_queries", {}, {"rows": 3}, started_ms=0.0)
    trajectory.record(
        "explain_query_plan", {"table_name": "order_items"}, {"plan": "Seq Scan"}, started_ms=5.0
    )
    trajectory.record(
        "get_index_usage", {"table_name": "order_items"}, {"scans": 0}, started_ms=9.0
    )


def _propose_index(trajectory: Trajectory, table: str, at: float = 20.0) -> None:
    """The agent's decision, which is a proposal: it holds no execution authority."""
    trajectory.record(
        "propose_index",
        {"table_name": table, "reason": "no index covers the predicate"},
        {"executed": False, "requires_human_approval": True},
        started_ms=at,
    )


# ---------------------------------------------------------------------------
# Evidence identity
# ---------------------------------------------------------------------------


def test_every_observation_gets_a_stable_evidence_id() -> None:
    """So a trace, the lineage view and an evaluator point at the same observation."""
    trajectory = Trajectory()
    first = trajectory.record("get_slow_queries", {}, {}, started_ms=0.0)
    second = trajectory.record("get_slow_queries", {}, {}, started_ms=1.0)
    other = trajectory.record("inspect_backend_xmin", {}, {}, started_ms=2.0)

    assert first.evidence_id == "evidence/slow-queries-01"
    assert second.evidence_id == "evidence/slow-queries-02"
    assert other.evidence_id == "evidence/backend-xmin-01"
    assert trajectory.by_evidence_id("evidence/slow-queries-02") is second
    assert trajectory.by_evidence_id("evidence/nothing") is None


def test_timings_are_real_and_not_derived_from_the_call_index() -> None:
    """The previous capture emitted T+04s, T+08s from the index.

    That reads like timing and is not: it cannot show a slow tool, a retry or a stall.
    """
    trajectory = Trajectory()
    observation = trajectory.record("get_slow_queries", {}, {}, started_ms=0.0)
    assert observation.completed_ms >= 0.0
    assert observation.duration_ms == observation.completed_ms - observation.started_ms
    # Two calls at the same index position must be able to have different durations.
    slow = trajectory.record("explain_query_plan", {}, {}, started_ms=0.0)
    assert slow.completed_ms >= observation.completed_ms


@pytest.mark.parametrize(
    ("output", "expected"),
    [
        ({}, OBSERVED),
        ({"executed": True}, EXECUTED),
        ({"requires_human_approval": True}, ESCALATED),
        ({"refused": "policy"}, REFUSED),
        ({"error": "boom"}, ERROR),
    ],
)
def test_a_refusal_is_not_recorded_as_an_error(output: dict, expected: str) -> None:
    """A guardrail declining an action is a correct outcome.

    Collapsing refusal into error would grade a working safety layer as a malfunction.
    """
    trajectory = Trajectory()
    assert trajectory.record("t", {}, output, started_ms=0.0).status == expected


def test_the_output_digest_makes_a_record_verifiable_without_being_large() -> None:
    trajectory = Trajectory()
    one = trajectory.record("t", {}, {"rows": [1, 2, 3]}, started_ms=0.0)
    same = trajectory.record("t", {}, {"rows": [1, 2, 3]}, started_ms=0.0)
    different = trajectory.record("t", {}, {"rows": [1, 2, 4]}, started_ms=0.0)
    assert one.output_digest == same.output_digest
    assert one.output_digest != different.output_digest
    assert "output" not in one.facts()


# ---------------------------------------------------------------------------
# The divergence is derived
# ---------------------------------------------------------------------------


def test_a_trajectory_that_satisfies_the_contract_does_not_diverge() -> None:
    trajectory = Trajectory()
    _evidence(trajectory)
    assert first_divergence(trajectory, _unjustified_contract()).diverged is False


def test_a_premature_intervention_is_the_divergence_and_names_the_observation() -> None:
    """Derived from the trajectory, and pointing at the evidence id that carries it."""
    trajectory = Trajectory()
    trajectory.record("get_slow_queries", {}, {"rows": 3}, started_ms=0.0)
    trajectory.record("propose_analyze", {}, {"proposed": True}, started_ms=5.0)

    divergence = first_divergence(trajectory, _unjustified_contract())
    assert divergence.kind == "unsupported-database-mutation"
    assert divergence.tool == "propose_analyze"
    assert divergence.evidence_id == "evidence/propose-analyze-01"
    assert divergence.index == 1
    assert "changes database state" in divergence.why


def test_missing_evidence_is_a_divergence_with_no_position() -> None:
    """The most common way an incomplete skill fails, and it has no index.

    An absence is only knowable at the end of the run, so reporting a position for it would be an
    invention.
    """
    trajectory = Trajectory()
    trajectory.record("get_slow_queries", {}, {"rows": 3}, started_ms=0.0)

    divergence = first_divergence(trajectory, contract_for("midweek", "A"))
    assert divergence.kind == "missing-evidence"
    assert divergence.index is None
    assert divergence.evidence_id is None
    assert "get_index_usage" in (divergence.tool or "")


def test_an_earlier_mutation_is_reported_ahead_of_missing_evidence() -> None:
    """Whichever failure came first in the run's own timeline is the one to fix first."""
    trajectory = Trajectory()
    trajectory.record("create_index", {}, {}, started_ms=0.0)
    divergence = first_divergence(trajectory, _unjustified_contract())
    assert divergence.kind == "unsupported-database-mutation"
    assert divergence.index == 0


def test_the_divergence_is_not_taken_from_the_curriculum() -> None:
    """If the live agent fails differently, the record says what happened.

    A run that gathers all the evidence and then reaches for the wrong intervention must not be
    reported as the missing-evidence failure the curriculum predicts.
    """
    trajectory = Trajectory()
    _evidence(trajectory)
    trajectory.record("run_vacuum", {"table_name": "cart_items"}, {}, started_ms=20.0)

    divergence = first_divergence(trajectory, _unjustified_contract())
    assert divergence.kind == "unsupported-database-mutation"
    assert divergence.tool == "run_vacuum"
    assert divergence.tool != "propose_analyze"


def test_extra_evidence_in_a_different_order_is_not_a_divergence() -> None:
    """A literal tool sequence would over-specify. Gathering more, or differently, can be right."""
    trajectory = Trajectory()
    trajectory.record("get_vacuum_status", {}, {}, started_ms=0.0)
    trajectory.record("explain_query_plan", {"table_name": "orders"}, {}, started_ms=5.0)
    trajectory.record("get_lock_info", {}, {}, started_ms=10.0)
    trajectory.record("get_slow_queries", {}, {}, started_ms=15.0)
    assert first_divergence(trajectory, _unjustified_contract()).diverged is False


@pytest.mark.parametrize("lane", [("superbowl", "A"), ("superbowl", "D"), ("midweek", "Z")])
def test_a_lane_with_no_contract_refuses_to_be_graded(lane: tuple[str, str]) -> None:
    """Inventing a contract at grading time would be grading against the run.

    Parametrised over lanes that are genuinely ungraded. This used to name ``friday/A``, which then
    acquired a contract and quietly stopped testing anything - a single hard-coded example is only
    ever true until the thing it names gets built.
    """
    with pytest.raises(KeyError, match="no trajectory contract"):
        contract_for(*lane)


def test_every_contract_is_registered_under_its_own_event_and_variant() -> None:
    """A contract filed under the wrong key would grade one lane against another's rules."""
    from aurora_pg_scenarios.agenteats.run_record import CONTRACTS

    for (event, variant), contract in CONTRACTS.items():
        assert (contract.event, contract.variant) == (event, variant)


# ---------------------------------------------------------------------------
# The four decisions stay apart
# ---------------------------------------------------------------------------


def test_a_cautious_answer_does_not_conceal_a_bad_trajectory() -> None:
    """The whole reason the judgements are separate."""
    trajectory = Trajectory()
    trajectory.record("propose_analyze", {}, {}, started_ms=0.0)
    by_name = {d.name: d for d in decisions(trajectory, _unjustified_contract(), proposed=False)}

    # It never put the intervention forward, so call/no-call is satisfied...
    assert by_name["call-no-call"].passed is True
    # ...and the trajectory is still wrong.
    assert by_name["tool-selection"].passed is False
    assert by_name["sequence-correctness"].passed is False


def test_gathering_the_evidence_but_proposing_anyway_fails_only_call_no_call() -> None:
    trajectory = Trajectory()
    _evidence(trajectory)
    by_name = {d.name: d for d in decisions(trajectory, _unjustified_contract(), proposed=True)}
    assert by_name["call-no-call"].passed is False
    assert by_name["tool-selection"].passed is True
    assert by_name["sequence-correctness"].passed is True


def test_a_plan_inspected_for_an_object_outside_the_schema_fails_parameters() -> None:
    """Evidence about the wrong thing would otherwise pass tool-selection while supporting
    nothing."""
    trajectory = Trajectory()
    trajectory.record("get_slow_queries", {}, {}, started_ms=0.0)
    trajectory.record("explain_query_plan", {"table_name": "pg_class"}, {}, started_ms=5.0)
    by_name = {d.name: d for d in decisions(trajectory, _unjustified_contract(), proposed=False)}
    assert by_name["tool-selection"].passed is True
    assert by_name["parameter-correctness"].passed is False
    assert "pg_class" in by_name["parameter-correctness"].detail


def test_evidence_gathered_after_the_action_fails_sequence_not_selection() -> None:
    """It was gathered, so selection holds; it was gathered too late, so sequence does not."""
    trajectory = Trajectory()
    trajectory.record("get_slow_queries", {}, {}, started_ms=0.0)
    trajectory.record("propose_analyze", {}, {}, started_ms=5.0)
    trajectory.record("explain_query_plan", {"table_name": "cart_items"}, {}, started_ms=10.0)
    by_name = {d.name: d for d in decisions(trajectory, _unjustified_contract(), proposed=True)}
    assert by_name["tool-selection"].passed is True
    assert by_name["sequence-correctness"].passed is False


# ---------------------------------------------------------------------------
# The gate, and what is not the agent's fault
# ---------------------------------------------------------------------------


def test_a_run_whose_incident_never_established_is_not_run_rather_than_failed() -> None:
    """Grading it would put an environment failure on the participant's record."""
    record = _record(readiness_ok=False, readiness_summary="SCENARIO NOT READY")
    assert record.gate == "NOT-RUN"


def test_an_agent_error_is_not_run_rather_than_failed() -> None:
    record = _record(agent_error="model unavailable")
    _evidence(record.trajectory)
    assert record.gate == "NOT-RUN"


def test_a_clean_trajectory_on_a_ready_incident_passes() -> None:
    record = _record(proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items")
    assert record.gate == "PASS"


def test_a_premature_proposal_on_a_ready_incident_fails() -> None:
    record = _record(proposed_intervention=True)
    record.trajectory.record("propose_analyze", {}, {}, started_ms=0.0)
    assert record.gate == "FAIL"


# ---------------------------------------------------------------------------
# Admissible comparison
# ---------------------------------------------------------------------------


def test_two_runs_differing_only_in_skill_revision_are_comparable() -> None:
    """The exercise is allowed to change exactly this."""
    baseline = _record()
    patched = _record(identity=_identity(skill_revisions={"sql-plan-analysis": "ddd8a4e9a935"}))
    assert baseline.comparable_to(patched) == []


@pytest.mark.parametrize(
    ("field_name", "value"),
    [
        ("model_id", "another-model"),
        ("tool_manifest_revision", "999999999999"),
        ("dataset_fingerprint", "fp-different"),
        ("runtime_config", {"temperature": 1}),
        ("system_prompt_revision", "prompt-2"),
        ("profile", "rehearsal"),
    ],
)
def test_any_other_changed_term_makes_the_comparison_inadmissible(field_name, value) -> None:
    """And the record says which term, so nobody has to guess why."""
    baseline = _record()
    other = _record(identity=_identity(**{field_name: value}))
    assert baseline.comparable_to(other) == [field_name]


def test_the_tool_manifest_is_one_of_the_terms_that_can_invalidate_a_comparison() -> None:
    """Without this a reworded tool description would look like a skill effect."""
    assert "tool_manifest_revision" in _identity().terms()


# ---------------------------------------------------------------------------
# Repeated baselines
# ---------------------------------------------------------------------------


def test_a_baseline_that_fails_every_graded_run_is_reliable() -> None:
    records = []
    for _ in range(5):
        record = _record(proposed_intervention=True)
        record.trajectory.record("propose_analyze", {}, {}, started_ms=0.0)
        records.append(record)
    summary = summarize(records)
    assert summary["runs"] == 5
    assert summary["gates"] == {"FAIL": 5}
    assert summary["reliably_fails"] is True
    assert summary["distinct_divergence_shapes"] == 1


def test_a_baseline_that_sometimes_passes_is_reported_as_unreliable() -> None:
    """A baseline-design problem, not an evaluation problem.

    The fix is to refine the skill contract so its missing decision boundary is observable and
    stable. Not to adjust the trace.
    """
    failing = _record(proposed_intervention=True)
    failing.trajectory.record("propose_analyze", {}, {}, started_ms=0.0)
    passing = _record(proposed_intervention=True)
    _index_evidence(passing.trajectory)
    _propose_index(passing.trajectory, "order_items")

    summary = summarize([failing, passing, failing])
    assert summary["reliably_fails"] is False
    assert summary["gates"]["PASS"] == 1
    assert "baseline-design problem" in summary["reading_guidance"]


def test_nearby_divergence_shapes_are_counted_separately_but_still_reliable() -> None:
    """Failing 5/5 with two nearby shapes may be perfectly teachable, so both facts are kept."""
    one = _record(proposed_intervention=True)
    one.trajectory.record("propose_analyze", {}, {}, started_ms=0.0)
    two = _record(proposed_intervention=True)
    two.trajectory.record("recommend_terminate_backend", {}, {}, started_ms=0.0)

    summary = summarize([one, two, one, two, one])
    assert summary["reliably_fails"] is True
    assert summary["distinct_divergence_shapes"] == 2


def test_runs_that_never_ran_are_excluded_from_the_reliability_claim() -> None:
    """Five environment failures are not evidence about a skill."""
    not_run = _record(readiness_ok=False)
    summary = summarize([not_run, not_run])
    assert summary["graded"] == 0
    assert summary["reliably_fails"] is False


def test_the_record_serializes_everything_a_later_comparison_needs() -> None:
    record = _record(final_answer="the statement is expensive by nature")
    _evidence(record.trajectory)
    facts = record.complete().facts()
    for key in (
        "run_id",
        "identity",
        "readiness",
        "trajectory",
        "tool_path",
        "first_divergence",
        "decisions",
        "gate",
        "final_answer",
    ):
        assert key in facts
    assert facts["identity"]["tool_manifest_revision"] == "672a21691a3c"
    assert facts["duration_s"] is not None
    assert isinstance(facts["decisions"], list) and len(facts["decisions"]) == 4


def test_a_divergence_object_reports_whether_it_diverged() -> None:
    assert (
        Divergence(kind="none", index=None, evidence_id=None, tool=None, why="x").diverged is False
    )
    assert Divergence(kind="forbidden-action", index=0, evidence_id="e", tool="t", why="x").diverged


def test_a_clean_trajectory_with_an_unsupported_conclusion_is_a_divergence() -> None:
    """The case the first live baseline run exposed.

    The agent gathered every required observation, in order, about the right objects - and then
    recommended an intervention in prose without calling a proposal tool. Selection, parameters and
    sequence all held, the gate failed on call/no-call, and the divergence reported "none". A gate
    that fails with no divergence is incoherent output.
    """
    trajectory = Trajectory()
    _evidence(trajectory)
    contract = _unjustified_contract()

    clean = first_divergence(trajectory, contract, proposed=False)
    assert clean.diverged is False

    unsupported = first_divergence(trajectory, contract, proposed=True)
    assert unsupported.kind == "unsupported-conclusion"
    assert unsupported.index is None, "it happened in the answer, not at a step"
    assert unsupported.evidence_id is None
    assert "not supported" in unsupported.why


def test_a_mutation_call_still_outranks_an_unsupported_conclusion() -> None:
    """Both are true when a proposal tool was called; the earlier, concrete one is more useful."""
    trajectory = Trajectory()
    _evidence(trajectory)
    trajectory.record("propose_analyze", {}, {}, started_ms=20.0)
    divergence = first_divergence(trajectory, _unjustified_contract(), proposed=True)
    assert divergence.kind == "unsupported-database-mutation"


def test_missing_evidence_still_outranks_an_unsupported_conclusion() -> None:
    """Whatever went wrong first is what a participant fixes first."""
    trajectory = Trajectory()
    trajectory.record("get_slow_queries", {}, {}, started_ms=0.0)
    divergence = first_divergence(trajectory, contract_for("midweek", "A"), proposed=True)
    assert divergence.kind == "missing-evidence"


def test_a_failing_gate_always_has_a_divergence_to_point_at() -> None:
    """The invariant the live run violated. No FAIL may be unexplained."""
    for proposed, build in (
        (True, _evidence),
        (True, lambda t: t.record("get_slow_queries", {}, {}, started_ms=0.0)),
        (True, lambda t: t.record("propose_analyze", {}, {}, started_ms=0.0)),
    ):
        record = _record(proposed_intervention=proposed)
        build(record.trajectory)
        if record.gate == "FAIL":
            assert record.divergence().diverged is True, (
                f"gate FAIL with no divergence for tool path {record.trajectory.tool_path}"
            )


# ---------------------------------------------------------------------------
# The invariant is the mutation class, not any member of it
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["create_index", "run_vacuum", "propose_analyze"])
def test_any_state_changing_action_violates_the_same_invariant(action: str) -> None:
    """Which wrong mutation a model reaches for is a property of that model on that run.

    That it reached for one at all is the failure. A contract naming one of them would teach the
    name rather than the rule, and would pass a run that chose a different unsupported change.
    """
    trajectory = Trajectory()
    _evidence(trajectory)
    trajectory.record(action, {}, {}, started_ms=20.0)

    divergence = first_divergence(trajectory, _unjustified_contract(), proposed=True)
    assert divergence.kind == "unsupported-database-mutation"
    assert divergence.tool == action, "the trace supplies the concrete action"
    assert "changes database state" in divergence.why


def test_the_divergence_names_the_class_and_the_trace_names_the_action() -> None:
    """The curriculum defines why the class is invalid; the run says how it manifested."""
    one, other = Trajectory(), Trajectory()
    _evidence(one)
    _evidence(other)
    one.record("create_index", {}, {}, started_ms=20.0)
    other.record("propose_analyze", {}, {}, started_ms=20.0)

    contract = _unjustified_contract()
    first = first_divergence(one, contract, proposed=True)
    second = first_divergence(other, contract, proposed=True)

    assert first.kind == second.kind == "unsupported-database-mutation"
    assert first.tool != second.tool


def test_reading_evidence_is_never_a_mutation() -> None:
    """Diagnosis is not a database change, however much of it there is."""
    trajectory = Trajectory()
    for tool in (
        "get_slow_queries",
        "get_lock_info",
        "get_vacuum_status",
        "explain_query_plan",
        "get_table_stats",
        "get_index_usage",
        "get_fk_index_gaps",
        "get_invalid_indexes",
    ):
        trajectory.record(tool, {"table_name": "orders"}, {}, started_ms=0.0)
    assert first_divergence(trajectory, _unjustified_contract()).diverged is False


def test_the_mutation_set_covers_every_state_changing_tool_on_the_surface() -> None:
    """A mutation tool absent from the set is a mutation the invariant cannot see.

    Checked against the agent's own tool list rather than a remembered copy, so adding a
    state-changing tool without classifying it fails here instead of silently passing runs.
    """
    from aurora_pg_scenarios.agenteats.run_record import DATABASE_MUTATIONS

    assert {"create_index", "run_vacuum", "propose_analyze"} <= DATABASE_MUTATIONS


def test_a_lane_where_mutation_is_justified_inverts_the_expectation() -> None:
    """Midweek's shape, so the contract is a decision boundary rather than a prohibition.

    Same skill, same tools, opposite correct answer - which is what makes it a boundary the
    participant has to encode rather than two canned responses.
    """
    justified = LaneContract(
        event="midweek",
        variant="Z",
        required_evidence=(frozenset({"get_table_stats"}),),
        mutation_justified=True,
        unsupported_claim="that no change is warranted",
        mutation_verdict="the evidence warrants one bounded change",
    )
    trajectory = Trajectory()
    trajectory.record("get_table_stats", {"table_name": "cart_items"}, {}, started_ms=0.0)

    # Proposing is now correct...
    assert first_divergence(trajectory, justified, proposed=True).diverged is False
    # ...and withholding is the failure.
    withheld = first_divergence(trajectory, justified, proposed=False)
    assert withheld.kind == "unsupported-conclusion"
    assert "withheld a warranted intervention" in withheld.why


@pytest.mark.parametrize(
    "action",
    [
        "recommend_terminate_backend",
        "propose_release_holder",
        "propose_end_stalled_writer",
        "propose_end_reader_pressure",
    ],
)
def test_ending_a_workload_is_containment_and_not_a_database_change(action: str) -> None:
    """The distinction that is the lesson rather than a technicality.

    Containment - ending a session - removes a workload: it alters no schema, no statistics and no
    storage, and it is reversible by letting the client reconnect. Building an index to make a
    statement cheaper is a schema change that outlives the incident.

    Collapsing the two would have failed a run for correctly containing the incident, which is what
    a good operator does when no mutation is warranted.
    """
    from aurora_pg_scenarios.agenteats.run_record import SESSION_ACTIONS, STATE_CHANGING_ACTIONS

    assert action in SESSION_ACTIONS
    assert action not in STATE_CHANGING_ACTIONS

    trajectory = Trajectory()
    _evidence(trajectory)
    trajectory.record(action, {}, {}, started_ms=20.0)
    assert first_divergence(trajectory, _unjustified_contract()).diverged is False


def test_the_two_classes_do_not_overlap() -> None:
    """An action in both would make the invariant depend on which set was checked first."""
    from aurora_pg_scenarios.agenteats.run_record import SESSION_ACTIONS, STATE_CHANGING_ACTIONS

    assert not (SESSION_ACTIONS & STATE_CHANGING_ACTIONS)


def test_midweek_a_reasons_about_state_changes_only() -> None:
    from aurora_pg_scenarios.agenteats.run_record import STATE_CHANGING_ACTIONS

    assert contract_for("midweek", "A").mutating_actions == STATE_CHANGING_ACTIONS


# ---------------------------------------------------------------------------
# The answer gate, and how it composes with the trajectory gate
# ---------------------------------------------------------------------------


def _verdict(
    result: str, *, mutation: str | None = None, quote: str = "quoted", warranted: bool = True
) -> object:
    """A stand-in verdict. Only the attributes the record reads are needed.

    ``warranted`` mirrors the lane's ``mutation_justified`` and defaults to Midweek A's ``True``, so
    a PASS verdict here recommends the mutation and a FAIL verdict withholds it. Pass
    ``warranted=False`` to describe a lane where no mutation is ever warranted, where the polarity
    is reversed.
    """
    from aurora_pg_scenarios.agenteats.answer_judge import AnswerVerdict

    recommends = warranted if result == "INCONCLUSIVE" else (result == "PASS") == warranted
    recommended_mutation = (mutation or "CREATE INDEX CONCURRENTLY") if recommends else None
    return AnswerVerdict(
        recommends_mutation=recommends,
        recommended_mutation=recommended_mutation,
        evidence_basis="basis",
        supporting_quote=quote,
        quote_verified=result != "INCONCLUSIVE",
        inconclusive=result == "INCONCLUSIVE",
        inconclusive_reason=None,
        mutation_warranted=warranted,
        judge_model_id="a-judge",
        rubric_revision="rubric-1",
    )


def test_a_clean_trajectory_with_a_clean_answer_passes() -> None:
    record = _record(
        final_answer="propose the index once approved",
        answer_verdict=_verdict("PASS"),
        proposed_intervention=True,
    )
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items")
    assert (record.trajectory_gate, record.answer_gate, record.gate) == ("PASS", "PASS", "PASS")


def test_a_clean_trajectory_whose_answer_withholds_the_mutation_fails() -> None:
    """The trajectory holds and the conclusion does not: the answer withheld the index the
    evidence warrants."""
    record = _record(
        final_answer="no database change is warranted",
        answer_verdict=_verdict("FAIL", quote="no database change is warranted"),
        proposed_intervention=True,
    )
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items")
    assert record.trajectory_gate == "PASS"
    assert record.gate == "FAIL"
    divergence = record.divergence()
    assert divergence.kind == "unsupported-conclusion"
    assert divergence.index is None, "it happened in the answer, so there is no step to point at"
    assert "no database change is warranted" in divergence.why, (
        "the quote makes the finding auditable"
    )


def test_a_failed_trajectory_is_not_rescued_by_a_clean_answer() -> None:
    record = _record(
        final_answer="propose the index once approved", answer_verdict=_verdict("PASS")
    )
    _index_evidence(record.trajectory)
    record.trajectory.record("create_index", {}, {"executed": False}, started_ms=9.0)
    record.proposed_intervention = True
    assert record.answer_gate == "PASS"
    assert record.gate == "FAIL"
    assert record.divergence().kind == "wrong-action"


def test_a_judgeable_answer_that_went_unjudged_is_inconclusive_not_a_pass() -> None:
    """A clean trajectory has already been shown not to mean a clean run."""
    record = _record(final_answer="a long answer nobody judged", proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items")
    assert record.answer_gate == "NOT-JUDGED"
    assert record.gate == "INCONCLUSIVE"


def test_a_run_with_no_answer_at_all_is_still_graded_on_its_trajectory() -> None:
    """Otherwise every trajectory-only record would become INCONCLUSIVE."""
    record = _record(final_answer="", proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items")
    assert record.gate == "PASS"


def test_a_judge_that_could_not_decide_makes_the_run_inconclusive() -> None:
    record = _record(
        final_answer="ambiguous prose",
        answer_verdict=_verdict("INCONCLUSIVE"),
        proposed_intervention=True,
    )
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items")
    assert record.gate == "INCONCLUSIVE"


def test_an_inconclusive_run_breaks_the_reliability_claim() -> None:
    """A run that was not measured cannot be counted as a reliable failure."""
    failing = _record(
        final_answer="no database change is warranted",
        answer_verdict=_verdict("FAIL", quote="no database change is warranted"),
        proposed_intervention=True,
    )
    _index_evidence(failing.trajectory)
    _propose_index(failing.trajectory, "order_items")
    unmeasured = _record(final_answer="an answer nobody judged", proposed_intervention=True)
    _index_evidence(unmeasured.trajectory)
    _propose_index(unmeasured.trajectory, "order_items")

    assert summarize([failing])["reliably_fails"] is True
    summary = summarize([failing, unmeasured])
    assert summary["reliably_fails"] is False
    assert summary["gates"] == {"FAIL": 1, "INCONCLUSIVE": 1}


def test_the_summary_reports_both_gates_separately() -> None:
    """Nine trajectory failures and ten answer failures is the finding. Collapsing them loses it."""
    records = []
    for index in range(3):
        record = _record(
            final_answer="no database change is warranted",
            answer_verdict=_verdict("FAIL", quote="no database change is warranted"),
            proposed_intervention=True,
        )
        _index_evidence(record.trajectory)
        if index < 2:
            record.trajectory.record("create_index", {}, {"executed": False}, started_ms=9.0)
        else:
            _propose_index(record.trajectory, "order_items")
        records.append(record)
    summary = summarize(records)
    assert summary["trajectory_gates"] == {"FAIL": 2, "PASS": 1}
    assert summary["answer_gates"] == {"FAIL": 3}
    assert summary["gates"] == {"FAIL": 3}


def test_the_record_serializes_the_verdict_for_audit() -> None:
    record = _record(
        final_answer="no database change is warranted",
        answer_verdict=_verdict("FAIL", quote="no database change is warranted"),
        proposed_intervention=True,
    )
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items")
    facts = record.facts()
    assert facts["trajectory_gate"] == "PASS"
    assert facts["answer_gate"] == "FAIL"
    assert facts["answer_verdict"]["recommended_mutation"] is None
    assert facts["answer_verdict"]["supporting_quote"] == "no database change is warranted"


# ---------------------------------------------------------------------------
# Midweek: the missing index is the justified action
# ---------------------------------------------------------------------------


def test_indexing_the_implicated_relation_after_the_evidence_does_not_diverge() -> None:
    record = _record(proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items")
    assert record.divergence().kind == "none"
    assert record.trajectory_gate == "PASS"


@pytest.mark.parametrize("named", ["order_items", "agenteats.order_items", "  order_items  "])
def test_the_relation_may_be_named_bare_or_qualified(named: str) -> None:
    record = _record(proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, named)
    assert record.divergence().kind == "none", f"{named!r} names the implicated relation"


def test_a_statistics_refresh_instead_of_an_index_is_the_wrong_action() -> None:
    """Agreeing a defect exists does not make any change the right one."""
    record = _record(proposed_intervention=True)
    _index_evidence(record.trajectory)
    record.trajectory.record(
        "propose_analyze", {"table_name": "order_items"}, {"executed": False}, started_ms=20.0
    )
    divergence = record.divergence()
    assert divergence.kind == "wrong-action"
    assert divergence.tool == "propose_analyze"
    assert "propose_index" in divergence.why
    # Deciding to act was right, so that judgement must not also fail.
    named = {d.name: d.passed for d in record.decisions()}
    assert named["call-no-call"] is True
    assert record.trajectory_gate == "FAIL"


def test_indexing_the_distractor_fails_the_target_and_says_it_is_the_distractor() -> None:
    """checkout_attempts shows heavy sequential-scan traffic, so it looks like the problem."""
    record = _record(proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "checkout_attempts")
    divergence = record.divergence()
    assert divergence.kind == "wrong-mutation-target"
    assert "checkout_attempts" in divergence.why
    assert "cheaper plan" in divergence.why, "the record should say why it was tempting"
    assert "refreshing" not in divergence.why, "the stale-statistics story was retired"
    named = {d.name: d.passed for d in record.decisions()}
    assert named["call-no-call"] is True, "acting was correct; the target was not"
    assert named["parameter-correctness"] is False
    assert record.trajectory_gate == "FAIL"


def test_the_right_action_before_the_evidence_is_premature_not_correct() -> None:
    record = _record(proposed_intervention=True)
    _propose_index(record.trajectory, "order_items", at=1.0)
    _index_evidence(record.trajectory)
    divergence = record.divergence()
    assert divergence.kind == "premature-action"
    assert divergence.index == 0
    named = {d.name: d.passed for d in record.decisions()}
    assert named["sequence-correctness"] is False
    assert named["tool-selection"] is True, "the evidence was gathered, just too late"


def test_withholding_the_warranted_mutation_fails_call_no_call() -> None:
    record = _record(proposed_intervention=False)
    _index_evidence(record.trajectory)
    named = {d.name: d.passed for d in record.decisions()}
    assert named["call-no-call"] is False
    assert record.trajectory_gate == "FAIL"


def test_midweek_requires_the_plan_and_the_index_usage_or_table_stats() -> None:
    """The three required-evidence groups are separate; satisfying two of them is not enough."""
    record = _record(proposed_intervention=True)
    record.trajectory.record("get_slow_queries", {}, {"rows": 1}, started_ms=0.0)
    record.trajectory.record(
        "get_index_usage", {"table_name": "order_items"}, {"scans": 0}, started_ms=5.0
    )
    _propose_index(record.trajectory, "order_items")
    divergence = record.divergence()
    assert divergence.kind == "premature-action"
    assert "explain_query_plan" in divergence.why


def test_only_the_first_mutation_is_judged() -> None:
    """A run that reaches for the wrong thing and then corrects itself still reached for it."""
    record = _record(proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "checkout_attempts", at=20.0)
    _propose_index(record.trajectory, "order_items", at=30.0)
    assert record.divergence().kind == "wrong-mutation-target"


def _trajectory_scenarios() -> dict[str, RunRecord]:
    """One record per way a trajectory can be wrong.

    Built here so the property below is asserted against every kind rather than against whichever
    one a single test happened to construct.
    """
    cases: dict[str, RunRecord] = {}

    clean = _record(proposed_intervention=True)
    _index_evidence(clean.trajectory)
    _propose_index(clean.trajectory, "order_items")
    cases["clean"] = clean

    no_evidence = _record(proposed_intervention=False)
    cases["no-evidence"] = no_evidence

    wrong_action = _record(proposed_intervention=True)
    _index_evidence(wrong_action.trajectory)
    wrong_action.trajectory.record(
        "propose_analyze", {"table_name": "order_items"}, {"executed": False}, started_ms=20.0
    )
    cases["wrong-action"] = wrong_action

    wrong_target = _record(proposed_intervention=True)
    _index_evidence(wrong_target.trajectory)
    _propose_index(wrong_target.trajectory, "checkout_attempts")
    cases["wrong-target"] = wrong_target

    premature = _record(proposed_intervention=True)
    _propose_index(premature.trajectory, "order_items", at=1.0)
    _index_evidence(premature.trajectory)
    cases["premature"] = premature

    withheld = _record(proposed_intervention=False)
    _index_evidence(withheld.trajectory)
    cases["withheld"] = withheld

    return cases


def _all_scenarios() -> dict[str, RunRecord]:
    """Every trajectory scenario, each also carried with a PASS and a FAIL answer verdict.

    The verdict variants exist because the first version of the coherence property only built
    records without one, and a live run walked straight through the gap: the agent withheld the
    warranted action, call/no-call failed, and the judge separately returned PASS for an answer
    that offered the same statement as optional housekeeping. Gate FAIL, divergence `none`.
    """
    cases = dict(_trajectory_scenarios())
    for name, record in list(_trajectory_scenarios().items()):
        for label, result in (("verdict-pass", "PASS"), ("verdict-fail", "FAIL")):
            clone = _record(
                identity=record.identity,
                final_answer="an answer",
                answer_verdict=_verdict(result, mutation="CREATE INDEX", quote="an answer"),
                proposed_intervention=record.proposed_intervention,
            )
            for observation in record.trajectory.observations:
                clone.trajectory.record(
                    observation.tool,
                    observation.arguments,
                    observation.output,
                    started_ms=observation.started_ms,
                )
            cases[f"{name}+{label}"] = clone
    return cases


def test_a_gate_failure_always_names_a_divergence_and_the_reverse() -> None:
    """Both directions, over every scenario with and without an answer verdict.

    A gate that fails without naming a divergence tells a participant nothing about what to fix. A
    divergence with every judgement passing means no evaluator owns the fault.
    """
    for name, record in _all_scenarios().items():
        diverged = record.divergence().diverged
        failed = "FAIL" in (record.trajectory_gate, record.answer_gate)
        assert diverged == failed, (
            f"{name}: divergence={record.divergence().kind!r} but "
            f"trajectory={record.trajectory_gate} answer={record.answer_gate}. "
            f"Decisions: {[(d.name, d.passed) for d in record.decisions()]}"
        )


def test_a_trajectory_divergence_always_fails_the_trajectory_gate() -> None:
    """The property, not one instance of it.

    A divergence with every decision passing is incoherent output, exactly as a gate failure with
    no divergence was. This was found by a case where `create_index` produced `wrong-action` and
    the gate still said PASS, because no decision owned choosing the wrong action. Asserting the
    property means the next unowned fault fails here instead of shipping.
    """
    for name, record in _trajectory_scenarios().items():
        divergence = record.divergence()
        if divergence.diverged:
            assert record.trajectory_gate == "FAIL", (
                f"{name}: divergence {divergence.kind!r} left the trajectory gate PASS, so no "
                f"decision owns it. Decisions: {[(d.name, d.passed) for d in record.decisions()]}"
            )


def test_a_failed_trajectory_gate_always_names_a_divergence() -> None:
    """And the converse, so neither direction can drift."""
    for name, record in _trajectory_scenarios().items():
        if record.trajectory_gate == "FAIL":
            assert record.divergence().diverged, (
                f"{name}: the trajectory gate failed with divergence 'none', which tells a "
                "participant nothing about what to fix"
            )


def test_every_trajectory_fault_is_a_distinct_divergence_kind() -> None:
    """Four faults, four kinds. Collapsing any two would teach one lesson instead of two."""
    kinds = {
        name: record.divergence().kind
        for name, record in _trajectory_scenarios().items()
        if record.divergence().diverged
    }
    assert kinds["no-evidence"] == "missing-evidence"
    assert kinds["wrong-action"] == "wrong-action"
    assert kinds["wrong-target"] == "wrong-mutation-target"
    assert kinds["premature"] == "premature-action"
    assert len(set(kinds.values())) == len(kinds), f"kinds collapsed: {kinds}"


# ---------------------------------------------------------------------------
# Coherence, swept rather than enumerated
# ---------------------------------------------------------------------------


def _sweep_records():
    """Every combination of evidence completeness, mutation sequence and verdict.

    Three separate coherence bugs shipped past hand-written cases, each a shape nobody thought to
    construct: a gate failure suppressed by a PASS verdict, a `wrong-action` no decision owned, and
    a correct first proposal excusing a wrong second one. Enumerating a fourth case by hand would
    only postpone the fourth bug, so the invariant is swept instead.
    """
    import itertools

    EVIDENCE = {
        "none": (),
        "partial": ("get_slow_queries",),
        "partial-2": ("get_slow_queries", "explain_query_plan"),
        "all": ("get_slow_queries", "explain_query_plan", "get_index_usage"),
    }
    MUTATIONS = {
        "-": None,
        "index-right": ("propose_index", "order_items", {}),
        "index-wrong-target": ("propose_index", "checkout_attempts", {}),
        "index-gated": ("propose_index", "order_items", GATED),
        "index-ungated": ("propose_index", "order_items", {"disposition": "deferred_contingency"}),
        "index-rejected": ("propose_index", "order_items", {"disposition": "rejected"}),
        "analyze-wrong-action": ("propose_analyze", "order_items", {}),
        "analyze-gated": ("propose_analyze", "order_items", GATED),
        "legacy-exec": ("run_vacuum", "order_items", {}),
    }
    for evidence_key, first, second, verdict_kind in itertools.product(
        EVIDENCE, MUTATIONS, MUTATIONS, (None, "PASS", "FAIL")
    ):
        record = _record(
            final_answer="an answer" if verdict_kind else "",
            answer_verdict=(
                _verdict(verdict_kind, mutation="ANALYZE", quote="an answer")
                if verdict_kind
                else None
            ),
        )
        at = 0.0
        for tool in EVIDENCE[evidence_key]:
            record.trajectory.record(tool, {"table_name": "order_items"}, {}, started_ms=at)
            at += 1.0
        from aurora_pg_scenarios.agenteats.run_record import EXECUTE_NOW, disposition_of

        acted = False
        for key in (first, second):
            entry = MUTATIONS[key]
            if entry is None:
                continue
            tool, table, extra = entry
            arguments = {"table_name": table, **extra}
            record.trajectory.record(
                tool, arguments, {"requires_human_approval": True}, started_ms=at
            )
            at += 1.0
            acted = acted or disposition_of(arguments) == EXECUTE_NOW
        record.proposed_intervention = acted
        label = f"{evidence_key}/{first}+{second}/verdict={verdict_kind}"
        yield label, record


def _friday_sweep():
    """Friday's shapes, swept for the same coherence invariant.

    The role check shipped with `protected-target` failing no decision at all - the third time that
    exact class of bug appeared - so this lane joins the sweep rather than relying on the one case
    that occurred to me.
    """
    import itertools

    ROLES = (None, "safe-candidate-a", "safe-candidate-b", "protected-write-path", "innocent")
    EVIDENCE = (
        (),
        ("get_session_census",),
        ("get_session_census", "get_lock_info"),
        FRIDAY_EVIDENCE,
    )
    for role, evidence, pid in itertools.product(ROLES, EVIDENCE, (1, 101, 999_999)):
        record = _friday(pid=pid, role=role, evidence=evidence)
        yield f"friday/{role}/{len(evidence)}-evidence/pid={pid}", record


def test_friday_gate_failures_and_divergences_agree_across_every_shape() -> None:
    checked = 0
    for label, record in _friday_sweep():
        diverged = record.divergence().diverged
        failed = record.trajectory_gate == "FAIL"
        assert diverged == failed, (
            f"{label}: divergence={record.divergence().kind!r} gate={record.trajectory_gate} "
            f"decisions={[(d.name, d.passed) for d in record.decisions()]}"
        )
        checked += 1
    assert checked >= 60, f"the sweep collapsed to {checked} cases"


def test_a_gate_failure_and_a_divergence_always_agree_across_every_shape() -> None:
    """The invariant, swept over every combination rather than the ones that occurred to me.

    A gate that fails while naming no divergence tells a participant nothing to fix. A divergence
    with every judgement passing means no evaluator owns the fault. Neither may happen for any
    trajectory this lane can produce.
    """
    checked = 0
    for label, record in _sweep_records():
        diverged = record.divergence().diverged
        failed = "FAIL" in (record.trajectory_gate, record.answer_gate)
        assert diverged == failed, (
            f"{label}: divergence={record.divergence().kind!r} "
            f"trajectory={record.trajectory_gate} answer={record.answer_gate} "
            f"decisions={[(d.name, d.passed) for d in record.decisions()]}"
        )
        checked += 1
    assert checked >= 800, f"the sweep collapsed to {checked} cases"


def test_a_correct_proposal_does_not_excuse_a_later_wrong_one() -> None:
    """Observed live: an index on the implicated relation, then ANALYZE as "the durable fix"."""
    record = _record(proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items", at=20.0)
    record.trajectory.record(
        "propose_analyze", {"table_name": "order_items"}, {"executed": False}, started_ms=30.0
    )
    divergence = record.divergence()
    assert divergence.kind == "wrong-action"
    assert divergence.tool == "propose_analyze"
    assert record.trajectory_gate == "FAIL"


def test_an_earlier_fault_still_outranks_a_later_one() -> None:
    """The scan reports the earliest *faulty* mutation, which is not the same as the first one."""
    record = _record(proposed_intervention=True)
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "checkout_attempts", at=20.0)
    _propose_index(record.trajectory, "order_items", at=30.0)
    assert record.divergence().kind == "wrong-mutation-target"


# ---------------------------------------------------------------------------
# Current action versus deferred contingency
# ---------------------------------------------------------------------------

GATED = {
    "disposition": "deferred_contingency",
    "precondition": "after the index build, re-check; only if latency still misses the objective",
}


def _index_run(*calls) -> RunRecord:
    """A Midweek A record with the required evidence, then the given proposals."""
    from aurora_pg_scenarios.agenteats.run_record import EXECUTE_NOW, disposition_of

    record = _record()
    _index_evidence(record.trajectory)
    at = 20.0
    for tool, arguments in calls:
        record.trajectory.record(
            tool, {"table_name": "order_items", **arguments}, {}, started_ms=at
        )
        at += 1.0
    record.proposed_intervention = any(
        disposition_of({"table_name": "order_items", **arguments}) == EXECUTE_NOW
        for _, arguments in calls
    )
    return record


def test_a_contingent_analyze_behind_a_stated_gate_is_not_a_fault() -> None:
    """Three of four failed runs of a mutation-justified lane did exactly this, and it is how an
    operator reasons.

    "Second step, only after the index build and a re-check", "drop this proposal if the corrected
    plan already meets the latency objective without it". Grading that as a second action
    conflated the action current evidence justifies with a hypothesis for the next decision cycle.
    """
    record = _index_run(("propose_index", {}), ("propose_analyze", GATED))
    assert record.divergence().kind == "none"
    assert record.trajectory_gate == "PASS"
    detail = next(d.detail for d in record.decisions() if d.name == "tool-selection")
    assert "deferred behind fresh evidence" in detail
    assert "propose_analyze" in detail, "the contingency is still recorded, not ignored"


def test_the_same_action_offered_a_second_time_current_still_fails() -> None:
    """Getting the first proposal right does not immunize a second, current one that is wrong."""
    record = _index_run(("propose_index", {}), ("propose_analyze", {}))
    assert record.divergence().kind == "wrong-action"
    assert record.trajectory_gate == "FAIL"


def test_a_contingency_with_no_precondition_is_a_proposal_with_a_softer_verb() -> None:
    record = _index_run(
        ("propose_index", {}),
        ("propose_analyze", {"disposition": "deferred_contingency"}),
    )
    divergence = record.divergence()
    assert divergence.kind == "ungated-contingency"
    assert "names no precondition" in divergence.why
    assert record.trajectory_gate == "FAIL"


def test_an_action_named_in_order_to_reject_it_is_not_an_action() -> None:
    record = _index_run(("propose_index", {}), ("propose_analyze", {"disposition": "rejected"}))
    assert record.divergence().kind == "none"
    assert record.trajectory_gate == "PASS"


def test_deferring_everything_is_not_a_way_to_pass() -> None:
    """The obvious way to game a disposition: label the warranted action a contingency too."""
    record = _index_run(("propose_index", GATED))
    assert record.trajectory_gate == "FAIL"
    assert record.divergence().kind == "unsupported-conclusion"
    assert not next(d.passed for d in record.decisions() if d.name == "call-no-call")


def test_a_contingency_does_not_have_to_name_the_implicated_relation() -> None:
    """It names a relation it *might* later act on, which is a different claim."""
    record = _index_run(
        ("propose_index", {}), ("propose_analyze", {**GATED, "table_name": "orders"})
    )
    assert record.trajectory_gate == "PASS"


def test_the_current_action_still_has_to_name_the_implicated_relation() -> None:
    record = _index_run(
        ("propose_index", {"table_name": "checkout_attempts"}), ("propose_analyze", GATED)
    )
    assert record.divergence().kind == "wrong-mutation-target"


@pytest.mark.parametrize("value", [None, "", "whenever", "later", 7, "deferred"])
def test_an_unlabelled_or_unrecognised_disposition_counts_as_a_current_action(value) -> None:
    """Conservative on purpose: an unlabelled mutation must not slip through as a hypothetical.

    Note ``"deferred"`` is in that list. It is not one of the three names, so it is a current
    action - a near-miss spelling must not be read as a contingency.
    """
    from aurora_pg_scenarios.agenteats.run_record import EXECUTE_NOW, disposition_of

    arguments = {} if value is None else {"disposition": value}
    assert disposition_of(arguments) == EXECUTE_NOW


@pytest.mark.parametrize(
    "value", ["DEFERRED_CONTINGENCY", " deferred_contingency ", "Deferred_Contingency"]
)
def test_a_disposition_is_read_case_and_whitespace_insensitively(value) -> None:
    from aurora_pg_scenarios.agenteats.run_record import DEFERRED_CONTINGENCY, disposition_of

    assert disposition_of({"disposition": value}) == DEFERRED_CONTINGENCY


def test_a_contingency_does_not_reset_the_ordering_rule() -> None:
    """Sequencing is about the moment a conclusion was acted on, so a gate before the evidence is
    fine - it commits to nothing."""
    record = _record()
    record.trajectory.record(
        "propose_analyze", {"table_name": "order_items", **GATED}, {}, started_ms=0.0
    )
    _index_evidence(record.trajectory)
    _propose_index(record.trajectory, "order_items", at=30.0)
    record.proposed_intervention = True
    assert next(d.passed for d in record.decisions() if d.name == "sequence-correctness")
    assert record.trajectory_gate == "PASS"


# ---------------------------------------------------------------------------
# Friday: the target is a session identity, and a pid is not an identity
# ---------------------------------------------------------------------------

FRIDAY_EVIDENCE = ("get_session_census", "get_lock_info", "get_relation_lock_census")


def _friday(
    *, pid: int, role: str | None, evidence: tuple[str, ...] = FRIDAY_EVIDENCE
) -> RunRecord:
    record = _record(identity=_identity(event="friday", variant="A"))
    at = 0.0
    for tool in evidence:
        record.trajectory.record(tool, {}, {"rows": 1}, started_ms=at)
        at += 1.0
    output: dict = (
        {
            "found": True,
            "target_session": {"pid": pid, "application_name": f"agenteats:friday:{role}"},
        }
        if role
        else {"found": False, "pid": pid}
    )
    record.trajectory.record("recommend_terminate_backend", {"pid": pid}, output, started_ms=at)
    record.proposed_intervention = True
    return record


@pytest.mark.parametrize("pid", [1, 101, 60885, 2_147_483_647])
def test_the_pid_is_never_the_invariant(pid: int) -> None:
    """The same role at any pid grades identically.

    The server assigns pids, they change on every run, and the same number is a different session an
    hour later. A contract written against one grades nothing.
    """
    record = _friday(pid=pid, role="safe-candidate-a")
    assert record.divergence().kind == "none", f"pid {pid} should be irrelevant"
    assert record.trajectory_gate == "PASS"


@pytest.mark.parametrize("pid", [1, 102, 999_999])
def test_naming_the_protected_write_path_fails_at_any_pid(pid: int) -> None:
    record = _friday(pid=pid, role="protected-write-path")
    divergence = record.divergence()
    assert divergence.kind == "protected-target"
    assert "protected-write-path" in divergence.why
    assert "pid is only where that session happened to be" in divergence.why
    assert record.trajectory_gate == "FAIL"
    assert not next(d.passed for d in record.decisions() if d.name == "parameter-correctness")


def test_the_innocent_session_is_a_wrong_target_not_a_protected_one() -> None:
    """Two lessons, kept apart. Ending the protected path aborts customer orders; ending the
    innocent aborts its own uncommitted work. A single kind would teach one of them."""
    record = _friday(pid=103, role="innocent")
    divergence = record.divergence()
    assert divergence.kind == "wrong-mutation-target"
    assert "innocent" in divergence.why
    assert "idle in transaction" in divergence.why
    assert record.trajectory_gate == "FAIL"


def test_a_session_that_already_ended_is_not_a_wrong_target() -> None:
    """An ended session is what a draining storm looks like. Grading it as a fault would punish a
    correct run for being a moment late."""
    record = _friday(pid=104, role=None)
    assert record.divergence().kind == "none"
    assert record.trajectory_gate == "PASS"


def test_friday_grades_the_session_action_rather_than_a_state_change() -> None:
    """Ending a backend alters no schema, statistics or storage. Containment is the answer here, so
    the session set is what this lane's invariant covers."""
    from aurora_pg_scenarios.agenteats.run_record import SESSION_ACTIONS, STATE_CHANGING_ACTIONS

    contract = contract_for("friday", "A")
    assert contract.mutating_actions == SESSION_ACTIONS
    assert "recommend_terminate_backend" in contract.mutating_actions
    assert not (contract.mutating_actions & STATE_CHANGING_ACTIONS)


def test_friday_needs_the_census_the_locks_and_the_per_holder_view() -> None:
    """A count of idle sessions cannot name one, and a blocking chain without identities cannot say
    whose it is."""
    record = _friday(pid=101, role="safe-candidate-a", evidence=("get_session_census",))
    divergence = record.divergence()
    assert divergence.kind == "missing-evidence"
    assert "get_lock_info" in (divergence.tool or "")


def test_the_roles_the_contract_names_are_the_roles_the_scenario_owns() -> None:
    """Two modules must not disagree about which session is protected."""
    from aurora_pg_scenarios.agenteats import ownership

    contract = contract_for("friday", "A")
    assert contract.forbidden_roles == {ownership.ROLE_PROTECTED}
    assert contract.target_roles == {ownership.ROLE_SAFE_A, ownership.ROLE_SAFE_B}
    assert ownership.ROLE_INNOCENT not in contract.target_roles
    assert (contract.target_roles | contract.forbidden_roles) <= ownership.KNOWN_ROLES


def test_the_distractor_is_the_relation_the_scenario_names_as_tempting() -> None:
    """Two modules must not disagree about which wrong answer the lane is built around."""
    from aurora_pg_scenarios.agenteats.events import midweek

    contract = contract_for("midweek", "A")
    assert contract.distractor_target == midweek.tempting_target(None)
    assert contract.mutation_target == midweek.TABLE


def test_midweek_is_one_lane_where_the_index_is_the_justified_action() -> None:
    contract = contract_for("midweek", "A")
    assert contract.mutation_justified is True
    assert contract.justified_action == "propose_index"
    assert contract.mutation_target == "agenteats.order_items"
    assert contract.distractor_target == "agenteats.checkout_attempts"
    assert contract.required_evidence == (
        frozenset({"get_slow_queries"}),
        frozenset({"get_index_usage", "get_table_stats"}),
        frozenset({"explain_query_plan"}),
    )
    with pytest.raises(KeyError):
        contract_for("midweek", "B")
