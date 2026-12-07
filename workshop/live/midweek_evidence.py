"""Judge a participant's live Midweek run from independently collected observations.

The participant evaluator is an additional check. It cannot override a missing
incident, incomplete drain, failed checkout, or mismatched Aurora ledger.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from typing import Any

from workshop_backend.week_proof import InvalidProof, checkout_proof

#: Midweek's two services by the letter the lab calls them: the menu app and the checkout.
SERVICE_NAMES = {"a": "menu-app-service", "b": "checkout-service"}
SERVICES = tuple(SERVICE_NAMES.values())
#: Every ``application_name`` a Midweek run opens: the two services and the checkout probe.
#: ``checkout-service`` is also the Friday and Sunday workers' name, so a session is Midweek's
#: only when its login is the run's own too (see ``midweek_runtime.LiveRun.inspect``).
SESSION_NAMES = (*SERVICES, "checkout-probe")


def service_order(service: str) -> int:
    """Sort key that lists the menu app before the checkout, as the names used to sort."""
    return SERVICES.index(service) if service in SERVICES else len(SERVICES)


#: One mechanical check: its ID, verdict, and the data it computed, for the receipt.
Check = tuple[str, bool, str]
#: A check that also returns the counts it decided on, which the receipt carries as ``measures``.
Measured = tuple[str, bool, str, dict[str, int]]


def instant(value: str) -> datetime:
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Live observations require timezone-aware timestamps")
    return result


def _process_start(facts: dict, service: str, row: dict) -> None:
    if row.get("run_id") != facts["run"] or row.get("service") != service:
        facts["foreign"] += 1
    facts["started"][(service, row["process_id"])] = row


def _traffic_drained(facts: dict, service: str, row: dict) -> None:
    if row.get("complete") is not True:
        return
    if row.get("run_id") == facts["run"] and row.get("service") == service:
        facts["drained"][(service, row["process_id"])] = instant(row["timestamp"])


def _config_ack(facts: dict, service: str, row: dict) -> None:
    if row.get("version") == facts["version"] and row.get("redundant_set") is False:
        facts["acknowledgements"][service] = instant(row["timestamp"])


def _soft_eviction(facts: dict, service: str, row: dict) -> None:
    if row.get("version") == facts["version"]:
        facts["evictions"][service] = instant(row["timestamp"])


def _checkout(facts: dict, service: str, row: dict) -> None:
    if row.get("service") != service:
        facts["foreign"] += 1
    facts["requests"].append(row)


_EVENT_READERS: dict[str, Callable[[dict, str, dict], None]] = {
    "process_start": _process_start,
    "traffic_drained": _traffic_drained,
    "config_ack": _config_ack,
    "soft_eviction": _soft_eviction,
    "checkout": _checkout,
}


def _read_events(run: str, version: int, events: dict) -> dict:
    """Index both services' event logs: processes, drains, acknowledgements, requests."""
    facts: dict[str, Any] = {
        "run": run,
        "version": version,
        "foreign": 0,
        "started": {},
        "drained": {},
        "acknowledgements": {},
        "evictions": {},
        "requests": [],
    }
    for service in SERVICES:
        for row in events.get(service, []):
            reader = _EVENT_READERS.get(row.get("type"))
            if reader:
                reader(facts, service, row)
    return facts


def _cohort(requests: list, service: str, begin: datetime, end: datetime) -> list:
    return [
        r
        for r in requests
        if r["service"] == service
        and instant(r["started_at"]) >= begin
        and instant(r["finished_at"]) <= end
    ]


def _healthy_cohorts(
    requests: list, begin: datetime, end: datetime, version: int
) -> tuple[bool, str]:
    """Every service committed at least 1000 requests at 99% within the window."""
    passed, counts = True, []
    for service in SERVICES:
        cohort = _cohort(requests, service, begin, end)
        committed = sum(r.get("outcome") == "COMMITTED" for r in cohort)
        passed &= (
            committed >= 1000
            and committed / max(len(cohort), 1) >= 0.99
            and all(r.get("version") == version and r.get("redundant_set") is False for r in cohort)
        )
        counts.append(f"{service} {committed} of {len(cohort)} committed")
    return passed, ", ".join(counts)


def _first_minute(requests: list, observations: dict) -> str:
    """When the healthy check measured a second minute, what the first one, which failed, saw:
    the receipt says so, so a passing second minute never hides the first."""
    earlier = observations.get("earlier_baseline_window")
    if not earlier:
        return ""
    begin, end = instant(earlier["started_at"]), instant(earlier["finished_at"])
    cohort = [row for service in SERVICES for row in _cohort(requests, service, begin, end)]
    committed = sum(row.get("outcome") == "COMMITTED" for row in cohort)
    return f"; a second minute: the first had {committed} of {len(cohort)} committed"


def _configuration(observations: dict, facts: dict) -> list[Check]:
    run, version = facts["run"], facts["version"]
    events, services = observations["events"], observations["services"]
    acknowledgements, evictions = facts["acknowledgements"], facts["evictions"]
    isolated = bool(run) and set(events) == set(SERVICES) == set(services)
    acknowledged = set(acknowledgements) == set(SERVICES)
    saved = [
        services.get(service, {}).get("saved_version") == version
        and services.get(service, {}).get("saved_redundant_set") is False
        and services.get(service, {}).get("config_version") == version
        and services.get(service, {}).get("redundant_set") is False
        and services.get(service, {}).get("run_id") == run
        for service in SERVICES
    ]
    ordered = bool(evictions) and bool(acknowledgements)
    after = ordered and min(evictions.values()) >= max(acknowledgements.values())
    return [
        (
            "isolated_run",
            isolated and facts["foreign"] == 0,
            f"{facts['foreign']} foreign event rows; "
            f"{len(set(events) & set(SERVICES))} of {len(SERVICES)} services logged",
        ),
        (
            "both_services_acknowledged",
            acknowledged,
            f"version {version} acknowledged by "
            f"{', '.join(sorted(acknowledgements, key=service_order)) or 'no service'}",
        ),
        (
            "saved_configuration",
            all(saved),
            f"{sum(saved)} of {len(SERVICES)} services saved and run version {version} "
            "without the redundant setting",
        ),
        (
            "acknowledged_before_recycling",
            acknowledged and set(evictions) == set(SERVICES) and after,
            f"{len(evictions)} of {len(SERVICES)} services recycled; first recycle "
            f"{'after' if after else 'not after'} the last acknowledgement",
        ),
    ]


def _restart_and_drain(
    observations: dict, facts: dict, restarted: dict, end: datetime
) -> list[Check]:
    version, services = facts["version"], observations["services"]
    started, drained = facts["started"], facts["drained"]
    restart = observations.get("restart", {})
    persisted = (
        bool(restart.get("old_process_id"))
        and restart.get("old_process_id") != restart.get("new_process_id")
        and (SERVICES[0], restart.get("old_process_id")) in started
        and restarted.get("version") == version
        and restart.get("saved_config_unchanged") is True
        and services.get(SERVICES[0], {}).get("process_id") == restart.get("new_process_id")
    )
    read = observations.get("database_read", {})
    fresh = (
        read.get("run_id") == facts["run"]
        and read.get("after_drain") is True
        and bool(drained)
        and instant(observations["database_read"]["observed_at"]) >= max(drained.values())
    ) & (instant(observations["database_read"]["observed_at"]) > end)
    replaced = bool(restart.get("old_process_id")) and restart.get("old_process_id") != restart.get(
        "new_process_id"
    )
    return [
        (
            # Process identifiers stay in the raw observations; details carry no identifier.
            "restart_persistence",
            persisted,
            f"new process: {'yes' if replaced else 'no'}; came back at version "
            f"{restarted.get('version')}; saved configuration unchanged: "
            f"{'yes' if restart.get('saved_config_unchanged') is True else 'no'}",
        ),
        (
            "all_processes_drained",
            bool(started) and set(started) == set(drained),
            f"{len(set(started) & set(drained))} of {len(started)} started processes drained",
        ),
        (
            "fresh_database_read",
            fresh,
            _read_timing(read, list(drained.values()), end, facts["run"]),
        ),
    ]


def _gap(later: datetime, earlier: datetime) -> str:
    seconds = (later - earlier).total_seconds()
    return f"{abs(seconds):.0f} s {'after' if seconds >= 0 else 'before'}"


def _read_timing(read: dict, drains: list[datetime], end: datetime, run: str) -> str:
    """When Aurora was read, against the last drain and the recovery window's end."""
    if "observed_at" not in read:
        return "Aurora was not read"
    observed = instant(read["observed_at"])
    drained = f"{_gap(observed, max(drains))} the last drain" if drains else "no drain recorded"
    detail = f"read {drained} and {_gap(observed, end)} the recovery window ended"
    if read.get("after_drain") is not True:
        detail += "; the reader did not mark it after the drain"
    if read.get("run_id") != run:
        detail += "; another run's read"
    return detail


def _windows(
    observations: dict, facts: dict, restarted: dict, begin: datetime, end: datetime
) -> list[Check]:
    version, requests = facts["version"], facts["requests"]
    evictions = facts["evictions"]
    after_recycling = bool(evictions) and begin >= max(evictions.values())
    after_restart = bool(restarted.get("timestamp")) and begin > instant(restarted["timestamp"])
    recovered, recovery_counts = _healthy_cohorts(requests, begin, end, version)
    window_seconds = (end - begin).total_seconds()
    baseline = observations["baseline_window"]
    healthy_begin, healthy_end = instant(baseline["started_at"]), instant(baseline["finished_at"])
    incident_begin = instant(observations.get("incident", {})["started_at"])
    healthy, healthy_counts = _healthy_cohorts(requests, healthy_begin, healthy_end, 0)
    healthy_seconds = (healthy_end - healthy_begin).total_seconds()
    ordering = "after recycling and restart" if after_recycling and after_restart else "misplaced"
    return [
        (
            "recovery_window",
            window_seconds >= 60 and after_recycling and after_restart and recovered,
            f"{window_seconds:.0f} s window {ordering}; {recovery_counts}",
        ),
        (
            "healthy_before_release",
            healthy_seconds >= 60 and healthy_end < incident_begin and healthy,
            f"{healthy_seconds:.0f} s before the application release; {healthy_counts}"
            + _first_minute(requests, observations),
        ),
    ]


#: The release must run this long, in seconds, before the incident counts.
INCIDENT_MINIMUM_SECONDS = 60
#: How many checkout-service requests the incident window needs, and the share of them that failed.
INCIDENT_MINIMUM_REQUESTS = 30
INCIDENT_FAILURE_SHARE = 0.95


def incident_requests(rows: list, begin: datetime, end: datetime) -> list:
    """The checkout service's requests that began and ended inside the incident window.

    ``rows`` are the checkout service's own checkout events. Start incident and Finish both
    decide on exactly these.
    """
    return [
        r for r in rows if instant(r["started_at"]) >= begin and instant(r["finished_at"]) <= end
    ]


def positive_pinning(incident: dict, begin: datetime, end: datetime) -> list:
    """The incident's CloudWatch pinning samples inside the window with a number above zero."""
    return [
        sample
        for sample in incident.get("pinning_samples", [])
        if begin <= instant(sample["timestamp"]) <= end
        and type(sample.get("value")) in (int, float)
        and sample["value"] > 0
    ]


def requests_failed(blocked: list) -> bool:
    """Whether enough of the incident window's checkout requests failed: at least
    ``INCIDENT_MINIMUM_REQUESTS``, ``INCIDENT_FAILURE_SHARE`` of them with an error."""
    failed = sum(r.get("outcome") == "ERROR" for r in blocked)
    return len(blocked) >= INCIDENT_MINIMUM_REQUESTS and (
        failed / len(blocked) >= INCIDENT_FAILURE_SHARE
    )


def probe_failed_uncommitted(incident: dict, run: str, begin: datetime) -> bool:
    """Whether this run's test order, sent inside the window, failed and left no committed row."""
    probe = incident.get("probe", {})
    return (
        probe.get("outcome") == "ERROR"
        and probe.get("run_id") == run
        and "started_at" in probe
        and instant(probe["started_at"]) >= begin
        and probe.get("database_order_ids") == []
    )


def _incident(observations: dict, facts: dict, begin: datetime) -> Check:
    incident = observations.get("incident", {})
    incident_begin = instant(incident["started_at"])
    incident_end = instant(incident["finished_at"])
    blocked = incident_requests(
        [r for r in facts["requests"] if r["service"] == SERVICES[1]], incident_begin, incident_end
    )
    failed_borrows = sum(r.get("outcome") == "ERROR" for r in blocked)
    positive = positive_pinning(incident, incident_begin, incident_end)
    probe = incident.get("probe", {})
    observed = (
        incident.get("run_id") == facts["run"]
        and (incident_end - incident_begin).total_seconds() >= INCIDENT_MINIMUM_SECONDS
        and incident_end < begin
        and requests_failed(blocked)
        and bool(positive)
        and probe_failed_uncommitted(incident, facts["run"], incident_begin)
    )
    return (
        "incident_observed",
        observed,
        f"{failed_borrows} of {len(blocked)} checkout-service requests failed; {len(positive)} "
        f"positive pinning samples; probe {probe.get('outcome')} with "
        f"{len(probe.get('database_order_ids') or [])} rows",
    )


def _reconciliation(checkout: dict) -> tuple[dict, Check | Measured]:
    try:
        reconciliation = checkout_proof(checkout)
    except InvalidProof as error:
        reconciliation = {"passed": False, "reason": str(error)}
        return reconciliation, ("independent_reconciliation", False, str(error))
    accepted = reconciliation["accepted"]
    missing = len(reconciliation["missing"])
    detail = (
        f"{accepted - missing} of {accepted} accepted orders committed; {missing} missing, "
        f"{len(reconciliation['ambiguous'])} ambiguous, "
        f"{len(reconciliation['unexpected'])} unexpected"
    )
    counts = {"accepted": accepted, "committed": accepted - missing, "missing": missing}
    return reconciliation, (
        "independent_reconciliation",
        reconciliation["passed"],
        detail,
        counts,
    )


def _ledger(observations: dict, facts: dict, restarted: dict) -> tuple[dict, list[Check]]:
    requests = facts["requests"]
    probes = observations.get("probes", [])
    requests.extend(probes)
    restart_checkout = any(
        p.get("phase") == "restart"
        and p.get("outcome") == "COMMITTED"
        and p.get("version") == facts["version"]
        and restarted.get("timestamp")
        and instant(p["started_at"]) > instant(restarted["timestamp"])
        for p in probes
    )
    restart_probes = [p for p in probes if p.get("phase") == "restart"]
    ledger = observations["database_rows"]
    in_run = sum(r.get("run_id") == facts["run"] for r in ledger)
    complete = sum(r.get("outcome") in {"COMMITTED", "ERROR"} for r in requests)
    checkout = {
        "accepted_order_ids": [r["order_id"] for r in requests if r.get("outcome") == "COMMITTED"],
        "failed_order_ids": [r["order_id"] for r in requests if r.get("outcome") == "ERROR"],
        "committed_order_ids": [r["order_id"] for r in ledger],
    }
    reconciliation, reconciled = _reconciliation(checkout)
    checks = [
        (
            "restart_checkout",
            restart_checkout,
            f"{sum(p.get('outcome') == 'COMMITTED' for p in restart_probes)} of "
            f"{len(restart_probes)} test orders committed",
        ),
        (
            "ledger_scope",
            in_run == len(ledger),
            f"{in_run} of {len(ledger)} Aurora rows belong to this run",
        ),
        (
            "complete_request_outcomes",
            complete == len(requests),
            f"{complete} of {len(requests)} requests ended COMMITTED or ERROR",
        ),
        reconciled,
    ]
    return {"checkout": checkout, "reconciliation": reconciliation}, checks


def assess(observations: dict) -> dict:
    """Return the mechanical verdict and the evidence for the authored gate.

    Callers must obtain database_rows with a separate writer connection after
    all workers drain. Request logs are not a substitute for that query.

    Returns:
        ``passed``, ``checks`` (check ID to verdict, in report order), ``details``
        (check ID to the counts or reason the check computed), ``measures`` (check ID to the
        whole counts of the checks the receipt draws), ``reconciliation`` and
        ``gate_evidence``.
    """
    facts = _read_events(
        observations["run_id"], observations["recovery_version"], observations["events"]
    )
    window = observations.get("recovery_window", {})
    begin, end = instant(window["started_at"]), instant(window["finished_at"])
    restarted = facts["started"].get(
        (SERVICES[0], observations.get("restart", {}).get("new_process_id")), {}
    )
    results = [
        *_configuration(observations, facts),
        *_restart_and_drain(observations, facts, restarted, end),
        *_windows(observations, facts, restarted, begin, end),
        _incident(observations, facts, begin),
    ]
    ledger, ledger_checks = _ledger(observations, facts, restarted)
    results.extend(ledger_checks)
    checks = {result[0]: result[1] for result in results}
    details = {result[0]: result[2] for result in results}
    measures = {result[0]: result[3] for result in results if len(result) == 4}
    evidence = {
        "configuration": {
            "redundant_setting_removed": checks["saved_configuration"],
            "acknowledged_services": sorted(facts["acknowledgements"], key=service_order),
            "connections_recycled": checks["acknowledged_before_recycling"],
            "restart_verified": checks["restart_persistence"] and checks["restart_checkout"],
        },
        "checkout": ledger["checkout"],
    }
    return {
        "passed": all(checks.values()),
        "checks": checks,
        "details": details,
        "measures": measures,
        "reconciliation": ledger["reconciliation"],
        "gate_evidence": evidence,
    }
