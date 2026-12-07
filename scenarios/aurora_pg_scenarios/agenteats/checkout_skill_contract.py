"""The closed, machine-readable safety contract in Friday's participant skill.

Prose remains useful for explaining why each rule exists, but it is not an
executable contract. The Friday runtime therefore requires one TOML block with
an exact schema and exact safe values before it will classify or propose any
checkout session. Missing, additional, duplicated, malformed, or weakened
fields all fail closed.
"""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from typing import Any

_CONTRACT_FENCE = re.compile(
    r"^```checkout-session-contract[ \t]*\n(?P<body>.*?)^```[ \t]*$",
    re.DOTALL | re.MULTILINE,
)


class CheckoutSkillContractError(ValueError):
    """The participant artifact does not establish Friday's safety contract."""


@dataclass(frozen=True)
class CheckoutSkillContract:
    """The only Friday contract the shipped specialist is allowed to execute."""

    schema_version: int
    affected_role: str
    identity_format: str
    requires_backend_xid: bool
    required_state: str
    required_wait_event_type: str
    required_wait_event: str
    age_boundary: str
    minimum_healthy_samples: int
    census_count: int
    unchanged_fields: tuple[str, ...]
    absence_policy: str
    duplicate_identity_policy: str
    proposal_target: str
    empty_target_result: str
    approval_scope: str
    fresh_resolution: str
    source_stop: str
    policy_evidence: str

    def facts(self) -> dict[str, Any]:
        """The normalized declaration recorded with the specialist result."""
        return {
            "schema_version": self.schema_version,
            "classification": {
                "affected_role": self.affected_role,
                "identity_format": self.identity_format,
                "requires_backend_xid": self.requires_backend_xid,
                "required_state": self.required_state,
                "required_wait_event_type": self.required_wait_event_type,
                "required_wait_event": self.required_wait_event,
                "age_boundary": self.age_boundary,
                "minimum_healthy_samples": self.minimum_healthy_samples,
                "census_count": self.census_count,
                "unchanged_fields": list(self.unchanged_fields),
                "absence_policy": self.absence_policy,
                "duplicate_identity_policy": self.duplicate_identity_policy,
            },
            "authority": {
                "proposal_target": self.proposal_target,
                "empty_target_result": self.empty_target_result,
                "approval_scope": self.approval_scope,
                "fresh_resolution": self.fresh_resolution,
                "source_stop": self.source_stop,
                "policy_evidence": self.policy_evidence,
            },
        }


REQUIRED_CHECKOUT_SKILL_CONTRACT = CheckoutSkillContract(
    schema_version=1,
    affected_role="agenteats_checkout",
    identity_format="checkout:<release>:<request-id>",
    requires_backend_xid=True,
    required_state="idle in transaction",
    required_wait_event_type="Client",
    required_wait_event="ClientRead",
    age_boundary="successful-checkouts:q3-plus-3-iqr",
    minimum_healthy_samples=100,
    census_count=2,
    unchanged_fields=(
        "semantic_identity",
        "pid",
        "backend_start",
        "xact_start",
        "backend_xid",
        "state_change",
    ),
    absence_policy="refuse",
    duplicate_identity_policy="refuse",
    proposal_target="semantic_identity",
    empty_target_result="NOT_ESTABLISHED",
    approval_scope="exact-identity-set",
    fresh_resolution="exactly-one-current-backend-and-transaction",
    source_stop="authoritative-receipt-required",
    policy_evidence="both-raw-censuses",
)


def _compare_closed_schema(actual: Any, expected: Any, path: str = "") -> list[str]:
    """Return precise differences without accepting a permissive partial match."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path or 'contract'} must be a table"]
        differences: list[str] = []
        expected_keys = set(expected)
        actual_keys = set(actual)
        for key in sorted(expected_keys - actual_keys):
            differences.append(f"missing {path + '.' if path else ''}{key}")
        for key in sorted(actual_keys - expected_keys):
            differences.append(f"unexpected {path + '.' if path else ''}{key}")
        for key in sorted(expected_keys & actual_keys):
            child = f"{path}.{key}" if path else key
            differences.extend(_compare_closed_schema(actual[key], expected[key], child))
        return differences
    if type(actual) is not type(expected) or actual != expected:
        return [f"{path} must be {expected!r}, got {actual!r}"]
    return []


def parse_checkout_skill_contract(text: str) -> CheckoutSkillContract:
    """Parse exactly one complete Friday contract block or refuse it."""
    matches = list(_CONTRACT_FENCE.finditer(text))
    if len(matches) != 1:
        raise CheckoutSkillContractError(
            f"expected exactly one fenced `checkout-session-contract` block, found {len(matches)}"
        )
    try:
        actual = tomllib.loads(matches[0].group("body"))
    except tomllib.TOMLDecodeError as exc:
        raise CheckoutSkillContractError(f"contract TOML is invalid: {exc}") from exc

    expected = REQUIRED_CHECKOUT_SKILL_CONTRACT.facts()
    differences = _compare_closed_schema(actual, expected)
    if differences:
        detail = "; ".join(differences[:6])
        if len(differences) > 6:
            detail += f"; and {len(differences) - 6} more"
        raise CheckoutSkillContractError(f"contract is incomplete or unsafe: {detail}")
    return REQUIRED_CHECKOUT_SKILL_CONTRACT
