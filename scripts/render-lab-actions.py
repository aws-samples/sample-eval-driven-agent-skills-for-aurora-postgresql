#!/usr/bin/env python3
"""Render "Behind every button" from the three labs' actions.json files.

Each card appears in click order under its lab and task: where it is, its button, the command
it runs, the result line to expect, its Why and Do this steps, its facts and its Go deeper
paragraphs, each with its sources. A fact or paragraph that waits for an unlock in the app is
left out, and the card says when it opens, so the page never shows an answer before the
participant's attempt.

Usage::

    .venv/bin/python scripts/render-lab-actions.py          # write docs/behind-every-button.md
    .venv/bin/python scripts/render-lab-actions.py --check  # exit 1 when the page is stale
"""

from __future__ import annotations

import argparse
import re
import sys
import textwrap
from collections.abc import Sequence
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workshop/labs"))
import action_cards  # noqa: E402

DOC = Path("docs/behind-every-button.md")
LABS = ("midweek", "friday", "superbowl")
WIDTH = 100
INTRO = (
    "Every button in the Incident Lab runs one command or saves one file, and every step in "
    "Code Editor edits one file. This page lists each of them in the order you meet them: "
    "where it is, the command it runs, the line to expect, why it matters, what to do, what it "
    "reads, writes and refuses, and the deeper story with its sources.",
    "Some content would give an exercise away before you try it. The app shows it only after "
    "your attempt, and this page leaves it out and says when it opens.",
)


def load_documents(root: Path = ROOT) -> list[dict[str, Any]]:
    """The three labs' validated cards, in week order."""
    return [action_cards.load(root, lab) for lab in LABS]


def wrap(text: str, first: str = "", rest: str = "") -> str:
    """Wrap one paragraph at 100 characters without breaking a link or a long path."""
    return textwrap.fill(
        text,
        WIDTH,
        initial_indent=first,
        subsequent_indent=rest,
        break_long_words=False,
        break_on_hyphens=False,
    )


def target(path: str) -> str:
    """A repository path as a link target from ``docs/``."""
    return path.removeprefix("docs/") if path.startswith("docs/") else f"../{path}"


def source(item: dict[str, str]) -> str:
    """One source: a documentation link, or a repository path and its section."""
    if "url" in item:
        return f"[{item['title']}]({item['url']})"
    path = item["path"]
    shown = f"[`{path}`]({target(path)})"
    return f'{shown}, section "{item["section"]}"' if "section" in item else shown


def sources(items: Sequence[dict[str, str]]) -> str:
    return "; ".join(source(item) for item in items)


def heading(card: dict[str, Any]) -> str:
    """The card's title, marked when it belongs to an advanced track or is optional."""
    if card["track"] == "advanced":
        return f"#### {card['title']} (advanced track)"
    return f"#### {card['title']} (optional)" if card["optional"] else f"#### {card['title']}"


def step_text(step: str) -> str:
    """A step as Markdown: its screen labels bold and its glossary terms as plain words."""
    parts = re.split(r"(`[^`]*`)", step)
    return "".join(
        part
        if part.startswith("`")
        else action_cards.TERM.sub(r"\1", action_cards.UI_LABEL.sub(r"**\1**", part))
        for part in parts
    )


def summary(card: dict[str, Any]) -> list[str]:
    """Where, button, command and result line, then the Why and the Do this steps."""
    lines = [wrap(f"**Where:** {card['where']}.")]
    if card["button"]:
        lines.append(wrap(f"**Button:** {card['button']}"))
    if card["command"]:
        lines.append(wrap(f"**Command:** `{card['command']}`"))
    if card["expected"]:
        lines.append(wrap(f"**Expected:** `{card['expected']}`"))
    blocks = ["\n\n".join(lines), wrap(f"**Why:** {card['why']}")]
    if card["steps"]:
        steps = [
            wrap(step_text(step), f"{number}. ", "   ")
            for number, step in enumerate(card["steps"], 1)
        ]
        blocks += ["**Do this**", "\n".join(steps)]
    return blocks


def behind(card: dict[str, Any]) -> list[str]:
    """The shown facts and the card's own sources."""
    facts = [
        wrap(f"**{fact['label']}:** {fact['text']}", "- ", "  ")
        for fact in card["facts"]
        if not action_cards.locked(fact)
    ]
    return [
        "**Behind the scenes**",
        "\n".join(facts),
        wrap(f"Sources: {sources(card['sources'])}"),
    ]


def deeper(card: dict[str, Any]) -> list[str]:
    """The shown Go deeper paragraphs, then when locked content opens."""
    blocks = ["**Go deeper**"]
    for item in card["deeper"]:
        if not action_cards.locked(item):
            blocks += [wrap(item["text"]), wrap(f"Sources: {sources(item['sources'])}")]
    conditions = {
        item["unlock"] for item in [*card["facts"], *card["deeper"]] if action_cards.locked(item)
    }
    if conditions:
        opens = " and ".join(action_cards.UNLOCKS[name] for name in sorted(conditions))
        blocks.append(wrap(f"More of this card opens in the app {opens}."))
    return blocks


def render_card(card: dict[str, Any]) -> list[str]:
    return [heading(card), *summary(card), *behind(card), *deeper(card)]


def render_lab(document: dict[str, Any]) -> list[str]:
    blocks = [f"## {document['title']}"]
    task = None
    for card in document["cards"]:
        if card["task"] != task:
            task = card["task"]
            blocks.append(f"### {task} {action_cards.TASKS[task]}")
        blocks += render_card(card)
    return blocks


def render(documents: Sequence[dict[str, Any]]) -> str:
    """Render the page: a title, a rendering note, then each lab's cards with relative links.

    Args:
        documents: The three labs' cards, from ``load_documents``.

    Returns:
        The page, ending with one newline.
    """
    blocks = [
        "# Behind every button",
        "<!-- Rendered from labs/*/actions.json by scripts/render-lab-actions.py.\n"
        "Edit the JSON, then re-render. -->",
    ]
    blocks += [wrap(paragraph) for paragraph in INTRO]
    for document in documents:
        blocks += render_lab(document)
    return "\n\n".join(blocks) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    """Write the page, or with ``--check`` report it when it differs from the rendering."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--check", action="store_true", help="Write nothing; exit 1 when the page is stale."
    )
    args = parser.parse_args(argv)
    path, text = ROOT / DOC, render(load_documents())
    if args.check:
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            return 0
        print(
            f"{path} differs from the rendering of labs/*/actions.json. Re-render with "
            "scripts/render-lab-actions.py.",
            file=sys.stderr,
        )
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
