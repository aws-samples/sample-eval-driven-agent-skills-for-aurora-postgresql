"""The three independent skills composed by Super Bowl Sunday."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from agenteats.scenarios.skill_contract import CensusScope, parse_census_scope
from workshop_backend.skill_service import SkillService

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / "skills"
HORIZON_CHECKPOINT = REPO_ROOT / "checkpoints" / "03_horizon_scope.txt"
CAPSTONE_SKILLS = (
    "vacuum-analysis",
    "replication-impact",
    "locks-and-concurrency",
)

REGISTERED_TOOLS = {
    "get_vacuum_status",
    "get_index_usage",
    "get_fk_index_gaps",
    "get_invalid_indexes",
    "get_table_stats",
    "explain_query_plan",
    "get_session_census",
    "get_relation_lock_census",
    "get_replication_slot_status",
    "get_index_build_progress",
    "get_lock_info",
    "get_slow_queries",
    "create_index",
    "run_vacuum",
    "recommend_terminate_backend",
}

WORKSHOP_LITERALS = ("8412", "312", "6:12", "SUPERBOWL25", "orders_2026_02")


def _read(name: str) -> str:
    path = SKILLS_DIR / name / "SKILL.md"
    assert path.is_file(), f"missing skill artifact: {path}"
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("name", CAPSTONE_SKILLS)
def test_front_matter_names_the_directory(name: str) -> None:
    match = re.search(r"^name:\s*(\S+)", _read(name), re.MULTILINE)
    assert match is not None
    assert match.group(1) == name


@pytest.mark.parametrize("name", CAPSTONE_SKILLS)
def test_skill_service_parses_the_production_anatomy(name: str) -> None:
    catalog = SkillService(skills_dir=SKILLS_DIR).list_skills()
    by_name = {skill["name"]: skill for skill in catalog}
    titles = [section["title"].lower() for section in by_name[name]["sections"]]
    for required in ("pre-flight", "execution", "validation", "rollback / escalation"):
        assert any(required in title for title in titles), (name, required, titles)


@pytest.mark.parametrize("name", CAPSTONE_SKILLS)
def test_skills_name_only_registered_tools_and_no_demo_ids(name: str) -> None:
    text = _read(name)
    named = set(
        re.findall(
            r"`(get_\w+|run_\w+|create_\w+|recommend_\w+|explain_\w+)`",
            text,
        )
    )
    assert not (named - REGISTERED_TOOLS), named - REGISTERED_TOOLS
    for literal in WORKSHOP_LITERALS:
        assert literal not in text


def test_supplied_vacuum_skill_accounts_for_the_cluster_horizon() -> None:
    text = _read("vacuum-analysis")
    assert "backend_xmin" in text
    assert "every instance" in text
    assert "catalog_xmin" in text
    assert "not the mechanism" in text
    assert "TODO(task 3 - horizon coverage)" not in text
    assert parse_census_scope(text) == CensusScope(
        instances="cluster-wide",
        reader_holders="accounted",
    )


def test_horizon_checkpoint_is_the_generalized_reference() -> None:
    fields = HORIZON_CHECKPOINT.read_text(encoding="utf-8")
    scope = parse_census_scope(f"```census-scope\n{fields}```\n")
    assert scope == CensusScope(
        instances="cluster-wide",
        reader_holders="accounted",
    )


def test_replication_skill_owns_read_staleness_and_slot_health_only() -> None:
    text = _read("replication-impact").lower()
    assert "aurorareplicalag" in text
    assert "active and inactive" in text
    assert "without filtering on `active`" in text
    assert "not proof of user-table vacuum retention" in text
    assert "pg_cancel_backend" not in text


def test_lock_skill_forbids_terminating_waiters_or_holders() -> None:
    text = _read("locks-and-concurrency").lower()
    assert "pg_terminate_backend" in text
    assert "never terminate the waiters or the holders" in text
    assert "spread the write" in text
