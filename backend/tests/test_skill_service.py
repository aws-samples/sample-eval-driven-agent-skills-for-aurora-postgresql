"""Tests for the read-only SKILL.md catalog parser."""

from workshop_backend.skill_service import SkillService


def test_skill_service_splits_front_matter_title_and_sections(tmp_path):
    skills_root = tmp_path / "skills"
    skill_dir = skills_root / "vacuum-analysis"
    skill_dir.mkdir(parents=True)
    (skill_dir / "SKILL.md").write_text(
        """---
name: vacuum-analysis
---

# Skill: Resolve Blocked VACUUM

## Pre-flight checks

Confirm dead tuples and a blocker.

## Rollback / escalation

Surface pg_terminate_backend for human approval.
"""
    )

    out = SkillService(skills_dir=skills_root).list_skills()

    assert out == [
        {
            "name": "vacuum-analysis",
            "title": "Skill: Resolve Blocked VACUUM",
            "path": "skills/vacuum-analysis/SKILL.md",
            "version": None,
            "sections": [
                {
                    "title": "Pre-flight checks",
                    "body": "Confirm dead tuples and a blocker.",
                },
                {
                    "title": "Rollback / escalation",
                    "body": "Surface pg_terminate_backend for human approval.",
                },
            ],
        }
    ]


def test_skill_service_reads_the_version_the_file_declares(tmp_path):
    """The version shown anywhere in the product is the file's own, never a default."""
    skills_root = tmp_path / "skills"
    for name, header in (
        ("vacuum-analysis", "version: 1.0.0"),
        ("replication-impact", "version: '2.1.0'"),
    ):
        skill_dir = skills_root / name
        skill_dir.mkdir(parents=True)
        (skill_dir / "SKILL.md").write_text(
            f"""---
name: {name}
surfaces: [agenteats]
product_skill: {name}
{header}
description: >
  A description whose body mentions version: 9.9.9 and must not be read as one.
---

# Skill: {name}

## Pre-flight checks

Body.
"""
        )

    out = {
        skill["name"]: skill["version"]
        for skill in SkillService(skills_dir=skills_root).list_skills()
    }

    assert out == {"vacuum-analysis": "1.0.0", "replication-impact": "2.1.0"}
