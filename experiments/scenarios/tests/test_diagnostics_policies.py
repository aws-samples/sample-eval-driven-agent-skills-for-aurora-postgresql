"""The agent's Cedar statements permit only pinned diagnostics calls and forbid every executor tool.

Every row of ``DECISIONS`` is evaluated by the real Cedar engine against the diagnostics
statements together with Plan 1's executor permits, and each row names the statement
that must decide it, so a row cannot pass because some other statement happened to give
the same answer.
"""

import json
import sys
from pathlib import Path

import cedarpy
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import diagnostics_policies as policies  # noqa: E402
import executor_policies  # noqa: E402

EXAMPLE = policies.EXAMPLE
AGENT = EXAMPLE.agent_role_arn
UPSTREAM = (
    "list_databases",
    "execute_read_only_db_query",
    "execute_read_only_cwli_query",
    "extract_cw_metric",
    "extract_pi_metric",
    "extract_sql_stats",
    "extract_db_load_with_dimensions",
)


def rendered(**overrides):
    arguments = {
        "region": EXAMPLE.region,
        "database_identifiers": EXAMPLE.database_identifiers,
        "proxy_name": EXAMPLE.proxy_name,
        **overrides,
    }
    return policies.render_statements(EXAMPLE.gateway_arn, AGENT, **arguments)


def test_one_statement_per_diagnostics_tool_plus_the_executor_forbid():
    statements = rendered()

    assert set(statements) == {*policies.TOOL_PINS, policies.FORBID}
    assert len(statements) == 11
    for tool in policies.TOOL_PINS:
        text = statements[tool]
        assert text.startswith("permit(principal is AgentCore::IamEntity, ")
        assert f'AgentCore::Action::"AgentEatsDiagnostics___{tool}"' in text
        assert f'AgentCore::Gateway::"{EXAMPLE.gateway_arn}"' in text
        assert f'(principal.id == "{AGENT}" || principal.id like "{AGENT}/*")' in text
    forbid = statements[policies.FORBID]
    assert forbid.startswith("forbid(principal is AgentCore::IamEntity, action in [")
    for tool in executor_policies.TOOL_OWNERS:
        assert f'AgentCore::Action::"AgentEatsExecutor___{tool}"' in forbid


def test_each_statement_conditions_exactly_the_arguments_its_tool_pins():
    statements = rendered()
    for tool, pins in policies.TOOL_PINS.items():
        for argument in ("region", "database_identifier", "proxy_name"):
            guarded = f"context.input has {argument}" in statements[tool]
            assert guarded == (argument in pins), (tool, argument)
            # The reading branch re-tests presence, the form AgentCore's validator accepts.
            narrowed = f"(!(context.input has {argument}) || context.input has {argument} && "
            assert (narrowed in statements[tool]) == (argument in pins), (tool, argument)
    assert policies.TOOL_PINS["describe_target"] == ()
    for tool in UPSTREAM:
        assert policies.TOOL_PINS[tool] == ("region", "database_identifier")
    for tool in ("describe_db_proxy", "extract_proxy_metric"):
        assert policies.TOOL_PINS[tool] == ("region", "proxy_name")


def test_without_a_proxy_the_proxy_tools_have_no_permit():
    statements = rendered(proxy_name=None)

    assert set(statements) == {*policies.TOOL_PINS, policies.FORBID} - {
        "describe_db_proxy",
        "extract_proxy_metric",
    }


def test_the_role_with_or_without_the_trailing_wildcard_renders_the_same_statements():
    assert (
        policies.render_statements(
            EXAMPLE.gateway_arn,
            f"{AGENT}/*",
            region=EXAMPLE.region,
            database_identifiers=EXAMPLE.database_identifiers,
            proxy_name=EXAMPLE.proxy_name,
        )
        == rendered()
    )


@pytest.mark.parametrize(
    ("argument", "value"),
    [
        ("gateway_arn", "arn:aws:bedrock-agentcore:us-east-1:123456789012:gateway/*"),
        ("agent_role_arn", "arn:aws:sts::123456789012:assumed-role/*/*"),
        ("agent_role_arn", "arn:aws:iam::123456789012:role/eval-skills-e1234567-agent"),
        ("region", 'us-east-1" || true || "'),
        ("database_identifiers", ()),
        ("database_identifiers", ('writer" || true || "',)),
        ("proxy_name", 'proxy" || true || "'),
    ],
)
def test_a_value_that_could_widen_a_statement_is_refused(argument, value):
    arguments = {
        "gateway_arn": EXAMPLE.gateway_arn,
        "agent_role_arn": AGENT,
        "region": EXAMPLE.region,
        "database_identifiers": EXAMPLE.database_identifiers,
        "proxy_name": EXAMPLE.proxy_name,
        argument: value,
    }
    gateway, role = arguments.pop("gateway_arn"), arguments.pop("agent_role_arn")

    with pytest.raises(ValueError):
        policies.render_statements(gateway, role, **arguments)


def test_the_decision_table_covers_the_required_cases():
    names = {decision.name for decision in policies.DECISIONS}
    executor_actions = {f"AgentEatsExecutor___{tool}" for tool in executor_policies.TOOL_OWNERS}
    agent_executor = [
        d for d in policies.DECISIONS if d.principal == AGENT and d.action in executor_actions
    ]

    assert {d.action for d in agent_executor} == executor_actions
    assert all(not d.allowed and d.statement == policies.FORBID for d in agent_executor)
    participant_diagnostics = [
        d
        for d in policies.DECISIONS
        if d.principal == EXAMPLE.participant_role_arn and d.action.startswith("AgentEatsDiag")
    ]
    assert {d.action.split("___")[1] for d in participant_diagnostics} == set(policies.TOOL_PINS)
    assert all(not d.allowed for d in participant_diagnostics)
    for required in ("wrong region", "wrong database", "wrong proxy", "missing optional field"):
        assert any(required in name for name in names), required
    lookalike = [d for d in policies.DECISIONS if d.principal == f"{AGENT}-evil"]
    assert lookalike and all(not d.allowed and d.statement is None for d in lookalike)
    assert len(names) == len(policies.DECISIONS)


def policy_set():
    """The diagnostics statements and Plan 1's executor permits, as one Cedar policy set."""
    diagnostics = rendered()
    executor = executor_policies.render_statements(
        EXAMPLE.gateway_arn, EXAMPLE.participant_role_arn
    )
    assert not set(diagnostics) & set(executor)
    return {**diagnostics, **executor}


def cedar_decide(statements, decision):
    keys = list(statements)
    entities = [
        {
            "uid": {"type": "AgentCore::IamEntity", "id": decision.principal},
            "attrs": {"id": decision.principal},
            "parents": [],
        },
        {
            "uid": {"type": "AgentCore::Gateway", "id": EXAMPLE.gateway_arn},
            "attrs": {},
            "parents": [],
        },
    ]
    result = cedarpy.is_authorized(
        {
            "principal": f'AgentCore::IamEntity::"{decision.principal}"',
            "action": f'AgentCore::Action::"{decision.action}"',
            "resource": f'AgentCore::Gateway::"{EXAMPLE.gateway_arn}"',
            "context": {"input": dict(decision.input)},
        },
        "\n".join(statements[key] for key in keys),
        json.dumps(entities),
    )
    assert not result.diagnostics.errors, result.diagnostics.errors
    deciding = [keys[int(reason.removeprefix("policy"))] for reason in result.diagnostics.reasons]
    return result.allowed, deciding


@pytest.mark.parametrize("decision", policies.DECISIONS, ids=lambda d: d.name)
def test_cedar_decides_every_row_by_the_named_statement(decision):
    allowed, deciding = cedar_decide(policy_set(), decision)

    assert allowed == decision.allowed
    assert deciding == ([decision.statement] if decision.statement else [])


def test_without_a_proxy_the_agent_cannot_call_the_proxy_tools():
    statements = {**rendered(proxy_name=None)}
    for decision in policies.DECISIONS:
        if decision.allowed and decision.action.endswith(("_db_proxy", "_proxy_metric")):
            assert cedar_decide(statements, decision) == (False, [])
