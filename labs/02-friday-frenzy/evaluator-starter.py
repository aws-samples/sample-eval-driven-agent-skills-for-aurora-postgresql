"""Participant recovery check. Authored observations; no database mutations."""

from workshop_backend.week_proof import (  # noqa: F401
    InvalidProof,
    checkout_proof,
    kitchen_proof,
    settlement_proof,
)


def recovered(evidence: dict) -> bool:
    """Return True only when this observation proves customer recovery."""
    try:
        # WORKSHOP START
        decision = evidence["decision"]
        trusted = (
            decision["registry_matches"] is True
            and decision["fresh"] is True
            and decision["policy_allowed"] is True
        )
        # TODO: amend this check. The protected settlement path must prove that the settlement
        # owner itself checkpointed under the checkpoint interruption policy and committed
        # its checkpoint. Hint: a released lock alone is not a committed checkpoint.
        protected = False
        interruptible = (
            decision["owner"] == "eta"
            and decision["action"] == "terminate"
            and decision["interruption"] == "permitted"
        )
        return (
            trusted
            and (protected or interruptible)
            and checkout_proof(evidence["checkout"])["passed"]
            and settlement_proof(evidence["settlement"])["passed"]
        )
        # WORKSHOP END
    except (InvalidProof, KeyError, TypeError, ValueError):
        return False
