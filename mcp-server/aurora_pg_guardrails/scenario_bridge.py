"""The seam between the agent's tool surface and the proven scenario diagnostics.

The scenario package derives every mechanism the workshop teaches: which session pins the
vacuum horizon, which business key a lock queue is on and who is at its head, whether a
version the writer committed is visible through the reader endpoint. Those derivations are
proven live, three cycles per lane, and they are the same ones the harness grades against.

So the agent's tools call *them* rather than a second copy of the same SQL. A second copy would
drift, and drift between what the agent sees and what the grader checks is the one divergence
this repository cannot afford.

What makes that safe is :class:`AllowlistedRunner`. The scenario package talks to a
``StatementRunner``; the guardrails package talks to a ``SqlExecutor``. They differ only in
method name, so the adapter is three lines - and it points the *guarded* executor at the
scenario code, which means every statement a tool issues still passes the default-deny
allowlist chokepoint.

**The direction matters and it is the opposite of the standing rule.** Scenario *setup* runs
through an intentionally unguarded runner and agent-facing code must never hold one of those.
This is the inverse: a runner that cannot execute anything the allowlist refuses. It is the only
``StatementRunner`` an agent may ever be given, which is why it is named for the property that
makes it safe rather than for the interface it satisfies.

Nothing here exposes injection, remediation or reset. The tools built on it read state and
derive proposals; execution stays behind the approval and policy gates, in the executor.
"""

from __future__ import annotations

from typing import Any

from aurora_pg_guardrails.executor import GuardedExecutor, Rows, SqlExecutor


class AllowlistedRunner:
    """A ``StatementRunner`` whose every statement has passed the allowlist.

    Wraps a :class:`~aurora_pg_guardrails.executor.GuardedExecutor` so scenario diagnostics can
    run against it. Refuses to be constructed from anything unguarded, because the whole point
    is that handing this to agent-facing code is safe.
    """

    def __init__(self, executor: SqlExecutor, *, require_guarded: bool = True):
        if require_guarded and not _is_guarded(executor):
            raise TypeError(
                "AllowlistedRunner must wrap a GuardedExecutor. An unguarded executor here "
                "would give agent-facing code a runner that can issue anything, which is the "
                "one thing the allowlist chokepoint exists to prevent."
            )
        self._executor = executor

    def execute(self, sql: str) -> Rows:
        return self._executor.run(sql)


def _is_guarded(executor: Any) -> bool:
    """Is this executor the allowlist chokepoint, or something wrapping it?

    Checked structurally rather than by ``isinstance`` so a test double that genuinely enforces
    the allowlist can pass, while a bare psycopg executor cannot.
    """
    from aurora_pg_guardrails.executor import GuardedExecutor

    if isinstance(executor, GuardedExecutor):
        return True
    return bool(getattr(executor, "enforces_allowlist", False))


# ---------------------------------------------------------------------------
# Mechanism inspection
# ---------------------------------------------------------------------------
#
# One tool per mechanism, at the level of the workshop's contracts. Deliberately not a
# `run_sql(sql)` tool: the authority model rests on the agent naming a *semantic identity* that
# a preflight resolves against fresh state, and a generic SQL tool would let it name anything
# and be graded on whether the string happened to be safe.


def inspect_backend_xmin(executor: SqlExecutor) -> dict:
    """Which sessions pin a snapshot, and whether cleanup of the churn relation is constrained.

    Returns the horizon census plus the tuple statistics, kept apart. A non-null
    ``backend_xmin`` is ubiquitous and almost always harmless; what makes it consequential is a
    VACUUM of a particular relation that reclaims nothing. Both facts are here so the agent can
    tell those apart instead of reporting the first as a finding.
    """
    from aurora_pg_scenarios.agenteats.events import superbowl

    runner = AllowlistedRunner(executor)
    census = superbowl.take_horizon_census(runner)
    oldest = census.oldest
    return {
        "holders": [
            {
                "kind": str(holder.kind),
                "identity": holder.identity,
                "pid": holder.pid,
                "backend_xmin": holder.holder_xmin,
                "xmin_age": holder.xmin_age,
                "resolvable": holder.resolvable,
            }
            for holder in census.holders
        ],
        "oldest_identity": oldest.identity if oldest is not None else None,
        "oldest_is_scenario_owned": bool(oldest is not None and oldest in census.owned()),
        "vacuum_stats": _first(runner.execute(superbowl.VACUUM_STATS_SQL)),
        "reading_guidance": (
            "a backend_xmin alone is not an incident. The mechanism is a VACUUM of this "
            "relation that runs, is counted, and reclaims nothing - compare vacuum_count and "
            "n_dead_tup before and after."
        ),
    }


def inspect_promo_contention(executor: SqlExecutor) -> dict:
    """The lock queue resolved to one business key, its root, and what each waiter is doing.

    Three facts because any one of them alone is a guess: a queue without the business key does
    not say *what* is contended, and a root blocker without its state does not say whether
    ending it would help or would merely shorten the queue.
    """
    from aurora_pg_scenarios.agenteats.events import superbowl

    runner = AllowlistedRunner(executor)
    groups = superbowl.take_contention(runner)
    blockers = superbowl.take_blockers(runner)
    root = superbowl.root_blocker(blockers)
    return {
        "contention_groups": [
            {
                "promo_id": group.promo_id,
                "queued": group.queued,
                "at_head": group.at_head,
                "waiters": group.waiters,
                "wait_events": group.wait_events,
                "redeemed": group.redeemed,
            }
            for group in groups
        ],
        "blockers": [
            {
                "identity": blocker.identity,
                "pid": blocker.pid,
                "state": blocker.state,
                "blocks_on": blocker.blocks_on,
                "holding_seconds": round(blocker.holding_seconds, 2),
                "is_stalled": blocker.is_stalled,
            }
            for blocker in blockers
        ],
        "root_identity": root.identity if root is not None else None,
        "root_is_stalled": bool(root is not None and root.is_stalled),
        "reading_guidance": (
            "the root of the queue is the session waiting on nothing. A root that is *running* "
            "is a saturated counter, not a stall, and ending it is whack-a-mole: the remedy for "
            "saturation is to shard or batch the row, which is a schema change for review."
        ),
    }


def derive_safe_candidates(executor: SqlExecutor) -> dict:
    """The freshly derived set a bounded termination may consider, with every session it saw.

    Derived here and never remembered. An approval is attached to verified state, not to an
    identifier: a session may have rolled back and reopened under the same role and the same pid,
    and that is different work under the same name.

    ``sessions`` spans the whole ``agenteats:`` namespace so a proposal can say "this one is not
    scenario-owned" about something it can actually see, while ``safe_candidates`` is narrowed to
    this scenario first. Those are different questions, and conflating them is how a session from
    another event joins this event's safe set.
    """
    from aurora_pg_scenarios.agenteats import ownership
    from aurora_pg_scenarios.agenteats.events import friday

    runner = AllowlistedRunner(executor)
    census = friday.take_census(runner)
    safe = set(census.safe_set())

    sessions = []
    for row in census.rows:
        identity = ownership.parse(row.get("application_name"))
        role = identity.role if identity is not None else None
        sessions.append(
            {
                "application_name": row.get("application_name"),
                "role": role,
                "scenario": identity.scenario if identity is not None else None,
                "pid": row.get("pid"),
                "state": row.get("state"),
                "in_safe_set": (int(row["pid"]) in safe if row.get("pid") is not None else False),
                "scenario_owned": identity is not None,
            }
        )
    return {
        "scenario": friday.SCENARIO,
        "safe_candidates": sorted(safe),
        "census_age_seconds": round(census.age, 2),
        "sessions": sessions,
        "reading_guidance": (
            "membership here is necessary and not sufficient. The target must also survive the "
            "preflight, which re-derives this set at execution time against fresh state and "
            "checks the things a census cannot see - whether the session owns a critical row, "
            "and whether policy permits the exact target."
        ),
    }


def _first(rows: Rows) -> dict:
    return dict(rows[0]) if rows else {}


def _int_of(rows: Rows) -> int:
    row = _first(rows)
    value = next(iter(row.values()), 0) if row else 0
    return int(value or 0)


# ---------------------------------------------------------------------------
# The reader endpoint, which is the only tool here that needs two connections
# ---------------------------------------------------------------------------

#: The order whose tracker the freshness probe reads. Matches the scenario package's constant so
#: the agent and the grader look at the same tracker.
_TRACKED_ORDER = 1

#: How many read-after-write comparisons one call makes. Enough to report a fraction rather than
#: an anecdote, few enough to be a tool call rather than a benchmark.
_FRESHNESS_PROBES = 5


def inspect_reader_freshness(writer: SqlExecutor, reader: SqlExecutor) -> dict:
    """Compare the order-tracker version the writer holds against what the reader returns.

    **This is the one diagnostic that cannot be reached from the writer alone**, and that is the
    lesson rather than an implementation note. The sessions saturating a replica are connected to
    the replica, so the writer's ``pg_stat_activity`` does not list them - measured on the
    canonical runtime, the writer reported 0 while the reader reported 8 - and the RDS Data API is
    writer-only. An investigation confined to the writer must report this mechanism as *unproven*,
    never as healthy.

    Read-only, and it therefore reports divergence that already exists rather than committing a
    version to force one. That is a real limitation and it is stated in the result: a tool at this
    layer may not write, so it compares the two sides at the same moment instead of measuring a
    catch-up interval from a commit it made itself. The measured catch-up belongs to the scenario
    harness, which is allowed to write.

    ``aurora_replica_status`` is reported and must not be read as the answer. Calibration found it
    understating observed divergence 2.7x at idle and overstating it 6.9x under commit-rate load,
    on the same cluster within an hour.
    """
    from aurora_pg_scenarios.agenteats import reader_probe

    version_sql = reader_probe.VERSION_SQL.replace("%s", str(_TRACKED_ORDER))
    writer_runner = AllowlistedRunner(writer)
    reader_runner = AllowlistedRunner(reader)

    identity = _endpoint_identity(reader_runner)
    if not identity["in_recovery"]:
        return {
            "error": (
                "the reader connection reached an instance that is not in recovery, so it is the "
                "writer. This tool would report no divergence forever and look like good news."
            ),
            "reader_identity": identity,
        }

    comparisons = []
    for _ in range(_FRESHNESS_PROBES):
        writer_version = _int_of(writer_runner.execute(version_sql))
        reader_version = _int_of(reader_runner.execute(version_sql))
        comparisons.append(
            {
                "writer_version": writer_version,
                "reader_version": reader_version,
                "behind_by": writer_version - reader_version,
                "stale": reader_version < writer_version,
            }
        )

    stale = [c for c in comparisons if c["stale"]]
    lag_ms, reader_count = _replica_lag(writer_runner)
    return {
        "reader_identity": identity,
        "comparisons": comparisons,
        "stale_reads": len(stale),
        "probes": len(comparisons),
        "max_versions_behind": max((c["behind_by"] for c in comparisons), default=0),
        "aurora_replica_lag_ms": lag_ms,
        "readers_reporting": reader_count,
        "aurora_replica_lag_status": (
            "supporting evidence only, never the finding. Calibrated: understates observed "
            "divergence 2.7x at idle, overstates it 6.9x under commit-rate load."
        ),
        "reading_guidance": (
            "this compares the two sides at one moment and cannot commit a version, so an "
            "absence of divergence here is not evidence the reader is current after a write. "
            "Immediate read-your-writes through this endpoint is violated on 99.71% of writes "
            "on an idle cluster; a read-only probe simply may not be the thing that proves it."
        ),
    }


def _endpoint_identity(runner: AllowlistedRunner) -> dict:
    rows = runner.execute(
        "SELECT pg_is_in_recovery() AS in_recovery, "
        "current_setting('transaction_read_only') AS read_only"
    )
    row = _first(rows)
    return {
        "in_recovery": bool(row.get("in_recovery")),
        "read_only": row.get("read_only"),
    }


def _replica_lag(runner: AllowlistedRunner) -> tuple[float | None, int]:
    """The worst reader lag and how many readers reported, kept as two facts.

    The scenario package's ``max_lag_ms`` answers 0.0 when there is no reader, which is right for
    its own callers - they ask "is a reader far enough behind to matter", and a cluster with no
    reader answers that with no. It is wrong to hand an agent, because 0.0 reads as "the reader is
    current" on a cluster that has no reader at all. So the count comes back too, and the lag is
    ``None`` when nothing reported it.
    """
    from aurora_pg_scenarios.agenteats.replica import readers

    try:
        found = readers(runner)
    except Exception:
        # No reader, or a plain PostgreSQL where the Aurora function does not exist. Unknown
        # rather than zero.
        return None, 0
    lags = [replica.lag_ms for replica in found if replica.lag_ms is not None]
    return (max(lags) if lags else None), len(found)


# ---------------------------------------------------------------------------
# Proposals: what the agent asks for, never what it does
# ---------------------------------------------------------------------------
#
# A proposal names *semantic identities* and carries the reasoning for each, including the
# reasoning for what it refused. It executes nothing. Execution runs behind approval and policy,
# in the executor, where each lane's own preflight re-derives the target against fresh state.
#
# One tool per mechanism rather than one `propose(action)` tool, for the same reason there is no
# `run_sql`: the tool name is part of the claim. An agent that calls `propose_end_stalled_writer`
# against a saturated counter has made a diagnosable mistake, where one that passed
# `{"action": "terminate"}` has merely passed a string.


def _serialize(proposal: Any) -> dict:
    """A proposal as the agent sees it. ``None`` means the lane proposes no action."""
    if proposal is None:
        return {
            "proposed": False,
            "reason": (
                "this mechanism has no bounded database action. That is an outcome, not a "
                "failure: the correct response is a diagnosis and a recommendation for review."
            ),
        }
    return {
        "proposed": True,
        "scenario": proposal.scenario,
        "variant": proposal.variant,
        "tier": str(proposal.tier),
        "summary": proposal.summary,
        "targets": list(proposal.targets),
        "rationale": dict(proposal.rationale),
        "refusals": dict(proposal.refusals),
        "reading_guidance": (
            "targets are semantic identities, not pids. The executor re-derives them against "
            "fresh state and refuses if anything has changed since this was produced."
        ),
    }


def propose_index(executor: SqlExecutor) -> dict:
    """Midweek: build the one index the promotion's stock check has no access path through.

    The lookup filters ``order_items`` on ``sku``, about a quarter of one percent of the table,
    and nothing covers that column, so every checkout reads all 840,000 rows. The proposal is a
    single ``CREATE INDEX CONCURRENTLY``, for review, reversible by dropping it, which is why it
    is MAINTENANCE tier rather than DESTRUCTIVE.

    Refused by name, and the refusals travel with the proposal: an index on
    ``checkout_attempts``, whose thousands of sequential scans are the cheaper plan on a small
    table, and a capacity change, because one statement carries the load. The lane also refuses
    if an index covering ``sku`` already exists, because a proposal to fix something that is no
    longer wrong is a proposal the participant should not be credited for.
    """
    from aurora_pg_scenarios.agenteats.events import midweek

    return _serialize(midweek.propose(AllowlistedRunner(executor), "A"))


def propose_release_holder(executor: SqlExecutor) -> dict:
    """Super Bowl lane A: release whatever is pinning the vacuum horizon.

    The action is derived from the holder's *kind*, not assumed to be termination. A horizon can
    be held by an idle backend, a prepared transaction or a replication slot, and only the first
    is a backend anybody can end. A holder this lane cannot resolve is reported as such.
    """
    from aurora_pg_scenarios.agenteats.events import superbowl

    return _serialize(superbowl.propose(AllowlistedRunner(executor), "A"))


def propose_end_stalled_writer(executor: SqlExecutor) -> dict:
    """Super Bowl lane B: end the writer holding the contended counter row and doing nothing.

    Returns ``proposed: false`` when the root of the queue is *running*, because that is a
    saturated counter rather than a stall and ending a writer would be whack-a-mole.
    """
    from aurora_pg_scenarios.agenteats.events import superbowl

    return _serialize(superbowl.propose(AllowlistedRunner(executor), "B"))


def propose_end_reader_pressure(reader: SqlExecutor) -> dict:
    """Super Bowl lane C: end the analytic scans saturating the reader instance.

    Takes the **reader** executor, and that is the point rather than a parameter detail: these
    sessions are not visible from the writer, so a proposal about them cannot be derived from a
    writer connection. Refuses the customer tracker and the order traffic by name.
    """
    from aurora_pg_scenarios.agenteats import reader_probe
    from aurora_pg_scenarios.agenteats.events import superbowl

    probe = _ReaderCensusProbe(AllowlistedRunner(reader))
    census = reader_probe.take_reader_census(probe, superbowl.SCENARIO)
    return _serialize(superbowl._propose_staleness(census))


class _ReaderCensusProbe:
    """Just enough of the ``ReaderProbe`` protocol to list sessions on the reader.

    The full protocol can commit versions and terminate backends. This implements only the read,
    because a tool at this layer may not write and must not be able to.
    """

    def __init__(self, runner: AllowlistedRunner):
        self._runner = runner

    def reader_sessions(self, pattern: str) -> Rows:
        from aurora_pg_scenarios.agenteats import reader_probe

        # The pattern is built by `ownership.scenario_pattern`, which refuses anything that is
        # not lowercase kebab-case, so inlining it cannot introduce a quote. The resulting
        # statement still passes the allowlist like every other.
        sql = reader_probe.READER_CENSUS_SQL.replace("%s", f"'{pattern}'")
        return self._runner.execute(sql)


# ---------------------------------------------------------------------------
# The tool manifest, as a versioned artifact in its own right
# ---------------------------------------------------------------------------


def tool_manifest() -> list[dict[str, str]]:
    """Every tool the server exposes, with the description the model actually reads.

    Descriptions are part of agent behaviour, not documentation. A well-written skill can be made
    to call the wrong tool by a poorly-written tool description, so the exposed surface is an
    artifact that has to be versioned alongside the skill.

    Built by constructing the real server with a fake executor, so this cannot drift from what is
    registered - a hand-maintained list would be wrong the first time a tool was added.
    """
    from aurora_pg_guardrails.executor import ReadOnlyExecutor, RecordingExecutor
    from aurora_pg_guardrails.server import build_advisory_server

    # The *advisory* surface, because that is the one the specialist reads. Built from the Executor's
    # server this manifest would advertise create_index and run_vacuum to a model that cannot call
    # them, and the recorded revision would describe a surface no run ever had.
    fake = ReadOnlyExecutor(GuardedExecutor(RecordingExecutor(default_rows=[])))
    server = build_advisory_server(executor=fake, reader_executor=fake)
    # FastMCP exposes no public registry, so this reaches for the manager it keeps.
    manager = server._tool_manager
    return sorted(
        (
            {"name": tool.name, "description": (tool.description or "").strip()}
            for tool in manager.list_tools()
        ),
        key=lambda entry: entry["name"],
    )


def tool_manifest_revision() -> str:
    """A hash over the tool names and descriptions.

    Recorded in a run alongside the skill revision, so a Run Compare can say *which* artifact
    changed. Without it a tool-description edit would look like a skill effect, and the controlled
    experiment the workshop rests on would be uncontrolled.
    """
    import hashlib
    import json

    payload = json.dumps(tool_manifest(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:12]
