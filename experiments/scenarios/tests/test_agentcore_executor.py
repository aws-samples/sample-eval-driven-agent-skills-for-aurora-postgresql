"""The executor Lambda trusts the registry and the live backend, never the caller."""

import importlib.util
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "executor_handler", ROOT / "agents/agentcore-executor/handler.py"
)
handler = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(handler)
sys.path.insert(0, str(ROOT / "workshop/live"))
import week_registry  # noqa: E402

NOW = datetime(2026, 9, 26, 18, 45, tzinfo=UTC)
START = "2026-09-26 18:40:00+00"
ISSUED = "2026-09-26 18:45:00.123456+00"
EXPIRES = "2026-09-26 18:45:30.123456+00"


def registry(**overrides):
    row = {
        "run_id": "friday-1",
        "worker_run": "settlement-17",
        "owner": "settlement",
        "interruption": "checkpoint",
        "lifecycle": "active",
        "registry_version": 7,
        "restart_count": 2,
        "backend_pid": 4127,
        "backend_start": START,
    }
    row.update(overrides)
    return row


def live(**overrides):
    row = {
        "pid": 4127,
        "backend_start": START,
        "application_name": "payout-job:weekly",
        "state": "idle in transaction",
        "observed_at": NOW.isoformat(),
    }
    row.update(overrides)
    return row


def event(**overrides):
    body = {
        "run_id": "friday-1",
        "worker_run": "settlement-17",
        "owner": "settlement",
        "backend_pid": 4127,
        "backend_start": START,
        "registry_version": 7,
        "restart_count": 2,
        "nonce": "n-1",
    }
    body.update(overrides)
    return body


def test_allow_binds_the_record_to_the_registry_not_the_claims():
    result = handler.evaluate("request_checkpoint", event(owner="settlement"), registry(), live())
    assert result["decision"] == "ALLOW"
    record = result["authorization"]
    assert record["action"] == "request_checkpoint"
    assert record["owner"] == "settlement"
    assert record["backend_pid"] == 4127 and record["backend_start"] == START
    assert record["registry_version"] == 7 and record["restart_count"] == 2
    assert len(record["authorization_id"]) >= 16
    # The Lambda's clock never stamps a record; the database does on insert.
    assert set(record) == set(handler.INSERT_COLUMNS)


@pytest.mark.parametrize(
    ("tool", "reg", "reason"),
    [
        ("terminate_backend", registry(), "owner settlement is not eta"),
        (
            "request_checkpoint",
            registry(owner="eta", interruption="permitted"),
            "owner eta is not settlement",
        ),
        ("request_checkpoint", registry(interruption="permitted"), "interruption"),
        ("request_checkpoint", registry(lifecycle="retired"), "lifecycle"),
        ("request_checkpoint", registry(registry_version=8), "registry_version"),
        ("request_checkpoint", registry(restart_count=3), "restart_count"),
        ("request_checkpoint", None, "no registry row"),
    ],
)
def test_registry_mismatch_denies(tool, reg, reason):
    result = handler.evaluate(tool, event(), reg, live())
    assert result["decision"] == "DENY"
    assert result["registry_matches"] is False
    assert reason.split()[0] in result["reason"]


def test_spoofed_owner_claim_cannot_flip_the_decision():
    # The caller claims eta so the Cedar pair for terminate_backend would match;
    # the registry says settlement, so the Lambda denies.
    result = handler.evaluate("terminate_backend", event(owner="eta"), registry(), live())
    assert result["decision"] == "DENY"


@pytest.mark.parametrize(
    "live_row",
    [None, live(pid=9999), live(backend_start="2026-09-26 18:41:00+00")],
)
def test_changed_or_missing_identity_is_not_fresh(live_row):
    result = handler.evaluate("request_checkpoint", event(), registry(), live_row)
    assert result["decision"] == "DENY"
    assert result["fresh"] is False


def test_unknown_tool_denies():
    result = handler.evaluate("drop_slot", event(), registry(), live())
    assert result["decision"] == "DENY" and "tool" in result["reason"]


class FakeApi:
    def __init__(self, registry_row, live_row, fail=False):
        self._registry, self._live, self.fail = registry_row, live_row, fail
        self.inserted = []
        self.lookups = []

    def registry_row(self, run_id, worker_run):
        self.lookups.append(("registry", run_id, worker_run))
        if self.fail:
            raise RuntimeError("Data API unavailable")
        return self._registry

    def live_row(self, pid):
        self.lookups.append(("live", pid))
        return self._live

    def insert_authorization(self, record, ttl_seconds):
        self.inserted.append((record, ttl_seconds))
        return {**record, "issued_at": ISSUED, "expires_at": EXPIRES, "consumed_at": None}


def context_for(tool):
    return SimpleNamespace(
        client_context=SimpleNamespace(
            custom={"bedrockAgentCoreToolName": f"AgentEatsExecutor___{tool}"}
        )
    )


def test_handler_inserts_exactly_one_record_on_allow(monkeypatch):
    api = FakeApi(registry(), live())
    monkeypatch.setattr(handler, "data_api", lambda: api)
    payload = handler.lambda_handler(event(), context_for("request_checkpoint"))
    assert payload["decision"] == "ALLOW"
    assert len(api.inserted) == 1
    inserted, ttl_seconds = api.inserted[0]
    assert ttl_seconds == handler.TTL_SECONDS == 30
    assert inserted["authorization_id"] == payload["authorization"]["authorization_id"]
    # The payload carries the row as the database stamped it, not the Lambda's clock.
    assert payload["authorization"]["issued_at"] == ISSUED
    assert payload["authorization"]["expires_at"] == EXPIRES
    assert payload["authorization"]["consumed_at"] is None


def test_the_runtime_binding_arguments_are_what_the_handler_allows(monkeypatch):
    # The runtime sends exactly Binding.as_arguments(nonce); the handler must read the
    # same keys, so a rename on either side fails here rather than in the dev proof.
    binding = week_registry.Binding.from_rows(registry(), live())
    api = FakeApi(registry(), live())
    monkeypatch.setattr(handler, "data_api", lambda: api)
    payload = handler.lambda_handler(binding.as_arguments("n-1"), context_for("request_checkpoint"))
    assert payload["decision"] == "ALLOW", payload
    assert api.lookups == [("registry", "friday-1", "settlement-17"), ("live", 4127)]
    assert len(api.inserted) == 1


def test_handler_inserts_nothing_on_deny(monkeypatch):
    api = FakeApi(registry(), live())
    monkeypatch.setattr(handler, "data_api", lambda: api)
    payload = handler.lambda_handler(event(), context_for("terminate_backend"))
    assert payload["decision"] == "DENY" and api.inserted == []
    assert payload["unverifiable"] is False


def test_handler_turns_data_api_failure_into_unverifiable_deny(monkeypatch):
    api = FakeApi(registry(), live(), fail=True)
    monkeypatch.setattr(handler, "data_api", lambda: api)
    payload = handler.lambda_handler(event(), context_for("request_checkpoint"))
    assert payload["decision"] == "DENY" and payload["reason"].startswith("UNVERIFIABLE")
    assert payload["unverifiable"] is True
    assert api.inserted == []


def test_data_api_parameters_are_typed(monkeypatch):
    calls = []

    class Client:
        def execute_statement(self, **kwargs):
            calls.append(kwargs)
            return {"records": [], "columnMetadata": []}

    api = handler.DataApi("arn:cluster", "arn:secret", "workshop", client=Client())
    assert api.registry_row("friday-1", "settlement-17") is None
    assert calls[0]["parameters"] == [
        {"name": "run_id", "value": {"stringValue": "friday-1"}},
        {"name": "worker_run", "value": {"stringValue": "settlement-17"}},
    ]
    api.live_row(4127)
    assert calls[1]["parameters"] == [{"name": "pid", "value": {"longValue": 4127}}]
    assert json.dumps(calls[1]["sql"])  # serialisable, no f-string interpolation of values


class RecordingClient:
    def __init__(self, formatted=None):
        self.calls = []
        self.formatted = formatted

    def execute_statement(self, **kwargs):
        self.calls.append(kwargs)
        return {"formattedRecords": self.formatted} if self.formatted is not None else {}


def test_insert_authorization_stamps_on_the_database_clock_and_binds_the_ttl():
    client = RecordingClient(json.dumps([{"issued_at": ISSUED, "expires_at": EXPIRES}]))
    api = handler.DataApi("arn:cluster", "arn:secret", "workshop", client=client)
    record = handler.evaluate("request_checkpoint", event(), registry(), live())["authorization"]
    stored = api.insert_authorization(record, 30)

    assert len(client.calls) == 1
    call = client.calls[0]
    sql = call["sql"]
    assert call["formatRecordsAs"] == "JSON"
    assert "clock_timestamp()" in sql
    assert "make_interval(secs => :ttl)" in sql
    assert "AS MATERIALIZED" in sql  # one clock read shared by issued_at and expires_at
    assert "CAST(:backend_start AS timestamptz)" in sql
    assert ":issued_at" not in sql and ":expires_at" not in sql
    assert "RETURNING" not in sql  # RETURNING needs SELECT; the login holds INSERT only

    parameters = call["parameters"]
    assert all("typeHint" not in parameter for parameter in parameters)
    by_name = {parameter["name"]: parameter for parameter in parameters}
    assert by_name["ttl"]["value"] == {"longValue": 30}
    assert by_name["backend_start"]["value"]["stringValue"] == START
    assert by_name["backend_pid"]["value"] == {"longValue": 4127}
    assert by_name["registry_version"]["value"] == {"longValue": 7}
    assert by_name["restart_count"]["value"] == {"longValue": 2}
    assert [parameter["name"] for parameter in parameters] == [*handler.INSERT_COLUMNS, "ttl"]

    assert stored == {**record, "issued_at": ISSUED, "expires_at": EXPIRES, "consumed_at": None}


@pytest.mark.parametrize("formatted", [None, "[]"], ids=["no-result-set", "no-row"])
def test_insert_without_a_stamp_row_is_an_error_not_an_allow(formatted):
    api = handler.DataApi(
        "arn:cluster", "arn:secret", "workshop", client=RecordingClient(formatted)
    )
    record = handler.evaluate("request_checkpoint", event(), registry(), live())["authorization"]
    with pytest.raises(RuntimeError, match="stamp rows"):
        api.insert_authorization(record, 30)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, 30), ("1", 1), ("45", 45), ("60", 60), ("0", 30), ("61", 30), ("-5", 30), ("x", 30)],
)
def test_ttl_is_clamped_to_one_through_sixty_seconds(raw, expected, capsys):
    assert handler.clamp_ttl(raw) == expected
    logged = capsys.readouterr().err
    if raw is not None and str(expected) != raw:
        assert "AUTHORIZATION_TTL_SECONDS" in logged and "using 30" in logged
    else:
        assert logged == ""
