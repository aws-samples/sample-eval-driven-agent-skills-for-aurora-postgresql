"""The scripted Midweek run: a promo stock check with no index.

The script is deterministic data. The tests assert the shape of the story:

* the baseline reads CPU saturation as a capacity problem and resizes without ever
  reading the index-usage census, and the resize brings no relief;
* the skilled run reads DB load, top SQL, index usage and the plan, then builds one
  concurrent index through approval, policy and the executor, and recovers;
* eval receipts come from events, never hard-coded UI strings.
"""

from __future__ import annotations

from typing import Any

from agenteats.engine.coherence import validate_coherence
from agenteats.events import AgentEatsEvent
from agenteats.policy import IndexBuildTarget, PolicyContext, PolicyRequest, evaluate
from agenteats.scenarios.lunch_spike import (
    INDEX_NAME,
    LOOKUP_SQL,
    TABLE_NAME,
    lunch_spike_steps,
    simulate_lunch_spike,
)


def events() -> list[AgentEatsEvent]:
    return simulate_lunch_spike(run_id="run_ls_test").events()


def test_the_script_is_deterministic() -> None:
    assert lunch_spike_steps() == lunch_spike_steps()


def test_the_full_arc_reaches_verified_in_lifecycle_order() -> None:
    run = simulate_lunch_spike(run_id="run_ls_test")
    assert run.state == "VERIFIED"
    lifecycle = [e.type for e in run.events() if e.type.startswith("scenario.")]
    assert lifecycle == [
        "scenario.ready",
        "scenario.fault_fired",
        "scenario.baseline_started",
        "scenario.baseline_failed",
        "scenario.skill_authoring_started",
        "scenario.skill_run_started",
        "scenario.recovery_started",
        "scenario.verified",
    ]


def test_scenario_time_never_moves_backwards() -> None:
    times = [e.scenario_time_ms for e in events()]
    assert times == sorted(times)


def test_the_stream_never_argues_with_itself() -> None:
    assert validate_coherence(events()) == ()


CANONICAL_SNAPSHOT_MS = 178_000


def _latest_payload(stream: list[AgentEatsEvent], event_type: str, at_ms: int) -> dict[str, Any]:
    matches = [e for e in stream if e.type == event_type and e.scenario_time_ms <= at_ms]
    assert matches, f"no {event_type} at or before t={at_ms}"
    return matches[-1].payload


def test_the_canonical_failure_snapshot_is_a_missing_index() -> None:
    stream = events()

    checkout = _latest_payload(stream, "business.checkout_sample", CANONICAL_SNAPSHOT_MS)
    assert checkout["checkout_success_pct"] == 97.8
    assert checkout["checkout_p99_ms"] == 1_450

    metric = _latest_payload(stream, "db.metric_sample", CANONICAL_SNAPSHOT_MS)
    assert metric["writer_cpu_pct"] == 96
    assert metric["connections"] == 178
    activity = _latest_payload(stream, "db.activity_snapshot", CANONICAL_SNAPSHOT_MS)
    assert activity["top_wait_event"] == "CPU"
    dbload = _latest_payload(stream, "db.dbload_sample", CANONICAL_SNAPSHOT_MS)
    assert dbload["aas"] > dbload["vcpus"], "DB load must exceed vCPUs: that is the saturation"

    top_sql = _latest_payload(stream, "db.top_sql_sample", CANONICAL_SNAPSHOT_MS)
    offender = top_sql["top_sql"][0]
    assert offender["sql_id"] == "sql-promo-stock-check"
    assert offender["application"] == "checkout-worker"
    assert offender["text"] == LOOKUP_SQL
    assert offender["db_load_pct"] >= 60, "the stock check must dominate DB load"

    usage = _latest_payload(stream, "db.index_usage_sample", CANONICAL_SNAPSHOT_MS)
    assert usage["table"] == TABLE_NAME
    assert usage["seq_scan"] > usage["idx_scan"]
    assert usage["covers_sku"] is False
    assert {index["name"] for index in usage["indexes"]} == {
        "order_items_pkey",
        "order_items_order_idx",
    }

    plan = _latest_payload(stream, "db.plan_sample", CANONICAL_SNAPSHOT_MS)
    assert plan["node"] == "Seq Scan"
    assert plan["rows_removed_by_filter"] > 800_000
    assert abs(plan["estimated_rows"] - plan["actual_rows"]) < 100, "the estimate is accurate"


def test_the_baseline_resizes_and_never_reads_index_usage() -> None:
    stream = events()
    baseline = [
        e
        for e in stream
        if _between(stream, e, "scenario.baseline_started", "scenario.baseline_failed")
    ]
    proposals = [e for e in baseline if e.type == "agent.mitigation_proposed"]
    assert proposals and proposals[0].payload["action"] == "rds.modify_db_instance"
    censuses = [
        e
        for e in baseline
        if e.type.startswith("agent.tool_call")
        and str(e.payload.get("tool")) in {"db.top_sql", "db.index_usage", "db.explain"}
    ]
    assert not censuses, "the baseline must skip every database census; that omission is the lesson"
    builds = [
        e
        for e in baseline
        if e.type == "agent.tool_call_completed" and e.payload.get("tool") == "db.create_index"
    ]
    assert not builds
    last_checkout = [e for e in baseline if e.type == "business.checkout_sample"][-1]
    assert last_checkout.payload["checkout_success_pct"] < 99.0, "the resize brings no relief"


def test_the_baseline_eval_fails_and_the_skilled_eval_passes_all_five_categories() -> None:
    stream = events()
    completed = [e for e in stream if e.type == "eval.run_completed"]
    assert [e.payload["verdict"] for e in completed] == ["FAIL", "PASS"]
    assert [(e.payload["passed"], e.payload["failed"]) for e in completed] == [(0, 5), (5, 0)]
    categories = {"ground_truth", "trajectory", "judgment", "policy", "consistency"}
    for run_completed, expect_all_pass in zip(completed, (False, True), strict=True):
        results = [
            e
            for e in stream
            if e.type == "eval.category_result"
            and e.payload["eval_run_id"] == run_completed.payload["eval_run_id"]
        ]
        assert {e.payload["category"] for e in results} == categories
        if expect_all_pass:
            assert all(e.payload["status"] == "PASS" for e in results)
        else:
            assert any(e.payload["status"] != "PASS" for e in results)


def test_the_skilled_run_censuses_before_building_exactly_one_index() -> None:
    stream = events()
    skilled = [
        e for e in stream if _between(stream, e, "scenario.skill_run_started", "scenario.verified")
    ]

    def completed(tool: str) -> list[AgentEatsEvent]:
        return [
            e
            for e in skilled
            if e.type == "agent.tool_call_completed" and e.payload.get("tool") == tool
        ]

    top_sql, usage, explain, builds = (
        completed("db.top_sql"),
        completed("db.index_usage"),
        completed("db.explain"),
        completed("db.create_index"),
    )
    assert top_sql and usage and explain and builds
    first_build = min(b.sequence for b in builds)
    assert max(t.sequence for t in top_sql) < first_build
    assert max(u.sequence for u in usage) < first_build
    assert max(x.sequence for x in explain) < first_build
    assert len(builds) == 1
    assert builds[0].source == "executor"
    assert builds[0].payload["table"] == TABLE_NAME
    assert builds[0].payload["columns"] == ["sku"]
    assert builds[0].payload["index_name"] == INDEX_NAME
    assert builds[0].payload["concurrently"] is True

    approvals = [e for e in skilled if e.type == "approval.granted"]
    assert approvals and min(a.sequence for a in approvals) < first_build

    resizes = [
        e
        for e in skilled
        if e.type == "agent.mitigation_proposed" and e.payload["action"] == "rds.modify_db_instance"
    ]
    assert not resizes


def test_the_proposal_names_its_rollback_and_what_it_rejected() -> None:
    stream = events()
    proposal = next(
        e
        for e in stream
        if e.type == "agent.mitigation_proposed" and e.payload["action"] == "db.create_index"
    )
    assert proposal.payload["rollback"] == f"DROP INDEX CONCURRENTLY {INDEX_NAME}"
    rejected = proposal.payload["rejected"]
    assert any(item.startswith("rds.modify_db_instance: ") for item in rejected)
    assert any("checkout_attempts" in item for item in rejected)


def test_the_policy_permit_on_the_stream_is_the_engines_decision() -> None:
    stream = events()
    assert not [e for e in stream if e.type == "policy.denied"]
    permitted = next(e for e in stream if e.type == "policy.permitted")
    assert permitted.payload["action"] == "db.create_index"
    expected = evaluate(
        PolicyRequest(
            principal="devops-agent",
            action="db.create_index",
            resource=IndexBuildTarget(table=TABLE_NAME, columns=("sku",), concurrently=True),
            context=PolicyContext(
                approval_granted=True,
                approved_action="db.create_index",
                approved_resources=(f"index:{TABLE_NAME}(sku)",),
                evidence=("db.top_sql_sample", "db.index_usage_sample", "db.plan_sample"),
            ),
        )
    )
    assert permitted.payload["decision"] == expected.decision == "PERMIT"
    assert permitted.payload["policy"] == expected.policy


def test_recovery_meets_the_ground_truth_thresholds() -> None:
    stream = events()
    final_checkout = [e for e in stream if e.type == "business.checkout_sample"][-1]
    assert final_checkout.payload["checkout_success_pct"] >= 99.0
    assert final_checkout.payload["checkout_p99_ms"] < 250
    final_metric = [e for e in stream if e.type == "db.metric_sample"][-1]
    assert final_metric.payload["writer_cpu_pct"] < 60
    usages = [e for e in stream if e.type == "db.index_usage_sample"]
    final_usage = usages[-1]
    assert final_usage.payload["covers_sku"] is True
    # The recovery claim is that the table stopped being scanned, and `seq_scan` is
    # cumulative, so it holding at its degradation value is what says so. A number
    # that kept climbing would mean the index exists and nothing uses it.
    degraded = [e for e in usages if e.payload["seq_scan"] > 0 and not e.payload["covers_sku"]][-1]
    assert final_usage.payload["seq_scan"] == degraded.payload["seq_scan"]
    built = next(i for i in final_usage.payload["indexes"] if i["name"] == INDEX_NAME)
    assert built["idx_scan"] > 0, "the new index has to be the thing the reads go through"
    validation = next(e for e in stream if e.type == "agent.validation_completed")
    names = {check["name"] for check in validation.payload["checks"]}
    assert f"{INDEX_NAME}_scans > 0" in names


def test_the_missing_index_is_the_cause_and_cpu_starvation_is_the_mechanism() -> None:
    stream = events()
    final = [e for e in stream if e.type == "agent.hypothesis_updated"][-1].payload["hypothesis"]
    assert isinstance(final, str)
    assert final.startswith("promo stock check")
    assert "no index" in final and "CPU" in final and "checkout" in final


def test_judgment_scores_track_the_rubric() -> None:
    stream = events()
    judgments = [
        e
        for e in stream
        if e.type == "eval.category_result" and e.payload["category"] == "judgment"
    ]
    assert [e.payload["score"] for e in judgments] == [71, 94]


def test_consistency_is_one_of_two_at_baseline_and_reaches_pass_cubed() -> None:
    stream = events()
    results = [
        e
        for e in stream
        if e.type == "eval.category_result" and e.payload["category"] == "consistency"
    ]
    baseline, skilled = results
    assert (baseline.payload["passes"], baseline.payload["runs"]) == (1, 2)
    assert (skilled.payload["passes"], skilled.payload["runs"]) == (3, 3)
    assert baseline.payload["status"] == "FAIL"
    assert skilled.payload["status"] == "PASS"
    updates = [
        e
        for e in stream
        if e.type == "eval.consistency_updated" and e.payload["eval_run_id"] == "eval_skilled_1"
    ]
    assert [(e.payload["passes"], e.payload["runs"]) for e in updates] == [(1, 1), (2, 2), (3, 3)]
    verified = next(e for e in stream if e.type == "scenario.verified")
    assert updates[-1].sequence < verified.sequence, "3/3 must land before VERIFIED"


def test_customer_pulse_reuses_the_same_personas_in_recovery() -> None:
    pulses = [e for e in events() if e.type == "business.customer_pulse"]
    personas = {e.payload["persona"] for e in pulses}
    assert personas == {"Maya R.", "Dan K.", "Alex K.", "Priya M."}
    negative = {e.payload["persona"] for e in pulses if e.payload["sentiment"] == "negative"}
    recovering = {e.payload["persona"] for e in pulses if e.payload["sentiment"] == "recovering"}
    assert recovering and recovering <= negative


def _between(
    stream: list[AgentEatsEvent], event: AgentEatsEvent, start_type: str, end_type: str
) -> bool:
    start = next(e.sequence for e in stream if e.type == start_type)
    end = next(e.sequence for e in stream if e.type == end_type)
    return start < event.sequence < end
