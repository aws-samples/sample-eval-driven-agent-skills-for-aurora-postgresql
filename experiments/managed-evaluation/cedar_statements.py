"""The experiment role's temporary Cedar statements, rendered by the workshop's own renderer.

They mirror the agent role's ten diagnostics permits and its forbid on every executor tool,
with the experiment role as the only principal. ``deploy.py cedar`` deploys them as one
stack on the rehearsal's policy engine, after checking that the same renderer reproduces
the agent role's live statements. Teardown deletes that stack.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "workshop/live"))
import diagnostics_policies  # noqa: E402

PREFIX = "mee_"
MAX_NAME = 48


class StatementDrift(RuntimeError):
    """The engine's agent statements differ from the renderer's; nothing was added."""


def live_name(key: str) -> str:
    """The name the rehearsal stack gives the agent role's statement for ``key``."""
    if key == diagnostics_policies.FORBID:
        return "forbid_agent_executor"
    return f"diagnostics_{key}"


def experiment_name(key: str) -> str:
    name = PREFIX + live_name(key)
    if len(name) > MAX_NAME:
        raise ValueError(f"Policy name {name!r} is longer than {MAX_NAME} characters")
    return name


def normalized(statement: str) -> str:
    """Collapse whitespace, which CloudFormation's folded scalars may change.

    Used to compare rendered text with live text, never for the agent digest.
    """
    return " ".join(statement.split())


def require_mirror(rendered_for_agent: dict[str, str], live: dict[str, str]) -> None:
    """Refuse unless the renderer reproduces every agent statement on the engine.

    Raises:
        StatementDrift: A statement is missing or differs, beyond whitespace.
    """
    for key, statement in rendered_for_agent.items():
        name = live_name(key)
        if name not in live:
            raise StatementDrift(f"The engine has no statement named {name}")
        if normalized(live[name]) != normalized(statement):
            raise StatementDrift(f"The engine's {name} differs from the renderer's output")


def require_no_experiment_statements(live: dict[str, str]) -> None:
    """Refuse if any statement already carries the experiment prefix.

    Raises:
        StatementDrift: Names the pre-existing offenders; nothing was added.
    """
    found = sorted(name for name in live if name.startswith(PREFIX))
    if found:
        raise StatementDrift(f"The engine already has experiment statements: {found}")


def require_deployed(live: dict[str, str], statements: dict[str, str]) -> None:
    """Refuse unless the engine's experiment statements are exactly ``statements``.

    Raises:
        StatementDrift: A statement is missing, extra or differs beyond whitespace.
    """
    expected = {experiment_name(key): text for key, text in statements.items()}
    actual = {name: text for name, text in live.items() if name.startswith(PREFIX)}
    missing, extra = (
        sorted(expected.keys() - actual.keys()),
        sorted(actual.keys() - expected.keys()),
    )
    different = sorted(
        name
        for name in expected.keys() & actual.keys()
        if normalized(actual[name]) != normalized(expected[name])
    )
    if missing or extra or different:
        raise StatementDrift(
            f"Experiment statements differ: missing {missing}, extra {extra}, different {different}"
        )


def agent_digest(live: dict[str, str]) -> str:
    """One digest over the raw text of every statement the experiment did not add."""
    kept = sorted((name, text) for name, text in live.items() if not name.startswith(PREFIX))
    return hashlib.sha256(json.dumps(kept).encode()).hexdigest()


def live_statements(control, policy_engine_id: str) -> dict[str, str]:
    """Every statement on the engine, by name, read through ``GetPolicy``."""
    statements: dict[str, str] = {}
    token = None
    while True:
        extra = {"nextToken": token} if token else {}
        page = control.list_policies(policyEngineId=policy_engine_id, **extra)
        for policy in page["policies"]:
            detail = control.get_policy(
                policyEngineId=policy_engine_id, policyId=policy["policyId"]
            )
            cedar = detail["definition"].get("cedar")
            if not cedar or "statement" not in cedar:
                raise StatementDrift(
                    f"Policy {detail['name']} has no cedar statement in its definition"
                )
            statements[detail["name"]] = cedar["statement"]
        token = page.get("nextToken")
        if not token:
            return statements


def policy_template(statements: dict[str, str], policy_engine_id: str) -> dict:
    """A CloudFormation template that adds ``statements`` under experiment names."""
    resources = {}
    for key, statement in sorted(statements.items()):
        name = experiment_name(key)
        logical = "".join(part.capitalize() for part in name.split("_"))
        resources[logical] = {
            "Type": "AWS::BedrockAgentCore::Policy",
            "Properties": {
                "PolicyEngineId": policy_engine_id,
                "Name": name,
                "Description": "DAT432 managed evaluation experiment only; deleted at teardown.",
                "Definition": {"Cedar": {"Statement": statement}},
            },
        }
    return {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": "Temporary Cedar statements for the managed evaluation experiment role.",
        "Resources": resources,
    }
