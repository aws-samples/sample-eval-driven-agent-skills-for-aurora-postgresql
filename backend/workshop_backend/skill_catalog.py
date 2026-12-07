"""Canonical operational skills exposed by the workshop runtime."""

from __future__ import annotations

from pathlib import Path

OPERATIONAL_SKILL_IDS: tuple[str, ...] = (
    "sql-plan-analysis",
    "connection-and-session",
    "vacuum-analysis",
    "replication-impact",
    "locks-and-concurrency",
)


def operational_skill_paths(skills_dir: Path) -> list[Path]:
    """Return the five live skill artifacts in curriculum order."""

    return [skills_dir / skill_id / "SKILL.md" for skill_id in OPERATIONAL_SKILL_IDS]
