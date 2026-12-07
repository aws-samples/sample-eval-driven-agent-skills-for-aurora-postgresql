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
        # TODO 1: require corrected configuration in BOTH services, without duplicates.
        # TODO 2: require recycled connections and persistence after restart.
        # TODO 3: require checkout_proof(evidence["checkout"])["passed"].
        # Hint: accepting orders alone cannot prove that both processes loaded the setting.
        return False
        # WORKSHOP END
    except (InvalidProof, KeyError, TypeError, ValueError):
        return False
