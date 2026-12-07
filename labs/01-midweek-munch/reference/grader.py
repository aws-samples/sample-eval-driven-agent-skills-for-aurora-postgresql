"""Solution business-evidence grader; does not grade agent prose."""

from workshop_backend.week_proof import InvalidProof, checkout_proof


def confirmed(evidence: dict) -> bool:
    try:
        return checkout_proof(evidence["checkout"])["passed"]
    except (InvalidProof, KeyError, TypeError, ValueError):
        return False
