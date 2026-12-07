"""The Incident Lab's cards: one ``labs/<NN>/actions.json`` per lab, and the rules it follows.

Each card is one button, form or Code Editor edit in a lab's click
path (design section 4.5), with the layers of section 4.1: a button and its expected result
line, an always visible **Why** and the card's **Do this** steps, **Behind the scenes** (the
command and labelled facts) and
**Go deeper** (paragraphs, each with its sources). A fact or paragraph that would reveal an
exercise answer carries an ``unlock`` condition (section 4.6), and the card's own sources never
point at an answer.

``load`` reads one lab's file and refuses it unless every rule below holds. The rules are plain
Python rather than a JSON Schema: the ones that matter read the repository (a cited path
exists, a cited heading exists in that file, an answer file is cited only behind an unlock),
and the repository installs no JSON Schema validator directly.
"""

from __future__ import annotations

import functools
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import lab_manifest

SCHEMA = "lab-actions-v1"
#: The six tasks every lab's stepper shows, in order.
TASKS = {
    1: "Customer impact",
    2: "Write skill",
    3: "Evaluate",
    4: "Prove recovery",
    5: "Operate",
    6: "Return to customer",
}
KINDS = frozenset({"action", "edit", "form"})
TRACKS = frozenset({"core", "advanced"})
#: Each condition under which the app shows locked content, and how the pages name it.
UNLOCKS = {
    "after_freeze": "after you select Freeze my rubric",
    "after_first_calibration": "after your first Check my grader",
    "after_grader_passes": "once your current grader agrees on all four labelled examples",
}
#: Public documentation a Go deeper paragraph may cite.
DOC_HOSTS = frozenset({"docs.aws.amazon.com", "www.postgresql.org"})
COMMAND = ".venv/bin/python scripts/workshop.py "
DOCUMENT_KEYS = frozenset({"schema_version", "lab", "title", "cards"})
CARD_KEYS = (
    "id",
    "task",
    "kind",
    "track",
    "optional",
    "title",
    "where",
    "button",
    "why",
    "steps",
    "action",
    "command",
    "expected",
    "facts",
    "deeper",
    "sources",
)
CARD_ID = re.compile(r"[a-z][a-z0-9-]{1,40}")
#: Files that hold an exercise's answer: the solution folders and the full lab rubrics.
ANSWER_PATH = re.compile(r"labs/[^/]+/reference/|workshop/skill-study/[^/]*rubric[^/]*\.json")
CODE_SPAN = re.compile(r"`[^`]*`")
#: Markup outside a code span that would render as HTML, emphasis, a table or a link.
MARKUP = re.compile(r"[<>*|]|\]\(")
SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
HEADING = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
#: The openings of a fenced code block, whose lines are not headings.
FENCES = ("`" * 3, "~" * 3)
LIMITS = {"title": 60, "where": 100, "button": 40, "why": 200}
#: A step's own markup: ``{Label}`` is a label on the screen and ``[[word]]`` a glossary term.
UI_LABEL = re.compile(r"\{([^{}]+)\}")
TERM = re.compile(r"\[\[([^\[\]]+)\]\]")
GLOSSARY = "workshop/labs/glossary.json"
GLOSSARY_SCHEMA = "lab-glossary-v1"


class CardError(ValueError):
    """A lab's actions.json breaks one of this module's rules."""


def path_for(root: Path, lab: str) -> Path:
    """The lab's ``actions.json``, beside its ``lab.json``."""
    return lab_manifest.manifest_path(root, lab).parent / "actions.json"


def load(root: Path, lab: str) -> dict[str, Any]:
    """Read and validate one lab's cards.

    Args:
        root: The repository root.
        lab: ``midweek``, ``friday`` or ``superbowl``.

    Returns:
        The parsed document.

    Raises:
        CardError: The file is missing, is not JSON or breaks a rule; the message names the
            card and the field.
    """
    path = path_for(root, lab)
    try:
        document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CardError(f"{path}: {error}") from error
    validate(document, root, lab)
    return document


def validate(document: Any, root: Path, lab: str) -> None:
    """Refuse a document that breaks a rule; see the module docstring."""
    if not isinstance(document, dict) or set(document) != DOCUMENT_KEYS:
        raise CardError(f"{lab}: keep exactly schema_version, lab, title and cards.")
    manifest = lab_manifest.load_manifest(root, lab)
    expected = (SCHEMA, lab, manifest["title"])
    if (document["schema_version"], document["lab"], document["title"]) != expected:
        raise CardError(f"{lab}: schema_version, lab and title must be {expected}.")
    cards = document["cards"]
    if not isinstance(cards, list) or not cards:
        raise CardError(f"{lab}: cards must be a non-empty list.")
    seen: set[str] = set()
    task = 1
    for card in cards:
        check_card(card, root)
        if card["id"] in seen:
            raise CardError(f"{lab}: card id {card['id']!r} appears twice.")
        if card["task"] < task:
            raise CardError(f"{lab}: card {card['id']!r} is out of task order.")
        seen.add(card["id"])
        task = card["task"]


def check_card(card: Any, root: Path) -> None:
    """Refuse one card that breaks a field, kind or source rule."""
    if not isinstance(card, dict) or tuple(card) != CARD_KEYS:
        raise CardError(f"Each card has exactly these keys, in order: {', '.join(CARD_KEYS)}.")
    where = f"card {card['id']!r}"
    if not isinstance(card["id"], str) or not CARD_ID.fullmatch(card["id"]):
        raise CardError(f"{where}: id must be lowercase words joined by hyphens.")
    if card["task"] not in TASKS or card["kind"] not in KINDS or card["track"] not in TRACKS:
        raise CardError(f"{where}: task 1 to 6, a known kind and a known track.")
    if not isinstance(card["optional"], bool):
        raise CardError(f"{where}: optional must be true or false.")
    check_texts(card, where)
    check_steps(card, root, where)
    check_kind(card, where)
    check_facts(card["facts"], where)
    check_deeper(card["deeper"], root, where)
    check_sources(card["sources"], root, f"{where} sources", locked=False)


def check_texts(card: dict[str, Any], where: str) -> None:
    """Titles, buttons and lines are short, single-line, and safe to render as Markdown."""
    for field, limit in LIMITS.items():
        if field == "button" and card[field] is None:
            continue
        check_text(card[field], f"{where} {field}", limit)
    if card["expected"] is not None:
        check_text(card["expected"], f"{where} expected", 250, code=True)
    if len(SENTENCE_END.findall(card["why"])) != 1 or not card["why"].endswith("."):
        raise CardError(f"{where} why: write one plain sentence ending with a full stop.")


def check_steps(card: dict[str, Any], root: Path, where: str) -> None:
    """Up to four Do this steps, each one plain line ending with a full stop.

    A step marks a label on the screen as ``{Label}`` and a glossary term as ``[[word]]``; every
    term is in the glossary, and a card with a button names it as a label in one of its steps.
    """
    steps = card["steps"]
    if not isinstance(steps, list) or len(steps) > 4:
        raise CardError(f"{where}: steps is a list of at most four.")
    for number, step in enumerate(steps, 1):
        check_text(step, f"{where} step {number}", 200)
        bare = TERM.sub("", UI_LABEL.sub("", CODE_SPAN.sub("", step)))
        if any(mark in bare for mark in "{}[]") or not step.endswith("."):
            raise CardError(f"{where} step {number}: close each {{label}} and [[term]], end with .")
        for word in TERM.findall(CODE_SPAN.sub("", step)):
            if word.casefold() not in glossary(root):
                raise CardError(f"{where} step {number}: {word!r} is not in {GLOSSARY}.")
    labels = {label for step in steps for label in UI_LABEL.findall(CODE_SPAN.sub("", step))}
    if steps and card["button"] is not None and card["button"] not in labels:
        raise CardError(f"{where}: one step names the button as {{{card['button']}}}.")


@functools.cache
def glossary(root: Path) -> dict[str, str]:
    """Every glossary word, folded, mapped to the term it defines.

    Raises:
        CardError: The glossary is missing or breaks its shape, or a word defines two terms.
    """
    path = root / GLOSSARY
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise CardError(f"{path}: {error}") from error
    if not isinstance(document, dict) or document.get("schema_version") != GLOSSARY_SCHEMA:
        raise CardError(f"{GLOSSARY}: schema_version must be {GLOSSARY_SCHEMA!r}.")
    words: dict[str, str] = {}
    for entry in document.get("terms", []):
        if not isinstance(entry, dict) or set(entry) != {"term", "forms", "text"}:
            raise CardError(f"{GLOSSARY}: each entry has exactly term, forms and text.")
        check_text(entry["term"], f"{GLOSSARY} term", 40)
        check_text(entry["text"], f"{GLOSSARY} {entry['term']!r}", 240)
        if not isinstance(entry["forms"], list):
            raise CardError(f"{GLOSSARY} {entry['term']!r}: forms is a list.")
        for word in [entry["term"], *entry["forms"]]:
            check_text(word, f"{GLOSSARY} {entry['term']!r} form", 40)
            if word.casefold() in words:
                raise CardError(f"{GLOSSARY}: {word!r} names two terms.")
            words[word.casefold()] = entry["term"]
    if not words:
        raise CardError(f"{GLOSSARY}: list at least one term.")
    return words


def check_text(value: Any, where: str, limit: int, code: bool = False) -> None:
    """One line of at most ``limit`` characters.

    Prose balances its code spans and keeps markup inside them; ``code`` text (a command or a
    result line, which the pages show as one code span) has no backtick at all.
    """
    if not isinstance(value, str) or not value or value != value.strip() or "\n" in value:
        raise CardError(f"{where}: a non-empty single line without surrounding spaces.")
    if len(value) > limit:
        raise CardError(f"{where}: at most {limit} characters.")
    if code and "`" in value:
        raise CardError(f"{where}: quote it without backticks.")
    if not code and (value.count("`") % 2 or MARKUP.search(CODE_SPAN.sub("", value))):
        raise CardError(f"{where}: balance backticks and keep <, >, *, | and links in code.")


def check_kind(card: dict[str, Any], where: str) -> None:
    """What each kind of card may carry: a button, a relay action, a command, a result line."""
    kind, button, action, command = card["kind"], card["button"], card["action"], card["command"]
    needs_button = kind in ("action", "edit")
    if needs_button != (button is not None) and kind != "form":
        raise CardError(f"{where}: action and edit cards have a button.")
    if kind == "edit" and (action, command, card["expected"]) != (None, None, None):
        raise CardError(f"{where}: an edit card runs nothing and shows no result line.")
    if action is not None and (not isinstance(action, str) or command is None):
        raise CardError(f"{where}: a relay action shows its command.")
    if command is not None:
        check_text(command, f"{where} command", 160, code=True)
        if not command.startswith(COMMAND) or card["expected"] is None:
            raise CardError(f"{where}: a command starts with {COMMAND!r} and has a result line.")


def check_facts(facts: Any, where: str) -> None:
    """One to five labelled facts, each optionally locked."""
    if not isinstance(facts, list) or not 1 <= len(facts) <= 5:
        raise CardError(f"{where}: one to five facts.")
    for fact in facts:
        if not isinstance(fact, dict) or set(fact) - {"unlock"} != {"label", "text"}:
            raise CardError(f"{where}: a fact has a label, a text and maybe an unlock.")
        check_text(fact["label"], f"{where} fact label", 24)
        check_text(fact["text"], f"{where} fact {fact['label']!r}", 300)
        check_unlock(fact, where)


def check_deeper(deeper: Any, root: Path, where: str) -> None:
    """One to three paragraphs, each with sources; at least one shown before any unlock."""
    if not isinstance(deeper, list) or not 1 <= len(deeper) <= 3:
        raise CardError(f"{where}: one to three Go deeper paragraphs.")
    if all(isinstance(item, dict) and "unlock" in item for item in deeper):
        raise CardError(f"{where}: Go deeper shows at least one paragraph before any unlock.")
    for number, item in enumerate(deeper, 1):
        if not isinstance(item, dict) or set(item) - {"unlock"} != {"text", "sources"}:
            raise CardError(f"{where}: a paragraph has a text, sources and maybe an unlock.")
        check_text(item["text"], f"{where} paragraph {number}", 700)
        check_unlock(item, where)
        check_sources(item["sources"], root, f"{where} paragraph {number}", "unlock" in item)


def check_unlock(item: dict[str, Any], where: str) -> None:
    if "unlock" in item and item["unlock"] not in UNLOCKS:
        raise CardError(f"{where}: unlock must be one of {', '.join(UNLOCKS)}.")


def check_sources(sources: Any, root: Path, where: str, locked: bool) -> None:
    """Every source exists; an answer file is cited only behind an unlock."""
    if not isinstance(sources, list) or not sources:
        raise CardError(f"{where}: cite at least one source.")
    for source in sources:
        if isinstance(source, dict) and set(source) == {"url", "title"}:
            check_url(source, where)
        elif isinstance(source, dict) and set(source) in ({"path"}, {"path", "section"}):
            check_path(source, root, where, locked)
        else:
            raise CardError(f"{where}: a source is a path (and section) or a url and title.")


def check_url(source: dict[str, Any], where: str) -> None:
    parts = urlsplit(str(source["url"]))
    if parts.scheme != "https" or parts.hostname not in DOC_HOSTS:
        raise CardError(f"{where}: cite https documentation on {', '.join(sorted(DOC_HOSTS))}.")
    check_text(source["title"], f"{where} source title", 100)


def check_path(source: dict[str, Any], root: Path, where: str, locked: bool) -> None:
    path = source["path"]
    if not isinstance(path, str) or path.startswith("/") or ".." in Path(path).parts:
        raise CardError(f"{where}: a path is relative to the repository root.")
    if not (root / path).exists():
        raise CardError(f"{where}: {path} does not exist.")
    if ANSWER_PATH.match(path) and not locked:
        raise CardError(f"{where}: {path} holds an answer; cite it only behind an unlock.")
    if "section" in source and source["section"] not in headings(root / path):
        raise CardError(f"{where}: {path} has no heading {source['section']!r}.")


@functools.cache
def headings(path: Path) -> frozenset[str]:
    """The Markdown headings of ``path``, outside fenced code."""
    found, fenced = set(), False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.lstrip().startswith(FENCES):
            fenced = not fenced
        match = None if fenced else HEADING.match(line)
        if match:
            found.add(match.group(1))
    return frozenset(found)


def locked(item: dict[str, Any]) -> bool:
    """Whether a fact or paragraph waits for an unlock condition."""
    return "unlock" in item
