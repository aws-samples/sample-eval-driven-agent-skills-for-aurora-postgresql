"""The shipped Cedar statements permit exactly the five action-owner pairs."""

import importlib.util
import json
import sys
from pathlib import Path

import cedarpy
import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import executor_policies as policies  # noqa: E402

GATEWAY = "arn:aws:bedrock-agentcore:us-east-1:123456789012:gateway/agenteats-e1234-abc"
ROLE = "arn:aws:sts::123456789012:assumed-role/eval-skills-e1234567-participant"
DOCUMENTED = ROLE
SESSION = f"{ROLE}/i-0abc"
LOOKALIKE = f"{ROLE}-evil"
STRANGER = "arn:aws:sts::123456789012:assumed-role/other-role"


def test_every_tool_has_one_statement_naming_the_gateway_and_the_target():
    assert policies.TARGET_NAME == "AgentEatsExecutor"
    statements = policies.render_statements(GATEWAY, ROLE)
    assert set(statements) == set(policies.TOOL_OWNERS)
    for tool, text in statements.items():
        assert f'AgentCore::Action::"AgentEatsExecutor___{tool}"' in text
        assert f'AgentCore::Gateway::"{GATEWAY}"' in text
        assert f'context.input.owner == "{policies.TOOL_OWNERS[tool]}"' in text
        assert f'(principal.id == "{ROLE}" || principal.id like "{ROLE}/*")' in text
        assert text.startswith("permit(principal is AgentCore::IamEntity, ")
        assert text.rstrip().endswith("};")


def test_role_with_or_without_the_trailing_wildcard_renders_the_same_statements():
    assert policies.render_statements(GATEWAY, f"{ROLE}/*") == policies.render_statements(
        GATEWAY, ROLE
    )


def test_a_wildcard_inside_the_role_is_refused():
    with pytest.raises(ValueError, match="wildcard"):
        policies.render_statements(GATEWAY, "arn:aws:sts::123456789012:assumed-role/*/*")


def test_decision_cases_cover_every_principal_form_and_a_wrong_owner_per_tool():
    assert {principal for principal, _ in policies.PRINCIPAL_FORMS} == {
        DOCUMENTED,
        SESSION,
        LOOKALIKE,
        STRANGER,
    }
    for tool, owner in policies.TOOL_OWNERS.items():
        rows = [case for case in policies.DECISION_CASES if case[0] == tool]
        right_owner = {(c[2], c[3]) for c in rows if c[1] == owner}
        assert right_owner == {
            (DOCUMENTED, True),
            (SESSION, True),
            (LOOKALIKE, False),
            (STRANGER, False),
        }, tool
        wrong_owner = {(c[2], c[3]) for c in rows if c[1] != owner}
        assert wrong_owner == {(DOCUMENTED, False), (SESSION, False)}, tool


def cedar_allows(statements, tool, owner, principal):
    request = {
        "principal": f'AgentCore::IamEntity::"{principal}"',
        "action": f'AgentCore::Action::"{policies.TARGET_NAME}___{tool}"',
        "resource": f'AgentCore::Gateway::"{GATEWAY}"',
        "context": {"input": {"owner": owner}},
    }
    entities = json.dumps(
        [
            {
                "uid": {"type": "AgentCore::IamEntity", "id": principal},
                "attrs": {"id": principal},
                "parents": [],
            },
            {"uid": {"type": "AgentCore::Gateway", "id": GATEWAY}, "attrs": {}, "parents": []},
        ]
    )
    return cedarpy.is_authorized(request, statements, entities).allowed


@pytest.mark.parametrize("role", [ROLE, f"{ROLE}/*"], ids=["bare-role", "role-with-wildcard"])
def test_cedar_engine_agrees_with_every_row_of_the_decision_table(role):
    statements = "\n".join(policies.render_statements(GATEWAY, role).values())
    observed = [
        (tool, owner, principal, cedar_allows(statements, tool, owner, principal))
        for tool, owner, principal, _ in policies.DECISION_CASES
    ]
    assert observed == list(policies.DECISION_CASES)
    assert len(observed) == 30


def test_handler_copies_of_the_interface_match_the_cedar_source():
    spec = importlib.util.spec_from_file_location(
        "executor_handler", ROOT / "agents/agentcore-executor/handler.py"
    )
    handler = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(handler)
    assert handler.TARGET_NAME == policies.TARGET_NAME
    assert handler.TOOL_OWNERS == policies.TOOL_OWNERS
    assert handler.TOOL_INTERRUPTION == policies.TOOL_INTERRUPTION
    assert set(policies.TOOL_INTERRUPTION) == set(policies.TOOL_OWNERS)
