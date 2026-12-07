"""The skill artifact, its provenance, and the three states a participant has to tell apart.

Every test here defends one claim: **editing SKILL.md changes what the agent does.** That claim is
only worth making if the runtime demonstrably loaded the participant's bytes, so most of what
follows is about refusing to pretend it did.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from aurora_pg_scenarios.agenteats.skill import (
    CANONICAL_SECTIONS,
    SkillLoadError,
    SkillRuntime,
    filesystem_revision,
    load_skill,
    repo_root,
    skill_path,
)

GOOD = """---
name: sql-plan-analysis
surfaces: [agenteats]
product_skill: sql-plan-analysis
description: >
  A multi-line description
  that spans lines.
---

# Skill: Do the thing

## When to use

When the thing needs doing.

## Bounded actions

Exactly one.
"""


def _write(tmp_path: Path, skill_id: str, text: str) -> Path:
    directory = tmp_path / skill_id
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "SKILL.md"
    path.write_text(text)
    return path


# ---------------------------------------------------------------------------
# The real artifact
# ---------------------------------------------------------------------------


def test_the_repository_skill_midweek_uses_actually_loads() -> None:
    """No fixture: the file the participant edits is the file the runtime reads."""
    revision = load_skill("sql-plan-analysis", surface="agenteats")
    assert revision.skill_id == "sql-plan-analysis"
    assert revision.byte_length > 1000
    assert revision.title.startswith("Skill:")
    assert revision.surfaces == ("agenteats",)
    assert len(revision.content_sha256) == 64
    assert revision.revision == revision.content_sha256[:12]


def test_the_loaded_text_is_the_bytes_on_disk() -> None:
    """The run record keeps the text so a run can be reproduced from what it used, not from a
    file that may have changed since."""
    revision = load_skill("sql-plan-analysis")
    on_disk = skill_path("sql-plan-analysis").read_text()
    assert revision.text == on_disk


def test_provenance_carries_everything_a_run_needs_and_not_the_text() -> None:
    facts = load_skill("sql-plan-analysis").facts()
    for key in ("skill_id", "source_path", "content_sha256", "revision", "loaded_at", "lint"):
        assert key in facts
    assert "text" not in facts


def test_the_repo_root_is_found_and_not_guessed() -> None:
    assert (repo_root() / "skills").is_dir()


# ---------------------------------------------------------------------------
# Failing closed
# ---------------------------------------------------------------------------


def test_a_missing_skill_raises_rather_than_using_a_default(tmp_path: Path) -> None:
    """The most damaging illusion available: the participant edits a file nothing reads."""
    with pytest.raises(SkillLoadError, match="will not substitute a default"):
        load_skill("sql-plan-analysis", skills_dir=tmp_path)


def test_a_skill_with_no_front_matter_is_refused(tmp_path: Path) -> None:
    _write(tmp_path, "sql-plan-analysis", "# Skill: no front matter\n\n## When to use\n\nx\n")
    with pytest.raises(SkillLoadError, match="no YAML front matter"):
        load_skill("sql-plan-analysis", skills_dir=tmp_path)


def test_a_skill_declaring_a_different_name_is_refused(tmp_path: Path) -> None:
    """Loading it would attribute the run to a skill the participant did not choose."""
    _write(tmp_path, "sql-plan-analysis", GOOD.replace("sql-plan-analysis", "something-else", 1))
    with pytest.raises(SkillLoadError, match="declares name"):
        load_skill("sql-plan-analysis", skills_dir=tmp_path)


def test_a_skill_with_front_matter_and_no_body_is_refused(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "sql-plan-analysis",
        "---\nname: sql-plan-analysis\nproduct_skill: sql-plan-analysis\n---\n\n",
    )
    with pytest.raises(SkillLoadError, match="no body"):
        load_skill("sql-plan-analysis", skills_dir=tmp_path)


def test_a_skill_with_no_title_is_refused(tmp_path: Path) -> None:
    """The scaffold could not be parsed, so the runtime cannot tell a skill from a note."""
    _write(
        tmp_path,
        "sql-plan-analysis",
        "---\nname: sql-plan-analysis\nproduct_skill: sql-plan-analysis\n---\n\nsome prose\n",
    )
    with pytest.raises(SkillLoadError, match="no '# ' title"):
        load_skill("sql-plan-analysis", skills_dir=tmp_path)


def test_a_skill_with_a_title_and_no_sections_is_refused(tmp_path: Path) -> None:
    _write(
        tmp_path,
        "sql-plan-analysis",
        "---\nname: sql-plan-analysis\nproduct_skill: sql-plan-analysis\n---\n\n# Skill: bare\n",
    )
    with pytest.raises(SkillLoadError, match="no '## ' sections"):
        load_skill("sql-plan-analysis", skills_dir=tmp_path)


def test_a_skill_for_another_surface_is_refused(tmp_path: Path) -> None:
    """A skill written for another surface may assume tools this one does not expose."""
    _write(tmp_path, "sql-plan-analysis", GOOD.replace("[agenteats]", "[chat]"))
    with pytest.raises(SkillLoadError, match="declares surfaces"):
        load_skill("sql-plan-analysis", skills_dir=tmp_path, surface="agenteats")


def test_a_skill_declaring_no_surfaces_loads_anywhere(tmp_path: Path) -> None:
    """Participants author skills without front-matter ceremony, and that must keep working."""
    _write(tmp_path, "sql-plan-analysis", GOOD.replace("surfaces: [agenteats]\n", ""))
    assert load_skill("sql-plan-analysis", skills_dir=tmp_path, surface="agenteats").surfaces == ()


def test_a_skill_id_that_is_not_an_id_is_refused_before_it_reaches_a_path() -> None:
    """The id is interpolated into a filesystem path."""
    for bad in ("../../etc", "Aurora_Hot_Query", "", "a/b"):
        with pytest.raises(SkillLoadError, match="is not a skill id"):
            skill_path(bad)


def test_unreadable_bytes_are_refused_rather_than_decoded_loosely(tmp_path: Path) -> None:
    path = _write(tmp_path, "sql-plan-analysis", GOOD)
    path.write_bytes(
        b"---\nname: sql-plan-analysis\nproduct_skill: sql-plan-analysis\n---\n\n# Skill: \xff\xfe bad\n\n## x\n\ny\n"
    )
    with pytest.raises(SkillLoadError, match="not valid UTF-8"):
        load_skill("sql-plan-analysis", skills_dir=tmp_path)


# ---------------------------------------------------------------------------
# Advisory lint, which must not become a gate
# ---------------------------------------------------------------------------


def test_a_skill_missing_canonical_sections_still_loads() -> None:
    """The existing skills do not share the template's heading set.

    Enforcing it would refuse `sql-plan-analysis`, which is the skill the first live agent run
    needs. Completeness is recorded for the evaluators to judge instead.
    """
    revision = load_skill("sql-plan-analysis")
    assert revision.lint.missing_canonical, "this test is vacuous if the skill covers everything"
    assert revision.lint.covers_canonical is False
    assert revision.lint.sections


def test_the_lint_reports_which_canonical_sections_are_missing(tmp_path: Path) -> None:
    _write(tmp_path, "sql-plan-analysis", GOOD)
    lint = load_skill("sql-plan-analysis", skills_dir=tmp_path).lint
    assert "when to use" in lint.sections
    assert "bounded actions" in lint.sections
    assert "human approval" in lint.missing_canonical
    assert set(lint.missing_canonical) <= set(CANONICAL_SECTIONS)


# ---------------------------------------------------------------------------
# The three states
# ---------------------------------------------------------------------------


def test_file_changed_is_not_the_same_fact_as_skill_loaded(tmp_path: Path) -> None:
    """The loop the workshop teaches: edit, then reload, then run.

    A runtime that re-read the file on every access would hide the middle step, and a participant
    would never see that deploying is a separate act from editing.
    """
    _write(tmp_path, "sql-plan-analysis", GOOD)
    runtime = SkillRuntime("sql-plan-analysis", skills_dir=tmp_path)
    baseline = runtime.loaded.revision
    assert runtime.is_stale is False

    _write(tmp_path, "sql-plan-analysis", GOOD + "\n## Policy refusal\n\nRefuse.\n")
    edited = filesystem_revision("sql-plan-analysis", tmp_path)[:12]

    # FILE CHANGED, but the runtime is still using the old bytes.
    assert edited != baseline
    assert runtime.is_stale is True
    assert runtime.loaded.revision == baseline
    state = runtime.state()
    assert state["filesystem_revision"] == edited
    assert state["loaded_revision"] == baseline
    assert state["reload_required"] is True

    # SKILL LOADED only after an explicit reload.
    assert runtime.reload().revision == edited
    assert runtime.is_stale is False
    assert runtime.state()["reload_required"] is False


def test_a_failed_reload_keeps_the_previous_revision_and_still_raises(tmp_path: Path) -> None:
    """A refusal must not be mistakable for a successful no-op."""
    _write(tmp_path, "sql-plan-analysis", GOOD)
    runtime = SkillRuntime("sql-plan-analysis", skills_dir=tmp_path)
    good = runtime.loaded.revision

    _write(tmp_path, "sql-plan-analysis", "# broken, no front matter\n")
    with pytest.raises(SkillLoadError):
        runtime.reload()
    assert runtime.loaded.revision == good


def test_two_different_texts_never_share_a_revision(tmp_path: Path) -> None:
    """Run Compare's whole claim rests on this."""
    _write(tmp_path, "sql-plan-analysis", GOOD)
    first = load_skill("sql-plan-analysis", skills_dir=tmp_path).content_sha256
    _write(tmp_path, "sql-plan-analysis", GOOD + "\n<!-- one comment -->\n")
    second = load_skill("sql-plan-analysis", skills_dir=tmp_path).content_sha256
    assert first != second


def test_the_same_text_always_gives_the_same_revision(tmp_path: Path) -> None:
    """Otherwise "unchanged" would be unprovable and every rerun would look like an edit."""
    _write(tmp_path, "sql-plan-analysis", GOOD)
    assert (
        load_skill("sql-plan-analysis", skills_dir=tmp_path).content_sha256
        == load_skill("sql-plan-analysis", skills_dir=tmp_path).content_sha256
    )


# ---------------------------------------------------------------------------
# Which artifact an event loads, and agreement with the UI
# ---------------------------------------------------------------------------


def test_every_event_resolves_to_artifacts_that_actually_load() -> None:
    """The mapping is only worth having if the files behind it exist and parse."""
    from aurora_pg_scenarios.agenteats.skill import EVENT_SKILLS, load_for_event

    for event in EVENT_SKILLS:
        revisions = load_for_event(event)
        assert revisions
        for revision in revisions:
            assert revision.byte_length > 0
            assert revision.surfaces in ((), ("agenteats",))


def test_a_superbowl_lane_loads_its_own_contract_and_the_compound_loads_all_three() -> None:
    """Telling three mechanisms apart is what the compound is testing, so it gets three."""
    from aurora_pg_scenarios.agenteats.skill import SUPERBOWL_LANE_SKILLS, skills_for

    for variant, skill_id in SUPERBOWL_LANE_SKILLS.items():
        assert skills_for("superbowl", variant) == (skill_id,)
    assert len(skills_for("superbowl", "D")) == 3
    assert set(skills_for("superbowl", "D")) == set(SUPERBOWL_LANE_SKILLS.values())


def test_an_unknown_event_is_refused_rather_than_given_an_empty_skill_set() -> None:
    from aurora_pg_scenarios.agenteats.skill import skills_for

    with pytest.raises(SkillLoadError, match="not an event with skills"):
        skills_for("nonexistent")


def test_run_provenance_records_the_tool_manifest_alongside_the_skill() -> None:
    """The attribution guard.

    The controlled experiment is scenario + dataset + tool manifest + runtime config + skill
    revision. Without the manifest in the record, a reworded tool description would look like a
    skill effect.
    """
    from aurora_pg_scenarios.agenteats.skill import load_for_event, run_provenance

    provenance = run_provenance(load_for_event("midweek", "A"), tool_manifest_revision="abc123")
    assert provenance["skill_revisions"] == {
        "sql-plan-analysis": load_skill("sql-plan-analysis").revision
    }
    assert provenance["tool_manifest_revision"] == "abc123"
    assert "every other term is equal" in provenance["attribution_note"]


def test_run_provenance_makes_a_missing_tool_manifest_visible() -> None:
    """None rather than an empty string, so an unrecorded manifest cannot read as an unchanged
    one."""
    from aurora_pg_scenarios.agenteats.skill import load_for_event, run_provenance

    assert run_provenance(load_for_event("midweek"))["tool_manifest_revision"] is None


# ---------------------------------------------------------------------------
# Alignment with the product's skill taxonomy
# ---------------------------------------------------------------------------

#: The Aurora PostgreSQL skills the RDS DBA Agent actually ships, from its skills-and-owners table.
#: Only the ones a workshop artifact may claim: `Major Version Upgrade pre-checks` and
#: `Partitioning-advisor` are explicitly not targeting GA, so nothing here should point at them.
PRODUCT_SKILLS = frozenset(
    {
        "cross-skill-coordinator",
        "index-analysis",
        "wait-event-analysis",
        "parameter-config-drift",
        "vacuum-analysis",
        "sql-plan-analysis",
        "db-load-decomposition",
        "sql-text-analysis",
        "workload-analysis",
        "storage-and-io-pressure",
        "locks-and-concurrency",
        "application-antipatterns",
        "connection-and-session",
        "replication-impact",
        "patch-analysis",
        "resource-saturation",
        "external-events",
    }
)


def _repository_skills() -> list[str]:
    root = Path(__file__).resolve().parents[2] / "skills"
    return sorted(
        p.name
        for p in root.iterdir()
        if p.is_dir() and not p.name.startswith("_") and (p / "SKILL.md").is_file()
    )


def test_every_skill_claims_a_real_product_capability() -> None:
    """The workshop must not drift from the product's taxonomy without somebody noticing.

    A participant should leave able to name the capability they were working on. If our artifact
    claims a skill the RDS DBA Agent does not ship, that name is a fiction and this fails.
    """
    for name in _repository_skills():
        revision = load_skill(name)
        assert revision.product_skill in PRODUCT_SKILLS, (
            f"{name} claims product skill {revision.product_skill!r}, which is not one the RDS DBA "
            f"Agent ships. Known: {sorted(PRODUCT_SKILLS)}"
        )


def test_an_event_skill_is_named_for_the_capability_it_teaches() -> None:
    """The five skills the three events load carry the product's own handle as their directory name.

    Not cosmetic. Some of the people reviewing this workshop build those skills, and a lane called
    `aurora-hot-query` costs them a translation step every time.
    """
    from aurora_pg_scenarios.agenteats.skill import EVENT_SKILLS

    for event, skills in EVENT_SKILLS.items():
        for name in skills:
            revision = load_skill(name)
            assert revision.product_skill == name, (
                f"{event} loads {name!r}, whose product skill is {revision.product_skill!r}. An "
                "event skill's directory name is the product handle so nobody has to translate."
            )


def test_the_repository_exposes_only_the_five_operational_skills() -> None:
    """Deleted compatibility fixtures must not drift back into the live catalog."""
    assert _repository_skills() == [
        "connection-and-session",
        "locks-and-concurrency",
        "replication-impact",
        "sql-plan-analysis",
        "vacuum-analysis",
    ]


def test_provenance_carries_the_product_skill() -> None:
    """A run record should say which product capability it was exercising."""
    facts = load_skill("sql-plan-analysis").facts()
    assert facts["product_skill"] == "sql-plan-analysis"
    assert "text" not in facts
