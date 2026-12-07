"""Assertions that remain active when Python runs with optimization enabled."""

from datetime import datetime

SERVICES = {"menu-app-service", "checkout-service"}


def require(condition, message="Required experiment condition was not met"):
    if not condition:
        raise RuntimeError(str(message))


def healthy_window(services, version):
    """Use recent request outcomes, never cumulative successes or stale errors."""
    require(
        len(services) == 2 and {s["service"] for s in services} == SERVICES,
        "Both distinct service observations are required.",
    )
    for service in services:
        attempts, committed, errors = (service["attempts"], service["committed"], service["errors"])
        require(
            attempts == committed + errors and min(attempts, committed, errors) >= 0,
            "Recent outcome counts must reconcile.",
        )
        require(committed >= 1000, "Insufficient successful traffic.")
        require(committed / attempts >= 0.99, "Recent checkout success is below the threshold.")
        require(service["versions"] == [version], "The window crosses configuration versions.")
        require(service["incomplete_tail_lines"] == 0, "Incomplete client event evidence.")


def recovery_acknowledgements(states, version, run_id):
    require(
        len(states) == 2 and {s["service"] for s in states} == SERVICES,
        "Both distinct service acknowledgements are required.",
    )
    require(
        all(
            s["config_version"] == version and not s["redundant_set"] and s["run_id"] == run_id
            for s in states
        ),
        "Each service must acknowledge the corrected version for this run.",
    )


def positive_writer_pinning(series, fault_started_at, captured_at):
    metric = series["metric"]
    dimensions = {d["Name"]: d["Value"] for d in metric["Metric"]["Dimensions"]}
    require(
        metric["Metric"]["MetricName"] == "DatabaseConnectionsCurrentlySessionPinned"
        and dimensions.get("TargetRole") == "READWRITE"
        and dimensions.get("TargetGroup") == "default"
        and metric["Stat"] == "Sum"
        and metric["Period"] == 60,
        "Pinning evidence must use the writer dimension set and 60-second Sum.",
    )
    start = datetime.fromisoformat(fault_started_at)
    end = datetime.fromisoformat(captured_at)
    positive = [
        point
        for point in series["datapoints"]
        if start <= datetime.fromisoformat(point["timestamp"]) <= end
        and (end - datetime.fromisoformat(point["timestamp"])).total_seconds() <= 120
        and point["value"] > 0
    ]
    require(positive, "Missing, stale or zero samples do not establish current pinning.")
    return positive


def order_reconciliation(committed, errors, database_ids):
    """Independent ID sets expose a success without a row or an ambiguous failure."""
    require(not committed & errors, "An order has conflicting client outcomes.")
    return {
        "client_committed": len(committed),
        "client_errors": len(errors),
        "database_committed": len(database_ids),
        "missing_from_database": sorted(committed - database_ids),
        "unexpected_database_rows": sorted(database_ids - committed),
        "error_ids_committed": sorted(errors & database_ids),
        "exact_set_equality": committed == database_ids,
    }


def terminal_answer_fragments(messages):
    """Reconstruct only recorded terminal text after the final tool result."""
    last_tool_result = max(
        (
            i
            for i, message in enumerate(messages)
            if any("toolResult" in block for block in message.get("content", []))
        ),
        default=-1,
    )
    return [
        {"message_index": i, "text": block["text"]}
        for i, message in enumerate(messages)
        if i > last_tool_result and message.get("role") == "assistant"
        for block in message.get("content", [])
        if "text" in block
    ]


def graceful_processes(events):
    """Every started process must retain exactly one completed traffic-drain receipt."""
    starts = [e for e in events if e.get("type") == "process_start"]
    drains = [e for e in events if e.get("type") == "traffic_drained"]
    identities = {(e["run_id"], e["service"], e["process_id"]) for e in starts}
    finished = {(e["run_id"], e["service"], e["process_id"]) for e in drains}
    require(starts and len(starts) == len(identities), "Missing or repeated process start.")
    require(
        len(drains) == len(finished) and identities == finished,
        "Every started process needs one matching drain receipt.",
    )
    require(all(e.get("complete") is True for e in drains), "A request drain did not complete.")
    return {"started_processes": len(starts), "completed_drains": len(drains)}
