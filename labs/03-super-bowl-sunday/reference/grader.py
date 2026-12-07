"""Participant recovery check. Authored observations; no database mutations."""

from workshop_backend.week_proof import (  # noqa: F401
    InvalidProof,
    checkout_proof,
    horizon_proof,
    kitchen_proof,
    settlement_proof,
)


def confirmed(evidence: dict) -> bool:
    """Return True only when this observation proves customer recovery."""
    try:
        # WORKSHOP START
        committed = set(evidence["checkout"]["committed_order_ids"])
        delivered_cohort = {row["order_id"] for row in evidence["kitchen"]["orders"]}
        return (
            evidence["slot_preserved"] is True
            and evidence["consumer_repaired"] is True
            and checkout_proof(evidence["checkout"])["passed"]
            and committed == delivered_cohort
            and kitchen_proof(evidence["kitchen"])["passed"]
            and horizon_proof(evidence["horizon"])["passed"]
        )
        # WORKSHOP END
    except (InvalidProof, KeyError, TypeError, ValueError):
        return False
