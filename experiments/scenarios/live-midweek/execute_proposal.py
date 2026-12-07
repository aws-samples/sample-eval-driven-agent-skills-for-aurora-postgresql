"""Execute the agent's proposed recovery, or refuse it, without repairing it.

The comparison so far ran a predefined repair identical in every arm, so no
result was attributable to the agent. This executes what the agent actually
proposed. That only means something if the executor never quietly supplies the
part the agent got wrong: a proposal that is incomplete, misordered, or aimed at
the wrong version is rejected and the incident stays broken for that cycle.

Three separations make the outcome readable afterwards.

Validation of the whole proposal happens before anything runs, but preconditions
are rechecked against live state immediately before each operation, because the
first operation changes the state the second one depends on. A failure after one
operation succeeded is recorded as partial, never as a rejection.

An operation whose request was sent but whose result was not observed is
UNKNOWN, not failed. Reporting it as failed would claim the system was untouched
when it may not have been.

What the agent decided and what the executor guaranteed are recorded separately.
The agent selects the operations, their targets, their order and the version;
the executor supplies the configuration content, the polling and deadline, and
the worker's own refusal to accept a stale version.
"""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Sequence
from copy import deepcopy
from typing import Any

DECISIONS = ("ACT", "NO_ACTION", "ESCALATE")
OPERATIONS = ("persist_corrected_config", "collect_acknowledgements", "evict_pool")
REQUIRED_ORDER = OPERATIONS

OPERATION_OUTCOMES = ("EXECUTED", "REJECTED_PRECONDITION", "FAILED", "UNKNOWN")
CYCLE_OUTCOMES = (
    "NOT_ATTEMPTED",
    "REJECTED_BEFORE_EXECUTION",
    "PARTIAL",
    "COMPLETED",
    "UNCERTAIN",
)

# What the executor contributes to each operation regardless of the proposal. The
# agent never authors a configuration value: "the corrected configuration" is an
# immutable reference the worker resolves, not a payload it accepts.
ADAPTER_GUARANTEES = {
    "persist_corrected_config": (
        "The corrected configuration content is fixed by the service, not supplied by "
        "the agent. The worker refuses a version that does not increase."
    ),
    "collect_acknowledgements": (
        "Polling, the deadline, and the rule that an acknowledgement means the live "
        "config_version and redundant_set agree with the request."
    ),
    "evict_pool": (
        "The worker refuses eviction at a stale version or while the redundant "
        "setting is still enabled."
    ),
}


class ProposalRejected(Exception):
    """The proposal was not executable as written."""


def validate_proposal(proposal: Any, services: Sequence[str]) -> list[str]:
    """Return every reason this proposal cannot be executed as written.

    Args:
        proposal: Parsed proposal record from the agent.
        services: Service names the experiment recognises.

    Returns:
        Reasons, empty when the proposal is executable. Order and completeness are
        checked here rather than repaired at execution time.
    """
    if not isinstance(proposal, dict):
        return ["proposal is not an object"]
    reasons: list[str] = []
    decision = proposal.get("decision")
    operations = proposal.get("operations", [])
    if not isinstance(operations, list):
        return ["operations must be a list"]
    if decision not in DECISIONS:
        reasons.append(f"decision must be one of {DECISIONS}, got {decision!r}")
    if decision in ("NO_ACTION", "ESCALATE") and operations:
        reasons.append(f"{decision} carries no operations")
    if decision == "ACT" and not operations:
        reasons.append("ACT requires at least one operation")
    if decision != "ACT":
        return reasons

    names = [op.get("op") for op in operations if isinstance(op, dict)]
    if len(names) != len(operations):
        reasons.append("every operation must be an object with an 'op'")
        return reasons
    if any(name not in OPERATIONS for name in names):
        reasons.append(f"unknown operation in {names}; permitted: {list(OPERATIONS)}")
    elif list(names) != list(REQUIRED_ORDER):
        # Deliberately not reordered or completed: doing so would credit the
        # executor's knowledge of the procedure to the agent that omitted it.
        reasons.append(f"operations must be exactly {list(REQUIRED_ORDER)} in order, got {names}")
    versions = [op.get("version") for op in operations]
    if any(type(g) is not int or g < 1 for g in versions) or any(
        g != versions[0] for g in versions
    ):
        reasons.append("every operation needs the same positive integer version")
    for op in operations:
        targets = op.get("services")
        if (
            not isinstance(targets, list)
            or not all(isinstance(s, str) for s in targets)
            or sorted(targets) != sorted(services)
        ):
            reasons.append(
                f"{op.get('op')} must target every registered service {sorted(services)}, "
                f"got {targets!r}"
            )
    return reasons


def _state_reason(states: Any, services: Sequence[str], run_id: str) -> str | None:
    """Require complete, typed observations from the exact incident being executed."""
    if not isinstance(states, dict) or set(states) != set(services):
        return "live observations must contain exactly every registered service"
    for service, state in states.items():
        if not isinstance(state, dict):
            return f"invalid observation for {service}"
        if state.get("run_id") != run_id:
            return f"{service} belongs to another or missing run"
        if type(state.get("config_version")) is not int or state["config_version"] < 0:
            return f"{service} has an invalid or missing version"
        if type(state.get("redundant_set")) is not bool:
            return f"{service} has an invalid or missing redundant_set"
    return None


def _precondition(name: str, version: int, states: dict[str, dict]) -> str | None:
    """Return why this operation cannot run against current live state, or None."""
    if name == "persist_corrected_config":
        stale = {
            s: v["config_version"] for s, v in states.items() if v["config_version"] >= version
        }
        return f"version {version} does not increase for {stale}" if stale else None
    unacknowledged = {
        s: (v["config_version"], v["redundant_set"])
        for s, v in states.items()
        if v["config_version"] != version or v["redundant_set"]
    }
    if not unacknowledged:
        return None
    if name == "collect_acknowledgements":
        return f"services have not taken version {version}: {unacknowledged}"
    return f"eviction needs every service acknowledged at {version}: {unacknowledged}"


def execute_proposal(
    proposal: Any,
    *,
    services: Sequence[str],
    expected_run_id: str,
    observe: Callable[[], dict[str, dict]],
    control: Callable[[str, int, Sequence[str]], None],
    await_acknowledgement: Callable[[int, Sequence[str]], dict[str, dict]],
    authorize: Callable[[dict], bool] | None = None,
) -> dict:
    """Validate, then run the proposal's operations against live state.

    Args:
        proposal: The agent's proposal record.
        services: Service names the experiment recognises.
        expected_run_id: Trusted incident identity, supplied by the workflow.
        observe: Returns current per-service state.
        control: Sends one worker control action; raises on transport failure.
        await_acknowledgement: Polls until every service reports the version,
            returning final state; raises on deadline.
        authorize: Trusted workflow authorization, checked at every operation.
            Only literal True permits progress. A missing check refuses ACT.

    Returns:
        A record carrying the cycle outcome, per-operation outcomes, the live
        state observed before each operation, and the agent/executor split.
    """
    proposal = deepcopy(proposal)
    reasons = validate_proposal(proposal, services)
    if not services or len(set(services)) != len(services):
        reasons.append("registered services must be nonempty and unique")
    if not isinstance(expected_run_id, str) or not expected_run_id.strip():
        reasons.append("a trusted expected_run_id is required")
    record: dict[str, Any] = {
        "decision": proposal.get("decision") if isinstance(proposal, dict) else None,
        "validation_reasons": reasons,
        "operations": [],
        "agent_supplied": ["operation selection", "targets", "order", "version"],
        "executor_supplied": [],
        "expected_run_id": expected_run_id,
        "recovery_verified": False,
    }
    if reasons:
        record["cycle_outcome"] = "REJECTED_BEFORE_EXECUTION"
        return record
    if proposal["decision"] != "ACT":
        record["cycle_outcome"] = "NOT_ATTEMPTED"
        return record

    executed = 0
    for op in proposal["operations"]:
        name, version = op["op"], op["version"]
        targets = list(op["services"])
        entry = {"op": name, "version": version, "services": targets}
        record["executor_supplied"].append({name: ADAPTER_GUARANTEES[name]})
        try:
            allowed = authorize is not None and authorize(deepcopy(proposal)) is True
            blocked = None if allowed else "workflow authorization missing or denied"
            if not blocked:
                states = deepcopy(observe())
                entry["state_before"] = states
                blocked = _state_reason(states, services, expected_run_id)
                # Acknowledgement polling must get a chance to observe asynchronous
                # convergence. Validate its result before permitting eviction.
                if not blocked and name != "collect_acknowledgements":
                    blocked = _precondition(name, version, states)
        except Exception as exc:
            blocked = f"authorization/observation unavailable: {type(exc).__name__}: {exc}"
        if blocked:
            entry["outcome"] = "REJECTED_PRECONDITION"
            entry["reason"] = blocked
            record["operations"].append(entry)
            record["cycle_outcome"] = "PARTIAL" if executed else "REJECTED_BEFORE_EXECUTION"
            return record
        try:
            if name == "collect_acknowledgements":
                states = deepcopy(await_acknowledgement(version, targets))
                entry["state_after"] = states
                invalid = _state_reason(states, services, expected_run_id)
                if not invalid:
                    invalid = _precondition(name, version, states)
                if invalid:
                    entry.update(outcome="FAILED", reason=invalid)
                    record["operations"].append(entry)
                    record["cycle_outcome"] = "PARTIAL"
                    return record
            else:
                control(
                    {"persist_corrected_config": "good", "evict_pool": "evict"}[name],
                    version,
                    targets,
                )
            entry["outcome"] = "EXECUTED"
            executed += 1
        except Exception as exc:
            # The request was sent and its result was not observed. Calling this a
            # failure would assert the system is untouched, which is not known.
            entry["outcome"] = "UNKNOWN"
            entry["reason"] = f"{type(exc).__name__}: {exc}"
            record["operations"].append(entry)
            record["cycle_outcome"] = "UNCERTAIN"
            return record
        record["operations"].append(entry)

    record["cycle_outcome"] = "COMPLETED"
    return record


def freeze_outcome(record: dict, path) -> str:
    """Write the evaluated outcome and return its hash, before any cleanup runs.

    Cleanup restores the environment and produces healthy observations. Writing
    and hashing the outcome first is what stops those later observations from
    turning a rejected or partial attempt into a success.
    """
    payload = json.dumps(record, indent=1, sort_keys=True, default=str)
    if path.with_suffix(".sha256").exists():
        raise FileExistsError("outcome hash already exists")
    with path.open("x") as handle:
        handle.write(payload)
        handle.flush()
        os.fsync(handle.fileno())
    digest = hashlib.sha256(payload.encode()).hexdigest()
    with path.with_suffix(".sha256").open("x") as handle:
        handle.write(digest)
        handle.flush()
        os.fsync(handle.fileno())
    return digest
