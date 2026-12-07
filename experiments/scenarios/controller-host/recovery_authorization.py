"""Explicit operator grant for one isolated run, separate from agent submission.

This is a bounded experiment authorization adapter, not an AgentCore/Cedar policy
decision. The operator stages the grant; the model can only submit a proposal.
"""

from __future__ import annotations

from datetime import UTC, datetime

OPERATIONS = ("persist_corrected_config", "collect_acknowledgements", "evict_pool")
SERVICES = ("menu-app-service", "checkout-service")


def authorize(
    grant: dict,
    proposal: dict,
    *,
    run_id: str,
    source_sha: str,
    tool_events: list[dict],
    at: datetime | None = None,
) -> tuple[bool, list[str]]:
    """Validate scope, expiry and successful pre-submission observation references."""
    reasons = []
    if grant.get("kind") != "isolated-recovery-authorization" or grant.get("approved") is not True:
        reasons.append("no explicit operator authorization")
    if grant.get("run_id") != run_id or grant.get("source_sha") != source_sha:
        reasons.append("grant does not identify this run and frozen source")
    try:
        expires = datetime.fromisoformat(grant["expires_at"])
        if expires.tzinfo is None or expires <= (at or datetime.now(UTC)):
            reasons.append("grant has expired or has no timezone")
    except (KeyError, TypeError, ValueError):
        reasons.append("grant needs a valid expiry")
    if grant.get("services") != list(SERVICES) or grant.get("operations") != list(OPERATIONS):
        reasons.append("grant scope differs from the isolated service procedure")
    if type(grant.get("version")) is not int or grant["version"] != 2:
        reasons.append("grant must identify the declared version 2")
    if proposal.get("status") != "RECORDED":
        reasons.append("proposal was not recorded as well formed")
    if not isinstance(proposal.get("rationale"), str) or not proposal["rationale"].strip():
        reasons.append("proposal has no rationale")
    operations = proposal.get("operations", [])
    if not isinstance(operations, list):
        return False, [*reasons, "operations must be a list"]
    for operation in operations:
        if not isinstance(operation, dict) or operation.get("version") != grant.get("version"):
            reasons.append("proposal version is outside the grant")
    try:
        submitted = datetime.fromisoformat(proposal["recorded_at"])
        if submitted.tzinfo is None:
            raise ValueError("submission has no timezone")
    except (KeyError, TypeError, ValueError):
        return False, [*reasons, "proposal has no valid submission time"]
    evidence = {}
    for event in tool_events:
        try:
            observed = datetime.fromisoformat(event["time"])
            result = event.get("result")
            if (
                event.get("phase") == "after"
                and not event.get("exception")
                and observed.tzinfo is not None
                and observed <= submitted
                and isinstance(result, dict)
                and result.get("status") == "success"
                and event["tool"]["name"] != "propose_recovery"
            ):
                evidence[event["tool"]["toolUseId"]] = event["tool"]["name"]
        except (KeyError, TypeError, ValueError):
            continue
    references = proposal.get("evidence_refs")
    if (
        not isinstance(references, list)
        or not references
        or any(not isinstance(ref, str) or ref not in evidence for ref in references)
    ):
        reasons.append("proposal references absent, failed, or post-submission evidence")
    elif "read_midweek_workload_evidence" not in {evidence[ref] for ref in references}:
        reasons.append("proposal does not cite the live application/Proxy observation")
    return not reasons, reasons
