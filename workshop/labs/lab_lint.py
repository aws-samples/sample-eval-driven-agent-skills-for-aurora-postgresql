"""Structure and control-tag checks for a participant SKILL.md.

Lint checks what can be checked mechanically. Passing lint says nothing about whether the
skill is operationally correct; evaluation and the recovery gate decide that. A control
tag is review metadata: it grants no authority and executes nothing.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

HEADING = re.compile(r"^##\s+(.+?)\s*$")
TAG = re.compile(r"^\s*(?:>\s*)*[-*]\s+\[([A-Za-z][\w-]{2,})\](?![(\[])")
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
FENCE = re.compile(r"^\s*(```|~~~)")


@dataclass(frozen=True)
class Finding:
    """One lint result. ``level`` is ``error``, ``warning`` or ``note``."""

    level: str
    line: int
    message: str


def has_errors(findings: list[Finding]) -> bool:
    return any(finding.level == "error" for finding in findings)


def lint_skill(data: bytes, manifest: dict, scaffold: bytes | None = None) -> list[Finding]:
    """Check a skill's structure, TODO markers and control tags against a lab manifest.

    Args:
        data: The exact SKILL.md bytes.
        manifest: A validated lab manifest.
        scaffold: The lab's starting SKILL.md. A line of a prefilled section that is still
            as it arrived there gets no mention warning, since the participant did not write it.

    Returns:
        Findings ordered by line. Errors block evaluation; warnings and notes do not.
    """
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [Finding("error", 1, "SKILL.md is not UTF-8 text.")]
    lines = _visible_lines(text)
    findings = _tag_findings(lines, manifest) + _mention_findings(
        lines, manifest, _starter_lines(scaffold)
    )
    if hashlib.sha256(data).hexdigest() == manifest["reference"]["sha256"]:
        findings.append(
            Finding("note", 1, "Qualified reference skill: structure rules not applied.")
        )
    else:
        findings += _structure_findings(lines, manifest)
    return sorted(findings, key=lambda finding: (finding.line, finding.level, finding.message))


def _visible_lines(text: str) -> list[tuple[int, str]]:
    """Lines outside front matter, comments and fenced code, with original line numbers."""
    text = COMMENT.sub(lambda match: "\n" * match.group(0).count("\n"), text)
    raw = text.splitlines()
    skip_through = _front_matter_end(raw)
    visible, fenced = [], False
    for number, line in enumerate(raw, 1):
        if number <= skip_through:
            continue
        if FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            visible.append((number, line))
    return visible


def _front_matter_end(raw: list[str]) -> int:
    if not raw or raw[0].strip() != "---":
        return 0
    for number, line in enumerate(raw[1:], 2):
        if line.strip() == "---":
            return number
    return 0


def _tag_findings(lines: list[tuple[int, str]], manifest: dict) -> list[Finding]:
    controls = manifest["controls"]
    supported = ", ".join(sorted(controls))
    findings = []
    for number, line in lines:
        match = TAG.match(line)
        if match and match.group(1) not in controls:
            findings.append(
                Finding(
                    "error",
                    number,
                    f"Unknown control ID [{match.group(1)}]. Supported: {supported}.",
                )
            )
    return findings


def _starter_lines(scaffold: bytes | None) -> frozenset[str]:
    """The stripped, non-empty lines of the starting file; none when it is absent or not text."""
    try:
        text = (scaffold or b"").decode("utf-8")
    except UnicodeDecodeError:
        return frozenset()
    return frozenset(line.strip() for line in text.splitlines() if line.strip())


def _mention_findings(
    lines: list[tuple[int, str]], manifest: dict, starter: frozenset[str]
) -> list[Finding]:
    """Warn on each unsupported phrase. A prefilled line the participant has not changed from
    the starter gets none: the prefilled text names these phrases as unsupported. One they
    edited in a section the scaffold supplies says where the section came from."""
    authored = set(manifest["authored_sections"])
    section_of = _section_of_lines(lines)
    findings = []
    for phrase in manifest["unsupported_mentions"]:
        for number, line in lines:
            if phrase.lower() in line.lower():
                section = section_of.get(number)
                prefilled = bool(section) and section not in authored
                if prefilled and line.strip() in starter:
                    continue
                where = f" in {section}, a section that arrived prefilled" if prefilled else ""
                findings.append(
                    Finding(
                        "warning",
                        number,
                        f"Mentions {phrase!r}{where}. Warning only: check the skill does not "
                        "recommend it.",
                    )
                )
    return findings


def _section_of_lines(lines: list[tuple[int, str]]) -> dict[int, str]:
    """Each visible line's section title, for lines below a ``## `` heading."""
    section_of, current = {}, None
    for number, line in lines:
        match = HEADING.match(line)
        if match:
            current = match.group(1)
        elif current is not None:
            section_of[number] = current
    return section_of


def _sections(lines: list[tuple[int, str]]) -> dict[str, list[tuple[int, list[str]]]]:
    sections: dict[str, list[tuple[int, list[str]]]] = {}
    body: list[str] | None = None
    for number, line in lines:
        match = HEADING.match(line)
        if match:
            body = []
            sections.setdefault(match.group(1), []).append((number, body))
        elif body is not None:
            body.append(line)
    return sections


def _structure_findings(lines: list[tuple[int, str]], manifest: dict) -> list[Finding]:
    sections = _sections(lines)
    findings = []
    for name in manifest["sections"]:
        found = sections.get(name, [])
        if not found:
            findings.append(Finding("error", 1, f"Missing section: ## {name}"))
        elif len(found) > 1:
            findings.append(Finding("error", found[1][0], f"Repeated section: ## {name}"))
        elif name in manifest["authored_sections"] and not any(t.strip() for t in found[0][1]):
            findings.append(Finding("error", found[0][0], f"Section is empty: ## {name}"))
    findings += [
        Finding("error", number, "Remove the TODO marker once the section is written.")
        for number, line in lines
        if "TODO" in line
    ]
    return findings
