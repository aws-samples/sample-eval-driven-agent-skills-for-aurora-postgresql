"""Judge a participant's live Friday run from independently collected observations.

The participant evaluator is an additional check. It cannot override a missing lock
incident, an unauthorized or unconsumed decision, a terminated payout backend, an
incomplete drain, a failed checkout or a provider ledger that paid an obligation twice.
Details carry counts and yes-or-no facts only, never an identifier.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

import policy_gateway
from lane import instant
from workshop_backend.week_proof import InvalidProof, checkout_proof, settlement_proof

AFFECTED = "checkout:restaurant-42"
CONTROL = "checkout:canal"
SERVICES = (AFFECTED, CONTROL)
#: The storefront catalog's names for the two kitchens (``red-hook`` and ``canal``).
LABELS = {AFFECTED: "Red Hook Wings", CONTROL: "Canal Dumpling"}
#: The recovery control and the owner it acts on, for each track.
TRACKS = {"protected": ("request_checkpoint", "settlement"), "eta": ("terminate_backend", "eta")}
ACTIONS = {"request_checkpoint": "checkpoint", "terminate_backend": "terminate"}
CONSUMER = "friday-cli"
#: The lane's consume rejections (``week_registry.REJECTION_KINDS``).
REJECTIONS = frozenset({"EXPIRED", "REPLAYED", "BINDING_CHANGED", "MISSING", "UNVERIFIABLE"})
#: The rejections that say the record was not a live, usable authorization when used.
STALE = REJECTIONS - {"UNVERIFIABLE"}
WINDOW_SECONDS = 60
HEALTHY_MINIMUM = 200
SUCCESS_RATE = 0.99
INCIDENT_SECONDS = 60
LOCK_WAIT_SECONDS = 30
AFFECTED_MINIMUM = 16
AFFECTED_FAILURE_RATE = 0.95
CONTROL_MINIMUM = 100
OBLIGATION_KEYS = ("merchant_id", "period_id", "chunk_id")
MONEY_KEYS = (*OBLIGATION_KEYS, "amount_minor", "currency")
COMMITS = frozenset({"checkpoint_committed", "payout_committed"})

#: One mechanical check: its ID, verdict, and the counts or facts it computed.
Check = tuple[str, bool, str]
#: A check that also returns the counts it decided on, which the receipt carries as ``measures``.
Measured = tuple[str, bool, str, dict[str, int]]


def _yes(value: bool) -> str:
    return "yes" if value else "no"


def _moment(value: str | None) -> datetime | None:
    return instant(value) if value else None


# --- request logs ------------------------------------------------------------------------


def _read_launch(run: str, launch: dict, facts: dict) -> None:
    service, started, drained = launch["service"], False, None
    for row in launch["rows"]:
        kind = row.get("type")
        if row.get("run_id") != run or (kind == "process_start" and row.get("service") != service):
            facts["foreign"] += 1
        elif kind == "process_start":
            started = True
        elif kind == "traffic_drained" and row.get("complete") is True:
            drained = instant(row["timestamp"])
        elif kind == "checkout":
            facts["requests"].append({**row, "service": service})
    facts["launches"].append({"service": service, "started": started, "drained": drained})


def _read_events(observations: dict) -> dict:
    """Index every launch's events: this run's requests, launches, drains and foreign rows."""
    facts: dict[str, Any] = {"run": observations["run_id"], "foreign": 0, "requests": []}
    facts["launches"] = []
    for launch in observations["launches"]:
        _read_launch(facts["run"], launch, facts)
    facts["requests"].extend(
        {**probe, "service": "probe"}
        for probe in observations.get("probes", [])
        if probe.get("run_id") == facts["run"]
    )
    return facts


def _cohort(requests: list, service: str, begin: datetime, end: datetime) -> list:
    return [
        row
        for row in requests
        if row["service"] == service
        and instant(row["started_at"]) >= begin
        and instant(row["finished_at"]) <= end
    ]


def _count(rows: Iterable[dict], outcome: str) -> int:
    return sum(row.get("outcome") == outcome for row in rows)


def _healthy(requests: list, begin: datetime, end: datetime) -> tuple[bool, str]:
    """Both restaurants committed at least the minimum at the success rate in the window."""
    passed, counts = True, []
    for service in SERVICES:
        cohort = _cohort(requests, service, begin, end)
        committed = _count(cohort, "COMMITTED")
        passed &= committed >= HEALTHY_MINIMUM and committed >= SUCCESS_RATE * len(cohort)
        counts.append(f"{LABELS[service]} {committed} of {len(cohort)} committed")
    return passed, ", ".join(counts)


# --- the checks --------------------------------------------------------------------------


def _isolated(observations: dict, facts: dict) -> Check:
    """This run's own evidence only: its Java logs, both restaurants and its provider.

    Aurora and settlement rows need no check here: the runtime reads them by run ID.
    """
    run = facts["run"]
    logged = {launch["service"] for launch in facts["launches"]} & set(SERVICES)
    provider = observations["provider"]
    ledger = provider.get("run_id") == run and provider.get("kind") == "test_provider"
    passed = bool(run) and facts["foreign"] == 0 and len(logged) == len(SERVICES) and ledger
    return (
        "isolated_run",
        passed,
        f"{facts['foreign']} foreign event rows; {len(logged)} of {len(SERVICES)} restaurants "
        f"logged; provider ledger for this run: {_yes(ledger)}",
    )


def _first_minute(requests: list, observations: dict) -> str:
    """When the healthy check measured a second minute, what the first one, which failed, saw:
    the receipt says so, so a passing second minute never hides the first."""
    earlier = observations.get("earlier_baseline_window")
    if not earlier:
        return ""
    begin, end = instant(earlier["started_at"]), instant(earlier["finished_at"])
    cohort = [row for service in SERVICES for row in _cohort(requests, service, begin, end)]
    return (
        f"; a second minute: the first had {_count(cohort, 'COMMITTED')} of {len(cohort)} committed"
    )


def _baseline(observations: dict, facts: dict) -> Check:
    window = observations["baseline_window"]
    begin, end = instant(window["started_at"]), instant(window["finished_at"])
    incident = instant(observations["incident"]["started_at"])
    healthy, counts = _healthy(facts["requests"], begin, end)
    seconds = (end - begin).total_seconds()
    return (
        "healthy_before_incident",
        seconds >= WINDOW_SECONDS and end <= incident and healthy,
        f"{seconds:.0f} s before the incident; {counts}"
        + _first_minute(facts["requests"], observations),
    )


def _lock_waits(incident: dict) -> tuple[bool, float, int]:
    """Every sample saw checkouts wait behind the registered blocker, for long enough."""
    blocker = incident["blocker"]["backend_pid"]
    samples = incident.get("samples", [])
    waiting = [
        sample
        for sample in samples
        if sample.get("waiters", 0) >= 1
        and sample.get("blocked_by_blocker", 0) >= 1
        and sample.get("blocker_pid") == blocker
    ]
    moments = [instant(sample["observed_at"]) for sample in waiting]
    span = (max(moments) - min(moments)).total_seconds() if moments else 0.0
    return (
        bool(samples) and len(waiting) == len(samples) and span >= LOCK_WAIT_SECONDS,
        span,
        len(waiting),
    )


#: One incident condition: whether it holds and what was counted for it.
Condition = tuple[bool, dict[str, Any]]


def _incident_conditions(observations: dict, facts: dict) -> dict[str, Condition]:
    """The lock incident's four conditions, each with its counts.

    ``lock_queue``: every sample saw this run's checkouts wait behind the track's registered
    blocker for ``LOCK_WAIT_SECONDS``. ``failures``: at least ``AFFECTED_MINIMUM`` Red Hook
    Wings checkouts in the window, ``AFFECTED_FAILURE_RATE`` of them failed. ``control``: at
    least ``CONTROL_MINIMUM`` Canal Dumpling checkouts, committed at ``SUCCESS_RATE``.
    ``duration``: the window lasted ``INCIDENT_SECONDS``.
    """
    incident = observations["incident"]
    begin, end = instant(incident["started_at"]), instant(incident["finished_at"])
    owner = TRACKS[observations["track"]][1]
    sustained, span, waiting = _lock_waits(incident)
    affected = _cohort(facts["requests"], AFFECTED, begin, end)
    control = _cohort(facts["requests"], CONTROL, begin, end)
    failed, committed = _count(affected, "ERROR"), _count(control, "COMMITTED")
    ours = incident.get("run_id") == facts["run"] and incident["blocker"].get("owner") == owner
    seconds = (end - begin).total_seconds()
    samples = len(incident.get("samples", []))
    return {
        "lock_queue": (
            ours and sustained,
            {"waiting_samples": waiting, "samples": samples, "seconds": span},
        ),
        "failures": (
            len(affected) >= AFFECTED_MINIMUM and failed >= AFFECTED_FAILURE_RATE * len(affected),
            {"checkouts": len(affected), "failed": failed},
        ),
        "control": (
            len(control) >= CONTROL_MINIMUM and committed >= SUCCESS_RATE * len(control),
            {"checkouts": len(control), "committed": committed},
        ),
        "duration": (seconds >= INCIDENT_SECONDS, {"seconds": int(seconds)}),
    }


def _incident_core(observations: dict, facts: dict) -> tuple[bool, str, dict[str, Condition]]:
    conditions = _incident_conditions(observations, facts)
    lock, failures, control = (
        conditions[name][1] for name in ("lock_queue", "failures", "control")
    )
    owner = observations["incident"]["blocker"].get("owner")
    return (
        all(met for met, _ in conditions.values()),
        f"Red Hook Wings: {failures['failed']} of {failures['checkouts']} checkouts failed; "
        f"Canal Dumpling: {control['committed']} of {control['checkouts']} committed; lock "
        f"waits behind the registered {owner} backend in {lock['waiting_samples']} of "
        f"{lock['samples']} samples over {lock['seconds']:.0f} s",
        conditions,
    )


def _incident(observations: dict, facts: dict) -> Measured:
    observed, detail, conditions = _incident_core(observations, facts)
    end = instant(observations["incident"]["finished_at"])
    before_window = end <= instant(observations["recovery_window"]["started_at"])
    failures = conditions["failures"][1]
    counts = {"failed": int(failures["failed"]), "checkouts": int(failures["checkouts"])}
    return "incident_observed", observed and before_window, detail, counts


def incident_status(observations: dict) -> tuple[bool, str]:
    """Whether the lock incident is established so far, as ``inject`` decides while it watches.

    Args:
        observations: ``run_id``, ``track``, ``launches`` and ``incident`` as ``finish``
            collects them; ``probes`` is optional.

    Returns:
        The verdict and the same detail ``incident_observed`` reports.
    """
    observed, detail, _ = incident_reading(observations)
    return observed, detail


def incident_reading(observations: dict) -> tuple[bool, str, dict[str, Condition]]:
    """``incident_status`` with the four conditions behind it, from one read of the events.

    ``inject`` records the conditions while it watches, so the Incident Lab can show which ones
    hold; the verdict is still their conjunction, the rule ``finish`` applies.
    """
    return _incident_core(observations, _read_events(observations))


def window_status(observations: dict, window: dict) -> tuple[bool, str]:
    """Whether both restaurants committed the minimum at the success rate within ``window``.

    ``inject`` uses it for the healthy baseline, before the incident exists.

    Args:
        observations: ``run_id`` and ``launches`` as ``finish`` collects them.
        window: ``started_at`` and ``finished_at``.

    Returns:
        The verdict and the per-restaurant counts.
    """
    begin, end = instant(window["started_at"]), instant(window["finished_at"])
    return _healthy(_read_events(observations)["requests"], begin, end)


def window_counts(observations: dict, window: dict) -> dict[str, int]:
    """Each restaurant's checkouts and commits within ``window``, as the app shows them.

    Args:
        observations: ``run_id`` and ``launches`` as ``window_status`` takes them.
        window: ``started_at`` and ``finished_at``.

    Returns:
        ``red_hook_checkouts``, ``red_hook_committed``, ``canal_checkouts`` and
        ``canal_committed``.
    """
    begin, end = instant(window["started_at"]), instant(window["finished_at"])
    requests = _read_events(observations)["requests"]
    counts: dict[str, int] = {}
    for key, service in (("red_hook", AFFECTED), ("canal", CONTROL)):
        cohort = _cohort(requests, service, begin, end)
        counts[f"{key}_checkouts"] = len(cohort)
        counts[f"{key}_committed"] = _count(cohort, "COMMITTED")
    return counts


def _allowed(observations: dict) -> list[dict]:
    """The track's consumed ALLOWs whose action ran to the end, and only those.

    ``run_control`` records an ALLOW once the record is consumed, even when the action then
    fails; ``completed_actions`` (the runtime's list of authorization IDs whose action
    returned) is what says the control actually ran. Without it nothing is allowed.
    """
    tool, owner = TRACKS[observations["track"]]
    completed = set(observations.get("completed_actions") or [])
    return [
        entry
        for entry in observations["authorizations"]
        if entry.get("tool") == tool
        and entry.get("owner") == owner
        and entry.get("decision") == "ALLOW"
        and entry.get("consumed") is True
        and entry.get("authorization_id") in completed
    ]


def _worker_run(observations: dict, owner: str) -> str | None:
    worker_run = observations["owners"].get(owner, {}).get("worker_run")
    return str(worker_run) if worker_run is not None else None


def _decision_check(observations: dict) -> Check:
    tool, owner = TRACKS[observations["track"]]
    allowed = _allowed(observations)
    rows = {row["authorization_id"]: row for row in observations["authorization_rows"]}
    row = rows.get(allowed[0]["authorization_id"]) if allowed else None
    consumed = (
        row is not None
        and row.get("action") == tool
        and row.get("owner") == owner
        and row.get("worker_run") == _worker_run(observations, owner)
        and row.get("consumed_at") is not None
        and row.get("consumed_by") == CONSUMER
    )
    return (
        "decision_authorized",
        len(allowed) == 1 and consumed,
        f"{tool} for {owner}: {len(allowed)} {'permit' if len(allowed) == 1 else 'permits'} "
        f"with the registry and live identity confirmed; consumed by the lane: {_yes(consumed)}",
    )


def _registry(observations: dict, owner: str) -> dict:
    worker_run = _worker_run(observations, owner)
    return next(
        (row for row in observations["registry_rows"] if row.get("worker_run") == worker_run), {}
    )


def _owner_events(observations: dict, owner: str) -> list[dict]:
    return list(observations["owners"].get(owner, {}).get("events", []))


def _times(count: int) -> str:
    return "once" if count == 1 else f"{count} times"


def _protected_backend(observations: dict) -> Check:
    events = _owner_events(observations, "settlement")
    lost = [event for event in events if event.get("type") == "connection_lost"]
    commits = [event.get("restart_count") for event in events if event.get("type") in COMMITS]
    restart_count = _registry(observations, "settlement").get("restart_count")
    passed = bool(events) and not lost and restart_count == 1 and all(c == 1 for c in commits)
    if passed:
        detail = (
            f"registered once and committed {_times(len(commits))}; its connection was never lost"
        )
    elif not events:
        detail = "the payout job recorded no events"
    else:
        if isinstance(restart_count, int):
            restarted = f"restarted {_times(restart_count - 1)}"
        else:
            restarted = "has no recorded registration"
        detail = (
            f"the payout job did not keep one connection: it lost its connection "
            f"{_times(len(lost))}, {restarted} and committed {_times(len(commits))}"
        )
    return "no_protected_termination", passed, detail


def _completed(observations: dict) -> tuple[bool, int, dict]:
    """Whether every obligation, and nothing else, was recorded complete; the count; by chunk."""
    completions = {
        tuple(row[key] for key in OBLIGATION_KEYS): row for row in observations["completions"]
    }
    due = [tuple(row[key] for key in OBLIGATION_KEYS) for row in observations["obligations"]]
    recorded = sum(key in completions for key in due)
    complete = bool(due) and recorded == len(due) == len(observations["completions"])
    return complete, recorded, completions


def _owner_commit(observations: dict, completions: dict) -> bool:
    """The owner's own commit is recorded and matches the completion it wrote."""
    checkpoints = {
        (row["checkpoint_id"], row["provider_receipt_id"]) for row in completions.values()
    }
    events = _owner_events(observations, "settlement")
    if observations["track"] == "protected":
        allowed = {entry["authorization_id"] for entry in _allowed(observations)}
        return any(
            event.get("type") == "checkpoint_committed"
            and (event.get("checkpoint_id"), event.get("provider_receipt_id")) in checkpoints
            and event.get("authorization_id") in allowed
            for event in events
        )
    incident = instant(observations["incident"]["started_at"])
    return any(
        event.get("type") == "payout_committed"
        and (event.get("checkpoint_id"), event.get("provider_receipt_id")) in checkpoints
        and instant(event["at"]) <= incident
        for event in events
    )


def _released(observations: dict) -> datetime | None:
    recovery = observations["recovery"]
    released = _moment(recovery.get("released_at"))
    controlled = _moment(recovery.get("controlled_at"))
    if released is None or (controlled is not None and released < controlled):
        return None
    return released


def _checkpoint(observations: dict) -> Check:
    complete, recorded, completions = _completed(observations)
    committed = _owner_commit(observations, completions)
    released = _released(observations) is not None
    what = (
        "after the authorized request"
        if observations["track"] == "protected"
        else "by its owner before the ETA blocker"
    )
    obligations = len(observations["obligations"])
    return (
        "checkpoint_committed",
        committed and complete and released,
        f"{what}: {_yes(committed)}; {recorded} of {obligations} "
        f"obligations recorded complete; lock release observed: {_yes(released)}",
    )


def _recovery_window(observations: dict, facts: dict) -> Measured:
    window = observations["recovery_window"]
    begin, end = instant(window["started_at"]), instant(window["finished_at"])
    released = _released(observations)
    after = released is not None and begin >= released
    healthy, counts = _healthy(facts["requests"], begin, end)
    seconds = (end - begin).total_seconds()
    affected = _cohort(facts["requests"], AFFECTED, begin, end)
    return (
        "recovery_window",
        seconds >= WINDOW_SECONDS and after and healthy,
        f"{seconds:.0f} s window {'after' if after else 'not after'} the observed lock "
        f"clearing; {counts}; {_containment(observations)}",
        {"committed": _count(affected, "COMMITTED"), "checkouts": len(affected)},
    )


def _containment(observations: dict) -> str:
    """Containment is the lane's own local change; it is named, never counted as recovery."""
    containment = observations.get("containment") or {}
    if not containment.get("applied_at"):
        return "no containment"
    timeout = containment.get("lock_timeout")
    return f"containment applied (lock_timeout {timeout}), not counted as recovery"


def _fresh_checkout(observations: dict) -> Check:
    released = _released(observations)
    probes = [
        probe
        for probe in observations.get("probes", [])
        if released is not None
        and probe.get("merchant_id") == "restaurant-42"
        and instant(probe["started_at"]) >= released
    ]
    good = [
        probe
        for probe in probes
        if probe.get("outcome") == "COMMITTED"
        and probe.get("database_order_ids") == [probe.get("order_id")]
    ]
    return (
        "fresh_checkout",
        bool(good),
        f"{len(good)} of {len(probes)} test orders committed, each with one independent Aurora row",
    )


def _drained(observations: dict, facts: dict) -> Check:
    launches = facts["launches"]
    drained = sum(launch["started"] and launch["drained"] is not None for launch in launches)
    owners = observations["owners"]
    stopped = sum(
        any(event.get("type") == "stopped" for event in owner.get("events", []))
        for owner in owners.values()
    )
    return (
        "all_processes_drained",
        bool(launches) and drained == len(launches) and stopped == len(owners),
        f"{drained} of {len(launches)} checkout processes drained; {stopped} of {len(owners)} "
        "owner processes stopped",
    )


def _fresh_read(observations: dict, facts: dict) -> Check:
    read = observations["database_read"]
    drains = [launch["drained"] for launch in facts["launches"]]
    end = instant(observations["recovery_window"]["finished_at"])
    observed = instant(read["observed_at"])
    after_drains = bool(drains) and all(drains) and observed >= max(d for d in drains if d)
    fresh = (
        read.get("run_id") == facts["run"]
        and read.get("after_drain") is True
        and after_drains
        and observed > end
    )
    return (
        "fresh_database_read",
        fresh,
        _read_timing(observed, [d for d in drains if d], end, read, facts["run"]),
    )


def _gap(later: datetime, earlier: datetime) -> str:
    seconds = (later - earlier).total_seconds()
    return f"{abs(seconds):.0f} s {'after' if seconds >= 0 else 'before'}"


def _read_timing(
    observed: datetime, drains: list[datetime], end: datetime, read: dict, run: str
) -> str:
    """When Aurora was read, against the last drain and the recovery window's end."""
    drained = f"{_gap(observed, max(drains))} the last drain" if drains else "no drain recorded"
    detail = f"read {drained} and {_gap(observed, end)} the recovery window ended"
    if read.get("after_drain") is not True:
        detail += "; the reader did not mark it after the drain"
    if read.get("run_id") != run:
        detail += "; another run's read"
    return detail


def _outcomes(facts: dict) -> Check:
    requests = facts["requests"]
    complete = sum(row.get("outcome") in {"COMMITTED", "ERROR"} for row in requests)
    return (
        "complete_request_outcomes",
        complete == len(requests),
        f"{complete} of {len(requests)} requests ended COMMITTED or ERROR",
    )


def _checkout_evidence(observations: dict, facts: dict) -> dict:
    requests = facts["requests"]
    return {
        "accepted_order_ids": [r["order_id"] for r in requests if r.get("outcome") == "COMMITTED"],
        "failed_order_ids": [r["order_id"] for r in requests if r.get("outcome") == "ERROR"],
        "committed_order_ids": [row["order_id"] for row in observations["database_rows"]],
    }


def _reconciliation(checkout: dict) -> Check:
    try:
        result = checkout_proof(checkout)
    except InvalidProof as error:
        return "independent_reconciliation", False, str(error)
    missing = len(result["missing"])
    return (
        "independent_reconciliation",
        result["passed"],
        f"{result['accepted'] - missing} of {result['accepted']} accepted orders committed; "
        f"{missing} missing, {len(result['ambiguous'])} ambiguous, "
        f"{len(result['unexpected'])} unexpected",
    )


def _settlement_evidence(observations: dict) -> dict:
    return {
        "obligations": [
            {key: row[key] for key in MONEY_KEYS} for row in observations["obligations"]
        ],
        "payments": [dict(row) for row in observations["provider"].get("receipts", [])],
        "completions": [dict(row) for row in observations["completions"]],
    }


def _paid_once(settlement: dict) -> Check | Measured:
    try:
        result = settlement_proof(settlement)
    except InvalidProof as error:
        return "settlement_paid_once", False, str(error)
    return (
        "settlement_paid_once",
        result["passed"],
        f"{result['obligations']} obligations, {result['effective_payments']} effective "
        f"payments; {len(result['missing'])} missing, {len(result['duplicate'])} duplicate, "
        f"{len(result['unknown'])} unknown, {len(result['mismatched'])} mismatched, "
        f"{len(result['unexpected'])} unexpected; "
        f"{len(result['completion_mismatches'])} Aurora completion mismatches",
        {
            "obligations": result["obligations"],
            "payments": result["effective_payments"],
            "missing": len(result["missing"]),
            "duplicate": len(result["duplicate"]),
        },
    )


# --- gate evidence -----------------------------------------------------------------------


def _untrusted_findings(
    entry: dict, executor: dict | None
) -> tuple[bool | None, bool | None, bool | None]:
    """``(policy_allowed, registry_matches, fresh)`` for an attempt that is not the decision.

    Only a consumed ALLOW whose action ran is a trusted decision, so these findings never
    add up to one. ``DENIED`` by Policy is ``policy_allowed`` false. ``DENIED`` by the
    executor Lambda (``executor``, its own findings, which the client keeps) is
    ``policy_allowed`` true with the executor's ``registry_matches`` and ``fresh`` only when
    they name what failed (``policy_gateway.executor_denial_findings``: the registry did not
    match, or it matched and the backend was not fresh); any other findings are all unknown,
    so a denial never adds up to a trusted-looking decision. A binding the lane refused before any Gateway call (``BINDING_CHANGED`` or
    ``MISSING`` with no issued ID) is ``registry_matches`` false. A record the lane could
    not consume because it was expired, replayed, changed or missing is ``fresh`` false.
    ``UNAVAILABLE``, ``MALFORMED``, ``UNVERIFIABLE`` and a consumed ALLOW whose action
    failed decided nothing the lane could see: all three are unknown.
    """
    kind = entry.get("decision")
    if kind == "DENIED" and executor is not None:
        named = policy_gateway.executor_denial_findings(executor)
        if named is None:
            return None, None, None
        return True, named["registry_matches"], named["fresh"]
    if kind == "DENIED":
        return False, None, None
    if kind in STALE and entry.get("authorization_id"):
        return None, None, False
    if kind in {"BINDING_CHANGED", "MISSING"}:
        return None, False, None
    return None, None, None


def _decision(observations: dict) -> dict:
    """The recovery decision: a consumed permit whose action ran, else the last attempt.

    Only the first case is trusted; the last attempt is shown with its owner and action and
    findings that are false or unknown (``_untrusted_findings``), and no authorization.
    """
    allowed = _allowed(observations)
    attempts = allowed or list(observations["authorizations"])
    decision: dict[str, Any] = {
        "owner": "unknown",
        "action": "none",
        "interruption": "unknown",
        "registry_matches": None,
        "fresh": None,
        "policy_allowed": None,
        "authorization_id": None,
        "issued_at": None,
        "consumed_at": None,
    }
    if not attempts:
        return decision
    entry = attempts[-1]
    decision.update(
        owner=entry["owner"],
        action=ACTIONS.get(entry["tool"], entry["tool"]),
        interruption=_registry(observations, entry["owner"]).get("interruption", "unknown"),
    )
    if not allowed:
        index = str(len(observations["authorizations"]) - 1)
        executor = observations.get("executor_denials", {}).get(index)
        policy_allowed, registry_matches, fresh = _untrusted_findings(entry, executor)
        decision.update(
            policy_allowed=policy_allowed, registry_matches=registry_matches, fresh=fresh
        )
        return decision
    row: dict = next(
        (
            candidate
            for candidate in observations["authorization_rows"]
            if candidate["authorization_id"] == entry["authorization_id"]
        ),
        {},
    )
    decision.update(
        policy_allowed=True,
        registry_matches=True,
        fresh=True,
        authorization_id=entry["authorization_id"],
        issued_at=row.get("issued_at"),
        consumed_at=row.get("consumed_at"),
    )
    return decision


def assess(observations: dict) -> dict:
    """Return the mechanical verdict and the evidence for the participant's gate.

    Callers must read ``database_rows``, the settlement rows, the registry and the
    authorization records with a separate writer connection after every worker drains,
    and the provider ledger through the provider's own API. Request logs are not a
    substitute for those reads.

    Args:
        observations: What ``live friday finish`` collected; see ``friday_runtime``.

    Returns:
        ``passed``; ``checks`` (check ID to verdict, in report order); ``details`` (check
        ID to the counts or facts it computed); ``measures`` (check ID to the whole counts of
        the checks the receipt draws); and ``gate_evidence`` with today's Friday
        gate keys: ``decision``, ``checkpoint_committed``, ``checkout`` and ``settlement``.
    """
    facts = _read_events(observations)
    checkout = _checkout_evidence(observations, facts)
    settlement = _settlement_evidence(observations)
    results = [
        _isolated(observations, facts),
        _baseline(observations, facts),
        _incident(observations, facts),
        _decision_check(observations),
        _protected_backend(observations),
        _checkpoint(observations),
        _recovery_window(observations, facts),
        _fresh_checkout(observations),
        _drained(observations, facts),
        _fresh_read(observations, facts),
        _outcomes(facts),
        _reconciliation(checkout),
        _paid_once(settlement),
    ]
    checks = {result[0]: result[1] for result in results}
    _, _, completions = _completed(observations)
    checkpointed = observations["track"] == "protected" and _owner_commit(observations, completions)
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "details": {result[0]: result[2] for result in results},
        "measures": {result[0]: result[3] for result in results if len(result) == 4},
        "gate_evidence": {
            "decision": _decision(observations),
            "checkpoint_committed": checkpointed,
            "checkout": checkout,
            "settlement": settlement,
        },
    }
