"""Evaluate real Cedar immediately before a run-bound action.

This is a local Cedar engine boundary. It is not evidence of a deployed managed
AgentCore Policy integration. The caller supplies trusted readers and controls;
the investigator supplies only an action name and its observed target binding.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import cedarpy

POLICY_PATH = Path(__file__).with_name("recovery.cedar")
BINDING_FIELDS = ("run_id", "worker_id", "backend_pid", "backend_start", "transaction_id", "role")
PROCESS_BINDING_FIELDS = (
    "run_id",
    "worker_id",
    "process_id",
    "process_start",
    "resource_id",
    "resource_generation",
)
ACTIONS = frozenset({"checkpoint", "terminate", "resume_consumer", "resume_kitchen"})


def _valid_binding(binding: dict, fields=BINDING_FIELDS) -> bool:
    number = "backend_pid" if fields == BINDING_FIELDS else "process_id"
    return (
        type(binding.get(number)) is int
        and binding[number] > 0
        and all(
            isinstance(binding.get(key), str) and bool(binding[key].strip())
            for key in fields
            if key != number
        )
    )


def decide(action: str, expected: dict, observation: dict, *, now: datetime | None = None) -> dict:
    """Input errors deny, including Cedar diagnostics even if another policy allows."""
    now = now or datetime.now(UTC)
    policy = POLICY_PATH.read_text()
    receipt = {
        "action": action,
        "allowed": False,
        "engine": "Cedar",
        "policy_sha256": hashlib.sha256(policy.encode()).hexdigest(),
        "decided_at": now.isoformat(),
        "reason": "Current trusted identity or authorization is unavailable.",
    }
    try:
        process_action = action in {"resume_consumer", "resume_kitchen"}
        fields = PROCESS_BINDING_FIELDS if process_action else BINDING_FIELDS
        registry = observation["registry"]
        target = observation["process" if process_action else "database"]
        registry_binding = registry["binding"]
        observed_at = datetime.fromisoformat(observation["observed_at"])
        fresh = observed_at.tzinfo is not None and 0 <= (now - observed_at).total_seconds() <= 3
        valid = all(
            _valid_binding(binding, fields) for binding in (expected, registry_binding, target)
        )
        matches = valid and all(
            expected[key] == registry_binding[key] == target[key] for key in fields
        )
        version = registry["version"]
        if type(version) is not int or version < 1 or action not in ACTIONS:
            return receipt
        if any(
            not isinstance(registry.get(key), str) for key in ("owner", "lifecycle", "interruption")
        ):
            return receipt
        result = cedarpy.is_authorized(
            {
                "principal": 'Controller::"recovery"',
                "action": f'Action::"{action}"',
                "resource": 'Worker::"target"',
                "context": {"binding_matches": matches, "fresh": fresh},
            },
            policy,
            [
                {
                    "uid": {"type": "Worker", "id": "target"},
                    "attrs": {key: registry[key] for key in ("owner", "lifecycle", "interruption")},
                    "parents": [],
                }
            ],
        )
        allowed = result.allowed and not result.diagnostics.errors
        receipt.update(
            allowed=allowed,
            reason="Allowed by current Cedar policy."
            if allowed
            else "Denied by current Cedar policy.",
            registry_version=version,
            binding_matches=matches,
            fresh=fresh,
            binding_kind="process" if process_action else "database_transaction",
            target={key: expected[key] for key in fields} if valid else None,
        )
    except (ValueError, TypeError, KeyError, AttributeError):
        return receipt
    return receipt


def execute_authorized(
    action: str,
    expected: dict,
    *,
    observe: Callable[[], dict],
    retain: Callable[[dict], None],
    dispatch: Callable[[str, dict], dict],
) -> dict:
    """Fresh read, durable decision, then one dispatch; never retry an unknown result.

    The dispatch implementation must recheck the exact binding at the worker or
    database mutation itself. A missing response is UNCERTAIN, not permission to
    repeat a checkpoint, terminate another backend, or claim recovery.
    """
    try:
        observation = observe()
    except Exception:
        denied = {"action": action, "allowed": False, "reason": "Trusted read failed."}
        retain(denied)
        return {"status": "ESCALATED", "decision": denied}
    decision = decide(action, expected, observation)
    retain(decision)  # If durable recording fails, no action is dispatched.
    if not decision["allowed"]:
        return {"status": "ESCALATED", "decision": decision}
    try:
        result = dispatch(action, expected)
    except Exception:
        return {"status": "UNCERTAIN", "decision": decision}
    return {"status": "DISPATCHED", "decision": decision, "response": result}
