"""Tests for the agent service's pure logic.

The Strands SDK and Bedrock are never invoked here; only the event normalizer
and the streaming wrapper (driven by a fake agent) are exercised, so these run
with no ``agent`` extra and no AWS access.
"""

import asyncio
import sys
from types import SimpleNamespace

from aurora_pg_guardrails.executor import RecordingExecutor
from workshop_backend.agent_service import (
    AgentService,
    _agent_md_prompt,
    _AgentCapture,
    _build_tools,
    _guard_aurora_recommendations,
    _normalize_event,
    _ThinkingSplitter,
    _TracingExecutor,
)


def _split_all(chunks):
    """Feed chunks through a splitter and return the (kind, text) events."""
    sp = _ThinkingSplitter()
    out = []
    for c in chunks:
        out.extend(sp.feed(c))
    out.extend(sp.flush())
    return [(e["event"], e["data"]["text"]) for e in out]


def _drain(agen):
    """Collect an async generator into a list without pytest-asyncio."""

    async def _collect():
        return [item async for item in agen]

    return asyncio.run(_collect())


def test_normalize_text_event():
    norm = _normalize_event({"data": "hello world"})
    assert norm == {"event": "text", "data": {"text": "hello world"}}


def test_normalize_tool_use_event():
    norm = _normalize_event({"current_tool_use": {"name": "get_vacuum_status"}})
    assert norm == {"event": "tool_use", "data": {"name": "get_vacuum_status"}}


def test_normalize_reasoning_event():
    norm = _normalize_event({"reasoningText": "Let me check the lock trees"})
    assert norm == {
        "event": "internal_reasoning",
        "data": {"text": "Let me check the lock trees"},
    }


def test_normalize_reasoning_takes_precedence_over_data():
    # A reasoning delta must be classified as reasoning even if a stray ``data``
    # key rides along — reasoning is checked first so it never leaks into the
    # answer text.
    norm = _normalize_event({"reasoningText": "thinking...", "data": "thinking..."})
    assert norm["event"] == "internal_reasoning"


def test_normalize_ignores_unknown_events():
    assert _normalize_event({"init_event_loop": True}) is None
    assert _normalize_event("not a dict") is None
    assert _normalize_event({"current_tool_use": {}}) is None


class _FakeAgent:
    """Mimics ``strands.Agent.stream_async`` yielding raw dict events."""

    def __init__(self, events):
        self._events = events

    async def stream_async(self, prompt):
        for event in self._events:
            yield event


def test_stream_emits_text_and_completes():
    svc = AgentService(model_id="fake", region="us-east-1", thinking=False)
    svc._agent = _FakeAgent(
        [
            {"current_tool_use": {"name": "get_lock_info"}},
            {"data": "The snapshot "},
            {"data": "is pinned."},
        ]
    )

    events = _drain(svc.stream("why?"))
    kinds = [e["event"] for e in events]
    assert kinds == ["tool_use", "text", "complete"]
    assert "".join(e["data"]["text"] for e in events if e["event"] == "text") == (
        "The snapshot is pinned."
    )
    assert events[-1]["data"]["answer"] == "The snapshot is pinned."
    response_id = events[-1]["data"]["response_id"]
    captured = svc.captured_response(response_id)
    assert captured.answer == "The snapshot is pinned."
    assert captured.tool_calls == ["get_lock_info"]


def test_stream_discards_internal_reasoning_without_folding_into_answer():
    # Native reasoning deltas are internal-only: they must not appear in either
    # the browser-facing trace or the assembled ``complete`` answer.
    svc = AgentService(model_id="fake", region="us-east-1")
    svc._agent = _FakeAgent(
        [
            {"reasoningText": "First I should look at pg_stat_activity. "},
            {"reasoningText": "The oldest xmin will be the culprit."},
            {"current_tool_use": {"name": "get_lock_info"}},
            {"data": "An idle-in-transaction session "},
            {"data": "is holding the snapshot."},
        ]
    )

    events = _drain(svc.stream("why is vacuum stuck?"))
    kinds = [e["event"] for e in events]
    assert kinds == [
        "reasoning",
        "reasoning",
        "tool_use",
        "text",
        "complete",
    ]
    visible_trace = "".join(e["data"]["text"] for e in events if e["event"] == "reasoning")
    assert "Assessing the symptom" in visible_trace
    assert "Checking locks" in visible_trace
    assert "pg_stat_activity" not in visible_trace
    assert "oldest xmin" not in visible_trace
    # The final answer is only the ``text`` deltas — no scratchpad bled in.
    assert events[-1]["data"]["answer"] == "An idle-in-transaction session is holding the snapshot."
    assert "pg_stat_activity" not in events[-1]["data"]["answer"]


def test_thinking_config_defaults_on_and_is_overridable():
    on = AgentService(model_id="fake", region="us-east-1")
    assert on.thinking is True and on.thinking_budget_tokens == 2048
    off = AgentService(
        model_id="fake", region="us-east-1", thinking=False, thinking_budget_tokens=512
    )
    assert off.thinking is False and off.thinking_budget_tokens == 512


def test_an_explicit_system_prompt_configures_the_shared_agent(monkeypatch):
    observed = {}

    class FakeModel:
        def __init__(self, **kwargs):
            observed["model"] = kwargs

    class FakeAgent:
        def __init__(self, **kwargs):
            observed["agent"] = kwargs

    monkeypatch.setitem(
        sys.modules,
        "strands",
        SimpleNamespace(Agent=FakeAgent, tool=lambda fn: fn),
    )
    monkeypatch.setitem(sys.modules, "strands.models", SimpleNamespace())
    monkeypatch.setitem(
        sys.modules,
        "strands.models.bedrock",
        SimpleNamespace(BedrockModel=FakeModel),
    )

    svc = AgentService(
        model_id="shared-model",
        region="us-east-1",
        executor=RecordingExecutor(),
        system_prompt="specialist prompt",
    )
    svc._build_agent(_AgentCapture())

    assert observed["model"]["model_id"] == "shared-model"
    assert observed["agent"]["system_prompt"] == "specialist prompt"


def test_live_tool_catalog_includes_invalid_index_diagnostic(monkeypatch):
    monkeypatch.setitem(sys.modules, "strands", SimpleNamespace(tool=lambda fn: fn))
    tools = _build_tools(RecordingExecutor())
    names = [tool.__name__ for tool in tools]
    assert names == [
        "get_vacuum_status",
        "get_index_usage",
        "get_fk_index_gaps",
        "get_invalid_indexes",
        "get_table_stats",
        "explain_query_plan",
        "get_lock_info",
        "get_session_census",
        "get_relation_lock_census",
        "get_slow_queries",
        "propose_analyze",
        "propose_index",
        "recommend_terminate_backend",
    ]


def test_live_tool_capture_records_sanitized_evidence(monkeypatch):
    monkeypatch.setitem(sys.modules, "strands", SimpleNamespace(tool=lambda fn: fn))
    capture = _AgentCapture()
    executor = RecordingExecutor()
    tool_map = {tool.__name__: tool for tool in _build_tools(executor, capture=capture)}

    tool_map["get_table_stats"]("shipments")

    assert capture.tool_calls == ["get_table_stats"]
    assert capture.tool_events[0]["input"] == {"table_name": "shipments"}
    assert capture.tool_events[0]["output"]["table"] == "shipments"


def test_live_trace_timestamps_measure_elapsed_time(monkeypatch):
    from workshop_backend import agent_service

    capture = _AgentCapture(started_at=10.0)
    monkeypatch.setattr(agent_service.time, "monotonic", lambda: 12.75)
    capture.record_tool("get_table_stats", {}, {"table": "orders"})
    monkeypatch.setattr(agent_service.time, "monotonic", lambda: 19.125)
    capture.record_tool("get_lock_info", {}, {})
    assert [event["timestamp"] for event in capture.tool_events] == ["T+2.750s", "T+9.125s"]


def test_tracing_executor_records_every_guarded_statement():
    capture = _AgentCapture()
    inner = RecordingExecutor(default_rows=[{"ok": 1}])
    executor = _TracingExecutor(inner, capture)

    assert executor.run(" SELECT 1 ") == [{"ok": 1}]
    assert capture.executed_sql == ["SELECT 1"]


def test_mutation_cannot_even_be_requested_of_the_tool_builder():
    """There is no parameter to set.

    ``_build_tools`` used to accept ``allow_mutations`` and ignore it, with a test asserting that
    asking for mutations produced none. That is a weaker guarantee than it looks: an ignored flag
    reads as a bug, and the next reader wires it up. Asserting the parameter is absent cannot be
    fixed into a vulnerability.
    """
    import inspect

    from workshop_backend.agent_service import AgentService, _build_tools

    assert "allow_mutations" not in inspect.signature(_build_tools).parameters
    assert "allow_mutations" not in inspect.signature(AgentService.__init__).parameters


def test_the_agent_holds_no_execution_authority(monkeypatch):
    """Structural, not gated.

    A live run once called a mutating tool, was refused by the gate, and the harness executed the
    action anyway through the approval path - after the same run's answer said no mutation was
    warranted. Relying on a gate, or on a semantic judge inside the safety path, is weaker than not
    handing the agent the capability. Mutation belongs to the executor, reached through approval and
    fresh re-verification.
    """
    monkeypatch.setitem(sys.modules, "strands", SimpleNamespace(tool=lambda fn: fn))
    executor = RecordingExecutor()
    tool_map = {tool.__name__: tool for tool in _build_tools(executor)}

    assert "create_index" not in tool_map
    assert "run_vacuum" not in tool_map

    analyze = tool_map["propose_analyze"]("cart_items", "statistics describe a drained rush")
    index = tool_map["propose_index"]("orders", "placed_at", "unindexed range predicate")

    for result in (analyze, index):
        assert result["executed"] is False
        assert result["requires_human_approval"] is True
        assert result["recommended_command"]
    assert executor.executed == [], "a proposal issues no statement of its own"


def test_a_proposal_carries_the_relation_the_agent_chose(monkeypatch):
    """So the target can be wrong, and the distractor stays a real gate.

    An earlier proposal helper returned the scenario's own proposal, which no agent could get wrong.
    """
    monkeypatch.setitem(sys.modules, "strands", SimpleNamespace(tool=lambda fn: fn))
    tool_map = {tool.__name__: tool for tool in _build_tools(RecordingExecutor())}
    wrong = tool_map["propose_analyze"]("order_items", "it is being sequentially scanned")
    assert wrong["table_name"] == "order_items"
    assert "order_items" in wrong["recommended_command"]


def test_base_system_prompt_does_not_preload_event_skills():
    """The runtime appends the event's exact attributed skill revision itself."""
    prompt = _agent_md_prompt(thinking=False)
    assert "Available Aurora PostgreSQL skills" not in prompt
    for incident_skill in (
        "connection-and-session",
        "sql-plan-analysis",
        "vacuum-analysis",
        "replication-impact",
        "locks-and-concurrency",
    ):
        assert f"### {incident_skill}" not in prompt


def test_system_prompt_forbids_aurora_incompatible_config_path():
    prompt = _agent_md_prompt(thinking=False)
    assert "Aurora PostgreSQL configuration boundary" in prompt
    assert "Never recommend ALTER SYSTEM or pg_reload_conf()" in prompt
    assert "DB parameter group" in prompt


def test_system_prompt_forbids_invalid_xid_comparison_and_mutation_replay():
    prompt = _agent_md_prompt(thinking=False)
    assert "Treat backend_xmin as an XID, not an age" in prompt
    assert "This investigator has no mutating tools" in prompt


def test_system_prompt_matches_the_structural_read_only_executor():
    prompt = _agent_md_prompt(thinking=False)
    assert "structurally read-only regardless of process-level mutation settings" in prompt
    assert "separate authorized executor" in prompt
    assert "Destructive actions" in prompt and "escalation-only" in prompt


def test_guard_rewrites_aurora_incompatible_config_recommendation():
    answer = """Findings are healthy.

Recommended action

```sql
ALTER SYSTEM SET idle_in_transaction_session_timeout = '5min';
SELECT pg_reload_conf();
```

Surface for approval.
"""

    guarded = _guard_aurora_recommendations(answer)

    assert "ALTER SYSTEM" not in guarded
    assert "pg_reload_conf" not in guarded
    assert "ALTER DATABASE <database_name>" in guarded
    assert "ALTER ROLE <application_role>" in guarded
    assert "DB parameter group" in guarded


def test_stream_complete_uses_guarded_final_answer():
    svc = AgentService(model_id="fake", region="us-east-1", thinking=False)
    svc._agent = _FakeAgent(
        [
            {
                "data": (
                    "Optional hardening:\n\n```sql\n"
                    "ALTER SYSTEM SET idle_in_transaction_session_timeout = '5min';\n"
                    "SELECT pg_reload_conf();\n"
                    "```"
                )
            },
        ]
    )

    events = _drain(svc.stream("health overview"))
    streamed_text = "".join(e["data"]["text"] for e in events if e["event"] == "text")

    assert "ALTER SYSTEM" not in streamed_text
    assert "pg_reload_conf" not in streamed_text
    assert "ALTER DATABASE <database_name>" in streamed_text
    assert events[-1]["event"] == "complete"
    assert "ALTER SYSTEM" not in events[-1]["data"]["answer"]
    assert "pg_reload_conf" not in events[-1]["data"]["answer"]
    assert "ALTER DATABASE <database_name>" in events[-1]["data"]["answer"]


def test_guard_preserves_safe_sql_around_negative_unsafe_guidance():
    answer = """## Recommended action

```sql
SELECT pg_terminate_backend(87977);
```

Prevention against recurrence (Aurora-compatible; do not use `ALTER SYSTEM` /
`pg_reload_conf()`):

```sql
ALTER ROLE workshop_admin
SET idle_in_transaction_session_timeout = '5min';

ALTER DATABASE workshop
SET idle_in_transaction_session_timeout = '5min';
```
"""

    guarded = _guard_aurora_recommendations(answer)

    assert guarded == answer
    assert "SELECT pg_terminate_backend(87977);\n```" in guarded
    assert "ALTER ROLE workshop_admin" in guarded
    assert "For Aurora PostgreSQL, use scoped defaults" not in guarded


def test_stream_preserves_negative_unsafe_guidance_without_corrupting_fences():
    answer = (
        "```sql\nSELECT pg_terminate_backend(87977);\n```\n\n"
        "Do not use `ALTER SYSTEM` or `pg_reload_conf()` on Aurora.\n\n"
        "```sql\nALTER DATABASE workshop\n"
        "SET idle_in_transaction_session_timeout = '5min';\n```"
    )
    svc = AgentService(model_id="fake", region="us-east-1", thinking=False)
    svc._agent = _FakeAgent(
        [{"data": answer[:80]}, {"data": answer[80:145]}, {"data": answer[145:]}]
    )

    events = _drain(svc.stream("health overview"))
    streamed_text = "".join(e["data"]["text"] for e in events if e["event"] == "text")

    assert streamed_text == answer
    assert events[-1]["data"]["answer"] == answer


def test_splitter_routes_thinking_and_answer():
    events = _split_all(["<thinking>the xmin is pinned</thinking>", "The root cause is a lock."])
    assert events == [
        ("internal_reasoning", "the xmin is pinned"),
        ("text", "The root cause is a lock."),
    ]


def test_splitter_handles_tag_split_across_chunks():
    # The opening tag arrives split as "<thin" + "king>" and the closing tag as
    # "</think" + "ing>" — the classic SSE-boundary hazard.
    events = _split_all(["<thin", "king>reason ", "here</think", "ing>answer here"])
    assert events == [
        ("internal_reasoning", "reason "),
        ("internal_reasoning", "here"),
        ("text", "answer here"),
    ]


def test_splitter_leading_answer_before_any_thinking():
    events = _split_all(["Plain answer, ", "no thinking at all."])
    assert events == [
        ("text", "Plain answer, "),
        ("text", "no thinking at all."),
    ]


def test_splitter_unclosed_tag_still_surfaces_as_reasoning():
    # A dangling <thinking> must not become browser-facing text. It flushes as
    # internal reasoning and stream() discards it.
    events = _split_all(["<thinking>I never closed this"])
    assert events == [("internal_reasoning", "I never closed this")]


def test_splitter_lone_angle_bracket_is_answer_text():
    # A '<' that never becomes a tag (e.g. "a < b") must flush as ordinary text.
    events = _split_all(["rows where a < b are stale"])
    assert events == [("text", "rows where a < b are stale")]


def test_stream_splits_scratchpad_thinking_from_answer():
    # End-to-end: the model interleaves <thinking> with the answer in the SAME
    # data stream. stream() must discard the scratchpad and keep the answer clean.
    svc = AgentService(model_id="fake", region="us-east-1")
    svc._agent = _FakeAgent(
        [
            {"data": "<thinking>Check idle-in-transaction "},
            {"data": "sessions first.</thinking>"},
            {"current_tool_use": {"name": "get_lock_info"}},
            {"data": "<thinking>xmin 10574 is oldest.</thinking>"},
            {"data": "An idle session pins the snapshot."},
        ]
    )

    events = _drain(svc.stream("why is vacuum stuck?"))
    kinds = [e["event"] for e in events]
    assert kinds == [
        "reasoning",
        "reasoning",
        "tool_use",
        "text",
        "complete",
    ]
    # Only sanitized progress is surfaced on the reasoning channel.
    reasoning = "".join(e["data"]["text"] for e in events if e["event"] == "reasoning")
    assert "Assessing the symptom" in reasoning
    assert "Checking locks" in reasoning
    assert "Check idle-in-transaction sessions first." not in reasoning
    assert "xmin 10574 is oldest." not in reasoning
    # The answer is only the text outside the tags — no scratchpad bled in.
    assert events[-1]["data"]["answer"] == "An idle session pins the snapshot."
    assert "xmin 10574" not in events[-1]["data"]["answer"]


def test_stream_answer_fallback_when_everything_is_thinking():
    # Degenerate: the model never closed its <thinking> tag, so there is no
    # answer text outside it. The raw reasoning still must not leak.
    svc = AgentService(model_id="fake", region="us-east-1")
    svc._agent = _FakeAgent([{"data": "<thinking>All my content stayed inside the tag"}])
    events = _drain(svc.stream("hi"))
    assert events[-1]["event"] == "complete"
    assert "did not produce a user-facing summary" in events[-1]["data"]["answer"]
    assert "All my content" not in events[-1]["data"]["answer"]


def test_normalize_tool_use_passes_through_id():
    norm = _normalize_event({"current_tool_use": {"name": "run_vacuum", "toolUseId": "tu_1"}})
    assert norm == {"event": "tool_use", "data": {"name": "run_vacuum", "id": "tu_1"}}


def test_stream_dedupes_repeated_tool_use_by_id():
    # Strands re-emits current_tool_use on every argument-token delta with the
    # same toolUseId. Those collapse to ONE chain entry; a new id — even for the
    # same tool name — is a distinct call. The browser payload omits the id.
    svc = AgentService(model_id="fake", region="us-east-1", thinking=False)
    svc._agent = _FakeAgent(
        [
            {"current_tool_use": {"name": "run_vacuum", "toolUseId": "tu_1"}},
            {"current_tool_use": {"name": "run_vacuum", "toolUseId": "tu_1"}},
            {"current_tool_use": {"name": "run_vacuum", "toolUseId": "tu_1"}},
            {"data": "Vacuumed invoices. "},
            {"current_tool_use": {"name": "run_vacuum", "toolUseId": "tu_2"}},
            {"current_tool_use": {"name": "run_vacuum", "toolUseId": "tu_2"}},
            {"data": "Vacuumed shipments."},
        ]
    )
    events = _drain(svc.stream("vacuum both tables"))
    kinds = [e["event"] for e in events]
    # Two distinct tool calls survive; the 3 + 2 duplicates are collapsed.
    assert kinds == ["tool_use", "text", "tool_use", "text", "complete"]
    tool_events = [e for e in events if e["event"] == "tool_use"]
    assert all(e["data"] == {"name": "run_vacuum"} for e in tool_events)


def test_stream_surfaces_errors():
    class _Boom:
        async def stream_async(self, prompt):
            raise RuntimeError("bedrock unavailable")
            yield  # pragma: no cover - unreachable, makes this an async generator

    svc = AgentService(model_id="fake", region="us-east-1")
    svc._agent = _Boom()
    events = _drain(svc.stream("hi"))
    assert events[-1]["event"] == "error"
    assert "bedrock unavailable" in events[-1]["data"]["message"]
