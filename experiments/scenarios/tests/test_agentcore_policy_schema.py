"""Every rendered Cedar statement passes the validation AgentCore Policy runs on CreatePolicy.

The engine refuses a statement its validator cannot type, so that policy never becomes
ACTIVE and the Gateway denies every call it should permit. The decision tests evaluate
requests and never run that validation. This module runs it, with
``cedarpy.validate_policies`` and a schema that mirrors what the engine enforced in the
development account on 27 September 2026:

- an IAM Gateway's principal is ``AgentCore::IamEntity``, which has ``id``, or
  ``AgentCore::UnauthenticatedUser``, which has not;
- the resource is ``AgentCore::Gateway`` and each target tool is one ``AgentCore::Action``;
- ``context.input`` holds the tool's input-schema properties, required exactly when the
  schema requires them.

The tool inputs come from the diagnostics Lambda's own catalog and from the arguments the
executor client sends, so the mirror follows the targets. The engine's own verdicts, in
``agentcore_policy_validation_cases.json``, check the mirror and pin the rendered text to
the text the engine accepted.
"""

import importlib.util
import json
import re
import sys
from pathlib import Path

import cedarpy
import pytest

ROOT = Path(__file__).resolve().parents[3]
DIAGNOSTICS = ROOT / "agents/agentcore-diagnostics"
for path in (
    DIAGNOSTICS,
    ROOT / "agents/agenteats-dba-agent/src/environment",
    ROOT / "mcp-server",
    ROOT / "workshop/live",
):
    sys.path.insert(0, str(path))
SPEC = importlib.util.spec_from_file_location("diagnostics_catalog", DIAGNOSTICS / "handler.py")
catalog = importlib.util.module_from_spec(SPEC)
# dataclasses resolves annotations through sys.modules, so register before executing.
sys.modules[SPEC.name] = catalog
SPEC.loader.exec_module(catalog)
import diagnostics_policies  # noqa: E402
import executor_policies  # noqa: E402
import week_registry  # noqa: E402

EXAMPLE = diagnostics_policies.EXAMPLE
ENGINE = json.loads(Path(__file__).with_name("agentcore_policy_validation_cases.json").read_text())
EXECUTOR = executor_policies.TARGET_NAME
DIAGNOSTICS_TARGET = diagnostics_policies.TARGET_NAME

#: The input-schema types the targets use, as Cedar types them. Extend it only from an
#: observed CreatePolicy: how the engine types any other JSON type is not known.
_CEDAR_TYPES = {"string": "String", "integer": "Long"}
_JSON_TYPES = {str: "string", int: "integer"}


def cedar_type(node, where):
    """Type one input-schema node; an object's attribute is required when it is listed."""
    kind = node.get("type")
    if kind == "object":
        required = set(node.get("required", ()))
        return {
            "type": "Record",
            "attributes": {
                name: {**cedar_type(child, f"{where}.{name}"), "required": name in required}
                for name, child in node.get("properties", {}).items()
            },
        }
    if kind in _CEDAR_TYPES:
        return {"type": _CEDAR_TYPES[kind]}
    raise ValueError(f"{where}: no observed CreatePolicy shows how AgentCore types {kind!r}")


def executor_input():
    """The executor tools' input: every argument the client sends, all required."""
    binding = week_registry.Binding(
        "friday-1", "settlement-17", "settlement", 4127, "2026-09-26 18:40:00+00", 7, 2
    )
    arguments = binding.as_arguments("nonce")
    return {
        "type": "object",
        "properties": {
            name: {"type": _JSON_TYPES[type(value)]} for name, value in arguments.items()
        },
        "required": list(arguments),
    }


def tool_inputs():
    """Each Gateway action's input schema, keyed by its target-qualified name."""
    inputs = {f"{EXECUTOR}___{tool}": executor_input() for tool in executor_policies.TOOL_OWNERS}
    for tool in catalog.tool_catalog():
        inputs[f"{DIAGNOSTICS_TARGET}___{tool['name']}"] = tool["inputSchema"]
    return inputs


def agentcore_schema(inputs):
    """The Cedar schema an IAM Gateway's policy engine validates statements against."""
    return {
        "AgentCore": {
            "entityTypes": {
                "IamEntity": {
                    "shape": {"type": "Record", "attributes": {"id": {"type": "String"}}}
                },
                "UnauthenticatedUser": {},
                "Gateway": {},
            },
            "actions": {
                action: {
                    "appliesTo": {
                        "principalTypes": ["IamEntity", "UnauthenticatedUser"],
                        "resourceTypes": ["Gateway"],
                        "context": {
                            "type": "Record",
                            "attributes": {"input": cedar_type(schema, action)},
                        },
                    }
                }
                for action, schema in inputs.items()
            },
        }
    }


SCHEMA = agentcore_schema(tool_inputs())


def findings(policies):
    """The validator's findings, without cedarpy's ``for policy `policyN`, `` prefix."""
    result = cedarpy.validate_policies(policies, SCHEMA)
    return sorted(re.sub(r"^for policy `[^`]+`, ", "", error.error) for error in result.errors)


def rendered(proxy_name=EXAMPLE.proxy_name):
    """Both renderers' statements for the example event, keyed ``<target> <key>``."""
    executor = executor_policies.render_statements(
        EXAMPLE.gateway_arn, EXAMPLE.participant_role_arn
    )
    diagnostics = diagnostics_policies.render_statements(
        EXAMPLE.gateway_arn,
        EXAMPLE.agent_role_arn,
        region=EXAMPLE.region,
        database_identifiers=EXAMPLE.database_identifiers,
        proxy_name=proxy_name,
    )
    return {
        **{f"{EXECUTOR} {key}": text for key, text in executor.items()},
        **{f"{DIAGNOSTICS_TARGET} {key}": text for key, text in diagnostics.items()},
    }


RENDERED = rendered()


@pytest.mark.parametrize("key", list(RENDERED))
def test_every_rendered_statement_passes_the_engines_validation(key):
    assert findings(RENDERED[key]) == []


@pytest.mark.parametrize("proxy_name", [EXAMPLE.proxy_name, None], ids=["proxy", "no-proxy"])
def test_the_whole_policy_set_validates_as_one_engine_holds_it(proxy_name):
    assert findings("\n".join(rendered(proxy_name).values())) == []


UNAUTHENTICATED = "attribute `id` on entity type `AgentCore::UnauthenticatedUser` not found"


def unguarded(argument, action):
    return (
        f"unable to guarantee safety of access to optional attribute `input.{argument}` "
        f'in context for AgentCore::Action::"{action}"'
    )


def earlier(statement, *, typed, guarded):
    """Undo the principal type, the presence re-test, or both: the text the engine refused."""
    if not typed:
        statement = statement.replace("(principal is AgentCore::IamEntity, ", "(principal, ")
    if not guarded:
        statement = re.sub(r"\|\| context\.input has \w+ && ", "|| ", statement)
    return statement


def pinned_arguments(key):
    target, _, name = key.partition(" ")
    if target == DIAGNOSTICS_TARGET and name != diagnostics_policies.FORBID:
        return diagnostics_policies.TOOL_PINS[name]
    return ()


@pytest.mark.parametrize(("typed", "guarded"), [(False, False), (True, False), (False, True)])
@pytest.mark.parametrize("key", list(RENDERED))
def test_the_earlier_text_is_refused_for_the_reasons_the_engine_gave(key, typed, guarded):
    statement = RENDERED[key]
    action = re.search(r'action == AgentCore::Action::"([^"]+)"', statement)
    # The validator reports each ``principal.id`` read; the engine listed each finding once.
    expected = [] if typed else [UNAUTHENTICATED] * statement.count("principal.id")
    if not guarded and action:
        expected += [unguarded(argument, action[1]) for argument in pinned_arguments(key)]

    assert findings(earlier(statement, typed=typed, guarded=guarded)) == sorted(expected)


@pytest.mark.parametrize("case", ENGINE["cases"], ids=lambda case: case["case"])
def test_the_mirror_agrees_with_every_verdict_the_engine_returned(case):
    mirrored = findings(case["statement"])

    if case["status"] == "ACTIVE":
        assert mirrored == []
    else:
        assert case["status"] == "CREATE_FAILED" and mirrored
        # The engine returned at most two findings per statement and clipped some.
        for finding in case["findings"]:
            assert any(ours.startswith(finding) for ours in mirrored), finding


PLACEHOLDERS = {
    EXAMPLE.gateway_arn: "<gateway-arn>",
    EXAMPLE.participant_role_arn: "<participant-role-arn>",
    EXAMPLE.agent_role_arn: "<agent-role-arn>",
    EXAMPLE.database_identifiers[0]: "<writer-instance>",
    EXAMPLE.database_identifiers[1]: "<reader-instance>",
    EXAMPLE.database_identifiers[2]: "<cluster>",
    EXAMPLE.proxy_name: "<proxy>",
}


def accepted_case(key):
    """The engine's ACTIVE case for a rendered statement, as the check named it."""
    target, _, name = key.partition(" ")
    if target == EXECUTOR:
        return f"exec_{name}_typed"
    return f"diag_{name}_typed_guarded"


@pytest.mark.parametrize("key", list(RENDERED))
def test_the_renderers_emit_exactly_the_text_the_engine_accepted(key):
    cases = {case["case"]: case for case in ENGINE["cases"]}
    accepted = cases[accepted_case(key)]
    text = RENDERED[key]
    for value, placeholder in PLACEHOLDERS.items():
        text = text.replace(value, placeholder)

    assert accepted["status"] == "ACTIVE"
    assert accepted["validation_mode"] == "FAIL_ON_ANY_FINDINGS"
    assert text == accepted["statement"]


def input_attributes(action):
    return SCHEMA["AgentCore"]["actions"][action]["appliesTo"]["context"]["attributes"]["input"][
        "attributes"
    ]


def test_the_mirror_declares_every_action_and_types_each_input_as_its_target_does():
    actions = set(SCHEMA["AgentCore"]["actions"])
    executor = input_attributes(f"{EXECUTOR}___request_checkpoint")
    query = input_attributes(f"{DIAGNOSTICS_TARGET}___execute_read_only_db_query")

    assert actions == {f"{EXECUTOR}___{tool}" for tool in executor_policies.TOOL_OWNERS} | {
        f"{DIAGNOSTICS_TARGET}___{tool}" for tool in diagnostics_policies.TOOL_PINS
    }
    assert executor["owner"] == {"type": "String", "required": True}
    assert executor["backend_pid"] == {"type": "Long", "required": True}
    assert len(executor) == 8 and all(value["required"] for value in executor.values())
    assert query["sql"] == {"type": "String", "required": True}
    assert query["region"] == {"type": "String", "required": False}
    assert query["database_identifier"] == {"type": "String", "required": False}
    assert input_attributes(f"{DIAGNOSTICS_TARGET}___describe_target") == {}
    for tool, pins in diagnostics_policies.TOOL_PINS.items():
        declared = input_attributes(f"{DIAGNOSTICS_TARGET}___{tool}")
        assert all(declared[argument]["required"] is False for argument in pins), tool


def test_the_mirror_refuses_an_argument_no_tool_declares():
    statement = RENDERED[f"{EXECUTOR} request_checkpoint"].replace(
        "context.input.owner", "context.input.principal_owner"
    )

    assert findings(statement) == [
        "attribute `input.principal_owner` in context for "
        f'AgentCore::Action::"{EXECUTOR}___request_checkpoint" not found'
    ]


def test_a_json_type_with_no_observed_cedar_type_is_refused():
    with pytest.raises(ValueError, match="number"):
        cedar_type({"type": "object", "properties": {"ratio": {"type": "number"}}}, "tool")
