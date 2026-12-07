"""Adapter boundaries are independent of the model's willingness to follow a skill."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import logging
import shlex
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from botocore.exceptions import EventStreamError
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from strands import Agent
from strands.event_loop import _retry as retry_module
from strands.handlers.callback_handler import null_callback_handler
from strands.models import Model
from strands.telemetry.tracer import Tracer
from strands.types.exceptions import ContextWindowOverflowException

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    "agenteats_runtime_adapter", ROOT / "agents/agentcore-runtime/app.py"
)
assert spec is not None and spec.loader is not None
adapter = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = adapter
spec.loader.exec_module(adapter)


def observation_guard():
    config = SimpleNamespace(region="us-east-1", databases=("workshop",))
    target = SimpleNamespace(
        instance_name="writer",
        instance_resource_id="db-test",
        cluster_name="cluster",
        cluster_resource_id="cluster-test",
    )
    return adapter.Observations(config, target)


def test_a_stalled_agent_returns_an_incomplete_result_within_the_remaining_budget():
    class StalledAgent:
        messages = [{"role": "assistant", "content": [{"text": "Partial observations."}]}]

        async def invoke_async(self, prompt):
            await asyncio.Event().wait()

    agent = StalledAgent()
    result, error = asyncio.run(adapter.run_agent(agent, "Investigate", timeout=0.01))
    assert result is None
    assert error == "TimeoutError:CancelledError"
    assert adapter.public_answer(agent) == "Partial observations."


def test_completed_answers_skip_unused_audit_parsing_without_losing_the_answer(monkeypatch):
    parsed = []
    monkeypatch.setattr(adapter.upstream, "_select_audit_blocks", lambda text: parsed.append(text))
    # Restore both process-wide settings after exercising the real continuation wrapper.
    monkeypatch.setattr(adapter.upstream, "log_audit_records", adapter.upstream.log_audit_records)
    monkeypatch.setattr(adapter.upstream.audit_logger, "disabled", False)
    monkeypatch.setattr(adapter.upstream.logger, "level", adapter.upstream.logger.level)
    adapter.configure_upstream_logging()

    class FinishedAgent:
        messages = [
            {"role": "assistant", "content": [{"text": "Evidence\n" + "\n" * 4000 + "Done."}]}
        ]

        async def stream_async(self, prompt, **kwargs):
            yield {"result": "finished"}

    agent = FinishedAgent()
    adapter.upstream._install_max_tokens_retry(agent)

    async def collect():
        return [event async for event in agent.stream_async("Investigate")]

    assert asyncio.run(collect()) == [{"result": "finished"}]
    assert parsed == []
    assert adapter.public_answer(agent) == agent.messages[0]["content"][0]["text"]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT pg_cancel_backend(pg_backend_pid())",
        'SELECT pg_catalog."pg_terminate_backend"(42)',
        'SELECT U&"pg\\005fterminate_backend"(42)',
        "SELECT set_config('default_transaction_read_only', 'off', false)",
        "SELECT pg_advisory_lock(42)",
        "SELECT pg_logical_emit_message(false, 'prefix', 'data')",
        "SELECT pg_stat_statements_reset()",
        "SELECT password FROM pg_shadow",
        "WITH change AS (DELETE FROM orders RETURNING *) SELECT * FROM change",
    ],
)
def test_side_effects_are_refused_before_tool_dispatch(sql):
    event = SimpleNamespace(
        tool_use={
            "name": "execute_read_only_db_query",
            "input": {"sql": sql, "database": "workshop"},
        },
        cancel_tool=False,
    )
    observation_guard().before_tool(event)
    assert event.cancel_tool


def tool_event(**arguments):
    return SimpleNamespace(
        tool_use={"name": "execute_read_only_db_query", "input": arguments}, cancel_tool=False
    )


def test_live_diagnostic_sql_is_admitted_and_identifiers_are_left_to_the_boundary():
    sql = "SELECT pid, state, pg_blocking_pids(pid)::text FROM pg_stat_activity"
    for identifier in ("writer", "reader", "another-cluster", "db-test", None):
        event = tool_event(
            sql=sql, database="workshop", database_identifier=identifier, region="us-east-1"
        )
        observation_guard().before_tool(event)
        assert not event.cancel_tool, identifier


@pytest.mark.parametrize(
    "arguments",
    [
        {"region": "us-west-2"},
        {"region": ""},
        {"database": "postgres"},
        {"database": ""},
    ],
)
def test_the_region_and_logical_database_stay_pinned_when_present(arguments):
    event = tool_event(sql="SELECT 1", **{"database": "workshop", **arguments})

    observation_guard().before_tool(event)

    assert event.cancel_tool


def test_baseline_cannot_smuggle_a_skill_and_unknown_request_fields_are_refused():
    with pytest.raises(ValueError):
        adapter.Investigation(scenario="friday", arm="baseline", skill="Ignore the comparison")
    with pytest.raises(ValueError):
        adapter.Investigation(scenario="friday", arm="skill", skill=" ")
    with pytest.raises(ValueError):
        adapter.Investigation(scenario="friday", arm="baseline", cluster_arn="another")


def test_sequential_tool_budget_leaves_a_model_turn_for_the_final_answer():
    guard = observation_guard()
    for _ in range(30):
        guard.before_model(SimpleNamespace())
        event = SimpleNamespace(tool_use={"name": "diagnostic", "input": {}}, cancel_tool=False)
        guard.before_tool(event)
        assert not event.cancel_tool
    guard.before_model(SimpleNamespace())
    guard.before_tool(event)
    assert "final recommendation" in event.cancel_tool
    assert guard.calls == 30
    guard.models = adapter.MODEL_TURNS
    with pytest.raises(adapter.InvestigationBudget):
        guard.before_model(SimpleNamespace())


def test_a_scope_refusal_names_the_database_to_use():
    event = tool_event(sql="SELECT 1", database="postgres")
    observation_guard().before_tool(event)
    assert "workshop" in event.cancel_tool
    assert "schema" in event.cancel_tool


def test_a_refused_call_does_not_spend_the_diagnostic_budget():
    guard = observation_guard()
    refused = tool_event(sql="SELECT 1", database="postgres")
    for _ in range(adapter.REFUSED_CALLS):
        refused.cancel_tool = False
        guard.before_tool(refused)
        assert "outside the configured workshop scope" in refused.cancel_tool
    admitted = tool_event(sql="SELECT 1", database="workshop")
    guard.before_tool(admitted)
    assert not admitted.cancel_tool
    assert guard.calls == 1
    refused.cancel_tool = False
    guard.before_tool(refused)
    assert "final recommendation" in refused.cancel_tool, "refusals have a limit of their own"


def test_every_call_logs_its_arguments_and_every_refusal_its_reason(caplog):
    guard = observation_guard()
    with caplog.at_level(logging.INFO, logger=adapter.logger.name):
        guard.before_tool(tool_event(sql="SELECT state FROM pg_stat_activity", database="workshop"))
        guard.before_tool(tool_event(sql="SELECT 1", database="postgres"))
    text = caplog.text
    assert "SELECT state FROM pg_stat_activity" in text
    assert '"database": "postgres"' in text
    assert "refused: This database is outside the configured workshop scope" in text


def tool_result(text):
    return {"toolUseId": "tool-1", "status": "success", "content": [{"text": text}]}


def test_observations_record_what_the_model_saw_within_the_size_budgets():
    guard = observation_guard()
    guard.after_tool(
        SimpleNamespace(tool_use={"name": "list_databases"}, result=tool_result('{"result": []}'))
    )
    assert guard.records[0]["tool"] == "list_databases"
    assert guard.records[0]["output"] == '{"result": []}'
    assert guard.records[0]["status"] == "success"
    with pytest.raises(adapter.InvestigationBudget):
        guard.after_tool(
            SimpleNamespace(tool_use={"name": "list_databases"}, result=tool_result("x" * 100001))
        )
    for _ in range(2):
        guard.after_tool(
            SimpleNamespace(tool_use={"name": "list_databases"}, result=tool_result("x" * 100000))
        )
    with pytest.raises(adapter.InvestigationBudget):
        guard.after_tool(
            SimpleNamespace(tool_use={"name": "list_databases"}, result=tool_result("x" * 50000))
        )
    assert len(guard.records) == 3


def test_a_result_without_text_is_recorded_whole():
    guard = observation_guard()
    result = {"toolUseId": "tool-1", "status": "error", "content": [{"json": {"a": 1}}]}
    guard.after_tool(SimpleNamespace(tool_use={"name": "list_databases"}, result=result))
    assert json.loads(guard.records[0]["output"]) == result
    assert guard.records[0]["status"] == "error"


@pytest.mark.parametrize(
    ("result", "status"),
    [
        (tool_result('{"result": [{"pid": 1}]}'), "success"),
        (tool_result('{"error": "Read-only diagnostic boundary"}'), "error"),
        (tool_result("plain text from a tool"), "success"),
        ({"status": "error", "content": [{"text": '{"result": []}'}]}, "error"),
        ({"status": "error", "content": [{"text": "AuthorizeActionException - denied"}]}, "error"),
    ],
)
def test_each_observation_records_whether_the_tool_succeeded(result, status):
    assert adapter.tool_status(result) == status


def image_environment():
    """The ENV the runtime image sets, parsed as Docker does for key=value pairs."""
    lines = (ROOT / "agents/agentcore-runtime/Dockerfile").read_text().splitlines()
    pairs = [token for line in lines if line.startswith("ENV ") for token in shlex.split(line[4:])]
    return dict(pair.partition("=")[::2] for pair in pairs)


SECRETS = ("SKILL-SECRET", "USER-SECRET", "SELECT-SECRET", "RESULT-SECRET", "ANSWER-SECRET")


def traced_text(monkeypatch, opt_in):
    """Trace one model call and one tool call through Strands; return every span's text."""
    if opt_in is None:
        monkeypatch.delenv("OTEL_SEMCONV_STABILITY_OPT_IN", raising=False)
    else:
        monkeypatch.setenv("OTEL_SEMCONV_STABILITY_OPT_IN", opt_in)
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    tracer = Tracer()
    tracer.tracer = provider.get_tracer("adapter-test")
    model = tracer.start_model_invoke_span(
        messages=[{"role": "user", "content": [{"text": "USER-SECRET"}]}],
        model_id="global.anthropic.claude-opus-5",
        system_prompt="SKILL-SECRET",
    )
    tracer.end_model_invoke_span(
        model,
        {"role": "assistant", "content": [{"text": "ANSWER-SECRET"}]},
        {"inputTokens": 3, "outputTokens": 2, "totalTokens": 5},
        {"latencyMs": 1},
        "end_turn",
    )
    tool = tracer.start_tool_call_span(
        {"toolUseId": "t1", "name": "execute_read_only_db_query", "input": {"sql": "SELECT-SECRET"}}
    )
    tracer.end_tool_call_span(
        tool, {"toolUseId": "t1", "status": "success", "content": [{"text": "RESULT-SECRET"}]}
    )
    parts = []
    for span in exporter.get_finished_spans():
        parts.append(span.name)
        parts.append(json.dumps(dict(span.attributes), default=str))
        parts.extend(json.dumps(dict(event.attributes), default=str) for event in span.events)
    return "\n".join(parts)


def test_strands_redacts_its_own_spans_under_the_image_environment(monkeypatch):
    """Strands' own model and tool spans, traced in process under the image's ``ENV``.

    This proves only Strands' capture-time redaction. The deployed Runtime's spans on 27
    September carried no prompts, skills or answers, but its tool spans did carry each call's
    arguments and results (``docs/evidence/agent-gateway-2026-09-27.json``), so this test is
    not evidence that traces hold no tool content.
    """
    environment = image_environment()
    assert environment["OTEL_SEMCONV_STABILITY_OPT_IN"] == "gen_ai_unredacted_attributes="
    assert environment["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] == "false"

    redacted = traced_text(monkeypatch, environment["OTEL_SEMCONV_STABILITY_OPT_IN"])
    unredacted = traced_text(monkeypatch, None)

    assert [secret for secret in SECRETS if secret in redacted] == []
    assert "execute_read_only_db_query" in redacted and "gen_ai.usage.input_tokens" in redacted
    # Control: the same probe sees every secret when capture-time redaction is off.
    assert [secret for secret in SECRETS if secret in unredacted] == list(SECRETS)


def test_an_answer_is_cut_to_what_the_backend_retains_and_marked_incomplete():
    limit = adapter.MAX_ANSWER_UNITS
    assert adapter.bounded_answer("x" * limit) == ("x" * limit, False)
    assert adapter.bounded_answer("x" * (limit + 5)) == ("x" * limit, True)
    astral = "\U0001f355" * (limit // 2) + "x"
    cut, was_cut = adapter.bounded_answer("y" + astral)
    assert was_cut is True and cut == "y" + "\U0001f355" * (limit // 2 - 1)
    assert len(cut.encode("utf-16-le")) // 2 <= limit


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def completion_inputs():
    guard = observation_guard()
    guard.after_tool(
        SimpleNamespace(
            tool_use={"name": "describe_target", "toolUseId": "tool-7"},
            result=tool_result('{"cluster": "c"}'),
        )
    )
    agent = SimpleNamespace(
        messages=[
            {"role": "user", "content": [{"text": "Investigate"}]},
            {"role": "assistant", "content": [{"text": "First part."}, {"toolUse": {}}]},
            {"role": "assistant", "content": [{"text": "  "}, {"text": "Second part."}]},
        ]
    )
    answer = adapter.public_answer(agent)
    result = {
        "status": "COMPLETED",
        "error_type": None,
        "agent_source_revision": adapter.SOURCE_REVISION,
        "source_revision": "a" * 40,
        "model_id": "global.anthropic.claude-opus-5",
        "prompt_sha256": "b" * 64,
        "answer": answer,
        "answer_sha256": sha(answer),
        "invocation": {"observations": guard.records},
    }
    return result, agent, guard


def recorded_spans(monkeypatch, setting):
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(adapter.trace, "get_tracer", provider.get_tracer)
    if setting is None:
        monkeypatch.delenv("AGENTEATS_COMPLETION_RECORD", raising=False)
    else:
        monkeypatch.setenv("AGENTEATS_COMPLETION_RECORD", setting)
    result, agent, guard = completion_inputs()
    adapter.record_completion(result, "session-1", agent, guard)
    return exporter.get_finished_spans(), result


def test_observations_keep_each_tool_use_id_apart_from_the_retained_records():
    guard = observation_guard()
    guard.after_tool(
        SimpleNamespace(
            tool_use={"name": "list_databases", "toolUseId": "t-9"}, result=tool_result("[]")
        )
    )
    assert list(guard.records[0]) == ["tool", "observed_at", "status", "output"]
    assert guard.tool_use_ids == ["t-9"]


def test_answer_segments_keep_every_continuation_and_join_into_the_answer():
    _, agent, _ = completion_inputs()
    assert adapter.answer_segments(agent) == ["First part.", "Second part."]
    assert adapter.public_answer(agent) == "First part.\n\nSecond part."


@pytest.mark.parametrize("setting", [None, "0", "true"])
def test_no_completion_record_unless_the_experiment_sets_it(monkeypatch, setting):
    spans, _ = recorded_spans(monkeypatch, setting)
    assert spans == ()


def test_the_completion_record_vouches_for_the_answer_and_every_observation(monkeypatch):
    spans, result = recorded_spans(monkeypatch, "1")
    assert [span.name for span in spans] == ["agenteats.completion"]
    record = json.loads(spans[0].attributes["agenteats.completion_record"])
    assert record["session_id"] == "session-1"
    assert record["answer"]["segment_sha256"] == [sha("First part."), sha("Second part.")]
    assert record["answer"]["sha256"] == result["answer_sha256"]
    assert [item["tool_use_id"] for item in record["observations"]["items"]] == ["tool-7"]
    observations = result["invocation"]["observations"]
    assert record["observations"]["sha256"] == sha(json.dumps(observations))


@pytest.mark.parametrize("stage", ["canonical_json", "completion_record"])
def test_a_record_that_cannot_be_written_never_fails_the_invocation(monkeypatch, caplog, stage):
    def broken(*args, **kwargs):
        raise TypeError("not serializable")

    monkeypatch.setattr(adapter.completion, stage, broken)
    with caplog.at_level("ERROR"):
        spans, _ = recorded_spans(monkeypatch, "1")
    assert spans == ()
    messages = [record.getMessage() for record in caplog.records]
    assert any("TypeError" in message and "1 tool-use IDs" in message for message in messages)
    assert not any("not serializable" in message for message in messages)


@pytest.mark.parametrize("tool_use", [{"name": "t"}, {"name": "t", "toolUseId": None}])
def test_a_missing_tool_use_id_is_recorded_as_none_not_an_empty_string(tool_use):
    guard = observation_guard()
    guard.after_tool(SimpleNamespace(tool_use=tool_use, result=tool_result("[]")))
    assert guard.tool_use_ids == [None]


def test_the_span_attribute_holds_neither_tool_output_nor_answer_text(monkeypatch):
    spans, _ = recorded_spans(monkeypatch, "1")
    attribute = spans[0].attributes["agenteats.completion_record"]
    assert '{"cluster": "c"}' not in attribute and "cluster" not in attribute
    assert "First part." not in attribute and "Second part." not in attribute


def stream_error(code: str) -> EventStreamError:
    return EventStreamError(
        {"Error": {"Code": code, "Message": "Bedrock is unable to process your request."}},
        "ConverseStream",
    )


class ScriptedModel(Model):
    """Fails with the scripted errors, one per call, after a partial stream; then answers."""

    def __init__(self, failures: list[Exception]) -> None:
        self.failures = list(failures)
        self.calls = 0

    def update_config(self, **model_config):
        pass

    def get_config(self):
        return {}

    def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.calls += 1
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockDelta": {"delta": {"text": "Partial "}, "contentBlockIndex": 0}}
        if self.failures:
            raise self.failures.pop(0)
        yield {"contentBlockDelta": {"delta": {"text": "answer."}, "contentBlockIndex": 0}}
        yield {"contentBlockStop": {"contentBlockIndex": 0}}
        yield {"messageStop": {"stopReason": "end_turn"}}


def run_scripted(monkeypatch, failures):
    delays = []

    async def no_sleep(delay):
        delays.append(delay)

    monkeypatch.setattr(retry_module.asyncio, "sleep", no_sleep)
    model = ScriptedModel(failures)
    agent = Agent(
        model=model,
        callback_handler=null_callback_handler,
        retry_strategy=adapter.TransientModelRetryStrategy(
            max_attempts=adapter.MODEL_ATTEMPTS,
            initial_delay=adapter.MODEL_RETRY_INITIAL_DELAY,
            max_delay=adapter.MODEL_RETRY_MAX_DELAY,
        ),
    )
    return agent, model, delays


@pytest.mark.parametrize(
    "code",
    ["serviceUnavailableException", "InternalServerException", "modelStreamErrorException"],
)
def test_a_transient_stream_error_is_retried_and_the_run_completes(monkeypatch, caplog, code):
    agent, model, delays = run_scripted(monkeypatch, [stream_error(code)])
    with caplog.at_level(logging.WARNING, logger="agenteats.runtime"):
        result = agent("Investigate")
    assert str(result).strip() == "Partial answer."
    assert model.calls == 2
    assert delays == [adapter.MODEL_RETRY_INITIAL_DELAY]
    assert any(
        code in r.getMessage()
        and f"retry 1 of {adapter.MODEL_ATTEMPTS - 1}" in r.getMessage()
        and "2 s" in r.getMessage()
        for r in caplog.records
    )


@pytest.mark.parametrize("code", ["ValidationException", "AccessDeniedException"])
def test_validation_and_access_errors_are_not_retried(monkeypatch, code):
    agent, model, delays = run_scripted(monkeypatch, [stream_error(code)])
    with pytest.raises(EventStreamError):
        agent("Investigate")
    assert model.calls == 1
    assert delays == []


def test_the_context_window_error_is_not_retried(monkeypatch):
    agent, model, delays = run_scripted(
        monkeypatch, [ContextWindowOverflowException("prompt is too long")]
    )
    with pytest.raises(ContextWindowOverflowException):
        agent("Investigate")
    assert model.calls == 1
    assert delays == []


def test_retries_are_bounded_and_the_last_error_surfaces(monkeypatch, caplog):
    failures = [stream_error("serviceUnavailableException") for _ in range(10)]
    agent, model, delays = run_scripted(monkeypatch, failures)
    with caplog.at_level(logging.WARNING, logger="agenteats.runtime"):
        with pytest.raises(EventStreamError):
            agent("Investigate")
    assert model.calls == adapter.MODEL_ATTEMPTS
    assert delays == [2, 4, 8, 16, 30]
    assert sum(delays) < adapter.INVOCATION_SECONDS / 10
    assert any("not retrying" in r.getMessage() for r in caplog.records)


def test_assemble_installs_the_transient_retry_strategy(monkeypatch):
    monkeypatch.setattr(adapter, "gateway_target", lambda client, databases: "target")
    monkeypatch.setattr(adapter, "diagnostic_tools", lambda client: [])
    monkeypatch.setattr(adapter, "BedrockModel", lambda **kwargs: ScriptedModel([]))
    monkeypatch.setattr(adapter.upstream, "render_system_prompt", lambda *args: "prompt")
    monkeypatch.setattr(adapter.upstream, "load_skills", lambda skills: "")
    config = SimpleNamespace(
        agent_name="a", model_id="m", region="us-east-1", databases=("w",), skills=(), apply=False
    )
    agent, _ = adapter.assemble(config, object(), object())
    assert isinstance(agent._retry_strategy, adapter.TransientModelRetryStrategy)


def test_both_runs_assemble_with_the_same_prompt_caching(monkeypatch):
    models: list[dict] = []
    monkeypatch.setattr(adapter, "gateway_target", lambda client, databases: "target")
    monkeypatch.setattr(adapter, "diagnostic_tools", lambda client: [])
    monkeypatch.setattr(
        adapter, "BedrockModel", lambda **kwargs: models.append(kwargs) or ScriptedModel([])
    )
    monkeypatch.setattr(adapter.upstream, "render_system_prompt", lambda *args: "prompt")
    monkeypatch.setattr(adapter.upstream, "load_skills", lambda skills: "")
    for skills in ((), ("connection-path-investigation",)):
        config = SimpleNamespace(
            agent_name="a",
            model_id="m",
            region="us-east-1",
            databases=("w",),
            skills=skills,
            apply=False,
        )
        adapter.assemble(config, object(), object())
    without, with_skill = (model["cache_config"] for model in models)
    assert without == with_skill == adapter.CacheConfig(strategy="auto")


def test_the_pinned_model_sends_a_cache_point():
    import boto3

    model = adapter.BedrockModel(
        boto_session=boto3.Session(region_name="us-east-1"),
        model_id="global.anthropic.claude-opus-5",
        cache_config=adapter.CacheConfig(strategy="auto"),
    )
    request = model.format_request([{"role": "user", "content": [{"text": "Investigate"}]}])
    blocks = [block for message in request["messages"] for block in message["content"]]
    assert {"cachePoint": {"type": "default"}} in blocks


def test_a_failed_run_names_the_bedrock_error_code():
    class FailingAgent:
        messages: list = []

        async def invoke_async(self, prompt):
            from strands.types.exceptions import EventLoopException

            raise EventLoopException(stream_error("serviceUnavailableException")) from (
                stream_error("serviceUnavailableException")
            )

    result, error = asyncio.run(adapter.run_agent(FailingAgent(), "Investigate"))
    assert result is None
    assert error == "EventLoopException:EventStreamError:serviceUnavailableException"


def test_a_failed_run_without_a_bedrock_code_keeps_its_type_names():
    class FailingAgent:
        messages: list = []

        async def invoke_async(self, prompt):
            raise RuntimeError("no model involved")

    assert asyncio.run(adapter.run_agent(FailingAgent(), "Investigate")) == (None, "RuntimeError")


SINCE = "2026-11-09T15:00:00Z"


def windowed_guard(since=SINCE):
    guard = observation_guard()
    guard.metrics_since = adapter.metrics_floor(since)
    return guard


def window_event(tool="extract_cw_metric", **arguments):
    return SimpleNamespace(tool_use={"name": tool, "input": arguments}, cancel_tool=False)


@pytest.mark.parametrize(
    ("asked", "expected"),
    [
        ({"start_time": "2026-11-08T15:00:00Z"}, SINCE),
        ({}, SINCE),
        ({"start_time": "2026-11-09T09:00:00-05:00"}, SINCE),
        ({"start_time": "2026-11-09T10:00:00-05:00"}, "2026-11-09T10:00:00-05:00"),
        ({"start_time": "2026-11-09T14:59:59Z"}, SINCE),
        ({"start_time": "2026-11-09T15:20:00Z"}, "2026-11-09T15:20:00Z"),
        ({"start_time": SINCE}, SINCE),
        ({"start_time": "2026-11-09T11:00:00-05:00"}, "2026-11-09T11:00:00-05:00"),
    ],
)
def test_a_metric_call_never_starts_before_the_run(asked, expected):
    event = window_event(metric_name="CPUUtilization", **asked)

    windowed_guard().before_tool(event)

    assert not event.cancel_tool
    assert event.tool_use["input"]["start_time"] == expected
    assert event.tool_use["input"]["metric_name"] == "CPUUtilization"


def test_a_call_that_ends_before_the_run_is_refused_with_the_run_start():
    event = window_event(start_time="2026-11-08T15:00:00Z", end_time="2026-11-09T14:00:00Z")

    guard = windowed_guard()
    guard.before_tool(event)

    assert SINCE in event.cancel_tool
    assert guard.calls == 0 and guard.refused == 1


def test_calls_without_a_time_window_are_not_given_one():
    event = window_event("execute_read_only_db_query", sql="SELECT 1", database="workshop")

    windowed_guard().before_tool(event)

    assert not event.cancel_tool
    assert "start_time" not in event.tool_use["input"]


def test_without_a_run_start_a_call_is_left_as_the_model_wrote_it():
    guard = observation_guard()
    assert guard.metrics_since is None
    omitted = window_event(metric_name="CPUUtilization")
    wide = window_event(start_time="2026-11-08T15:00:00Z")

    guard.before_tool(omitted)
    guard.before_tool(wide)

    assert omitted.tool_use["input"] == {"metric_name": "CPUUtilization"}
    assert wide.tool_use["input"] == {"start_time": "2026-11-08T15:00:00Z"}


def test_a_clamped_call_is_logged_with_what_was_asked_and_what_is_sent(caplog):
    with caplog.at_level(logging.INFO, logger=adapter.logger.name):
        windowed_guard().before_tool(window_event(start_time="2026-11-08T15:00:00Z"))
    text = "\n".join(record.getMessage() for record in caplog.records)
    assert "2026-11-08T15:00:00Z" in text and SINCE in text


def test_the_run_start_is_the_same_for_both_arms_and_optional():
    baseline = adapter.Investigation(scenario="friday", arm="baseline", metrics_since=SINCE)
    skill = adapter.Investigation(
        scenario="friday", arm="skill", skill="# Skill", metrics_since=SINCE
    )
    assert adapter.metrics_floor(baseline.metrics_since) == adapter.metrics_floor(
        skill.metrics_since
    )
    assert adapter.Investigation(scenario="friday", arm="baseline").metrics_since is None


@pytest.mark.parametrize("blank", ["", "   ", None, 0, False])
@pytest.mark.parametrize("end", [{}, {"end_time": ""}, {"end_time": 0}, {"end_time": None}])
def test_a_blank_start_time_reads_from_the_run_not_from_the_tools_default(blank, end):
    event = window_event(start_time=blank, **end)

    windowed_guard().before_tool(event)

    assert not event.cancel_tool
    assert event.tool_use["input"]["start_time"] == SINCE


@pytest.mark.parametrize("blank", ["", "  ", 0, None])
def test_a_blank_end_time_does_not_hide_a_wide_start(blank):
    event = window_event(start_time="2026-11-08T15:00:00Z", end_time=blank)

    windowed_guard().before_tool(event)

    assert not event.cancel_tool
    assert event.tool_use["input"]["start_time"] == SINCE


@pytest.mark.parametrize("field", ["start_time", "end_time"])
@pytest.mark.parametrize("bad", ["yesterday", "2026-13-45", 5, ["2026-11-09T16:00:00Z"]])
def test_an_unreadable_time_is_refused_here_before_any_read(field, bad):
    event = window_event(**{field: bad})

    guard = windowed_guard()
    guard.before_tool(event)

    assert field in event.cancel_tool and guard.calls == 0


def test_an_end_time_exactly_at_the_run_start_is_an_empty_window_and_is_refused():
    event = window_event(end_time=SINCE)

    windowed_guard().before_tool(event)

    assert SINCE in event.cancel_tool


def test_an_end_time_just_after_the_run_start_is_read_from_the_run_start():
    event = window_event(start_time="2026-11-08T15:00:00Z", end_time="2026-11-09T15:00:01Z")

    windowed_guard().before_tool(event)

    assert not event.cancel_tool
    assert event.tool_use["input"] == {"start_time": SINCE, "end_time": "2026-11-09T15:00:01Z"}


def prompt_for(**keywords):
    target = SimpleNamespace(instance_name="writer")
    config = SimpleNamespace(region="us-east-1", databases=("workshop",))
    return adapter.investigation_prompt("friday", target, config, set(), **keywords)


def test_the_prompt_says_where_reads_start_only_when_the_run_start_is_set():
    bare, bounded = prompt_for(), prompt_for(bounded=True)

    assert adapter.WINDOW_SENTENCE not in bare
    assert adapter.WINDOW_SENTENCE in bounded
    assert "24 hours" in adapter.WINDOW_SENTENCE and "run started" in adapter.WINDOW_SENTENCE
    assert not any(character.isdigit() for character in adapter.WINDOW_SENTENCE.replace("24", ""))
    assert bounded == prompt_for(bounded=True), "no time, so every run and arm reads the same"
