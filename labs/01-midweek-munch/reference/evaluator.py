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
        config = evidence["configuration"]
        return (
            config["redundant_setting_removed"] is True
            and len(config["acknowledged_services"]) == 2
            and set(config["acknowledged_services"]) == {"menu-app-service", "checkout-service"}
            and config["connections_recycled"] is True
            and config["restart_verified"] is True
            and checkout_proof(evidence["checkout"])["passed"]
        )
        # WORKSHOP END
    except (InvalidProof, KeyError, TypeError, ValueError):
        return False
