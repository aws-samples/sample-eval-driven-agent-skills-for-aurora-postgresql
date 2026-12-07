"""Friday's semantic-identity skill scaffold and completed checkpoint."""

from __future__ import annotations

import re
from pathlib import Path

from aurora_pg_scenarios.agenteats.checkout_skill_contract import (
    parse_checkout_skill_contract,
)
from workshop_backend.skill_service import SkillService

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_PATH = REPO_ROOT / "skills" / "connection-and-session" / "SKILL.md"
CHECKPOINT_PATH = REPO_ROOT / "checkpoints" / "02_connection_and_session_skill.md"

REGISTERED_MCP_TOOLS = {
    "get_session_census",
    "get_lock_info",
    "recommend_terminate_backend",
}


def _assert_common_contract(text: str, tmp_path: Path) -> None:
    assert re.search(r"^name:\s*connection-and-session$", text, re.MULTILINE)
    assert "checkout:<release>:<request-id>" in text
    assert "backend_start" in text
    assert "xact_start" in text
    assert "backend_xid" in text
    assert "state_change" in text
    assert "exact semantic" in text.lower()
    assert "PID as the durable target" in text
    assert not any(literal in text for literal in ("4187", "79969", "84200"))

    named = set(
        re.findall(
            r"`(get_\w+|run_\w+|create_\w+|recommend_\w+|explain_\w+)`",
            text,
        )
    )
    assert not (named - REGISTERED_MCP_TOOLS)

    skills_dir = tmp_path / "skills"
    target = skills_dir / "connection-and-session"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text(text, encoding="utf-8")
    skill = SkillService(skills_dir=skills_dir).list_skills()[0]
    titles = [section["title"].lower() for section in skill["sections"]]
    for required in ("pre-flight", "execution", "validation", "rollback / escalation"):
        assert any(required in title for title in titles), titles


def test_shipped_skill_is_a_bounded_contract_scaffold(tmp_path: Path) -> None:
    text = SKILL_PATH.read_text(encoding="utf-8")
    _assert_common_contract(text, tmp_path)
    assert text.count("TODO(task 2") == 2


def test_checkpoint_completes_the_semantic_safety_contract(tmp_path: Path) -> None:
    text = CHECKPOINT_PATH.read_text(encoding="utf-8")
    _assert_common_contract(text, tmp_path)
    assert "TODO" not in text
    for required in (
        "state='idle in transaction'",
        "wait_event_type='Client'",
        "wait_event='ClientRead'",
        "present in both censuses",
        "Duplicate or unresolvable identities fail closed",
        "approval covers exactly that identity set",
        "empty safe set returns `NOT_ESTABLISHED`",
    ):
        assert required in text
    contract = parse_checkout_skill_contract(text)
    assert contract.census_count == 2
    assert contract.empty_target_result == "NOT_ESTABLISHED"


def test_checkpoint_is_not_the_scaffold() -> None:
    assert SKILL_PATH.read_bytes() != CHECKPOINT_PATH.read_bytes()
