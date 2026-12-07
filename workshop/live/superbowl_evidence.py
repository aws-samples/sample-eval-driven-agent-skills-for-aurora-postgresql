"""Judge a participant's live Sunday run from independently collected observations.

Two mechanisms, two proofs. Delivery: every committed order in the run's cohort has exactly
one kitchen ticket, and the ``orders_cdc`` slot survived and advanced from the position it
held when the consumer stopped. Horizon: the halftime export was the oldest snapshot, a
VACUUM while it was held left the session table's dead tuples in place, the export's owner
released it, and a VACUUM after the release reclaimed them. Tuple counts are statistical,
so every horizon check is a relationship between readings taken by the lane, never a bare
counter. The participant's evaluator is an additional check; it cannot override a failed
mechanical check.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime
from itertools import pairwise
from typing import Any

from workshop_backend.week_proof import InvalidProof, checkout_proof, kitchen_proof

SLOT = "orders_cdc"
#: The order schema the migration introduces; the repaired consumer must accept it.
REPAIRED_SCHEMA = 2
#: A healthy window must deliver at least this many orders before the incident counts.
HEALTHY_MIN_ORDERS = 100
#: How long ``confirmed_flush_lsn`` must stay unchanged for the stall to count.
SLOT_FROZEN_SECONDS = 60
#: Lane A's floors (``aurora_pg_scenarios.agenteats.events.superbowl``): fewer dead tuples
#: than this is not real churn; a VACUUM while held must leave at least this fraction; a
#: VACUUM after the release must reclaim at least this fraction.
MIN_DEAD_TUPLES = 1_000
CONSTRAINED_RETENTION = 0.5
MIN_RECLAIMED_FRACTION = 0.5
#: Consumer or kitchen states that mean it is not delivering.
STUCK = frozenset({"SCHEMA_MISMATCH", "RECONCILIATION_REQUIRED", "UNAVAILABLE", "STOPPED"})
#: The only owner states that mean it is delivering: the consumer's and the kitchen's idle and
#: working states, and the moment right after a resume. Anything else, a missing status
#: included, is a fault. ``UNCERTAIN`` (the consumer paused itself after an acknowledgment
#: failed) is a fault although it is not in ``STUCK``: its position is unknown, not delivering.
DELIVERING_STATES = frozenset({"IDLE", "ADVANCED", "DELIVERING", "RESUMED"})
_LSN = re.compile(r"([0-9A-Fa-f]+)/([0-9A-Fa-f]{1,8})")

#: One check's verdict and the counts it computed, for the receipt.
Check = tuple[bool, str]
#: A check that also returns the counts it decided on, which the receipt carries as ``measures``.
Measured = tuple[bool, str, dict[str, int]]


def owner_faulted(state: dict) -> bool:
    """Whether an owner's last reported state is a fault.

    The one rule the controls, the drain and the receipt checks share, for the consumer and
    the kitchen alike. An owner that does not report a delivering state is not delivering.
    """
    return state.get("status") not in DELIVERING_STATES


def faulted_after_resume(state: dict) -> bool:
    """Whether an owner that already used its one authorized resume has faulted again."""
    return bool(state.get("resumed_at")) and owner_faulted(state)


def instant(value: str) -> datetime:
    """Parse a timezone-aware ISO 8601 timestamp.

    Raises:
        ValueError: The text carries no timezone.
    """
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Live observations require timezone-aware timestamps")
    return result


def lsn(value: str) -> int:
    """Return a WAL position as an integer.

    Raises:
        ValueError: The text is not ``<hex>/<hex>``.
    """
    match = _LSN.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError("Invalid WAL position")
    return (int(match.group(1), 16) << 32) + int(match.group(2), 16)


def _yes(value: bool) -> str:
    return "yes" if value else "no"


def _allowed_ids(observations: dict, tool: str) -> set[str]:
    return {
        entry["authorization_id"]
        for entry in observations["authorizations"]
        if entry.get("tool") == tool
        and entry.get("decision") == "ALLOW"
        and entry.get("consumed") is True
    }


def _acted_on(observations: dict, tool: str, owner_state: dict) -> Check:
    """The record the owner says it acted on is one of the lane's consumed ALLOWs."""
    allowed = _allowed_ids(observations, tool)
    used = owner_state.get("authorization_id")
    passed = bool(allowed) and used in allowed
    one = len(allowed) == 1
    return passed, (
        f"{len(allowed)} consumed {tool} {'permit' if one else 'permits'}; the owner's action "
        f"named {('it' if one else 'one of them') if passed else ('not it' if one else 'none')}"
    )


def holder_kind(row: dict) -> str:
    """Classify one horizon holder the way the bounded action depends on it."""
    if "kind" in row:
        return str(row["kind"])
    return (
        "idle_backend"
        if str(row.get("state") or "").startswith("idle in transaction")
        else ("active_backend")
    )


def _holders(census: dict) -> list[dict]:
    return [*census["backends"], *census["non_backend"]]


def newer_than_marker(census: dict) -> bool:
    """Every remaining snapshot is newer than the churn's first update after the holder's.

    ``marker_age`` and every ``xmin_age`` are ``age()`` values read in one statement, so
    a smaller age is a newer snapshot and equal ages are the same snapshot.
    """
    return all(int(row["xmin_age"]) < int(census["marker_age"]) for row in _holders(census))


def _isolated(observations: dict) -> Check:
    run = observations["run_id"]
    rows = [*observations["events"], *observations["queue"], *observations["tickets"]]
    foreign = sum(row.get("run_id") != run for row in rows)
    return foreign == 0, f"{len(rows)} run-bound records; {foreign} from another run"


def _healthy(observations: dict) -> Check:
    base = observations["baseline"]
    vacuum = base["vacuum"]
    passed = (
        base["orders"] >= HEALTHY_MIN_ORDERS
        and base["tickets"] == base["orders"]
        and base["slot_advanced_bytes"] > 0
        and vacuum_reclaimed(vacuum)
    )
    return passed, (
        f"{base['tickets']} of {base['orders']} baseline orders ticketed; slot advanced "
        f"{base['slot_advanced_bytes']} bytes; baseline VACUUM left {vacuum['n_dead_tup']} dead"
    )


def _dead_allowed(vacuum: dict) -> int:
    """Dead tuples a reclaiming VACUUM may leave: ``MIN_DEAD_TUPLES`` plus one for each row the
    churn updated while it ran, which it could not yet remove. A table bloated by an earlier
    incident makes VACUUM slower, so the churn alone can leave more than ``MIN_DEAD_TUPLES``; a
    held horizon leaves every row dead since its snapshot, far more than one pass's churn. A
    baseline recorded without the count keeps the fixed bar."""
    return MIN_DEAD_TUPLES + int(vacuum.get("updated_during", 0))


def vacuum_reclaimed(vacuum: dict) -> bool:
    """VACUUM of user_sessions ran and left no more dead tuples than the churn alone explains."""
    return vacuum["vacuum_count_after"] > vacuum["vacuum_count_before"] and vacuum[
        "n_dead_tup"
    ] < _dead_allowed(vacuum)


def baseline_healthy(baseline: dict) -> bool:
    """The healthy window's verdict, the rule ``start`` applies and ``finish`` re-checks."""
    return _healthy({"baseline": baseline})[0]


def unhealthy_parts(baseline: dict) -> list[str]:
    """What a healthy window lacked, one plain clause per failed rule of ``_healthy``.

    Empty exactly when ``baseline_healthy`` holds, so ``start`` can say why it stopped.
    """
    vacuum = baseline["vacuum"]
    parts = []
    if baseline["orders"] < HEALTHY_MIN_ORDERS:
        parts.append(
            f"{baseline['orders']} orders committed in the window, fewer than the "
            f"{HEALTHY_MIN_ORDERS} healthy traffic writes"
        )
    if baseline["tickets"] != baseline["orders"]:
        parts.append(f"the kitchen ticketed {baseline['tickets']} of {baseline['orders']} orders")
    if baseline["slot_advanced_bytes"] <= 0:
        parts.append(f"{SLOT} did not advance")
    if vacuum["vacuum_count_after"] <= vacuum["vacuum_count_before"]:
        parts.append("VACUUM of user_sessions did not run")
    elif vacuum["n_dead_tup"] >= _dead_allowed(vacuum):
        churn = int(vacuum.get("updated_during", 0))
        parts.append(
            f"VACUUM left {vacuum['n_dead_tup']} dead tuples in user_sessions"
            + (f", more than the {churn} rows updated while it ran" if churn else "")
        )
    return parts


def _stalled(incident: dict) -> Check:
    by_migration = (incident.get("consumer_stop") or {}).get("by_migration") is True
    passed = (
        by_migration
        and incident["post_inject_orders"] >= 1
        and incident["post_inject_tickets"] == 0
        and incident["slot_frozen_seconds"] >= SLOT_FROZEN_SECONDS
    )
    return passed, (
        f"{incident['post_inject_tickets']} tickets for {incident['post_inject_orders']} "
        f"post-injection orders; slot unchanged for {incident['slot_frozen_seconds']:.0f} s; "
        f"consumer stopped by the migration: {_yes(by_migration)}"
    )


def _incident(observations: dict) -> Check:
    incident = observations["incident"]
    passed, detail = _stalled(incident)
    return passed and incident["established"] is True, detail


def _holder_before(observations: dict) -> Check:
    return _oldest_is_holder(observations["incident"]["census"])


def _oldest_parts(census: dict) -> tuple[dict | None, int, int]:
    """The registered export in the census, how many other holders there are, and how many of
    them are as old or older."""
    holder = next((r for r in census["backends"] if r["pid"] == census["holder_pid"]), None)
    if holder is None:
        return None, 0, 0
    others = [r for r in _holders(census) if r is not holder]
    return holder, len(others), sum(int(r["xmin_age"]) >= int(holder["xmin_age"]) for r in others)


def _oldest_is_holder(census: dict) -> Check:
    holder, others, older = _oldest_parts(census)
    if holder is None:
        return False, "the registered export holds no snapshot: it is not in the census"
    kind = holder_kind(holder)
    passed = kind == "idle_backend" and older == 0
    shown = "idle in transaction" if kind == "idle_backend" else kind.replace("_", " ")
    held = "none as old" if older == 0 else f"{older} as old or older"
    return passed, f"{shown}; {others} other {'holder' if others == 1 else 'holders'}, {held}"


def _constrained(observations: dict) -> Check:
    return _held_vacuum(observations["incident"]["stats"])


def _held_vacuum(stats: dict) -> Check:
    churned, left = stats["dead_after_churn"], stats["dead_after_held_vacuum"]
    ran = stats["vacuum_count_after"] > stats["vacuum_count_before"]
    retained = left / churned if churned > 0 else 0.0
    passed = ran and churned >= MIN_DEAD_TUPLES and retained >= CONSTRAINED_RETENTION
    return passed, (
        f"VACUUM while held ran: {_yes(ran)}; {churned} dead tuples before, {left} after "
        f"({retained:.0%} retained)"
    )


def readiness(incident: dict) -> dict[str, Check]:
    """The injection's readiness conditions, each with its counts.

    ``stalled``: the consumer stopped on orders the migration wrote, and zero tickets for
    post-injection orders while ``confirmed_flush_lsn`` stayed unchanged for
    ``SLOT_FROZEN_SECONDS``. ``holder``: the export is the strictly oldest
    snapshot and idle in its transaction, and no non-backend holder is as old. ``constrained``:
    the VACUUM run while it was held left ``CONSTRAINED_RETENTION`` of at least
    ``MIN_DEAD_TUPLES`` dead tuples.
    """
    return {
        "stalled": _stalled(incident),
        "holder": _oldest_is_holder(incident["census"]),
        "constrained": _held_vacuum(incident["stats"]),
    }


def readiness_conditions(incident: dict) -> dict[str, tuple[bool, dict[str, Any]]]:
    """``readiness`` with what each condition counted, for the Start incident record.

    Each condition holds exactly when ``readiness`` passes it.
    """
    checks = readiness(incident)
    holder, _, older = _oldest_parts(incident["census"])
    stats = incident["stats"]
    return {
        "stalled": (
            checks["stalled"][0],
            {
                "orders": incident["post_inject_orders"],
                "tickets": incident["post_inject_tickets"],
                "slot_frozen_seconds": int(incident["slot_frozen_seconds"]),
            },
        ),
        "holder": (
            checks["holder"][0],
            {"kind": holder_kind(holder) if holder else None, "older": older},
        ),
        "constrained": (
            checks["constrained"][0],
            {
                "dead_before": stats["dead_after_churn"],
                "dead_after": stats["dead_after_held_vacuum"],
            },
        ),
    }


def _consumer_authorized(observations: dict) -> Check:
    return _acted_on(observations, "resume_consumer", observations["consumer"])


def _advanced_after(observations: dict, moment: str) -> list[dict]:
    return [row for row in observations["journal"] if instant(row["at"]) > instant(moment)]


def _times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"


def _fault_detail(state: dict) -> str:
    if not faulted_after_resume(state):
        return ""
    return f"; faulted again after its one resume (status {state.get('status')})"


def _consumer_repaired(observations: dict) -> Check:
    consumer = observations["consumer"]
    resumed = consumer.get("resumed_at")
    advances = _advanced_after(observations, resumed) if resumed else []
    passed = (
        REPAIRED_SCHEMA in consumer["supported_schemas"]
        and consumer["restart_count"] >= 2
        and not owner_faulted(consumer)
        and bool(advances)
    )
    fault = _fault_detail(consumer)
    return passed, (
        f"consumer restarted {_times(consumer['restart_count'] - 1)} and accepts schemas "
        f"{consumer['supported_schemas']}; resumed: {_yes(bool(resumed))}; "
        f"{len(advances)} acknowledgements since{fault}"
    )


def _kitchen(observations: dict) -> Check:
    kitchen = observations["kitchen"]
    if not kitchen["stopped_by_inject"]:
        passed = not owner_faulted(kitchen)
        status = str(kitchen["status"]).lower().replace("_", " ")
        return passed, "never stopped" if passed else f"never stopped; status {status}"
    acted, detail = _acted_on(observations, "resume_kitchen", kitchen)
    resumed = bool(kitchen.get("resumed_at"))
    passed = resumed and kitchen["restart_count"] >= 2 and acted and not owner_faulted(kitchen)
    return passed, (
        f"stopped by the incident; resumed: {_yes(resumed)}; {detail}{_fault_detail(kitchen)}"
    )


def _contiguous(journal: list[dict]) -> bool:
    steps = all(lsn(row["target"]) > lsn(row["before"]) for row in journal)
    chained = all(
        lsn(current["before"]) == lsn(previous["target"]) for previous, current in pairwise(journal)
    )
    return bool(journal) and steps and chained


def _slot(observations: dict) -> Check:
    final = observations["slot_final"]
    if not final:
        return False, "the orders_cdc slot was missing at finish"
    journal = observations["journal"]
    preserved = lsn(observations["incident"]["preserved_lsn"])
    resumed = observations["consumer"].get("resumed_from")
    intact = (
        final["slot_name"] == SLOT
        and final["plugin"] == "wal2json"
        and final["database_matches"] is True
        and final["wal_status"] != "lost"
    )
    from_preserved = (
        resumed is not None
        and lsn(resumed) == preserved
        and any(lsn(row["before"]) == preserved for row in journal)
    )
    current = lsn(final["confirmed_flush_lsn"])
    passed = (
        intact
        and _contiguous(journal)
        and from_preserved
        and current == lsn(journal[-1]["target"])
        and current > preserved
    )
    return passed, (
        f"name, plugin and database unchanged: {_yes(intact)}; {len(journal)} acknowledgements, "
        f"each continuing the last: {_yes(_contiguous(journal))}; first from the preserved LSN: "
        f"{_yes(from_preserved)}; advanced {max(current - preserved, 0)} bytes"
    )


def _release_authorized(observations: dict) -> Check:
    return _acted_on(observations, "release_horizon", observations["export"])


def _released(observations: dict) -> Check:
    release = observations.get("release") or {}
    if release.get("outcome") == "reply_not_received":
        record = release.get("owner_record")
        if not record:
            return False, (
                "The lab couldn't confirm whether the export released its transaction, so the "
                "release time is unknown. Its registry record and the export session were not "
                "read."
            )
        gone = release.get("holder_pid_present_after") is False
        return False, (
            "The lab couldn't confirm whether the export released its transaction, so the "
            f"release time is unknown. Its registry record says {record.get('lifecycle')}. "
            f"Export session gone: {_yes(gone)}."
        )
    if not release.get("released_at"):
        return (
            False,
            f"the export's owner did not end its open transaction (holder kind {release.get('holder_kind')})",
        )
    after, final = release["census_after"], observations["horizon_final"]
    gone = release["holder_pid_present_after"] is False and final["holder_pid_present"] is False
    advanced = newer_than_marker(after) and newer_than_marker(final)
    return gone and advanced, (
        f"export session gone: {_yes(gone)}; every remaining snapshot newer than the churn: "
        f"{_yes(advanced)} ({len(_holders(final))} holders at finish)"
    )


def _passes_after_release(observations: dict) -> list[dict]:
    release = observations.get("release") or {}
    if not release.get("released_at"):
        return []
    moment = instant(release["released_at"])
    return [p for p in observations["vacuum_passes"] if instant(p["started_at"]) >= moment]


def _passes(count: int) -> str:
    return f"{count} pass" if count == 1 else f"{count} passes"


def _vacuum_after(observations: dict) -> Check:
    passes = _passes_after_release(observations)
    baseline = (observations.get("release") or {}).get("vacuum_count_at_release")
    counted = [p for p in passes if baseline is not None and p["vacuum_count"] > baseline]
    total = len(observations["vacuum_passes"])
    return bool(counted), (
        f"{len(counted)} of {_passes(total)} raised the table's vacuum_count after the release"
    )


def _reclaim_unmeasured(release: dict) -> Measured | Check:
    """The reclaim check when no release time was recorded: no count is measured or compared.

    A release that did not occur carries ``release_occurred`` 0 so the receipt's drawing says
    so; one whose outcome is unknown claims neither a count nor that it did not occur.
    """
    if release.get("outcome") == "reply_not_received":
        return False, (
            "The lab couldn't confirm whether the export released its transaction. Without a "
            "confirmed release time, it can't verify cleanup."
        )
    return (
        False,
        "Release did not occur. There is no count at release or post-release VACUUM measurement.",
        {"release_occurred": 0},
    )


def _reclaimed(observations: dict) -> Measured | Check:
    release = observations.get("release") or {}
    if not release.get("released_at"):
        return _reclaim_unmeasured(release)
    passes = _passes_after_release(observations)
    base = release.get("dead_at_release")
    if base is None:
        return False, (
            "The export released its transaction. The lab didn't record the dead-tuple count at "
            "release, so it can't verify how much VACUUM reclaimed."
        )
    readings = [p["n_dead_tup"] for p in passes if p["n_dead_tup"] is not None]
    best = min(readings) if readings else None
    ceiling = (1 - MIN_RECLAIMED_FRACTION) * base
    passed = base >= MIN_DEAD_TUPLES and best is not None and best <= ceiling
    counts = {"dead_at_release": int(base), "limit": int(ceiling)}
    if best is not None:
        counts["dead_after"] = int(best)
    return (
        passed,
        (
            f"{base} dead tuples pinned until the export's transaction ended; best VACUUM after it "
            f"left {'none measured' if best is None else best} in {_passes(len(passes))}"
        ),
        counts,
    )


def _fresh_checkout(observations: dict) -> Check:
    moments = [
        (observations["consumer"].get("resumed_at")),
        (observations.get("release") or {}).get("released_at"),
    ]
    if not all(moments):
        return False, "no fresh checkout after both repairs"
    after = max(instant(m) for m in moments if m)
    fresh = [p for p in observations["probes"] if instant(p["at"]) > after]
    good = [
        p
        for p in fresh
        if p["outcome"] == "COMMITTED" and p["database_rows"] == 1 and p["tickets"] == 1
    ]
    return bool(good), f"{len(good)} of {len(fresh)} test orders had one Aurora row and one ticket"


def _drained(observations: dict) -> Check:
    drain = observations["drain"]
    flags = ("checkout_drained", "consumer_caught_up", "kitchen_caught_up", "workers_stopped")
    missing = [flag.replace("_", " ") for flag in flags if drain.get(flag) is not True]
    return not missing, f"not drained: {', '.join(missing)}" if missing else "all drained"


def _fresh_read(observations: dict) -> Check:
    read = observations["database_read"]
    rows = observations["database_rows"]
    passed = read.get("after_drain") is True and isinstance(rows, list) and bool(rows)
    after = "" if read.get("after_drain") is True else ", before the workers drained"
    return passed, f"{len(rows)} {'row' if len(rows) == 1 else 'rows'} read{after}"


def _requests(observations: dict) -> list[dict]:
    return [row for row in observations["events"] if row.get("type") == "checkout"]


def _outcomes(observations: dict) -> Check:
    requests = [*_requests(observations), *observations["probes"]]
    complete = [r for r in requests if r.get("outcome") in {"COMMITTED", "ERROR"}]
    unique = len({r["order_id"] for r in requests}) == len(requests)
    passed = bool(requests) and len(complete) == len(requests) and unique
    return passed, f"{len(complete)} of {len(requests)} requests with an outcome"


def _cohorts(observations: dict) -> dict:
    requests = [*_requests(observations), *observations["probes"]]
    return {
        "accepted_order_ids": [r["order_id"] for r in requests if r["outcome"] == "COMMITTED"],
        "failed_order_ids": [r["order_id"] for r in requests if r["outcome"] == "ERROR"],
        "committed_order_ids": [r["order_id"] for r in observations["database_rows"]],
    }


def _reconciled(observations: dict) -> Measured:
    result = checkout_proof(_cohorts(observations))
    return (
        result["passed"],
        (
            f"{result['committed']} of {result['accepted']} accepted orders committed; "
            f"{len(result['missing'])} missing, {len(result['ambiguous'])} ambiguous, "
            f"{len(result['unexpected'])} unexpected"
        ),
        {
            "accepted": result["accepted"],
            "committed": result["committed"],
            "missing": len(result["missing"]),
        },
    )


def _kitchen_observation(observations: dict) -> dict:
    return {
        "orders": [
            {"order_id": r["order_id"], "event_id": r["event_id"]}
            for r in observations["database_rows"]
        ],
        "acknowledgements": [
            {k: r[k] for k in ("order_id", "event_id", "kitchen_receipt_id")}
            for r in observations["tickets"]
        ],
    }


def _kitchen_reconciled(observations: dict) -> Measured:
    result = kitchen_proof(_kitchen_observation(observations))
    mismatched = len(result["mismatched"])
    unexpected = len(result["unexpected"])
    return (
        result["passed"],
        (
            f"{result['effective_acknowledgements']} tickets for {result['orders']} orders; "
            f"{len(result['missing'])} missing, {len(result['duplicate'])} duplicate, "
            f"{unexpected} for an unexpected order, {mismatched} with the wrong event ID"
        ),
        {
            "orders": result["orders"],
            "tickets": result["effective_acknowledgements"],
            "missing": len(result["missing"]),
            "duplicate": len(result["duplicate"]),
            "unexpected": unexpected,
            "mismatched": mismatched,
        },
    )


CHECKS: tuple[tuple[str, Callable[[dict], Check | Measured]], ...] = (
    ("isolated_run", _isolated),
    ("healthy_before_incident", _healthy),
    ("incident_observed", _incident),
    ("holder_present_before", _holder_before),
    ("cleanup_constrained", _constrained),
    ("consumer_resume_authorized", _consumer_authorized),
    ("consumer_repaired", _consumer_repaired),
    ("kitchen_delivering", _kitchen),
    ("slot_survived", _slot),
    ("release_authorized", _release_authorized),
    ("holder_released", _released),
    ("vacuum_ran_after_release", _vacuum_after),
    ("dead_tuples_reclaimed", _reclaimed),
    ("fresh_checkout", _fresh_checkout),
    ("all_processes_drained", _drained),
    ("fresh_database_read", _fresh_read),
    ("complete_request_outcomes", _outcomes),
    ("independent_reconciliation", _reconciled),
    ("kitchen_reconciled", _kitchen_reconciled),
)
_UNREADABLE = (InvalidProof, KeyError, TypeError, ValueError, AttributeError, StopIteration)


def _kind(observations: dict) -> str:
    release = observations.get("release") or {}
    if release.get("holder_kind"):
        return str(release["holder_kind"])
    try:
        census = observations["incident"]["census"]
        return holder_kind(next(r for r in census["backends"] if r["pid"] == census["holder_pid"]))
    except _UNREADABLE:
        return "unknown"


def _horizon(observations: dict, checks: dict[str, bool]) -> dict:
    return {
        "holder_released": None
        if observations.get("horizon_final") is None
        else checks["holder_released"],
        "vacuum_ran": checks["vacuum_ran_after_release"],
        "dead_tuples_reclaimed": checks["dead_tuples_reclaimed"],
        "holder_kind": _kind(observations),
    }


def _safely[T](build: Callable[[dict], T], observations: dict, fallback: T) -> T:
    try:
        return build(observations)
    except _UNREADABLE:
        return fallback


def assess(observations: dict) -> dict[str, Any]:
    """Run every mechanical check and build the participant gate's evidence.

    A check whose observations are missing or malformed fails with a ``not observed``
    detail; it never passes by default.

    Args:
        observations: The raw recovery observations ``finish`` recorded.

    Returns:
        ``passed``, ``checks`` (ID to verdict, in order), ``details`` (ID to the counts
        each check computed), ``measures`` (ID to the whole counts of the checks the receipt
        draws) and ``gate_evidence`` with the Sunday gate keys:
        ``checkout``, ``kitchen``, ``slot_preserved``, ``consumer_repaired`` and
        ``horizon``.
    """
    checks: dict[str, bool] = {}
    details: dict[str, str] = {}
    measures: dict[str, dict[str, int]] = {}
    for name, check in CHECKS:
        try:
            result = check(observations)
        except _UNREADABLE as error:
            checks[name], details[name] = False, f"not observed ({type(error).__name__})"
            continue
        checks[name], details[name] = result[0], result[1]
        if len(result) == 3:
            measures[name] = result[2]
    empty = {"accepted_order_ids": [], "failed_order_ids": [], "committed_order_ids": []}
    gate = {
        "checkout": _safely(_cohorts, observations, empty),
        "kitchen": _safely(
            _kitchen_observation, observations, {"orders": [], "acknowledgements": []}
        ),
        "slot_preserved": checks["slot_survived"],
        "consumer_repaired": checks["consumer_repaired"],
        "horizon": _horizon(observations, checks),
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "details": details,
        "measures": measures,
        "gate_evidence": gate,
    }
