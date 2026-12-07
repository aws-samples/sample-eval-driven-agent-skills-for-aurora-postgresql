"""First-party RDS Proxy tools for the AgentEats diagnostics target.

Both tools read only the event's proxy. ``proxy_name`` is optional: omitted, the tool
uses the event's proxy; given, it must name that proxy. Metrics come from ``AWS/RDS``
with the ``ProxyName`` dimension pinned, and only the allowlisted metric names below.
Time windows and results use the vendored agent's own helpers, so a Proxy series has
the same shape as an ``extract_cw_metric`` series.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import apg_investigation_agent as upstream
from botocore.config import Config
from strands import tool


@dataclass(frozen=True)
class ProxyMetric:
    """How RDS Proxy publishes one metric, from the metrics table of the Aurora User Guide's
    "Monitoring RDS Proxy metrics with Amazon CloudWatch".

    Attributes:
        statistic: The statistic AWS calls most useful: Sum for counts, Average for the
            latencies and AvailabilityPercentage.
        gauge: Reported every minute with a valid period of one minute, so a Sum over a longer
            period would add several minutes' readings together.
        writer_target: Also published with the ProxyName, TargetGroup and TargetRole dimensions;
            this tool then reads the writer target (``WRITER_TARGET``).
    """

    statistic: str
    gauge: bool
    writer_target: bool


#: RDS Proxy publishes each metric once per underlying node. On the 8 November 2026 test event,
#: over ProxyName alone, the pinned sessions' Sum was 394 from two samples of 197 and the writer
#: itself held 396 connections; Average, this tool's earlier default, read 197.
#: MaxDatabaseConnectionsAllowed's Sum read 788 from four samples of 197, above the 400 that
#: MaxConnectionsPercent 80 allows of the writer's 500, so ProxyName alone also counts another
#: target (inferred: the reader). The writer target's Sum is the reading the incident turns on.
PROXY_METRICS: dict[str, ProxyMetric] = {
    "DatabaseConnectionsCurrentlySessionPinned": ProxyMetric("Sum", True, True),
    "DatabaseConnections": ProxyMetric("Sum", True, True),
    "DatabaseConnectionsCurrentlyBorrowed": ProxyMetric("Sum", True, True),
    "DatabaseConnectionsCurrentlyInTransaction": ProxyMetric("Sum", True, True),
    "DatabaseConnectionRequests": ProxyMetric("Sum", False, True),
    "DatabaseConnectionsBorrowLatency": ProxyMetric("Average", False, False),
    "ClientConnections": ProxyMetric("Sum", True, False),
    "ClientConnectionsReceived": ProxyMetric("Sum", False, False),
    "MaxDatabaseConnectionsAllowed": ProxyMetric("Sum", True, True),
    "QueryDatabaseResponseLatency": ProxyMetric("Average", False, True),
    "AvailabilityPercentage": ProxyMetric("Average", True, True),
}

#: The target the proxy's read/write endpoint serves. CloudFormation allows only ``default`` as
#: a DBProxyTargetGroup's name.
WRITER_TARGET = (
    {"Name": "TargetGroup", "Value": "default"},
    {"Name": "TargetRole", "Value": "READWRITE"},
)

#: Like the Incident Lab's live tiles (``workshop_backend.workspace_signals``): a Sum's minute
#: among the newest ``ARRIVING_MINUTES``, the current one included, that holds fewer node samples
#: than the fullest minute of the last ``COMPARED_MINUTES`` is still arriving.
ARRIVING_MINUTES = 4
COMPARED_MINUTES = 15

_RETRIES = Config(retries={"max_attempts": 4, "mode": "adaptive"})


def pinned_proxy(configured: str | None, requested: str | None) -> str:
    """Return the event's proxy, refusing any other name.

    Args:
        configured: The event's proxy name, or None when the event has none.
        requested: The name the caller passed, or None or empty to use the event's proxy.

    Returns:
        The configured proxy name.

    Raises:
        ValueError: The event has no proxy, or ``requested`` names another one.
    """
    if configured is None:
        raise ValueError("No RDS Proxy is configured for this workshop event.")
    if requested and requested != configured:
        raise ValueError(
            f"This target is restricted to the workshop proxy {configured!r}; "
            f"{requested!r} is not in scope."
        )
    return configured


def _pinned_region(configured: str, requested: str | None) -> None:
    if requested and requested != configured:
        raise ValueError(f"This target is restricted to the workshop region {configured!r}.")


def _proxy_summary(proxy: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": proxy.get("DBProxyName"),
        "status": proxy.get("Status"),
        "engine_family": proxy.get("EngineFamily"),
        "require_tls": proxy.get("RequireTLS"),
        "idle_client_timeout": proxy.get("IdleClientTimeout"),
        "debug_logging": proxy.get("DebugLogging"),
    }


def _target_group_summary(group: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": group.get("TargetGroupName"),
        "is_default": group.get("IsDefault"),
        "status": group.get("Status"),
        "connection_pool": group.get("ConnectionPoolConfig", {}),
    }


def _target_summary(target: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": target.get("Type"),
        "rds_resource_id": target.get("RdsResourceId"),
        "role": target.get("Role"),
        "health": target.get("TargetHealth", {}),
    }


def _describe_db_proxy_tool(rds: Any, event_region: str, event_proxy: str | None) -> Any:
    @tool
    def describe_db_proxy(
        proxy_name: str | None = None, region: str | None = None
    ) -> dict[str, Any]:
        """Describe the workshop event's RDS Proxy, its connection pool and its targets.

        Reports the proxy's status, TLS requirement and idle client timeout; each target
        group's connection pool settings (InitQuery, MaxConnectionsPercent,
        MaxIdleConnectionsPercent, ConnectionBorrowTimeout, SessionPinningFilters); and the
        health of each registered target. Only the event's proxy is in scope.

        Args:
            proxy_name: The RDS Proxy name. Omit to use the event's proxy; any other name
                is refused.
            region: AWS region of the proxy. Omit to use the event's region.

        Returns:
            Dict with "proxy", "target_groups" and "targets".
        """
        name = pinned_proxy(event_proxy, proxy_name)
        _pinned_region(event_region, region)
        proxy = rds.describe_db_proxies(DBProxyName=name)["DBProxies"][0]
        groups = rds.get_paginator("describe_db_proxy_target_groups").paginate(DBProxyName=name)
        targets = rds.get_paginator("describe_db_proxy_targets").paginate(DBProxyName=name)
        return {
            "proxy": _proxy_summary(proxy),
            "target_groups": [
                _target_group_summary(group) for page in groups for group in page["TargetGroups"]
            ],
            "targets": [_target_summary(target) for page in targets for target in page["Targets"]],
        }

    return describe_db_proxy


def proxy_dimensions(metric_name: str, proxy: str) -> list[dict[str, str]]:
    """The dimensions this tool reads ``metric_name`` with: the proxy, and the writer target
    where RDS Proxy publishes the metric per target."""
    dimensions = [{"Name": "ProxyName", "Value": proxy}]
    if PROXY_METRICS[metric_name].writer_target:
        dimensions += [dict(item) for item in WRITER_TARGET]
    return dimensions


def _metric_query(
    query_id: str, metric_name: str, proxy: str, stat: str, period: int
) -> dict[str, Any]:
    return {
        "Id": query_id,
        "MetricStat": {
            "Metric": {
                "Namespace": "AWS/RDS",
                "MetricName": metric_name,
                "Dimensions": proxy_dimensions(metric_name, proxy),
            },
            "Period": period,
            "Stat": stat,
        },
        "ReturnData": True,
    }


def _now() -> datetime:
    return datetime.now(UTC)


def _minutes_before(stamp: datetime, now: datetime) -> int:
    return int(now.timestamp()) // 60 - int(stamp.timestamp()) // 60


def settled(series: dict[str, Any], counts: dict[str, Any], now: datetime) -> dict[str, Any]:
    """Leave out a Sum's newest minutes whose node samples are still arriving.

    Each node's sample for a minute arrives separately, so a minute among the newest
    ``ARRIVING_MINUTES`` holding fewer samples than the fullest minute of the last
    ``COMPARED_MINUTES`` would read as part of the proxy (197 of 394 on the 8 November 2026
    test event). Older minutes are final as delivered.

    Args:
        series: The metric's CloudWatch MetricDataResult.
        counts: The same metric's SampleCount result, for the same period.
        now: The current time.

    Returns:
        ``series`` without its still-arriving minutes.
    """
    samples = dict(zip(counts.get("Timestamps", []), counts.get("Values", []), strict=False))
    recent = [n for stamp, n in samples.items() if _minutes_before(stamp, now) < COMPARED_MINUTES]
    if not recent:
        return series
    full = max(recent)
    kept = [
        (stamp, value)
        for stamp, value in zip(
            series.get("Timestamps", []), series.get("Values", []), strict=False
        )
        if _minutes_before(stamp, now) >= ARRIVING_MINUTES or samples.get(stamp, 0) >= full
    ]
    return {**series, "Timestamps": [s for s, _ in kept], "Values": [v for _, v in kept]}


def _merged_results(pages: Any) -> dict[str, dict[str, Any]]:
    """Each query's datapoints across every page, with the last page's status."""
    merged: dict[str, dict[str, Any]] = {}
    for page in pages:
        for result in page["MetricDataResults"]:
            row = merged.setdefault(result["Id"], {**result, "Timestamps": [], "Values": []})
            row["Timestamps"] += result.get("Timestamps", [])
            row["Values"] += result.get("Values", [])
            row["StatusCode"] = result.get("StatusCode")
    return merged


def _extract_proxy_metric_tool(cloudwatch: Any, event_region: str, event_proxy: str | None) -> Any:
    @tool
    def extract_proxy_metric(
        *,
        metric_name: str,
        proxy_name: str | None = None,
        stat: str | None = None,
        period: int = 60,
        start_time: str | None = None,
        end_time: str | None = None,
        region: str | None = None,
    ) -> list[dict[str, Any]]:
        """Extract an RDS Proxy CloudWatch metric for the workshop event's proxy.

        Reads the AWS/RDS namespace with the ProxyName dimension pinned to the event's
        proxy, and the writer target (TargetGroup default, TargetRole READWRITE) for every
        metric RDS Proxy publishes per target. RDS Proxy publishes each metric once per
        underlying node, so a count is the Sum of the nodes' samples, the default; Average or
        Maximum of a count is one node's share. A current count (connections, pinned,
        borrowed, in transaction, allowed) is read per minute only, and its newest minutes
        whose node samples are still arriving are left out.

        Allowed metrics: DatabaseConnectionsCurrentlySessionPinned, DatabaseConnections,
        DatabaseConnectionsCurrentlyBorrowed, DatabaseConnectionsCurrentlyInTransaction,
        DatabaseConnectionRequests, DatabaseConnectionsBorrowLatency, ClientConnections,
        ClientConnectionsReceived, MaxDatabaseConnectionsAllowed, QueryDatabaseResponseLatency
        and AvailabilityPercentage.

        Args:
            metric_name: One of the allowed RDS Proxy metric names.
            proxy_name: The RDS Proxy name. Omit to use the event's proxy; any other name
                is refused.
            stat: Statistic (Sum, Average, Maximum, Minimum, SampleCount, or a percentile
                like p99). Omit for the one AWS documents for the metric: Sum for counts,
                Average for the two latencies and AvailabilityPercentage.
            period: Aggregation granularity in seconds (default 60). Must be a multiple of 60,
                and 60 for a current count.
            start_time: ISO-8601 UTC start. Defaults to the last 24 hours.
            end_time: ISO-8601 UTC end. Defaults to now.
            region: AWS region of the proxy. Omit to use the event's region.

        Returns:
            A list with one series: {"id", "label", "status", "datapoints": [{"timestamp",
            "value"}, ...]}, oldest first.
        """
        if metric_name not in PROXY_METRICS:
            allowed = ", ".join(sorted(PROXY_METRICS))
            raise ValueError(
                f"{metric_name!r} is not an allowlisted RDS Proxy metric. Allowed: {allowed}"
            )
        name = pinned_proxy(event_proxy, proxy_name)
        _pinned_region(event_region, region)
        metric = PROXY_METRICS[metric_name]
        if metric.gauge and period != 60:
            raise ValueError(
                f"{metric_name} is reported every minute, so its only period is 60 seconds; "
                "a longer period would add several minutes' readings together."
            )
        statistic = stat or metric.statistic
        queries = [_metric_query("m1", metric_name, name, statistic, period)]
        arriving = statistic == "Sum" and period == 60
        if arriving:
            queries.append(_metric_query("c1", metric_name, name, "SampleCount", period))
        window_start, window_end = upstream._default_window()
        start = upstream._parse_time(start_time, field_name="start_time") if start_time else None
        end = upstream._parse_time(end_time, field_name="end_time") if end_time else None
        pages = cloudwatch.get_paginator("get_metric_data").paginate(
            MetricDataQueries=queries,
            StartTime=start or window_start,
            EndTime=end or window_end,
        )
        results = _merged_results(pages)
        series = results.get("m1")
        if series is None:
            return []
        if arriving and "c1" in results:
            series = settled(series, results["c1"], _now())
        return [upstream._format_cw_result(series)]

    return extract_proxy_metric


def build_proxy_tools(session: Any, event_region: str, event_proxy: str | None) -> list[Any]:
    """Build ``describe_db_proxy`` and ``extract_proxy_metric`` for the event's proxy.

    Args:
        session: A boto3 session; its ``rds`` and ``cloudwatch`` clients are made here and
            no AWS call happens until a tool runs.
        event_region: The event's region, the only one the tools accept.
        event_proxy: The event's proxy, or None when the event has none (every call is then
            refused).

    Returns:
        The two Strands tools, whose specs become the Gateway catalog entries.
    """
    rds = session.client("rds", region_name=event_region, config=_RETRIES)
    cloudwatch = session.client("cloudwatch", region_name=event_region, config=_RETRIES)
    return [
        _describe_db_proxy_tool(rds, event_region, event_proxy),
        _extract_proxy_metric_tool(cloudwatch, event_region, event_proxy),
    ]
