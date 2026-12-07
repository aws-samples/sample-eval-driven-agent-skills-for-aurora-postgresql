"""Pure configuration tests for the MCP registration layer."""

from aurora_pg_guardrails.server import _mutation_disabled, _mutations_enabled


def test_mutations_disabled_by_default(monkeypatch):
    monkeypatch.delenv("AURORA_MCP_ALLOW_MUTATIONS", raising=False)
    monkeypatch.delenv("WORKSHOP_ALLOW_MUTATIONS", raising=False)
    assert _mutations_enabled() is False
    result = _mutation_disabled("create_index")
    assert result["executed"] is False
    assert "AURORA_MCP_ALLOW_MUTATIONS=1" in result["error"]


def test_mcp_specific_mutation_gate_takes_precedence(monkeypatch):
    monkeypatch.setenv("WORKSHOP_ALLOW_MUTATIONS", "1")
    monkeypatch.setenv("AURORA_MCP_ALLOW_MUTATIONS", "0")
    assert _mutations_enabled() is False
    monkeypatch.setenv("AURORA_MCP_ALLOW_MUTATIONS", "yes")
    assert _mutations_enabled() is True


def test_the_evidence_tools_are_registered_on_the_server():
    """docs/02: the census/lock/replication/index-progress evidence reads must
    be callable by the agent, not just importable from tools.py."""
    import asyncio

    from aurora_pg_guardrails import GuardedExecutor, ReadOnlyExecutor, RecordingExecutor
    from aurora_pg_guardrails.server import build_advisory_server

    server = build_advisory_server(executor=ReadOnlyExecutor(GuardedExecutor(RecordingExecutor())))
    names = {tool.name for tool in asyncio.run(server.list_tools())}
    assert {
        "get_session_census",
        "get_relation_lock_census",
        "get_replication_slot_status",
        "get_index_build_progress",
    } <= names
