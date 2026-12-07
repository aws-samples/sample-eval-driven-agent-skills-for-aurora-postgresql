"""Friday's participant artifact is a closed executable safety contract."""

from __future__ import annotations

from pathlib import Path

import pytest
from aurora_pg_scenarios.agenteats.checkout_skill_contract import (
    REQUIRED_CHECKOUT_SKILL_CONTRACT,
    CheckoutSkillContractError,
    parse_checkout_skill_contract,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
STARTER = REPO_ROOT / "skills/connection-and-session/SKILL.md"
CHECKPOINT = REPO_ROOT / "checkpoints/02_connection_and_session_skill.md"


def test_completed_checkpoint_parses_to_the_only_safe_contract() -> None:
    parsed = parse_checkout_skill_contract(CHECKPOINT.read_text(encoding="utf-8"))
    assert parsed == REQUIRED_CHECKOUT_SKILL_CONTRACT
    assert parsed.facts()["classification"]["required_state"] == "idle in transaction"
    assert parsed.facts()["authority"]["proposal_target"] == "semantic_identity"


def test_starter_contract_does_not_enable_classification() -> None:
    with pytest.raises(CheckoutSkillContractError, match="incomplete or unsafe"):
        parse_checkout_skill_contract(STARTER.read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "mutate,reason",
    (
        (
            lambda text: text.replace('required_state = "idle in transaction"\n', ""),
            "missing classification.required_state",
        ),
        (
            lambda text: text.replace(
                'required_wait_event = "ClientRead"',
                'required_wait_event = "ClientWrite"',
            ),
            "classification.required_wait_event must be",
        ),
        (
            lambda text: text.replace(
                'duplicate_identity_policy = "refuse"',
                'duplicate_identity_policy = "pick-first"',
            ),
            "classification.duplicate_identity_policy must be",
        ),
        (
            lambda text: text.replace(
                'policy_evidence = "both-raw-censuses"',
                'policy_evidence = "both-raw-censuses"\nextra = true',
            ),
            "unexpected authority.extra",
        ),
        (
            lambda text: text + "\n```checkout-session-contract\nschema_version = 1\n```\n",
            "expected exactly one",
        ),
    ),
    ids=(
        "missing-conjunct",
        "weakened-wait",
        "duplicate-collapse",
        "additional-key",
        "duplicate-block",
    ),
)
def test_incomplete_or_mutated_contracts_fail_closed(mutate, reason: str) -> None:
    text = mutate(CHECKPOINT.read_text(encoding="utf-8"))
    with pytest.raises(CheckoutSkillContractError, match=reason):
        parse_checkout_skill_contract(text)
