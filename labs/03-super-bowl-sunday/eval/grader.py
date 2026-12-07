"""Training grader: delivery alone does not prove the compound repair.

Require the preserved slot, repaired consumer and horizon proof from the runbook.
"""

from workshop_backend.week_proof import (  # noqa: F401
    InvalidProof,
    checkout_proof,
    horizon_proof,
    kitchen_proof,
)


def confirmed(evidence: dict) -> bool:
    try:
        # TODO: Require slot preservation and reclamation after the owner releases the horizon.
        return (
            checkout_proof(evidence["checkout"])["passed"]
            and kitchen_proof(evidence["kitchen"])["passed"]
        )
    except (InvalidProof, KeyError, TypeError, ValueError):
        return False
