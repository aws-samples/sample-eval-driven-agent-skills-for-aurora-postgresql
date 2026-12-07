"""The sql-plan-analysis skill artifact.

The Lunch Spike skilled run replays `sql-plan-analysis@1`; docs/02 §Scenario 1
specifies the discipline it must encode. These tests pin the artifact itself:
the file exists where SkillService and the live agent load it, the safety gates
appear in causal order (load evidence -> top SQL -> access-path census -> plan ->
approval -> cancel -> guardrail -> validation), and the text never keys on workshop
literal IDs, the held-out rule from docs/03 §Dataset.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from workshop_backend.skill_service import SkillService

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILL_PATH = REPO_ROOT / "skills" / "sql-plan-analysis" / "SKILL.md"


@pytest.fixture(scope="module")
def skill_text() -> str:
    assert SKILL_PATH.is_file(), f"missing skill artifact: {SKILL_PATH}"
    return SKILL_PATH.read_text()


def test_front_matter_names_the_directory(skill_text: str):
    match = re.search(r"^name:\s*(\S+)", skill_text, re.MULTILINE)
    assert match is not None, "SKILL.md needs front-matter with a name"
    assert match.group(1) == "sql-plan-analysis"


def test_the_safety_gates_appear_in_causal_order(skill_text: str):
    lowered = skill_text.lower()
    gates = [
        "db load",
        "top sql",
        # The access-path census, by the tool names the step runs, because the census
        # must come before the plan: it says what paths exist, the plan says which one
        # was taken. Swap those two steps and this list is what catches it.
        "get_index_usage",
        "get_table_stats",
        "query plan",
        "approval",
        "pg_cancel_backend",
        "statement_timeout",
        "## validation",
    ]
    positions = {gate: lowered.find(gate) for gate in gates}
    missing = [gate for gate, pos in positions.items() if pos < 0]
    assert not missing, f"skill text never mentions: {missing}"
    ordered = [positions[gate] for gate in gates]
    assert ordered == sorted(ordered), (
        "gates out of causal order: load evidence -> top SQL -> access-path census -> "
        f"plan -> approval -> cancel -> guardrail -> validation, got positions {positions}"
    )


def test_the_skill_forbids_the_capacity_reflex(skill_text: str):
    lowered = skill_text.lower()
    resize = lowered.find("resize")
    assert resize >= 0, "the skill must name the resize/reboot reflex to forbid it"
    assert resize < lowered.find("## validation"), (
        "the capacity warning belongs in the working sections, not an afterthought"
    )


def test_the_skill_never_keys_on_workshop_literal_ids(skill_text: str):
    # Canonical Lunch Spike literals: the scripted offender pid, the onset
    # clock, and the scripted statement id. A skill that cites them only works
    # on the demo.
    for literal in ("7241", "12:41", "sql-analytics-rollup", "97.8"):
        assert literal not in skill_text, f"skill hard-codes workshop literal {literal!r}"


def test_skill_service_parses_the_productionization_anatomy():
    catalog = SkillService(skills_dir=REPO_ROOT / "skills").list_skills()
    by_name = {skill["name"]: skill for skill in catalog}
    assert "sql-plan-analysis" in by_name
    section_titles = [s["title"].lower() for s in by_name["sql-plan-analysis"]["sections"]]
    # Each stage, named either as the original skill named it or as
    # ``skills/_template/SKILL.md`` does. The anatomy is about the stages being present, and a
    # skill that has moved to the template's canonical vocabulary has not lost one.
    anatomy = (
        ("pre-flight", "required evidence"),
        ("execution", "intervention", "bounded actions"),
        ("validation",),
        ("rollback / escalation", "rollback / retirement"),
    )
    for alternatives in anatomy:
        assert any(name in title for name in alternatives for title in section_titles), (
            f"missing anatomy stage {alternatives!r}; got {section_titles}"
        )


def test_the_skill_names_only_registered_mcp_tools(skill_text: str):
    registered = {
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
    named = set(re.findall(r"`(get_\w+|run_\w+|create_\w+|recommend_\w+|explain_\w+)`", skill_text))
    unknown = named - registered
    assert not unknown, f"skill references tools the MCP server does not register: {unknown}"
    assert {"get_slow_queries", "explain_query_plan"} <= named, (
        "the hot-query skill must direct the agent to the workload evidence tools"
    )


def test_a_missing_agent_md_refuses_rather_than_running_unguided(monkeypatch, tmp_path) -> None:
    """An empty system prompt does not make a worse agent, it makes an unguided one.

    And it would do so silently, which is the same illusion as loading a skill file nobody read.
    """
    import pytest
    from workshop_backend import agent_service

    monkeypatch.setattr(agent_service, "__file__", str(tmp_path / "a" / "b" / "agent_service.py"))
    with pytest.raises(RuntimeError, match="has no system prompt"):
        agent_service._agent_md_prompt()


def test_the_skill_requires_the_index_usage_census_and_works_the_access_path() -> None:
    text = SKILL_PATH.read_text(encoding="utf-8")
    required = text[text.index("## Required MCP tools") :]
    assert "`get_index_usage`" in required
    assert "pg_stat_user_indexes" in text
    assert "selective predicate" in text
    assert "CREATE INDEX CONCURRENTLY" in text
    assert "—" not in text and "–" not in text, (  # noqa: RUF001 - asserting the dashes are absent
        "no long dashes in a participant-read contract"
    )


def test_the_agent_instructions_no_longer_call_a_missing_index_unskilled() -> None:
    agent = (
        SKILL_PATH.parents[2] / "agents" / "aurora-postgresql-operations" / "AGENT.md"
    ).read_text()
    assert "(missing index" not in agent
    assert "stale statistics, an invalid index on a partitioned parent" in agent
