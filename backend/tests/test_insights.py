"""The DatabaseInsights / CloudWatch adapter seam.

docs/03 §Adapters: the workshop must run with zero live AWS telemetry (mock)
and, when credentials exist, against the real Performance Insights API through
the same interface. These tests pin both sides: the mock is deterministic and
storm-shaped; the AWS side issues exactly the PI calls the IAM policy allows
(GetResourceMetrics, DescribeDimensionKeys, GetDimensionKeyDetails) against a
DbiResourceId.
"""

from __future__ import annotations

from datetime import datetime

from workshop_backend.insights import (
    AwsCloudWatchAdapter,
    AwsDatabaseInsightsAdapter,
    MetricPoint,
    MockCloudWatchAdapter,
    MockDatabaseInsightsAdapter,
    resolve_dbi_resource_id,
)

START = 1_755_000_000.0
STORM = (START + 600, START + 1_200)
END = START + 1_800


def mock_adapter() -> MockDatabaseInsightsAdapter:
    return MockDatabaseInsightsAdapter(storm_window=STORM)


class TestMockDatabaseInsights:
    def test_db_load_is_deterministic_and_on_the_period_grid(self):
        adapter = mock_adapter()
        first = adapter.get_db_load(start=START, end=END, period_seconds=60)
        second = adapter.get_db_load(start=START, end=END, period_seconds=60)
        assert first == second
        assert all(isinstance(p, MetricPoint) for p in first)
        assert [p.timestamp for p in first] == [START + i * 60 for i in range(len(first))]

    def test_db_load_spikes_inside_the_storm_window(self):
        adapter = mock_adapter()
        points = adapter.get_db_load(start=START, end=END, period_seconds=60)
        calm = [p.value for p in points if not STORM[0] <= p.timestamp < STORM[1]]
        storm = [p.value for p in points if STORM[0] <= p.timestamp < STORM[1]]
        assert storm and calm
        assert min(storm) > max(calm)

    def test_lock_waits_dominate_the_storm(self):
        adapter = mock_adapter()
        by_wait = adapter.get_load_by_wait_event(start=STORM[0], end=STORM[1])
        totals = {wait: sum(p.value for p in pts) for wait, pts in by_wait.items()}
        assert max(totals, key=lambda w: totals[w]) == "Lock:transactionid"

    def test_top_sql_and_sql_text_round_trip(self):
        adapter = mock_adapter()
        top = adapter.get_top_sql(start=STORM[0], end=STORM[1])
        assert top and top == adapter.get_top_sql(start=STORM[0], end=STORM[1])
        sql_id = top[0]["sql_id"]
        text = adapter.get_sql_text(sql_id)
        assert isinstance(text, str) and text
        assert adapter.get_sql_text("nonexistent") is None


class FakePiClient:
    def __init__(self):
        self.calls: list[tuple[str, dict]] = []

    def get_resource_metrics(self, **kwargs):
        self.calls.append(("get_resource_metrics", kwargs))
        group_by = kwargs["MetricQueries"][0].get("GroupBy")
        if group_by:
            return {
                "MetricList": [
                    {
                        "Key": {
                            "Metric": "db.load.avg",
                            "Dimensions": {"db.wait_event.name": "Lock:transactionid"},
                        },
                        "DataPoints": [{"Timestamp": datetime.fromtimestamp(START), "Value": 41.0}],
                    }
                ]
            }
        return {
            "MetricList": [
                {
                    "Key": {"Metric": "db.load.avg"},
                    "DataPoints": [
                        {"Timestamp": datetime.fromtimestamp(START), "Value": 8.0},
                        {"Timestamp": datetime.fromtimestamp(START + 60), "Value": 62.0},
                    ],
                }
            ]
        }

    def describe_dimension_keys(self, **kwargs):
        self.calls.append(("describe_dimension_keys", kwargs))
        return {
            "Keys": [
                {
                    "Dimensions": {
                        "db.sql_tokenized.id": "sql-abc",
                        "db.sql_tokenized.statement": "UPDATE payments SET ...",
                    },
                    "Total": 38.4,
                }
            ]
        }

    def get_dimension_key_details(self, **kwargs):
        self.calls.append(("get_dimension_key_details", kwargs))
        return {"Dimensions": [{"Value": "UPDATE payments SET status = $1 WHERE order_id = $2"}]}


class TestAwsDatabaseInsights:
    def test_db_load_issues_get_resource_metrics_for_the_dbi(self):
        client = FakePiClient()
        adapter = AwsDatabaseInsightsAdapter(client, dbi_resource_id="db-ABC123")
        points = adapter.get_db_load(start=START, end=END, period_seconds=60)
        name, kwargs = client.calls[0]
        assert name == "get_resource_metrics"
        assert kwargs["ServiceType"] == "RDS"
        assert kwargs["Identifier"] == "db-ABC123"
        assert kwargs["MetricQueries"][0]["Metric"] == "db.load.avg"
        assert kwargs["PeriodInSeconds"] == 60
        assert points == [MetricPoint(START, 8.0), MetricPoint(START + 60, 62.0)]

    def test_load_by_wait_event_groups_on_db_wait_event(self):
        client = FakePiClient()
        adapter = AwsDatabaseInsightsAdapter(client, dbi_resource_id="db-ABC123")
        by_wait = adapter.get_load_by_wait_event(start=START, end=END)
        _, kwargs = client.calls[0]
        assert kwargs["MetricQueries"][0]["GroupBy"]["Group"] == "db.wait_event"
        assert by_wait == {"Lock:transactionid": [MetricPoint(START, 41.0)]}

    def test_top_sql_uses_describe_dimension_keys(self):
        client = FakePiClient()
        adapter = AwsDatabaseInsightsAdapter(client, dbi_resource_id="db-ABC123")
        top = adapter.get_top_sql(start=START, end=END, limit=5)
        name, kwargs = client.calls[0]
        assert name == "describe_dimension_keys"
        assert kwargs["GroupBy"] == {"Group": "db.sql_tokenized", "Limit": 5}
        assert top == [{"sql_id": "sql-abc", "statement": "UPDATE payments SET ...", "load": 38.4}]

    def test_a_counter_metric_is_read_by_its_name_and_statistic(self):
        client = FakePiClient()
        adapter = AwsDatabaseInsightsAdapter(client, dbi_resource_id="db-ABC123")
        points = adapter.get_metric(
            "db.state.idle_in_transaction_max_time.max", start=START, end=END, period_seconds=1
        )
        _, kwargs = client.calls[0]
        assert kwargs["MetricQueries"] == [{"Metric": "db.state.idle_in_transaction_max_time.max"}]
        assert kwargs["PeriodInSeconds"] == 1
        assert points == [MetricPoint(START, 8.0), MetricPoint(START + 60, 62.0)]

    def test_top_sql_can_keep_one_logins_statements(self):
        client = FakePiClient()
        adapter = AwsDatabaseInsightsAdapter(client, dbi_resource_id="db-ABC123")
        adapter.get_top_sql(start=START, end=END, limit=5, user="agenteats_live_reader")
        adapter.get_top_sql(start=START, end=END, limit=5)
        assert client.calls[0][1]["Filter"] == {"db.user.name": "agenteats_live_reader"}
        assert "Filter" not in client.calls[1][1]

    def test_sql_text_uses_get_dimension_key_details(self):
        client = FakePiClient()
        adapter = AwsDatabaseInsightsAdapter(client, dbi_resource_id="db-ABC123")
        text = adapter.get_sql_text("sql-abc")
        name, kwargs = client.calls[0]
        assert name == "get_dimension_key_details"
        assert kwargs["Group"] == "db.sql"
        assert kwargs["GroupIdentifier"] == "sql-abc"
        assert text == "UPDATE payments SET status = $1 WHERE order_id = $2"


class FakeRdsClient:
    def describe_db_instances(self, **kwargs):
        self.kwargs = kwargs
        return {"DBInstances": [{"DbiResourceId": "db-ABC123XYZ"}]}


def test_resolve_dbi_resource_id_reads_describe_db_instances():
    client = FakeRdsClient()
    assert resolve_dbi_resource_id(client, "agenteats-cluster-instance-1") == "db-ABC123XYZ"
    assert client.kwargs == {"DBInstanceIdentifier": "agenteats-cluster-instance-1"}


class FakeCloudWatchClient:
    def get_metric_data(self, **kwargs):
        self.kwargs = kwargs
        return {
            "MetricDataResults": [
                {
                    "Timestamps": [datetime.fromtimestamp(START)],
                    "Values": [71.0],
                }
            ]
        }


class TestCloudWatchAdapters:
    def test_mock_is_deterministic(self):
        adapter = MockCloudWatchAdapter(storm_window=STORM)
        first = adapter.get_metric("DatabaseConnections", start=START, end=END)
        assert first == adapter.get_metric("DatabaseConnections", start=START, end=END)
        assert first, "the mock must produce believable points without AWS"

    def test_aws_adapter_queries_rds_namespace_for_the_instance(self):
        client = FakeCloudWatchClient()
        adapter = AwsCloudWatchAdapter(client, db_instance_identifier="agenteats-1")
        points = adapter.get_metric("CPUUtilization", start=START, end=END)
        queries = client.kwargs["MetricDataQueries"]
        metric = queries[0]["MetricStat"]["Metric"]
        assert metric["Namespace"] == "AWS/RDS"
        assert metric["MetricName"] == "CPUUtilization"
        assert metric["Dimensions"] == [{"Name": "DBInstanceIdentifier", "Value": "agenteats-1"}]
        assert points == [MetricPoint(START, 71.0)]
