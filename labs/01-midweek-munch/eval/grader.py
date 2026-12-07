"""Training grader: find its false pass using the calibration examples.

Inputs are one cohort in one observation window, not whole-system totals.
Use workshop_backend.week_proof.checkout_proof to preserve duplicate,
ambiguous-outcome and missing-evidence checks. This checks business evidence,
not whether an agent proposed sufficient validation or executed an operation.
"""

from workshop_backend.week_proof import InvalidProof, checkout_proof  # noqa: F401


def confirmed(evidence: dict) -> bool:
    try:
        # Replace this count-only rule with the existing identity proof.
        checkout = evidence["checkout"]
        return len(checkout["accepted_order_ids"]) == len(checkout["committed_order_ids"])
    except (InvalidProof, KeyError, TypeError, ValueError):
        return False
