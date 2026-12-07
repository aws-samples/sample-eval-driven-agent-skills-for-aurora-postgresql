"""A participant's edit must be visible without restarting the backend.

Authoring task 1 is budgeted at 5-6 minutes. A full backend restart inside that
budget would make the loop unaffordable, so "no restart required" is a contract
this test pins rather than a property we hope holds.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from workshop_backend.skill_service import SkillService

_SKILL = """---
name: connection-and-session
surfaces: [agenteats]
description: >
  A probe skill used only to prove the authoring loop reads from disk.
---

# Skill: Loop Probe

## Pre-flight checks

ORIGINAL BODY

## Validation

Unchanged.
"""


@pytest.fixture()
def skills_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "skills" / "connection-and-session"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(_SKILL)
    return tmp_path / "skills"


def _preflight_body(service: SkillService) -> str:
    skill = next(item for item in service.list_skills() if item["name"] == "connection-and-session")
    section = next(s for s in skill["sections"] if s["title"] == "Pre-flight checks")
    return str(section["body"])


def test_an_edit_is_visible_without_reconstructing_the_service(skills_dir: Path) -> None:
    service = SkillService(skills_dir=skills_dir)
    assert "ORIGINAL BODY" in _preflight_body(service)

    path = skills_dir / "connection-and-session" / "SKILL.md"
    path.write_text(_SKILL.replace("ORIGINAL BODY", "PARTICIPANT EDIT"))

    # Same service instance, no restart, no cache invalidation call.
    assert "PARTICIPANT EDIT" in _preflight_body(service)
    assert "ORIGINAL BODY" not in _preflight_body(service)


def test_agenteats_skills_stay_out_of_the_chat_agent_prompt() -> None:
    """The four incident skills are rendered by the scenario arc, not loaded into
    the chat agent. If that changed, editing one would need a prompt rebuild and
    the authoring budget would no longer hold."""
    from workshop_backend.agent_service import _serves_chat

    agenteats_skill = "---\nname: x\nsurfaces: [agenteats]\n---\n# x\n"
    plain_skill = "---\nname: y\ndescription: z\n---\n# y\n"

    assert _serves_chat(agenteats_skill) is False
    assert _serves_chat(plain_skill) is True
