"""README.md stays the repository's short public front page.

The README grew from a focused page to 531 lines once, one feature at a time, because every
change was asked to update it. Feature detail belongs in workshop.md, docs/incident-lab.md,
docs/workshop-exercises.md or docs/repository-guide.md. These tests hold the README to a line
budget and to its sections, so growing it is a deliberate edit of this file, not a side effect.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
README = REPO / "README.md"

#: The most lines the front page may have. It had 234 when this budget was set at 250; it rose
#: to 265 for the two diagrams' colour classes (Mermaid classDef and style lines), not prose.
LINE_BUDGET = 265

#: The front page's sections, in order.
SECTIONS = (
    "Why this workshop",
    "At a glance",
    "The three labs",
    "How a lab works",
    "Architecture",
    "Results",
    "Run it yourself",
    "Repository layout",
    "Validation",
    "Learn more",
    "Security and license",
)

WHERE_DETAIL_GOES = (
    "put feature detail in workshop.md, docs/incident-lab.md, docs/workshop-exercises.md or "
    "docs/repository-guide.md, and link it from Learn more"
)


def sections(text: str) -> tuple[str, ...]:
    return tuple(re.findall(r"^## (.+)$", text, re.MULTILINE))


def test_the_readme_stays_within_its_line_budget():
    lines = len(README.read_text(encoding="utf-8").splitlines())
    assert lines <= LINE_BUDGET, (
        f"README.md has {lines} lines, over its budget of {LINE_BUDGET}: {WHERE_DETAIL_GOES}"
    )


def test_the_readme_keeps_its_sections():
    found = sections(README.read_text(encoding="utf-8"))
    assert found == SECTIONS, (
        f"README.md's sections changed to {found}: {WHERE_DETAIL_GOES}, or change SECTIONS "
        "here on purpose"
    )


def test_the_section_reader_sees_only_second_level_headings():
    text = "# Title\n\n## One\n\ntext\n\n### Inner\n\n## Two\n"
    assert sections(text) == ("One", "Two")
