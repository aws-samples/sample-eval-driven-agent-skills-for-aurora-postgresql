"""Telemetry provenance and adapter composition for AgentEats.

The scenario stream stays deterministic for replay.  This store owns the
separate observability boundary: it builds either the offline adapters or the
AWS Database Insights / CloudWatch adapters, exposes their current read-only
diagnostics, and supplies one truthful provenance object to every run.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Literal

from workshop_backend.config import Settings
from workshop_backend.insights import (
    AwsCloudWatchAdapter,
    AwsDatabaseInsightsAdapter,
    CloudWatchAdapter,
    DatabaseInsightsAdapter,
    MetricPoint,
    MockCloudWatchAdapter,
    MockDatabaseInsightsAdapter,
)

TelemetryMode = Literal["mock", "live"]


def _points(points: list[MetricPoint]) -> list[dict[str, float]]:
    return [{"timestamp": point.timestamp, "value": point.value} for point in points]


@dataclass(frozen=True)
class AgentEatsTelemetryStore:
    """One adapter-backed telemetry source for diagnostic inspection.

    AgentEats scenario events remain deterministic captures.  These fields
    identify the separate Aurora observability source precisely enough for the
    UI to say what is live without implying that the scripted incident metrics
    came from that cluster.
    """

    mode: TelemetryMode
    database_insights: DatabaseInsightsAdapter
    cloudwatch: CloudWatchAdapter
    writer_instance_id: str
    dbi_resource_id: str | None
    region: str = "us-east-1"
    engine: str = "aurora-postgresql"
    engine_version: str = ""

    @classmethod
    def from_settings(cls, settings: Settings) -> AgentEatsTelemetryStore:
        if settings.agenteats_telemetry_mode == "mock":
            return cls(
                mode="mock",
                database_insights=MockDatabaseInsightsAdapter(),
                cloudwatch=MockCloudWatchAdapter(),
                writer_instance_id="deterministic-scenario",
                dbi_resource_id=None,
                region=settings.aws_region,
            )

        # Live is deliberately explicit. Falling back to mock after the caller
        # asks for live telemetry would create a plausible-looking but false
        # observability surface.
        if not settings.aurora_writer_instance_id:
            raise ValueError("AGENTEATS_TELEMETRY_MODE=live requires AURORA_WRITER_INSTANCE_ID")
        try:
            import boto3
        except ImportError as exc:  # pragma: no cover - depends on install extras
            raise RuntimeError(
                "live AgentEats telemetry requires boto3; install the backend agent extra"
            ) from exc

        rds = boto3.client("rds", region_name=settings.aws_region)
        response = rds.describe_db_instances(
            DBInstanceIdentifier=settings.aurora_writer_instance_id
        )
        instances = response.get("DBInstances", [])
        if not instances:
            raise ValueError(
                "describe_db_instances returned no writer for "
                f"{settings.aurora_writer_instance_id!r}"
            )
        instance = instances[0]
        dbi = settings.aurora_writer_dbi_resource_id or instance.get("DbiResourceId")
        if not dbi:
            raise ValueError(
                "describe_db_instances returned no DbiResourceId for "
                f"{settings.aurora_writer_instance_id!r}"
            )
        return cls(
            mode="live",
            database_insights=AwsDatabaseInsightsAdapter(
                boto3.client("pi", region_name=settings.aws_region),
                dbi_resource_id=str(dbi),
            ),
            cloudwatch=AwsCloudWatchAdapter(
                boto3.client("cloudwatch", region_name=settings.aws_region),
                db_instance_identifier=settings.aurora_writer_instance_id,
            ),
            writer_instance_id=settings.aurora_writer_instance_id,
            dbi_resource_id=str(dbi),
            region=settings.aws_region,
            engine=str(instance.get("Engine", "aurora-postgresql")),
            engine_version=str(instance.get("EngineVersion", "")),
        )

    def provenance(self) -> dict[str, str]:
        """Stable metadata suitable for a run receipt and UI diagnostics."""
        return {
            "mode": self.mode,
            "source": (
                "deterministic-scenario-adapters"
                if self.mode == "mock"
                else "aws-database-insights-cloudwatch"
            ),
            "scope": "diagnostics-only",
            "region": self.region,
            "writer_instance_id": self.writer_instance_id,
            "engine": self.engine,
            "engine_version": self.engine_version,
        }

    def diagnostics(self, now: float | None = None) -> dict[str, Any]:
        """Read a short, bounded observation window through the selected adapters."""
        end = now if now is not None else time.time()
        start = end - 300
        db_load = self.database_insights.get_db_load(start=start, end=end)
        waits = self.database_insights.get_load_by_wait_event(start=start, end=end)
        return {
            **self.provenance(),
            "writer_instance_id": self.writer_instance_id,
            "dbi_resource_id": self.dbi_resource_id,
            "window": {"start": start, "end": end, "period_seconds": 60},
            "database_insights": {
                "db_load": _points(db_load),
                "waits": {name: _points(points) for name, points in waits.items()},
                "top_sql": self.database_insights.get_top_sql(start=start, end=end, limit=5),
            },
            "cloudwatch": {
                metric: _points(self.cloudwatch.get_metric(metric, start=start, end=end))
                for metric in ("CPUUtilization", "DatabaseConnections", "AuroraReplicaLag")
            },
        }
