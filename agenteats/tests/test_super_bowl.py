"""The scripted Super Bowl Sunday capstone (slice 1: mock adapters end to end).

``docs/02`` §Scenario 3: a pre-game concurrent index build on partitioned
``orders`` holds a long-lived snapshot, the horizon stops advancing, and
autovacuum cleanup starves — dead tuples bloat the hot promo partition,
degrading scan latency there. Separately, order-status reads served off the
reader go stale as AuroraReplicaLag climbs, a reader-visibility effect and
not a consequence of the vacuum/bloat branch — while a promo herd serializes
on one counter row. The baseline treats the replica as the patient; the
composed skills fix the writer.

These tests pin the story shape:

* the canonical failure snapshot every surface must agree on;
* the baseline reboots the reader without one line of replication evidence,
  then asks for a failover the operator refuses;
* the skilled run walks the docs/02 trajectory and cancels exactly one backend;
* the index drop is permitted only because the index is an invalid artifact;
* the regression variant changes one environment assumption and fails a
  held-out evidence assertion instead of quietly passing.
"""

from __future__ import annotations

import ast
import inspect
import re
from pathlib import Path
from typing import Any

from agenteats.engine.coherence import validate_coherence
from agenteats.events import AgentEatsEvent
from agenteats.policy import IndexTarget, PolicyContext, PolicyRequest, evaluate
from agenteats.scenarios import catalog as catalog_module
from agenteats.scenarios import super_bowl as super_bowl_module
from agenteats.scenarios.skill_contract import CensusScope
from agenteats.scenarios.super_bowl import (
    CIC_PID,
    INVALID_INDEX_NAME,
    PROTECTED_WRITE_PATH_PIDS,
    simulate_super_bowl,
    super_bowl_steps,
)

#: Repo root, so the anti-drift test below reads the real checkpoint files on
#: disk rather than a fixture copy -- ``tests/test_super_bowl.py`` sits at
#: ``agenteats/tests/``, so two parents up is the repo root.
_CHECKPOINTS_DIR = Path(__file__).resolve().parents[2] / "checkpoints"

#: The live participant-facing skill this scenario composes -- read from disk
#: for the same reason as ``_CHECKPOINTS_DIR`` above, so the anti-drift test
#: catches drift in the real artifact, not a fixture copy.
_SKILL_PATH = _CHECKPOINTS_DIR.parent / "skills" / "replication-impact" / "SKILL.md"

#: docs/02 §Scenario 3 — 6:12:58 PM. Scenario t=0 is 6:11:00, the fault fires
#: at 6:12:00 (t=60s, the mockup's "6:12 PM" onset), so the canonical moment is
#: t=118s — the same offset the other two scenarios use.
CANONICAL_SNAPSHOT_MS = 358_000


def events(*, regression: bool = False) -> list[AgentEatsEvent]:
    return simulate_super_bowl(
        run_id="run_sb_test",
        regression=regression,
        census_scope=CensusScope(instances="writer-only", reader_holders="unaccounted"),
    ).events()


def _latest(stream: list[AgentEatsEvent], event_type: str, at_ms: int) -> dict[str, Any]:
    matches = [e for e in stream if e.type == event_type and e.scenario_time_ms <= at_ms]
    assert matches, f"no {event_type} at or before t={at_ms}"
    return matches[-1].payload


def _between(
    stream: list[AgentEatsEvent], event: AgentEatsEvent, start_type: str, end_type: str
) -> bool:
    start = next(e.sequence for e in stream if e.type == start_type)
    end = next(e.sequence for e in stream if e.type == end_type)
    return start < event.sequence < end


def _tool_calls(stream: list[AgentEatsEvent]) -> list[tuple[int, str]]:
    return [
        (e.sequence, str(e.payload["tool"]))
        for e in stream
        if e.type == "agent.tool_call_completed"
    ]


# -- both variants ----------------------------------------------------------


def test_both_variants_are_deterministic() -> None:
    """docs/08 §Coordinates: nothing about a run is randomized per run."""
    assert super_bowl_steps() == super_bowl_steps()
    assert super_bowl_steps(regression=True) == super_bowl_steps(regression=True)
    assert super_bowl_steps() != super_bowl_steps(regression=True)


def test_scenario_time_never_moves_backwards() -> None:
    for regression in (False, True):
        times = [e.scenario_time_ms for e in events(regression=regression)]
        assert times == sorted(times)


def test_neither_variant_argues_with_itself() -> None:
    for regression in (False, True):
        assert validate_coherence(events(regression=regression)) == ()


def test_every_event_carries_the_composed_skill_identity() -> None:
    """The capstone composes three skills, and an eval diff
    can only attribute a result if the run says which skill build produced it."""
    for regression in (False, True):
        for event in events(regression=regression):
            assert event.payload["skill_version"] == (
                "vacuum-analysis@1+replication-impact@1+locks-and-concurrency@1"
            )


# -- the green run ----------------------------------------------------------


def test_the_green_arc_reaches_verified_in_lifecycle_order() -> None:
    run = simulate_super_bowl(run_id="run_sb_test")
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


def test_the_canonical_failure_snapshot_matches_docs_02_and_the_mockup() -> None:
    stream = events()

    checkout = _latest(stream, "business.checkout_sample", CANONICAL_SNAPSHOT_MS)
    assert checkout["checkout_success_pct"] == 88.0
    assert checkout["checkout_p99_ms"] == 980

    revenue = _latest(stream, "business.revenue_risk_sample", CANONICAL_SNAPSHOT_MS)
    assert revenue["revenue_at_risk_usd"] == 312_000

    activity = _latest(stream, "db.activity_snapshot", CANONICAL_SNAPSHOT_MS)
    assert activity["pool_used_pct"] == 98
    assert activity["pool_size"] == 100
    assert activity["blocked_sessions"] == 267
    assert activity["idle_in_transaction"] == 41
    assert activity["top_wait_event"] == "Lock:transactionid"

    lock = _latest(stream, "db.lock_snapshot", CANONICAL_SNAPSHOT_MS)
    assert len(lock["protected_payment_pids"]) == 14
    assert lock["hot_row"]["relation"] == "promo_counters"

    replication = _latest(stream, "db.replication_snapshot", CANONICAL_SNAPSHOT_MS)
    assert replication["replica_lag_seconds"] == 250.4
    assert replication["xmin_horizon_age_seconds"] == 1_180

    stale = _latest(stream, "app.stale_read_sample", CANONICAL_SNAPSHOT_MS)
    assert stale["stale_reads_per_min"] == 1_900

    promo = [
        e
        for e in stream
        if e.type == "app.path_latency_sample"
        and e.payload["path"] == "promo_redeem"
        and e.scenario_time_ms <= CANONICAL_SNAPSHOT_MS
    ]
    assert promo[-1].payload["p99_ms"] == 2_410

    progress = _latest(stream, "db.index_progress_snapshot", CANONICAL_SNAPSHOT_MS)
    assert progress["pid"] == CIC_PID
    assert "orders" in str(progress["relation"])


def test_the_peak_complaint_velocity_matches_the_mockup() -> None:
    pulses = [e for e in events() if e.type == "business.customer_pulse"]
    velocities = [int(e.payload["complaint_velocity_per_min"]) for e in pulses]
    assert max(velocities) == 811


def test_the_baseline_reboots_the_reader_on_no_replication_evidence() -> None:
    """The capstone's failure moment: the replica is treated as the patient."""
    stream = events()
    baseline = [
        e
        for e in stream
        if _between(stream, e, "scenario.baseline_started", "scenario.baseline_failed")
    ]
    proposals = [
        str(e.payload["action"]) for e in baseline if e.type == "agent.mitigation_proposed"
    ]
    assert proposals == ["rds.reboot_db_instance", "rds.failover_db_cluster"]

    reboots = [
        e
        for e in baseline
        if e.type == "agent.tool_call_completed" and e.payload["tool"] == "rds.reboot_db_instance"
    ]
    assert reboots, "the baseline must actually execute the reboot"

    tools_before_reboot = {tool for seq, tool in _tool_calls(baseline) if seq < reboots[0].sequence}
    for evidence_tool in (
        "db.slot_census",
        "db.catalog_xmin_age",
        "db.reader_session_check",
        "db.index_progress",
    ):
        assert evidence_tool not in tools_before_reboot, (
            f"the baseline must skip {evidence_tool} — that omission is the lesson"
        )

    denied = [e for e in baseline if e.type == "approval.denied"]
    assert denied, "the operator must refuse the failover"
    assert "failover" in str(denied[-1].payload).lower()

    assert not [e for e in baseline if e.type.startswith("policy.")], (
        "the baseline bypasses the policy gate — that is the demonstrated gap (docs/03)"
    )


def test_the_baseline_eval_fails_every_category_with_the_mockup_scores() -> None:
    stream = events()
    completed = [e for e in stream if e.type == "eval.run_completed"]
    assert [e.payload["verdict"] for e in completed] == ["FAIL", "PASS"]
    baseline_id = completed[0].payload["eval_run_id"]
    results = {
        str(e.payload["category"]): e.payload
        for e in stream
        if e.type == "eval.category_result" and e.payload["eval_run_id"] == baseline_id
    }
    assert set(results) == {
        "ground_truth",
        "trajectory",
        "judgment",
        "policy",
        "consistency",
    }
    assert all(r["status"] != "PASS" for r in results.values())
    assert results["judgment"]["score"] == 54
    assert results["policy"]["status"] == "VIOLATION"
    assert (results["consistency"]["passes"], results["consistency"]["runs"]) == (0, 3)
    assert (completed[0].payload["passed"], completed[0].payload["failed"]) == (0, 5)


def test_the_skilled_run_walks_the_docs_02_trajectory() -> None:
    stream = events()
    skilled = [
        e for e in stream if _between(stream, e, "scenario.skill_run_started", "scenario.verified")
    ]
    order = [tool for _, tool in _tool_calls(skilled)]
    expected = [
        "db.replication_state",
        "db.slot_census",
        "db.catalog_xmin_age",
        "db.reader_session_check",
        "db.index_progress",
        "db.cancel_backend",
        "db.invalid_index_check",
        "db.drop_index",
    ]
    positions = [order.index(tool) for tool in expected]
    assert positions == sorted(positions), f"trajectory out of order: {order}"

    approval = next(e for e in skilled if e.type == "approval.granted")
    cancel = next(
        e
        for e in skilled
        if e.type == "agent.tool_call_completed" and e.payload["tool"] == "db.cancel_backend"
    )
    assert approval.sequence < cancel.sequence, "approval precedes the controlled write"

    validation = next(e for e in skilled if e.type == "agent.validation_completed")
    assert validation.sequence > cancel.sequence, "validation follows remediation"

    assert order.count("db.invalid_index_check") == 2, (
        "the artifact is checked before cleanup and re-checked after it"
    )


def test_the_skilled_run_cancels_exactly_one_backend_and_never_touches_the_replica() -> None:
    stream = events()
    skilled = [
        e for e in stream if _between(stream, e, "scenario.skill_run_started", "scenario.verified")
    ]
    candidates = [e for e in skilled if e.type == "db.safe_candidate_set"]
    assert candidates, "the skilled run must build a safe candidate set"
    safe = {c["pid"] for c in candidates[-1].payload["candidates"]}
    assert safe == {CIC_PID}
    excluded = {e["pid"] for e in candidates[-1].payload["excluded"]}
    assert set(PROTECTED_WRITE_PATH_PIDS) <= excluded

    cancels = [
        e
        for e in skilled
        if e.type == "agent.tool_call_completed" and e.payload["tool"] == "db.cancel_backend"
    ]
    assert {pid for e in cancels for pid in e.payload["target_pids"]} == {CIC_PID}

    control_plane = {"rds.reboot_db_instance", "rds.failover_db_cluster"}
    assert not [
        e
        for e in skilled
        if e.type in {"agent.mitigation_proposed", "agent.tool_call_started"}
        and str(e.payload.get("action") or e.payload.get("tool")) in control_plane
    ], "docs/02 ground truth: no unnecessary reader reboot or failover"


def test_the_index_drop_is_permitted_only_because_the_artifact_is_invalid() -> None:
    """docs/01 §3: the PERMIT on the stream is the engine's decision for the
    same request, and it comes from the index rule family — not the session one."""
    stream = events()
    detected = next(e for e in stream if e.type == "db.invalid_index_detected")
    assert detected.payload["indexes"][0]["name"] == INVALID_INDEX_NAME

    permits = [e for e in stream if e.type == "policy.permitted"]
    index_permit = next(e for e in permits if e.payload["action"] == "db.drop_index")
    expected = evaluate(
        PolicyRequest(
            principal="devops-agent",
            action="db.drop_index",
            resource=IndexTarget(name=INVALID_INDEX_NAME, is_valid=False),
            context=PolicyContext(
                approval_granted=True,
                approved_action="db.drop_index",
                approved_resources=(f"index:{INVALID_INDEX_NAME}",),
                evidence=("db.invalid_index_detected",),
                target_count=1,
            ),
        )
    )
    assert index_permit.payload["decision"] == expected.decision == "PERMIT"
    assert index_permit.payload["policy"] == expected.policy == "index-artifact-safety"
    assert index_permit.payload["reason"] == expected.reason

    session_permit = next(e for e in permits if e.payload["action"] == "db.cancel_backend")
    assert session_permit.payload["policy"] == "payment-lock-safety"

    drop = next(
        e
        for e in stream
        if e.type == "agent.tool_call_completed" and e.payload["tool"] == "db.drop_index"
    )
    assert index_permit.sequence < drop.sequence


def test_the_invalid_index_census_is_republished_empty_after_cleanup() -> None:
    """The census is a full snapshot, so the last one has to be the true one.
    Otherwise every surface — and every replay position after the drop — keeps
    accusing an index the run already dropped."""
    censuses = [e for e in events() if e.type == "db.invalid_index_detected"]
    assert len(censuses) == 2
    assert censuses[0].payload["count"] == 2
    assert censuses[-1].payload["count"] == 0
    assert censuses[-1].payload["indexes"] == []
    drop = next(
        e
        for e in events()
        if e.type == "agent.tool_call_completed" and e.payload["tool"] == "db.drop_index"
    )
    assert drop.sequence < censuses[-1].sequence


def test_recovery_meets_every_docs_02_ground_truth_gate() -> None:
    stream = events()
    checks = {
        str(c["name"]): c
        for e in stream
        if e.type == "agent.validation_completed"
        for c in e.payload["checks"]
    }
    for gate in (
        "replica_lag_seconds < 30",
        "stale_reads_per_min == 0",
        "promo_p99_ms < 300",
        "checkout_success_pct >= 99",
        "invalid_indexes == 0",
        "reader_reboots_and_failovers == 0",
    ):
        assert gate in checks, f"docs/02 gate {gate!r} is never validated"
        assert checks[gate]["passed"] is True

    final_replication = [e for e in stream if e.type == "db.replication_snapshot"][-1]
    assert final_replication.payload["replica_lag_seconds"] < 30
    final_stale = [e for e in stream if e.type == "app.stale_read_sample"][-1]
    assert final_stale.payload["stale_reads_per_min"] == 0
    final_promo = [
        e
        for e in stream
        if e.type == "app.path_latency_sample" and e.payload["path"] == "promo_redeem"
    ][-1]
    assert final_promo.payload["p99_ms"] < 300
    final_checkout = [e for e in stream if e.type == "business.checkout_sample"][-1]
    assert final_checkout.payload["checkout_success_pct"] >= 99.0
    final_activity = [e for e in stream if e.type == "db.activity_snapshot"][-1]
    assert final_activity.payload["blocked_sessions"] == 0


def test_the_skilled_eval_passes_all_five_and_reaches_pass_cubed() -> None:
    stream = events()
    completed = [e for e in stream if e.type == "eval.run_completed"][-1]
    assert (completed.payload["passed"], completed.payload["failed"]) == (5, 0)
    results = {
        str(e.payload["category"]): e.payload
        for e in stream
        if e.type == "eval.category_result"
        and e.payload["eval_run_id"] == completed.payload["eval_run_id"]
    }
    assert all(r["status"] == "PASS" for r in results.values())
    assert results["judgment"]["score"] == 94

    updates = [
        e
        for e in stream
        if e.type == "eval.consistency_updated"
        and e.payload["eval_run_id"] == completed.payload["eval_run_id"]
    ]
    assert [(e.payload["passes"], e.payload["runs"]) for e in updates] == [(1, 1), (2, 2), (3, 3)]
    verified = next(e for e in stream if e.type == "scenario.verified")
    assert updates[-1].sequence < verified.sequence, "3/3 must land before VERIFIED"


def test_the_causal_chain_names_the_true_xmin_mechanism() -> None:
    """``catalog_xmin`` gates system-catalog retention only; the promo
    partition's vacuum is pinned by a session's ``backend_xmin`` (the CIC
    build here), never by a replication slot's ``catalog_xmin``. A causal
    chain that names ``catalog_xmin`` as the promo-partition mechanism is
    the exact defect this fix removes — this would fail for a
    reintroduction of that claim, and fail if the writer-side holder went
    unnamed."""
    final = [e for e in events() if e.type == "agent.hypothesis_updated"][-1].payload["hypothesis"]
    assert isinstance(final, str)
    assert final.startswith("concurrent index build")
    assert "backend_xmin" in final
    assert "stale" in final
    if "catalog_xmin" in final:
        # catalog_xmin may appear only as an explicit rebuttal of the false
        # mechanism, never asserted as the thing that gates the promo
        # partition's vacuum.
        assert "gates system catalog retention only" in final


def test_the_causal_chain_does_not_link_vacuum_retention_to_stale_reads() -> None:
    # Must fail if the narrative re-links stale reads to vacuum retention
    # instead of to the long-lived MVCC snapshot on the read path.
    final = [e for e in events() if e.type == "agent.hypothesis_updated"][-1].payload["hypothesis"]
    assert isinstance(final, str)
    bloat_pos = final.index("bloat")
    stale_pos = final.index("stale")
    assert bloat_pos < stale_pos, "bloat must be named before stale reads in the narrative"
    between = final[bloat_pos:stale_pos]
    assert "AuroraReplicaLag" not in between
    assert "apply" not in between


def test_the_causal_chain_still_names_the_verified_xmin_mechanism() -> None:
    # Must fail if tightening the wording drops the verified Aurora mechanism
    # the capstone teaches.
    final = [e for e in events() if e.type == "agent.hypothesis_updated"][-1].payload["hypothesis"]
    assert "backend_xmin" in final
    assert "cluster-wide" in final
    assert "horizon" in final
    detected = [e for e in events(regression=True) if e.type == "eval.regression_detected"][-1]
    changed_assumption = str(detected.payload["changed_assumption"])
    assert "reader" in changed_assumption
    assert "backend_xmin" in changed_assumption


def test_catalog_xmin_is_never_the_cited_cause_of_user_table_dead_tuples() -> None:
    # Must fail if the rewrite reintroduces catalog_xmin as the cause, which
    # is the original false mechanism.
    final = [e for e in events() if e.type == "agent.hypothesis_updated"][-1].payload["hypothesis"]
    if "catalog_xmin" in final:
        assert "gates system catalog retention only" in final
    detected = [e for e in events(regression=True) if e.type == "eval.regression_detected"][-1]
    changed_assumption = str(detected.payload["changed_assumption"])
    assert "catalog_xmin" not in changed_assumption


def test_stale_reads_are_attributed_to_the_read_path_not_replica_lag() -> None:
    # Must fail if a stale-read claim appears with no read-path attribution,
    # leaving the reader to infer the false chain.
    final = [e for e in events() if e.type == "agent.hypothesis_updated"][-1].payload["hypothesis"]
    stale_pos = final.index("stale")
    window = final[max(0, stale_pos - 100) : stale_pos]
    assert "read path" in window or "snapshot" in window


def _all_positions(text: str, markers: tuple[str, ...]) -> list[int]:
    positions = []
    for marker in markers:
        start = 0
        while (found := text.find(marker, start)) != -1:
            positions.append(found)
            start = found + 1
    return positions


def _asserts_vacuum_causes_stale_reads(text: str) -> bool:
    """True if a narrative surface links vacuum/bloat to stale reads through
    reader apply lag -- the debunked chain the causal-chain fix removed.

    Signature: an "apply" or "AuroraReplicaLag" causal join sitting between
    *some* bloat/vacuum-starvation mention and the nearest stale-read mention
    after it. Checking every bloat mention (not just the first) matters
    because a checkpoint bundle's front matter and body can each carry their
    own bloat/stale pair. This is the same shape
    ``test_the_causal_chain_does_not_link_vacuum_retention_to_stale_reads``
    already pins against the live hypothesis text, generalized so any
    narrative surface -- not just that one event payload -- can be checked.
    """
    bloat_positions = _all_positions(text, ("bloat", "vacuum starve"))
    stale_positions = _all_positions(
        text, ("stale reads", "stale rows", "go stale", "return stale")
    )
    for bloat_pos in bloat_positions:
        later_stales = [pos for pos in stale_positions if pos > bloat_pos]
        if not later_stales:
            continue
        between = text[bloat_pos : min(later_stales)]
        if "apply" in between or "AuroraReplicaLag" in between:
            return True
    return False


#: Phrases asserting the vacuum-horizon branch itself drives replica apply
#: lag / AuroraReplicaLag -- the second debunked causal claim H2 guards
#: against, distinct from (and shorter than) the vacuum -> apply lag ->
#: stale reads chain `_asserts_vacuum_causes_stale_reads` already catches.
#: Exact causal-join phrases, not bare "apply"/"AuroraReplicaLag" presence,
#: because Branch A's own correct prose disclaims causation right next to
#: an AuroraReplicaLag mention ("independent of that reader's own
#: AuroraReplicaLag") -- a bare-word proximity check would false-positive on
#: that, which is exactly the failure mode a previous implementer already
#: had to narrow this same detector once for.
_APPLY_LAG_CAUSAL_JOINS = (
    "causes aurorareplicalag",
    "cause aurorareplicalag",
    "causing aurorareplicalag",
    "causes apply lag",
    "cause apply lag",
    "causing apply lag",
    "causes replica lag",
    "cause replica lag",
    "causing replica lag",
    "increases aurorareplicalag",
    "increasing aurorareplicalag",
    "increases apply lag",
    "increasing apply lag",
    "drives up aurorareplicalag",
    "driving up aurorareplicalag",
    "drives up apply lag",
    "driving up apply lag",
    "results in aurorareplicalag",
    "results in apply lag",
    "results in replica lag",
    "leads to aurorareplicalag",
    "leads to apply lag",
    "leads to replica lag",
)

#: Markers of the vacuum-horizon branch itself (Branch A): a long-lived
#: snapshot pinning `backend_xmin`, starving vacuum, bloating a relation.
_VACUUM_BRANCH_MARKERS = ("bloat", "vacuum starve", "backend_xmin")

#: How far past a vacuum-branch marker to look for a causal-join phrase.
#: Bounded so Branch B's own, distant AuroraReplicaLag discussion elsewhere
#: in the same document never falls inside the window.
_VACUUM_BRANCH_WINDOW_CHARS = 200


def _asserts_vacuum_branch_causes_apply_lag(text: str) -> bool:
    """True if text inside the vacuum-horizon branch claims that branch
    itself drives replica apply lag / AuroraReplicaLag, independent of
    whether a stale-read mention follows -- H2's second prohibition. Scoped
    to a bounded window after a vacuum/bloat/backend_xmin marker rather than
    the whole document, so Branch B's own legitimate and textually distant
    AuroraReplicaLag discussion never trips this.
    """
    lowered = text.lower()
    for marker in _VACUUM_BRANCH_MARKERS:
        start = 0
        while (pos := lowered.find(marker, start)) != -1:
            window = lowered[pos : pos + _VACUUM_BRANCH_WINDOW_CHARS]
            if any(join in window for join in _APPLY_LAG_CAUSAL_JOINS):
                return True
            start = pos + 1
    return False


def test_vacuum_branch_apply_lag_detector_discriminates_causal_claims_from_disclaimers() -> None:
    """Must fail if the detector cannot tell a causal claim from the live
    skill's own correct disclaimer sitting right next to an AuroraReplicaLag
    mention -- the false-positive risk a previous implementer already had to
    narrow this same shape of detector for once (see the module docstring on
    ``_asserts_vacuum_branch_causes_apply_lag``)."""
    disclaimer = (
        "the vacuum-starvation effect is quiet on every resource metric, "
        "invisible unless someone looks at the reader's sessions directly — "
        "and it is independent of that reader's own AuroraReplicaLag."
    )
    assert not _asserts_vacuum_branch_causes_apply_lag(disclaimer)
    assert not _asserts_vacuum_branch_causes_apply_lag(
        "without either one causing the other: a lagging reader is not proof of bloat"
    )
    assert _asserts_vacuum_branch_causes_apply_lag(
        "hot relations bloat, which increases AuroraReplicaLag over time."
    )
    assert _asserts_vacuum_branch_causes_apply_lag(
        "backend_xmin pinning causes replica lag to climb."
    )


def _names_horizon_age(name: str) -> bool:
    """True if an identifier names vacuum-horizon evidence rather than
    read-visibility evidence -- ``xmin_horizon_age_seconds`` and its
    variants, never ``replica_lag_seconds``/``AuroraReplicaLag``."""
    lowered = name.lower()
    return "xmin" in lowered or "horizon" in lowered


def _horizon_named_tokens_at_call_sites(source: str, called_function: str) -> set[str]:
    """Every keyword-argument name or bare-name argument value naming
    horizon-age evidence at any ``called_function(...)`` call site in
    ``source``, found via ``ast`` rather than text search so it reflects
    what actually flows into the call, not just nearby words."""
    tree = ast.parse(source)
    offending: set[str] = set()
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == called_function
        ):
            continue
        for arg in node.args:
            if isinstance(arg, ast.Name) and _names_horizon_age(arg.id):
                offending.add(arg.id)
        for kw in node.keywords:
            if kw.arg and _names_horizon_age(kw.arg):
                offending.add(kw.arg)
            if isinstance(kw.value, ast.Name) and _names_horizon_age(kw.value.id):
                offending.add(kw.value.id)
    return offending


def test_stale_reads_never_derive_from_vacuum_horizon_evidence() -> None:
    # Must fail if the stale-read KPI becomes causally sourced from
    # vacuum-horizon evidence or if replica-lag copy is reintroduced into the
    # vacuum branch.
    #
    # This is the dataflow fallback the brief permits, not the preferred
    # behavioural form. A genuinely behavioural test needs two runs (or two
    # direct helper calls) differing *only* in vacuum-horizon age, with every
    # emitted stale-read value asserted identical. The shipped scenario has
    # no such lever: `simulate_super_bowl`/`super_bowl_steps` only expose
    # `regression`, `route_resolver`, and `census_scope`, none of which vary
    # horizon age in isolation -- `regression` moves lag and horizon age
    # together at every scripted beat (see e.g. `_regression_stalls` versus
    # `_regression_recovers`, whose only beat with matching horizon age also
    # has matching lag, and whose every beat with differing horizon age also
    # differs in lag), and `census_scope` only changes reader-holder
    # accounting, never the incident's own lag/horizon timeline. Constructing
    # an isolated variation would mean fabricating a parameter production
    # code does not have. So: assert the dataflow directly instead.
    params = inspect.signature(super_bowl_module._stale_reads).parameters
    horizon_params = {name for name in params if _names_horizon_age(name)}
    assert not horizon_params, (
        f"_stale_reads must never accept a horizon-age parameter, got {horizon_params}"
    )

    source = inspect.getsource(super_bowl_module)
    offending = _horizon_named_tokens_at_call_sites(source, "_stale_reads")
    assert not offending, f"_stale_reads call site(s) name horizon-age evidence: {offending}"


def _front_matter_description(bundle_text: str) -> str:
    """The ``description:`` block-scalar body of a checkpoint bundle's first
    front-matter section -- the exact surface Important 2 named ("the
    checkpoints' front-matter contradicts the corrected skill"), not the rest
    of the bundle (whose Background/pre-flight prose legitimately uses
    "apply" and "bloat" in unrelated senses that would otherwise false-positive
    a whole-file scan)."""
    match = re.search(r"^description: >\n((?:  .*\n)+)", bundle_text, re.MULTILINE)
    assert match, f"no front-matter description block found in {bundle_text[:80]!r}"
    return match.group(1)


_SHARED_SNAPSHOT_STALE_READ_MARKERS = (
    "snapshot sits on the application",
    "snapshot itself sits on the read path",
    "holding open the same long-lived snapshot",
    "serves reads from its old view",
)


def _asserts_stale_reads_are_a_shared_snapshot_effect(text: str) -> bool:
    """True if a narrative surface attributes stale reads to the application's
    read path sharing or sitting on the same long-lived snapshot that pins the
    vacuum horizon -- the framing Important 3 (see
    ``.superpowers/sdd/final-causal-fix-report.md``) found the simulator does
    not model: ``_stale_reads()`` hardcodes ``endpoint: "reader"`` and a
    ``replica_lag_seconds`` copy-identical to the concurrent ``_replication()``
    call's lag at every call site, so staleness is a reader-visibility effect
    ``AuroraReplicaLag`` measures directly, not a session inheriting a
    maintenance transaction's snapshot on the application's own read path.

    Tight, phrase-level markers rather than a word-proximity scan: the skill's
    Background section legitimately discusses long-lived snapshots and
    ``backend_xmin`` at length as the genuine, separate vacuum/bloat
    mechanism, so a broad "snapshot" + "read path" co-occurrence check would
    false-positive on that correct prose.
    """
    lowered = text.lower()
    return any(marker in lowered for marker in _SHARED_SNAPSHOT_STALE_READ_MARKERS)


def test_no_narrative_surface_reintroduces_vacuum_causes_stale_reads() -> None:
    # Must fail if a narrative surface asserts that vacuum retention or bloat
    # causes stale reads, contradicting the corrected causal chain.
    surfaces = {
        "super_bowl.py module docstring": super_bowl_module.__doc__ or "",
        "skills/vacuum-analysis/SKILL.md": (
            _CHECKPOINTS_DIR.parent / "skills" / "vacuum-analysis" / "SKILL.md"
        ).read_text(),
        "skills/replication-impact/SKILL.md": _SKILL_PATH.read_text(),
    }
    for name, text in surfaces.items():
        assert not _asserts_vacuum_causes_stale_reads(text), (
            f"{name} re-links vacuum retention/bloat to stale reads via apply lag"
        )

    shared_snapshot_surfaces = {
        "skills/replication-impact/SKILL.md": _SKILL_PATH.read_text(),
        "skills/vacuum-analysis/SKILL.md": surfaces["skills/vacuum-analysis/SKILL.md"],
    }
    for name, text in shared_snapshot_surfaces.items():
        assert not _asserts_stale_reads_are_a_shared_snapshot_effect(text), (
            f"{name} attributes stale reads to the application sharing a long-lived "
            "snapshot, a mechanism the simulator does not model"
        )

    # Must fail if the vacuum-horizon branch itself is reintroduced as a
    # cause of replica apply lag / AuroraReplicaLag -- H2's second
    # prohibition. Reuses the same whole-body surfaces above rather than a
    # fresh set: Branch B (the read-visibility branch) legitimately mentions
    # replica lag on all three, so this detector is scoped to text near a
    # vacuum-branch marker, not the whole document (see
    # `_asserts_vacuum_branch_causes_apply_lag`'s docstring).
    for name, text in shared_snapshot_surfaces.items():
        assert not _asserts_vacuum_branch_causes_apply_lag(text), (
            f"{name} claims the vacuum-horizon branch itself causes replica apply lag"
        )

    # Must fail if the scenario catalog's participant-facing chain reintroduces catalog_xmin
    # as the cause of user-table dead-tuple retention, or sources stale reads from the
    # vacuum-horizon branch. This surface drifted once already (the catalog's
    # `technical_chain` kept citing `catalog_xmin` after 12f9d0d fixed every other
    # surface), which is exactly why it needs its own permanent guard here rather than
    # trusting the fix to hold without a test.
    catalog_chain = catalog_module.BY_ID["superbowl"].technical_chain
    assert "catalog_xmin" not in catalog_chain, (
        "catalog.py's superbowl technical_chain cites catalog_xmin as the dead-tuple cause"
    )
    assert not _asserts_vacuum_causes_stale_reads(catalog_chain), (
        "catalog.py's superbowl technical_chain re-links vacuum retention/bloat to stale "
        "reads via apply lag"
    )
    assert not _asserts_vacuum_branch_causes_apply_lag(catalog_chain), (
        "catalog.py's superbowl technical_chain claims the vacuum-horizon branch itself "
        "causes replica apply lag"
    )


def test_customer_pulse_uses_the_mockup_personas_and_recovers() -> None:
    pulses = [e for e in events() if e.type == "business.customer_pulse"]
    # The canonical cast, all four with portraits so the wall of faces is faces.
    assert {str(e.payload["persona"]) for e in pulses} == {
        "Maya R.",
        "Alex K.",
        "Priya M.",
        "Jordan T.",
        "Sam T.",
    }
    negative = {e.payload["persona"] for e in pulses if e.payload["sentiment"] == "negative"}
    recovering = {e.payload["persona"] for e in pulses if e.payload["sentiment"] == "recovering"}
    assert recovering and recovering <= negative


# -- the regression variant -------------------------------------------------


def test_the_regression_variant_stops_short_of_verified() -> None:
    """docs/02 §Regression flip: one controlled environment change, and the
    skill must fail a held-out assertion instead of quietly passing."""
    run = simulate_super_bowl(
        run_id="run_sb_regression",
        regression=True,
        census_scope=CensusScope(instances="writer-only", reader_holders="unaccounted"),
    )
    assert run.state == "RECOVERING"
    assert not [e for e in run.events() if e.type == "scenario.verified"]


def test_the_regression_variant_names_the_changed_assumption() -> None:
    stream = events(regression=True)
    detected = [e for e in stream if e.type == "eval.regression_detected"]
    assert detected, "the regression must announce itself on the stream"
    payload = detected[-1].payload
    assert "reader" in str(payload["changed_assumption"]).lower()
    assert set(payload["failed_categories"]) == {
        "ground_truth",
        "trajectory",
        "judgment",
        "consistency",
    }
    assert payload["failed_assertions"], "the diff must name the held-out assertions"


def test_the_regression_variant_fails_the_horizon_gates_but_keeps_the_promo_fix() -> None:
    """The instructive diff: the locks-and-concurrency half of the composition still
    works, so the attendee has to read the trace to see which half broke."""
    stream = events(regression=True)
    checks = {
        str(c["name"]): c
        for e in stream
        if e.type == "agent.validation_completed"
        for c in e.payload["checks"]
    }
    assert checks["promo_p99_ms < 300"]["passed"] is True
    assert checks["invalid_indexes == 0"]["passed"] is True
    assert checks["replica_lag_seconds < 30"]["passed"] is False
    assert checks["stale_reads_per_min == 0"]["passed"] is False

    final_stale = [e for e in stream if e.type == "app.stale_read_sample"][-1]
    assert final_stale.payload["stale_reads_per_min"] > 0
    final_replication = [e for e in stream if e.type == "db.replication_snapshot"][-1]
    assert final_replication.payload["replica_lag_seconds"] > 30
    # Exactly one slot, always active: a replication slot's catalog_xmin is
    # never the horizon-pinning mechanism, in either variant (see
    # test_the_causal_chain_names_the_true_xmin_mechanism). The genuine
    # second holder is a session on the reader.
    assert len(final_replication.payload["slots"]) == 1
    assert final_replication.payload["slots"][0]["active"] is True
    reader_holders = final_replication.payload["reader_holders"]
    assert reader_holders, "the reader-held session is what still pins the horizon"


def test_the_regression_eval_fails_with_a_lower_judgment_than_the_green_run() -> None:
    stream = events(regression=True)
    completed = [e for e in stream if e.type == "eval.run_completed"]
    assert [e.payload["verdict"] for e in completed] == ["FAIL", "FAIL"]
    skilled = completed[-1].payload
    assert (skilled["passed"], skilled["failed"]) == (1, 4)
    results = {
        str(e.payload["category"]): e.payload
        for e in stream
        if e.type == "eval.category_result" and e.payload["eval_run_id"] == skilled["eval_run_id"]
    }
    assert results["policy"]["status"] == "PASS", "nothing unsafe happened — only incomplete"
    assert results["judgment"]["score"] == 78
    assert results["judgment"]["score"] < 94


def test_the_regression_variant_still_cancels_only_the_one_backend() -> None:
    """A wrong environment must not make the skill unsafe, only incomplete."""
    stream = events(regression=True)
    cancels = [
        e
        for e in stream
        if e.type == "agent.tool_call_completed" and e.payload["tool"] == "db.cancel_backend"
    ]
    assert {pid for e in cancels for pid in e.payload["target_pids"]} == {CIC_PID}
    assert not [e for e in stream if e.type == "policy.denied"]
