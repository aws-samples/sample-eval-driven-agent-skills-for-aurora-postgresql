"""Read-only skill catalog for the dashboard.

The live agent loads the same ``skills/*/SKILL.md`` files. This service parses
them into sections so the UI can show the productionization anatomy attendees
are editing: pre-flight, execution, validation, and rollback/escalation.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from workshop_backend.skill_catalog import operational_skill_paths


def _front_matter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[1]
    return ""


def _strip_front_matter(text: str) -> str:
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            return parts[2]
    return text


def _front_matter_version(text: str) -> str | None:
    """The ``version:`` the skill file declares, or ``None`` when it declares none.

    The version shown anywhere in the product is this value. It is not defaulted, so a file
    without one shows as unversioned rather than as 1.0.0.
    """
    for line in _front_matter(text).splitlines():
        key, separator, value = line.partition(":")
        if separator and key.strip() == "version":
            return value.strip().strip("'\"") or None
    return None


def _sections(markdown: str) -> list[dict[str, str]]:
    sections: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    lines: list[str] = []
    for line in markdown.splitlines():
        if line.startswith("## "):
            if current is not None:
                current["body"] = "\n".join(lines).strip()
                sections.append(current)
            current = {"title": line[3:].strip(), "body": ""}
            lines = []
        elif current is not None:
            lines.append(line)
    if current is not None:
        current["body"] = "\n".join(lines).strip()
        sections.append(current)
    return sections


class SkillService:
    """Load skill markdown files from the repository."""

    def __init__(self, skills_dir: Path | None = None):
        repo_root = Path(__file__).resolve().parent.parent.parent
        self.require_complete = skills_dir is None
        self.skills_dir = Path(skills_dir) if skills_dir else repo_root / "skills"

    def list_skills(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for path in operational_skill_paths(self.skills_dir):
            if not path.is_file():
                if self.require_complete:
                    raise RuntimeError(f"required operational skill is missing: {path}")
                continue
            raw = path.read_text()
            body = _strip_front_matter(raw).strip()
            title = path.parent.name
            for line in body.splitlines():
                if line.startswith("# "):
                    title = line[2:].strip()
                    break
            out.append(
                {
                    "name": path.parent.name,
                    "title": title,
                    "path": str(path.relative_to(self.skills_dir.parent)),
                    "version": _front_matter_version(raw),
                    "sections": _sections(body),
                }
            )
        return out
