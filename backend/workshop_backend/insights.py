"""Database telemetry adapters: Performance Insights and CloudWatch.

The workshop dashboard and the agent read Aurora telemetry through
two narrow interfaces so the arc runs identically with or without live AWS:

* :class:`DatabaseInsightsAdapter` — DB load (average active sessions), load
  split by wait event, top tokenized SQL, and full statement text. The AWS
  implementation is a thin wrapper over the Performance Insights API
  (GetResourceMetrics, DescribeDimensionKeys, GetDimensionKeyDetails) keyed by
  a ``DbiResourceId``; the mock produces a deterministic, storm-shaped series.
* :class:`CloudWatchAdapter` — instance metrics (CPUUtilization,
  DatabaseConnections, AuroraReplicaLag) from the ``AWS/RDS`` namespace.

Both AWS wrappers take an already-constructed boto3 client so tests inject
fakes and callers own credential/region wiring (``Settings.aws_region``).
The IAM scope these calls need is pinned by the exact participant policy in the
Aurora template and ``scenarios/tests/test_iam_policy.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar, Protocol


@dataclass(frozen=True)
class MetricPoint:
    """One sample: epoch seconds and a value."""

    timestamp: float
    value: float


class DatabaseInsightsAdapter(Protocol):
    """Performance-Insights-shaped reads the DBA investigation consumes."""

    def get_db_load(
        self, *, start: float, end: float, period_seconds: int = 60
    ) -> list[MetricPoint]: ...

    def get_load_by_wait_event(
        self, *, start: float, end: float, period_seconds: int = 60, top: int = 10
    ) -> dict[str, list[MetricPoint]]: ...

    def get_top_sql(
        self, *, start: float, end: float, limit: int = 10
    ) -> list[dict[str, object]]: ...

    def get_sql_text(self, sql_id: str) -> str | None: ...


class CloudWatchAdapter(Protocol):
    """Instance-level metric reads from the AWS/RDS namespace."""

    def get_metric(
        self, metric_name: str, *, start: float, end: float, period_seconds: int = 60
    ) -> list[MetricPoint]: ...


def _period_grid(start: float, end: float, period_seconds: int) -> list[float]:
    if period_seconds <= 0:
        raise ValueError(f"period_seconds must be positive, got {period_seconds}")
    if end <= start:
        raise ValueError(f"empty window: start={start} end={end}")
    count = int((end - start) // period_seconds)
    return [start + i * period_seconds for i in range(count)]


class MockDatabaseInsightsAdapter:
    """Deterministic, dinner-arc-shaped Performance Insights stand-in.

    ``storm_window`` marks the connection-storm interval (epoch seconds).
    Inside it DB load climbs well past the calm baseline and
    ``Lock:transactionid`` dominates the wait profile — the same shape a live
    Aurora instance shows during the Friday Frenzy failure.
    """

    # Wait-event share of DB load per period, calm vs. storm.
    _CALM_WAITS: ClassVar[dict[str, float]] = {
        "CPU": 0.68,
        "IO:DataFileRead": 0.22,
        "Client:ClientRead": 0.10,
    }
    _STORM_WAITS: ClassVar[dict[str, float]] = {
        "Lock:transactionid": 0.61,
        "Client:ClientRead": 0.22,
        "CPU": 0.11,
        "IO:XactSync": 0.06,
    }

    _CALM_TOP_SQL: tuple[dict[str, object], ...] = (
        {
            "sql_id": "sql-menu-browse",
            "statement": "SELECT * FROM menu_items WHERE restaurant_id = $1 AND available",
            "load": 2.1,
        },
        {
            "sql_id": "sql-order-insert",
            "statement": "INSERT INTO orders (customer_id, restaurant_id, total_cents) VALUES ...",
            "load": 1.4,
        },
    )
    _STORM_TOP_SQL: tuple[dict[str, object], ...] = (
        {
            "sql_id": "sql-payment-update",
            "statement": "UPDATE payments SET status = $1, updated_at = now() WHERE order_id = $2",
            "load": 38.4,
        },
        {
            "sql_id": "sql-order-insert",
            "statement": "INSERT INTO orders (customer_id, restaurant_id, total_cents) VALUES ...",
            "load": 9.7,
        },
        {
            "sql_id": "sql-menu-browse",
            "statement": "SELECT * FROM menu_items WHERE restaurant_id = $1 AND available",
            "load": 4.2,
        },
    )
    _SQL_TEXT: ClassVar[dict[str, str]] = {
        "sql-payment-update": (
            "UPDATE payments SET status = $1, updated_at = now() WHERE order_id = $2"
        ),
        "sql-order-insert": (
            "INSERT INTO orders (customer_id, restaurant_id, total_cents) "
            "VALUES ($1, $2, $3) RETURNING order_id"
        ),
        "sql-menu-browse": (
            "SELECT * FROM menu_items WHERE restaurant_id = $1 AND available = true"
        ),
    }

    def __init__(self, storm_window: tuple[float, float] | None = None) -> None:
        self._storm = storm_window

    def _in_storm(self, timestamp: float) -> bool:
        return self._storm is not None and self._storm[0] <= timestamp < self._storm[1]

    def _load_at(self, timestamp: float, index: int) -> float:
        if self._storm is not None and self._in_storm(timestamp):
            progress = (timestamp - self._storm[0]) / (self._storm[1] - self._storm[0])
            # Pool saturation is fast: ramp to the ~62 AAS plateau in the
            # first 40% of the window, then hold.
            return round(26.0 + 36.0 * min(1.0, progress * 2.5), 1)
        # Calm baseline wobbles between 5.2 and 6.0 AAS, repeatably.
        return round(5.2 + 0.2 * ((index * 3) % 5), 1)

    def get_db_load(
        self, *, start: float, end: float, period_seconds: int = 60
    ) -> list[MetricPoint]:
        return [
            MetricPoint(ts, self._load_at(ts, i))
            for i, ts in enumerate(_period_grid(start, end, period_seconds))
        ]

    def get_load_by_wait_event(
        self, *, start: float, end: float, period_seconds: int = 60, top: int = 10
    ) -> dict[str, list[MetricPoint]]:
        series: dict[str, list[MetricPoint]] = {}
        for point in self.get_db_load(start=start, end=end, period_seconds=period_seconds):
            shares = self._STORM_WAITS if self._in_storm(point.timestamp) else self._CALM_WAITS
            for wait, share in shares.items():
                series.setdefault(wait, []).append(
                    MetricPoint(point.timestamp, round(point.value * share, 2))
                )
        totals = {wait: sum(p.value for p in pts) for wait, pts in series.items()}
        ranked = sorted(series, key=lambda w: totals[w], reverse=True)[:top]
        return {wait: series[wait] for wait in ranked}

    def get_top_sql(self, *, start: float, end: float, limit: int = 10) -> list[dict[str, object]]:
        stormy = self._storm is not None and start < self._storm[1] and end > self._storm[0]
        rows = self._STORM_TOP_SQL if stormy else self._CALM_TOP_SQL
        return [dict(row) for row in rows[:limit]]

    def get_sql_text(self, sql_id: str) -> str | None:
        return self._SQL_TEXT.get(sql_id)


def _to_datetime(epoch_seconds: float) -> datetime:
    return datetime.fromtimestamp(epoch_seconds, tz=UTC)


def _to_epoch(timestamp: object) -> float:
    if isinstance(timestamp, datetime):
        return timestamp.timestamp()
    if isinstance(timestamp, (int, float)):
        return float(timestamp)
    raise TypeError(f"unexpected timestamp type from AWS response: {type(timestamp)!r}")


def _parse_datapoints(datapoints: list[dict[str, Any]]) -> list[MetricPoint]:
    return [
        MetricPoint(_to_epoch(p["Timestamp"]), float(p["Value"]))
        for p in datapoints
        if p.get("Value") is not None
    ]


class AwsDatabaseInsightsAdapter:
    """Thin Performance Insights wrapper keyed by an instance's DbiResourceId."""

    def __init__(self, pi_client: Any, dbi_resource_id: str) -> None:
        self._client = pi_client
        self._dbi = dbi_resource_id

    def get_db_load(
        self, *, start: float, end: float, period_seconds: int = 60
    ) -> list[MetricPoint]:
        return self.get_metric("db.load.avg", start=start, end=end, period_seconds=period_seconds)

    def get_metric(
        self, metric: str, *, start: float, end: float, period_seconds: int = 60
    ) -> list[MetricPoint]:
        """One metric with its statistic, such as ``db.load.avg`` or the counter
        ``db.state.idle_in_transaction_max_time.max``; points without a value are left out."""
        response = self._client.get_resource_metrics(
            ServiceType="RDS",
            Identifier=self._dbi,
            MetricQueries=[{"Metric": metric}],
            StartTime=_to_datetime(start),
            EndTime=_to_datetime(end),
            PeriodInSeconds=period_seconds,
        )
        metric_list = response.get("MetricList", [])
        if not metric_list:
            return []
        return _parse_datapoints(metric_list[0].get("DataPoints", []))

    def get_load_by_wait_event(
        self, *, start: float, end: float, period_seconds: int = 60, top: int = 10
    ) -> dict[str, list[MetricPoint]]:
        response = self._client.get_resource_metrics(
            ServiceType="RDS",
            Identifier=self._dbi,
            MetricQueries=[
                {"Metric": "db.load.avg", "GroupBy": {"Group": "db.wait_event", "Limit": top}}
            ],
            StartTime=_to_datetime(start),
            EndTime=_to_datetime(end),
            PeriodInSeconds=period_seconds,
        )
        series: dict[str, list[MetricPoint]] = {}
        for entry in response.get("MetricList", []):
            dimensions = entry.get("Key", {}).get("Dimensions", {})
            wait = dimensions.get("db.wait_event.name")
            if wait is None:
                # The ungrouped overall-load series PI returns alongside the split.
                continue
            series[wait] = _parse_datapoints(entry.get("DataPoints", []))
        return series

    def get_top_sql(
        self, *, start: float, end: float, limit: int = 10, user: str | None = None
    ) -> list[dict[str, object]]:
        """The tokenized SQL with the most load; ``user`` keeps one database login's only."""
        response = self._client.describe_dimension_keys(
            ServiceType="RDS",
            Identifier=self._dbi,
            StartTime=_to_datetime(start),
            EndTime=_to_datetime(end),
            Metric="db.load.avg",
            GroupBy={"Group": "db.sql_tokenized", "Limit": limit},
            **({"Filter": {"db.user.name": user}} if user else {}),
        )
        top: list[dict[str, object]] = []
        for key in response.get("Keys", []):
            dimensions = key.get("Dimensions", {})
            top.append(
                {
                    "sql_id": dimensions.get("db.sql_tokenized.id"),
                    "statement": dimensions.get("db.sql_tokenized.statement"),
                    "load": key.get("Total"),
                }
            )
        return top

    def get_sql_text(self, sql_id: str) -> str | None:
        response = self._client.get_dimension_key_details(
            ServiceType="RDS",
            Identifier=self._dbi,
            Group="db.sql",
            GroupIdentifier=sql_id,
            RequestedDimensions=["statement"],
        )
        dimensions = response.get("Dimensions", [])
        if not dimensions:
            return None
        value = dimensions[0].get("Value")
        return str(value) if value is not None else None


def resolve_dbi_resource_id(rds_client: Any, db_instance_identifier: str) -> str:
    """Look up the Performance Insights identifier for an RDS/Aurora instance."""
    response = rds_client.describe_db_instances(DBInstanceIdentifier=db_instance_identifier)
    instances = response.get("DBInstances", [])
    if not instances or not instances[0].get("DbiResourceId"):
        raise ValueError(
            f"describe_db_instances returned no DbiResourceId for "
            f"{db_instance_identifier!r}; check the instance identifier and region"
        )
    return str(instances[0]["DbiResourceId"])


class MockCloudWatchAdapter:
    """Deterministic AWS/RDS instance metrics matching the mock PI shape."""

    # (calm, storm-plateau) values per supported metric.
    _LEVELS: ClassVar[dict[str, tuple[float, float]]] = {
        "CPUUtilization": (23.0, 68.0),
        "DatabaseConnections": (41.0, 100.0),
        "AuroraReplicaLag": (19.0, 260.0),
    }

    def __init__(self, storm_window: tuple[float, float] | None = None) -> None:
        self._storm = storm_window

    def get_metric(
        self, metric_name: str, *, start: float, end: float, period_seconds: int = 60
    ) -> list[MetricPoint]:
        if metric_name not in self._LEVELS:
            supported = ", ".join(sorted(self._LEVELS))
            raise ValueError(
                f"MockCloudWatchAdapter has no shape for {metric_name!r}; "
                f"supported metrics: {supported}"
            )
        calm, plateau = self._LEVELS[metric_name]
        points = []
        for index, ts in enumerate(_period_grid(start, end, period_seconds)):
            if self._storm is not None and self._storm[0] <= ts < self._storm[1]:
                progress = (ts - self._storm[0]) / (self._storm[1] - self._storm[0])
                value = calm + (plateau - calm) * min(1.0, progress * 2.5)
            else:
                value = calm + 0.5 * ((index * 3) % 5)
            points.append(MetricPoint(ts, round(value, 1)))
        return points


class AwsCloudWatchAdapter:
    """Thin GetMetricData wrapper over one instance's AWS/RDS metrics."""

    def __init__(self, cloudwatch_client: Any, db_instance_identifier: str) -> None:
        self._client = cloudwatch_client
        self._instance = db_instance_identifier

    def get_metric(
        self, metric_name: str, *, start: float, end: float, period_seconds: int = 60
    ) -> list[MetricPoint]:
        response = self._client.get_metric_data(
            StartTime=_to_datetime(start),
            EndTime=_to_datetime(end),
            MetricDataQueries=[
                {
                    "Id": "m0",
                    "MetricStat": {
                        "Metric": {
                            "Namespace": "AWS/RDS",
                            "MetricName": metric_name,
                            "Dimensions": [
                                {"Name": "DBInstanceIdentifier", "Value": self._instance}
                            ],
                        },
                        "Period": period_seconds,
                        "Stat": "Average",
                    },
                }
            ],
        )
        results = response.get("MetricDataResults", [])
        if not results:
            return []
        points = [
            MetricPoint(_to_epoch(ts), float(value))
            for ts, value in zip(
                results[0].get("Timestamps", []),
                results[0].get("Values", []),
                strict=True,
            )
        ]
        return sorted(points, key=lambda p: p.timestamp)
