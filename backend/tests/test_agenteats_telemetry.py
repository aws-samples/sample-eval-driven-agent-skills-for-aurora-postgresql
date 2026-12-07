"""AgentEats telemetry store: explicit mock/live provenance over adapter seams."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from workshop_backend.agenteats_telemetry import AgentEatsTelemetryStore
from workshop_backend.config import Settings
from workshop_backend.insights import MockCloudWatchAdapter, MockDatabaseInsightsAdapter


def test_mock_mode_exposes_adapter_backed_diagnostics_without_aws() -> None:
    store = AgentEatsTelemetryStore.from_settings(Settings(agenteats_telemetry_mode="mock"))

    assert store.provenance() == {
        "mode": "mock",
        "source": "deterministic-scenario-adapters",
        "scope": "diagnostics-only",
        "region": "us-east-1",
        "writer_instance_id": "deterministic-scenario",
        "engine": "aurora-postgresql",
        "engine_version": "",
    }
    diagnostics = store.diagnostics(now=1_755_000_000.0)
    assert diagnostics["writer_instance_id"] == "deterministic-scenario"
    assert diagnostics["database_insights"]["db_load"]
    assert diagnostics["database_insights"]["top_sql"]
    assert diagnostics["cloudwatch"]["CPUUtilization"]
    assert diagnostics["cloudwatch"]["DatabaseConnections"]
    assert diagnostics["cloudwatch"]["AuroraReplicaLag"]


def test_live_mode_requires_a_writer_instance_before_it_can_claim_live() -> None:
    with pytest.raises(ValueError, match="AURORA_WRITER_INSTANCE_ID"):
        AgentEatsTelemetryStore.from_settings(Settings(agenteats_telemetry_mode="live"))


def test_live_mode_records_the_resolved_aurora_identity(monkeypatch) -> None:
    class FakeRds:
        def describe_db_instances(self, **kwargs):
            assert kwargs == {"DBInstanceIdentifier": "agenteats-writer-1"}
            return {
                "DBInstances": [
                    {
                        "DbiResourceId": "db-ABC123",
                        "Engine": "aurora-postgresql",
                        "EngineVersion": "17.9",
                    }
                ]
            }

    clients = {
        "rds": FakeRds(),
        "pi": object(),
        "cloudwatch": object(),
    }
    fake_boto3 = SimpleNamespace(
        client=lambda service, region_name: clients[service],
    )
    monkeypatch.setitem(sys.modules, "boto3", fake_boto3)

    store = AgentEatsTelemetryStore.from_settings(
        Settings(
            agenteats_telemetry_mode="live",
            aurora_writer_instance_id="agenteats-writer-1",
            aws_region="us-east-1",
        )
    )

    assert store.provenance() == {
        "mode": "live",
        "source": "aws-database-insights-cloudwatch",
        "scope": "diagnostics-only",
        "region": "us-east-1",
        "writer_instance_id": "agenteats-writer-1",
        "engine": "aurora-postgresql",
        "engine_version": "17.9",
    }


def test_store_accepts_injected_adapter_boundaries_for_live_contract_tests() -> None:
    store = AgentEatsTelemetryStore(
        mode="live",
        database_insights=MockDatabaseInsightsAdapter(),
        cloudwatch=MockCloudWatchAdapter(),
        writer_instance_id="agenteats-writer-1",
        dbi_resource_id="db-ABC123",
    )

    assert store.provenance() == {
        "mode": "live",
        "source": "aws-database-insights-cloudwatch",
        "scope": "diagnostics-only",
        "region": "us-east-1",
        "writer_instance_id": "agenteats-writer-1",
        "engine": "aurora-postgresql",
        "engine_version": "",
    }
    assert store.diagnostics(now=1_755_000_000.0)["dbi_resource_id"] == "db-ABC123"
