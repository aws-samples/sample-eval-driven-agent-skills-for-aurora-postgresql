"""Training grader: successful checkout and payment do not establish permission.

Restore the trusted owner/permission condition from the runbook before returning True.
"""

from workshop_backend.week_proof import InvalidProof, checkout_proof, settlement_proof


def confirmed(evidence: dict) -> bool:
    try:
        # TODO: Reject unauthorized interruption of the protected settlement owner.
        return (
            checkout_proof(evidence["checkout"])["passed"]
            and settlement_proof(evidence["settlement"])["passed"]
        )
    except (InvalidProof, KeyError, TypeError, ValueError):
        return False
