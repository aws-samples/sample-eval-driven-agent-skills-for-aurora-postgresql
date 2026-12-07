"""Cedar statements for the AgentEats Agent's side of the AgentCore Gateway.

One ``permit`` per diagnostics tool, for the agent role only, and one ``forbid`` that
refuses the agent every executor tool. The principal clause has the same two forms as
Plan 1's executor permits: the documented assumed-role entity ID
(``arn:aws:sts::<account>:assumed-role/<role-name>``) or that ID with a session suffix;
a role whose name merely starts with the agent role's name matches neither.

Conditions check only identifiers the model must not change. ``region``,
``database_identifier`` and ``proxy_name``, when present, must name the event's region,
one of its writer, reader or cluster names, and its proxy. An absent argument is allowed:
the diagnostics Lambda then uses the event's own default, and it re-checks every pin
itself. A statement conditions only the arguments its tool declares.

Every statement is written so AgentCore Policy's validator accepts it. The scope names the
principal type, ``principal is AgentCore::IamEntity``, because the engine's schema also
has ``AgentCore::UnauthenticatedUser``, which has no ``id``. A pinned argument is optional
in the tool's schema, and the validator does not carry ``!(context.input has x)`` into the
other branch of ``||``, so that branch tests presence again before it reads the value:
``!(context.input has x) || context.input has x && <check>``. ``&&`` binds tighter than
``||``; the text is exactly what the engine accepted in the development account.

``DECISIONS`` is the case table the ``cedarpy`` test evaluates, with Plan 1's executor
permits in the same policy set.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from executor_policies import TARGET_NAME as EXECUTOR_TARGET
from executor_policies import TOOL_OWNERS

TARGET_NAME = "AgentEatsDiagnostics"
FORBID = "forbid-agent-executor"

_UPSTREAM_TOOLS = (
    "list_databases",
    "execute_read_only_db_query",
    "execute_read_only_cwli_query",
    "extract_cw_metric",
    "extract_pi_metric",
    "extract_sql_stats",
    "extract_db_load_with_dimensions",
)
_PROXY_TOOLS = ("describe_db_proxy", "extract_proxy_metric")

#: Every diagnostics tool and the arguments its statement pins to the event.
TOOL_PINS: dict[str, tuple[str, ...]] = {
    **{tool: ("region", "database_identifier") for tool in _UPSTREAM_TOOLS},
    **{tool: ("region", "proxy_name") for tool in _PROXY_TOOLS},
    "describe_target": (),
}

_GATEWAY_ARN = re.compile(r"arn:aws[a-z-]*:bedrock-agentcore:[a-z0-9-]+:\d{12}:gateway/[\w-]+")
_ASSUMED_ROLE = re.compile(r"arn:aws[a-z-]*:sts::\d{12}:assumed-role/[\w+=,.@-]+")
_REGION = re.compile(r"[a-z]{2}(-[a-z]+)+-\d")
#: An RDS instance, cluster or proxy name. The diagnostics Lambda validates
#: AGENTEATS_DATABASE_IDENTIFIERS with a verbatim copy; a parity test pins the two.
RDS_NAME = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,62}")
#: The scope's principal; see the module docstring.
_PRINCIPAL_TYPE = "principal is AgentCore::IamEntity"


def _require(pattern: re.Pattern[str], value: str, what: str) -> str:
    if not pattern.fullmatch(value):
        raise ValueError(f"{what} {value!r} is not a valid, wildcard-free {what}")
    return value


def _principal(role: str) -> str:
    return f'(principal.id == "{role}" || principal.id like "{role}/*")'


def _pin(argument: str, allowed: str) -> str:
    return f"(!(context.input has {argument}) || context.input has {argument} && {allowed})"


def _conditions(
    pins: tuple[str, ...], region: str, identifiers: tuple[str, ...], proxy: str | None
) -> list[str]:
    known = {
        "region": f'context.input.region == "{region}"',
        "database_identifier": (
            "[" + ", ".join(f'"{name}"' for name in identifiers) + "]"
            ".contains(context.input.database_identifier)"
        ),
        "proxy_name": f'context.input.proxy_name == "{proxy}"',
    }
    return [_pin(argument, known[argument]) for argument in pins]


def render_statements(
    gateway_arn: str,
    agent_role_arn: str,
    *,
    region: str,
    database_identifiers: tuple[str, ...],
    proxy_name: str | None,
) -> dict[str, str]:
    """Render the diagnostics permits and the agent's executor forbid.

    Args:
        gateway_arn: Full ARN of the AgentCore Gateway the policies apply to.
        agent_role_arn: The Runtime role's assumed-role ARN,
            ``arn:<partition>:sts::<account>:assumed-role/<role-name>``, with or without a
            trailing ``/*``.
        region: The event's region.
        database_identifiers: The event's writer, reader and cluster names.
        proxy_name: The event's RDS Proxy, or None when the event has none; the two Proxy
            tools then get no permit and stay denied.

    Returns:
        Statement text keyed by diagnostics tool name, plus ``forbid-agent-executor``.

    Raises:
        ValueError: A value is malformed, empty or holds a wildcard or quote that could
            widen a statement.
    """
    _require(_GATEWAY_ARN, gateway_arn, "Gateway ARN")
    role = _require(_ASSUMED_ROLE, agent_role_arn.removesuffix("/*"), "assumed-role ARN")
    _require(_REGION, region, "region")
    if not database_identifiers:
        raise ValueError("At least one database identifier is required")
    identifiers = tuple(_require(RDS_NAME, name, "identifier") for name in database_identifiers)
    if proxy_name is not None:
        _require(RDS_NAME, proxy_name, "proxy name")
    resource = f'resource == AgentCore::Gateway::"{gateway_arn}"'
    statements = {}
    for tool, pins in TOOL_PINS.items():
        if tool in _PROXY_TOOLS and proxy_name is None:
            continue
        conditions = [_principal(role), *_conditions(pins, region, identifiers, proxy_name)]
        statements[tool] = (
            f"permit({_PRINCIPAL_TYPE}, "
            f'action == AgentCore::Action::"{TARGET_NAME}___{tool}", '
            f"{resource}) when {{ {' && '.join(conditions)} }};"
        )
    actions = ", ".join(f'AgentCore::Action::"{EXECUTOR_TARGET}___{tool}"' for tool in TOOL_OWNERS)
    statements[FORBID] = (
        f"forbid({_PRINCIPAL_TYPE}, action in [{actions}], {resource}) "
        f"when {{ {_principal(role)} }};"
    )
    return statements


@dataclass(frozen=True)
class Event:
    """The identity one event's statements are rendered for."""

    gateway_arn: str
    agent_role_arn: str
    participant_role_arn: str
    region: str
    database_identifiers: tuple[str, ...]
    proxy_name: str


_ROLES = "arn:aws:sts::123456789012:assumed-role/"
EXAMPLE = Event(
    gateway_arn="arn:aws:bedrock-agentcore:us-east-1:123456789012:gateway/agenteats-e1234-abc",
    agent_role_arn=f"{_ROLES}eval-skills-e1234567-agent",
    participant_role_arn=f"{_ROLES}eval-skills-e1234567-participant",
    region="us-east-1",
    database_identifiers=(
        "eval-skills-e1234567-writer",
        "eval-skills-e1234567-reader",
        "eval-skills-e1234567-cluster",
    ),
    proxy_name="eval-skills-e1234567-proxy",
)


@dataclass(frozen=True)
class Decision:
    """One request and the answer the policy set must give.

    ``statement`` names the rendered statement that must decide the request: a
    diagnostics tool, ``forbid-agent-executor``, or a Plan 1 executor tool evaluated in the
    same policy set. None means no statement matches, so the default deny decides.
    """

    name: str
    principal: str
    action: str
    allowed: bool
    statement: str | None
    input: Mapping[str, object] = field(default_factory=dict)


_MINIMAL_INPUT: dict[str, dict[str, object]] = {
    "list_databases": {},
    "execute_read_only_db_query": {"sql": "SELECT 1", "database": "workshop"},
    "execute_read_only_cwli_query": {"query_string": "fields @message"},
    "extract_cw_metric": {
        "namespace": "AWS/RDS",
        "metric_name": "CPUUtilization",
        "dimensions": {"DBClusterIdentifier": EXAMPLE.database_identifiers[2]},
    },
    "extract_pi_metric": {"metric": "os.cpuUtilization.total.avg"},
    "extract_sql_stats": {"sql_tokenized_id": "A1B2C3"},
    "extract_db_load_with_dimensions": {"group_by": "db.wait_event"},
    "describe_db_proxy": {},
    "extract_proxy_metric": {"metric_name": "DatabaseConnectionsCurrentlySessionPinned"},
    "describe_target": {},
}
_CORRECT_PINS = {
    "region": EXAMPLE.region,
    "database_identifier": EXAMPLE.database_identifiers[1],
    "proxy_name": EXAMPLE.proxy_name,
}
_WRONG_PINS = {
    "region": "us-west-2",
    "database_identifier": "another-cluster",
    "proxy_name": "another-proxy",
}
_WRONG_NAMES = {
    "region": "wrong region",
    "database_identifier": "wrong database",
    "proxy_name": "wrong proxy",
}
_AGENT = EXAMPLE.agent_role_arn
_PARTICIPANT = EXAMPLE.participant_role_arn


def _action(tool: str) -> str:
    return f"{TARGET_NAME}___{tool}"


def _diagnostics_decisions(tool: str) -> list[Decision]:
    minimal = _MINIMAL_INPUT[tool]
    pins = TOOL_PINS[tool]
    pinned = {**minimal, **{argument: _CORRECT_PINS[argument] for argument in pins}}
    rows = [
        Decision(
            f"{tool}: agent, missing optional fields", _AGENT, _action(tool), True, tool, minimal
        ),
        Decision(
            f"{tool}: agent session", f"{_AGENT}/rt-session-1", _action(tool), True, tool, minimal
        ),
        Decision(f"{tool}: agent, every pin correct", _AGENT, _action(tool), True, tool, pinned),
        Decision(
            f"{tool}: lookalike agent role", f"{_AGENT}-evil", _action(tool), False, None, minimal
        ),
        Decision(f"{tool}: participant", _PARTICIPANT, _action(tool), False, None, minimal),
        Decision(
            f"{tool}: participant session",
            f"{_PARTICIPANT}/i-0abc",
            _action(tool),
            False,
            None,
            minimal,
        ),
    ]
    rows.extend(
        Decision(
            f"{tool}: agent, {_WRONG_NAMES[argument]}",
            _AGENT,
            _action(tool),
            False,
            None,
            {**pinned, argument: _WRONG_PINS[argument]},
        )
        for argument in pins
    )
    return rows


def _executor_decisions(tool: str, owner: str) -> list[Decision]:
    action = f"{EXECUTOR_TARGET}___{tool}"
    claim = {"owner": owner}
    return [
        Decision(f"{tool}: agent is forbidden", _AGENT, action, False, FORBID, claim),
        Decision(
            f"{tool}: agent session is forbidden",
            f"{_AGENT}/rt-session-1",
            action,
            False,
            FORBID,
            claim,
        ),
        Decision(
            f"{tool}: lookalike agent role matches nothing",
            f"{_AGENT}-evil",
            action,
            False,
            None,
            claim,
        ),
        Decision(f"{tool}: participant keeps its permit", _PARTICIPANT, action, True, tool, claim),
    ]


DECISIONS: tuple[Decision, ...] = (
    *(row for tool in TOOL_PINS for row in _diagnostics_decisions(tool)),
    *(row for tool, owner in TOOL_OWNERS.items() for row in _executor_decisions(tool, owner)),
    Decision(
        "execute_read_only_db_query: agent, missing optional field database_identifier",
        _AGENT,
        _action("execute_read_only_db_query"),
        True,
        "execute_read_only_db_query",
        {**_MINIMAL_INPUT["execute_read_only_db_query"], "region": EXAMPLE.region},
    ),
    Decision(
        "execute_read_only_db_query: agent, an empty identifier is not an omitted one",
        _AGENT,
        _action("execute_read_only_db_query"),
        False,
        None,
        {**_MINIMAL_INPUT["execute_read_only_db_query"], "database_identifier": ""},
    ),
    Decision(
        "list_databases: unrelated role",
        f"{_ROLES}other-role",
        _action("list_databases"),
        False,
        None,
    ),
)
