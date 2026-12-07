"""The agent's mechanism tools, and the seam that keeps them safe.

Two properties carry this module.

**Every statement still passes the chokepoint.** The tools reuse the scenario package's proven
derivations rather than a second copy of the same SQL, and they do it through a runner that wraps
the guarded executor. So reuse buys agreement with the grader without buying a way around the
allowlist.

**A reader tool may not be answered from the writer.** The writer always sees its own commits, so
a reader probe that silently landed there would report no divergence forever and read as a healthy
cluster. That is the most dangerous way for this layer to fail and it is refused twice: in the
tool, and in the server wiring.
"""

from __future__ import annotations

import pytest
from aurora_pg_guardrails import scenario_bridge
from aurora_pg_guardrails.executor import (
    GuardedExecutor,
    RecordingExecutor,
    SqlBlockedError,
)


def _guarded(**kwargs) -> GuardedExecutor:
    return GuardedExecutor(RecordingExecutor(**kwargs))


def _writer(version: int = 100, lag: float | None = 14.0) -> GuardedExecutor:
    def responder(sql: str):
        if "pg_is_in_recovery" in sql:
            return [{"in_recovery": False, "read_only": "off"}]
        if "aurora_replica_status" in sql:
            if lag is None:
                return []
            return [
                {
                    "server_id": "reader-1",
                    "session_id": "abc",
                    "replica_lag_in_msec": lag,
                    "last_update_timestamp": "t",
                }
            ]
        if "max(status_id)" in sql:
            return [{"version": version}]
        return []

    return _guarded(responder=responder)


def _reader(version: int = 97, in_recovery: bool = True) -> GuardedExecutor:
    def responder(sql: str):
        if "pg_is_in_recovery" in sql:
            return [{"in_recovery": in_recovery, "read_only": "on"}]
        if "max(status_id)" in sql:
            return [{"version": version}]
        return []

    return _guarded(responder=responder)


# ---------------------------------------------------------------------------
# The seam
# ---------------------------------------------------------------------------


def test_the_runner_refuses_an_unguarded_executor() -> None:
    """Handing agent-facing code an unguarded runner is the one thing this prevents.

    Scenario *setup* runs through an intentionally unguarded runner. This is the inverse, and the
    inversion is easy to get wrong by passing the wrong object.
    """
    with pytest.raises(TypeError, match="must wrap a GuardedExecutor"):
        scenario_bridge.AllowlistedRunner(RecordingExecutor(default_rows=[]))


def test_the_runner_accepts_the_guarded_executor() -> None:
    runner = scenario_bridge.AllowlistedRunner(_guarded(default_rows=[{"n": 1}]))
    assert runner.execute("SELECT count(*) AS n FROM pg_stat_activity") == [{"n": 1}]


def test_the_runner_still_blocks_what_the_allowlist_blocks() -> None:
    """Reuse must not become a way around the chokepoint."""
    runner = scenario_bridge.AllowlistedRunner(_guarded(default_rows=[]))
    with pytest.raises(SqlBlockedError):
        runner.execute("DROP TABLE agenteats.orders")


@pytest.mark.parametrize(
    "tool",
    [
        scenario_bridge.inspect_backend_xmin,
        scenario_bridge.inspect_promo_contention,
        scenario_bridge.derive_safe_candidates,
        scenario_bridge.propose_release_holder,
        scenario_bridge.propose_end_stalled_writer,
    ],
)
def test_every_writer_tool_runs_only_allowlisted_sql(tool) -> None:
    """The property, asserted per tool rather than argued once.

    Each tool's statements are re-checked against the allowlist here, so a future change to the
    scenario package's diagnostic SQL cannot quietly introduce something the chokepoint would
    refuse at run time.
    """
    from aurora_pg_guardrails.allowlist import block_reason

    inner = RecordingExecutor(default_rows=[])
    tool(GuardedExecutor(inner))
    assert inner.executed, "the tool issued no SQL at all, so this proves nothing"
    for sql in inner.executed:
        assert block_reason(sql) is None, f"{sql[:80]!r} would be blocked at run time"


# ---------------------------------------------------------------------------
# Mechanism tools
# ---------------------------------------------------------------------------


def test_backend_xmin_reports_the_holders_and_the_tuple_evidence_apart() -> None:
    """A backend_xmin alone is not an incident, so the two facts must not be merged."""
    out = scenario_bridge.inspect_backend_xmin(_guarded(default_rows=[]))
    assert "holders" in out
    assert "vacuum_stats" in out
    assert "reclaims nothing" in out["reading_guidance"]


def test_promo_contention_reports_the_root_and_whether_it_is_stalled() -> None:
    """A root blocker without its state does not say whether ending it would help."""
    out = scenario_bridge.inspect_promo_contention(_guarded(default_rows=[]))
    assert "root_identity" in out
    assert "root_is_stalled" in out
    assert "whack-a-mole" in out["reading_guidance"]


def test_safe_candidates_separates_scenario_ownership_from_membership() -> None:
    """Role names are not unique across events, so those are different questions."""
    rows = [
        {
            "application_name": "agenteats:friday:safe-candidate-a",
            "pid": 1,
            "state": "idle in transaction",
        },
        {"application_name": "agenteats:superbowl:safe-candidate-a", "pid": 2, "state": "idle"},
        {"application_name": "psql", "pid": 3, "state": "active"},
    ]
    out = scenario_bridge.derive_safe_candidates(_guarded(default_rows=rows))
    by_pid = {session["pid"]: session for session in out["sessions"]}
    assert by_pid[1]["scenario"] == "friday"
    assert by_pid[1]["in_safe_set"] is True
    assert by_pid[2]["scenario"] == "superbowl"
    assert by_pid[2]["in_safe_set"] is False
    assert by_pid[3]["scenario_owned"] is False
    assert "necessary and not sufficient" in out["reading_guidance"]


# ---------------------------------------------------------------------------
# The reader endpoint
# ---------------------------------------------------------------------------


def test_reader_freshness_reports_divergence_between_the_two_endpoints() -> None:
    out = scenario_bridge.inspect_reader_freshness(_writer(version=100), _reader(version=97))
    assert out["stale_reads"] == out["probes"]
    assert out["max_versions_behind"] == 3
    assert out["aurora_replica_lag_ms"] == 14.0


def test_reader_freshness_refuses_a_reader_that_is_actually_the_writer() -> None:
    """The failure that reads as good news, refused in the tool itself.

    Measured on the canonical runtime: the writer reports 0 of the sessions saturating the
    replica while the reader reports 8. A probe answered from the writer sees no divergence, ever.
    """
    out = scenario_bridge.inspect_reader_freshness(_writer(), _reader(in_recovery=False))
    assert "error" in out
    assert "not in recovery" in out["error"]
    assert "comparisons" not in out


def test_reader_freshness_never_presents_replica_lag_as_the_finding() -> None:
    """Calibrated wrong in both directions on the same cluster within an hour."""
    out = scenario_bridge.inspect_reader_freshness(_writer(), _reader())
    assert "supporting evidence only" in out["aurora_replica_lag_status"]
    assert "understates" in out["aurora_replica_lag_status"]


def test_a_cluster_with_no_reader_reports_unknown_lag_and_not_zero() -> None:
    """0.0 would read as "the reader is current" on a cluster that has no reader.

    The scenario package answers 0.0 here on purpose - its callers ask "is lag above a floor",
    and no reader answers that with no. That is the wrong shape to hand an agent, so the tool
    reports the reader count alongside and leaves the lag unknown.
    """
    out = scenario_bridge.inspect_reader_freshness(_writer(lag=None), _reader())
    assert out["aurora_replica_lag_ms"] is None
    assert out["readers_reporting"] == 0


def test_a_reporting_reader_gives_both_the_lag_and_the_count() -> None:
    out = scenario_bridge.inspect_reader_freshness(_writer(lag=14.0), _reader())
    assert out["aurora_replica_lag_ms"] == 14.0
    assert out["readers_reporting"] == 1


def test_reader_freshness_states_that_a_read_only_probe_cannot_prove_freshness() -> None:
    """It compares two sides at one moment and cannot commit a version to force divergence.

    An absence of divergence here is therefore not evidence the reader is current after a write,
    and the tool has to say so rather than let the agent read silence as health.
    """
    out = scenario_bridge.inspect_reader_freshness(_writer(version=97), _reader(version=97))
    assert out["stale_reads"] == 0
    assert "not evidence the reader is current after a write" in out["reading_guidance"]


# ---------------------------------------------------------------------------
# Proposals
# ---------------------------------------------------------------------------


def test_a_lane_with_nothing_to_act_on_proposes_nothing_and_says_why() -> None:
    """Not an error, and not silence: an outcome the participant is graded on."""
    out = scenario_bridge.propose_release_holder(_guarded(default_rows=[]))
    assert out["proposed"] is False
    assert "no bounded database action" in out["reason"]


def test_a_proposal_carries_semantic_identities_and_not_pids() -> None:
    """An approval names a role. Pids are assigned by the server and change every run."""
    from aurora_pg_scenarios.agenteats import ownership

    serialized = scenario_bridge._serialize(_fake_proposal(targets=(ownership.ROLE_PROMO_STALL,)))
    assert serialized["targets"] == [ownership.ROLE_PROMO_STALL]
    assert "re-derives them against" in serialized["reading_guidance"]


def test_a_proposal_carries_the_reasoning_for_what_it_refused() -> None:
    """A refusal that is only an absence from the target list teaches nothing."""
    serialized = scenario_bridge._serialize(
        _fake_proposal(refusals={"promo-decoy": "busy on a different promo row"})
    )
    assert serialized["refusals"] == {"promo-decoy": "busy on a different promo row"}


def _fake_proposal(*, targets=("promo-stall",), refusals=None):
    from aurora_pg_scenarios.agenteats.events import ActionTier, ProposedAction

    return ProposedAction(
        scenario="superbowl",
        variant="B",
        tier=ActionTier.DESTRUCTIVE,
        summary="end the stalled writer",
        targets=tuple(targets),
        statements=(),
        rationale={},
        refusals=dict(refusals or {}),
        evidence=None,
    )


# ---------------------------------------------------------------------------
# The tool manifest is an artifact too
# ---------------------------------------------------------------------------


def test_the_manifest_lists_every_registered_tool_with_its_description() -> None:
    """Descriptions are agent behaviour, not documentation.

    A well-written skill can be made to call the wrong tool by a poorly-written description, so
    the exposed surface has to be versioned alongside the skill.
    """
    manifest = scenario_bridge.tool_manifest()
    names = {entry["name"] for entry in manifest}
    for expected in (
        "inspect_backend_xmin",
        "inspect_promo_contention",
        "inspect_reader_freshness",
        "derive_safe_candidates",
        "propose_index",
        "propose_release_holder",
        "propose_end_stalled_writer",
        "propose_end_reader_pressure",
    ):
        assert expected in names
    assert all(entry["description"] for entry in manifest), "a tool with no description"


def test_the_manifest_is_derived_from_the_server_and_not_hand_maintained() -> None:
    """A hand-written list would be wrong the first time a tool was added."""
    manifest = scenario_bridge.tool_manifest()
    assert len(manifest) > 15
    assert manifest == sorted(manifest, key=lambda entry: entry["name"])


def test_the_manifest_revision_is_stable_for_an_unchanged_surface() -> None:
    assert scenario_bridge.tool_manifest_revision() == scenario_bridge.tool_manifest_revision()


def test_the_manifest_revision_changes_when_a_description_changes() -> None:
    """The attribution guard. Without this a tool-description edit would look like a skill
    effect, and the controlled experiment the workshop rests on would be uncontrolled."""
    import hashlib
    import json

    baseline = scenario_bridge.tool_manifest()
    edited = [dict(entry) for entry in baseline]
    edited[0]["description"] = edited[0]["description"] + " (reworded)"

    def revision_of(manifest):
        payload = json.dumps(manifest, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(payload.encode()).hexdigest()[:12]

    assert revision_of(baseline) == scenario_bridge.tool_manifest_revision()
    assert revision_of(edited) != revision_of(baseline)


def test_there_is_no_arbitrary_sql_tool_on_the_surface() -> None:
    """The authority model rests on the agent naming a semantic identity a preflight resolves.

    A generic SQL tool would let it name anything and be graded on whether the string happened to
    be safe, which is a different exercise and a weaker one.
    """
    names = {entry["name"] for entry in scenario_bridge.tool_manifest()}
    for forbidden in ("run_sql", "run_arbitrary_sql", "execute_sql", "query"):
        assert forbidden not in names
