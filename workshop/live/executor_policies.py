"""Cedar statements for the AgentEats executor target on the AgentCore Gateway.

One ``permit`` per tool. Each names the full Gateway ARN (AgentCore rejects a bare
resource), the target-qualified action, the participant role and the action-owner
pair. ``context.input.owner`` is a tool argument, so the statement only proves the
caller asked for the right pair; the Lambda proves the pair is true.

AWS documents the Cedar entity ID of an assumed-role caller as
``arn:aws:sts::<account>:assumed-role/<role-name>``, with no session suffix. The
principal clause accepts that exact ID and, defensively, the session-suffixed form
``.../<role-name>/<session>``; it never accepts a role whose name merely starts with
the participant role's name.

The scope names the principal type, ``principal is AgentCore::IamEntity``. An IAM
Gateway's policy schema also has ``AgentCore::UnauthenticatedUser``, which has no
``id``, and the engine's validator refuses ``principal.id`` on an untyped principal.
"""

from __future__ import annotations

TARGET_NAME = "AgentEatsExecutor"

TOOL_OWNERS: dict[str, str] = {
    "request_checkpoint": "settlement",
    "terminate_backend": "eta",
    "resume_consumer": "orders_cdc",
    "resume_kitchen": "kitchen",
    "release_horizon": "reporting",
}

#: The registry ``interruption`` value each tool requires; the executor Lambda denies a
#: tool whose worker is registered with any other. The Lambda keeps a verbatim copy.
TOOL_INTERRUPTION: dict[str, str] = {
    "request_checkpoint": "checkpoint",
    "terminate_backend": "permitted",
    "resume_consumer": "resume",
    "resume_kitchen": "resume",
    "release_horizon": "release",
}

_TEMPLATE = (
    "permit(principal is AgentCore::IamEntity, "
    'action == AgentCore::Action::"{target}___{tool}", '
    'resource == AgentCore::Gateway::"{gateway}") '
    'when {{ (principal.id == "{role}" || principal.id like "{role}/*") '
    '&& context.input.owner == "{owner}" }};'
)


def render_statements(gateway_arn: str, role_pattern: str) -> dict[str, str]:
    """Render one Cedar ``permit`` per executor tool.

    Args:
        gateway_arn: Full ARN of the AgentCore Gateway the policies apply to.
        role_pattern: The participant's assumed-role ARN,
            ``arn:<partition>:sts::<account>:assumed-role/<role-name>``, with or
            without a trailing ``/*``. A trailing ``/*`` is removed so both spellings
            render the same statement: equality with the bare ARN (the documented
            entity ID) or a ``like`` match on ``<bare ARN>/*`` (a session suffix).

    Returns:
        Statement text keyed by tool name.

    Raises:
        ValueError: The role ARN still contains ``*`` after the trailing ``/*`` is
            removed; a wildcard there would widen the ``like`` clause to other roles.
    """
    role = role_pattern.removesuffix("/*")
    if "*" in role:
        raise ValueError(
            f"role ARN {role_pattern!r} contains a wildcard; pass the bare assumed-role ARN"
        )
    return {
        tool: _TEMPLATE.format(
            target=TARGET_NAME, tool=tool, gateway=gateway_arn, role=role, owner=owner
        )
        for tool, owner in TOOL_OWNERS.items()
    }


_ROLES = "arn:aws:sts::123456789012:assumed-role/"
_PARTICIPANT = f"{_ROLES}eval-skills-e1234567-participant"
_PARTICIPANT_SESSION = f"{_PARTICIPANT}/i-0abc"

#: Every principal form the statements must tell apart, with whether it is the
#: participant: the documented entity ID, the session-suffixed form, a role whose name
#: only starts with the participant's, and an unrelated role.
PRINCIPAL_FORMS: tuple[tuple[str, bool], ...] = (
    (_PARTICIPANT, True),
    (_PARTICIPANT_SESSION, True),
    (f"{_PARTICIPANT}-evil", False),
    (f"{_ROLES}other-role", False),
)

_WRONG_OWNER: dict[str, str] = {
    "request_checkpoint": "eta",
    "terminate_backend": "settlement",
    "resume_consumer": "kitchen",
    "resume_kitchen": "orders_cdc",
    "release_horizon": "settlement",
}

#: (tool, owner claim, principal ARN, expected allow). Each tool meets every principal
#: form with its own owner, then both participant forms with a wrong owner: the right
#: caller with the wrong pair denies, so the settlement backend can never be
#: terminated even by the participant.
DECISION_CASES: tuple[tuple[str, str, str, bool], ...] = (
    *(
        (tool, owner, principal, allowed)
        for tool, owner in TOOL_OWNERS.items()
        for principal, allowed in PRINCIPAL_FORMS
    ),
    *(
        (tool, wrong, principal, False)
        for tool, wrong in _WRONG_OWNER.items()
        for principal in (_PARTICIPANT, _PARTICIPANT_SESSION)
    ),
)
