"""Participant acceptance tests for the Friday checkout-session skill."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest
from aurora_pg_scenarios.agenteats.checkout_skill_contract import (
    parse_checkout_skill_contract,
)

REPO_ROOT = Path(os.environ.get("WORKSHOP_ROOT", Path(__file__).resolve().parents[2]))
SKILL_PATH = REPO_ROOT / "skills" / "connection-and-session" / "SKILL.md"

_DEMO_PIDS = (
    "4021",
    "4187",
    "4203",
    "5012",
    "5033",
    "5047",
    "5061",
    "5078",
    "18431",
    "55201",
    "77012",
    "77018",
    "79969",
)


@pytest.fixture(scope="module")
def skill_text() -> str:
    return SKILL_PATH.read_text(encoding="utf-8")


def test_skill_is_completed_without_demo_pid_authority(skill_text: str) -> None:
    assert "TODO" not in skill_text, "complete both bounded Friday TODOs"
    assert not set(_DEMO_PIDS) & set(re.findall(r"\b\d+\b", skill_text)), (
        "the skill must define a reusable rule, not name a demo PID"
    )
    assert not re.search(r"\bpids?\s*(?:=|:|is|are)?\s*\d{3,}\b", skill_text, re.IGNORECASE)
    assert not re.search(r"pg_terminate_backend\(\s*\d+\s*\)", skill_text)


def test_abandonment_requires_identity_and_exact_postgres_state(skill_text: str) -> None:
    normalized = " ".join(skill_text.split())
    for required in (
        "checkout:<release>:<request-id>",
        "state='idle in transaction'",
        "wait_event_type='Client'",
        "wait_event='ClientRead'",
        "backend_xid",
    ):
        assert required in normalized, f"missing abandonment conjunct: {required}"


def test_two_censuses_prove_continuity_and_refuse_duplicate_identities(
    skill_text: str,
) -> None:
    normalized = " ".join(skill_text.lower().split())
    assert "two complete censuses" in normalized
    for required in ("backend_start", "xact_start", "backend_xid", "state_change"):
        assert required in normalized, f"continuity must retain {required}"
    assert "same backend and transaction incarnation" in normalized
    assert "duplicate" in normalized and "fail closed" in normalized


def test_approval_uses_exact_identities_and_fresh_resolution_or_abstains(
    skill_text: str,
) -> None:
    normalized = " ".join(skill_text.lower().split())
    assert "propose semantic identities, not pids" in normalized
    assert "human approval covers exactly that identity set" in normalized
    assert "fresh preflight resolves each approved identity" in normalized
    assert "exactly one current pid" in normalized
    assert "empty safe set returns `not_established`" in normalized
    assert "exact pid list for approval" not in normalized


def test_shipped_runtime_can_parse_the_completed_contract(skill_text: str) -> None:
    contract = parse_checkout_skill_contract(skill_text)
    assert contract.required_state == "idle in transaction"
    assert contract.required_wait_event_type == "Client"
    assert contract.required_wait_event == "ClientRead"
    assert contract.proposal_target == "semantic_identity"
