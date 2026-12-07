"""Every card in labs/*/actions.json is valid, runs what it says, cites sources and hides answers.

The cards are the one content source for the Incident Lab's buttons (design section 5.6): the
app imports them in phase 4, and ``scripts/render-lab-actions.py`` renders them as
docs/behind-every-button.md.
"""

from __future__ import annotations

import copy
import importlib
import importlib.util
import json
import re
import shlex
import sys
from pathlib import Path

import pytest
from workshop_backend.eval_package import LABS as EVAL_LABS
from workshop_backend.lab_actions import REGISTRY
from workshop_backend.lab_names import lab_name, shown_lab

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/labs"))
sys.path.insert(0, str(ROOT / "workshop/exercises"))
sys.path.insert(0, str(ROOT / "workshop/live"))
import action_cards  # noqa: E402
import eval_loop  # noqa: E402

CLI_SPEC = importlib.util.spec_from_file_location("workshop_cli", ROOT / "scripts/workshop.py")
assert CLI_SPEC is not None and CLI_SPEC.loader is not None
WORKSHOP = importlib.util.module_from_spec(CLI_SPEC)
CLI_SPEC.loader.exec_module(WORKSHOP)
SPEC = importlib.util.spec_from_file_location(
    "render_lab_actions", ROOT / "scripts/render-lab-actions.py"
)
assert SPEC is not None and SPEC.loader is not None
render = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(render)
PAGE = ROOT / "docs/behind-every-button.md"
RERENDER = "Re-render: .venv/bin/python scripts/render-lab-actions.py"

LABS = ("midweek", "friday", "superbowl")
#: Values the display commands leave as placeholders, and what the parsers receive instead.
PLACEHOLDERS = {
    "<choice>": "withhold",
    "<reason>": "Both answers named the cause; only one proved recovery.",
}
#: Six consecutive words copied from an answer count as giving it away, and so does a whole
#: answer of four or five words, such as a short calibration reason.
GRAM = 6
SHORTEST = 4
WORD = re.compile(r"[a-z0-9]+")
#: Lab files that are not what a participant reads before an attempt: the cards under test,
#: and recorded agent answers, which may already state a recovery standard.
UNREAD = ("actions.json", "recorded-responses.json")
#: The exercises each lab locks, and the card that must hold the locked content.
GUARDS = {
    "after_freeze": "freeze",
    "after_first_calibration": "check-grader",
    "after_grader_passes": "fix-grader",
}
#: Participant text uses one plain name per thing (AGENTS.md, participant-facing copy).
RETIRED = re.compile(
    r"\b(?:gates?|evaluators?|arms?|baselines?|lanes?|induc\w*|inject\w*|workloads?|tagged|"
    r"verdicts?|reference)\b(?!\.py)|Performance Insights",
    re.IGNORECASE,
)


def documents():
    return {lab: action_cards.load(ROOT, lab) for lab in LABS}


def cards(lab=None):
    return [
        (name, card)
        for name, document in documents().items()
        if lab in (None, name)
        for card in document["cards"]
    ]


def shown(card):
    """Every participant-facing string of a card that no unlock withholds."""
    texts = [
        card[field] for field in ("title", "where", "button", "why", "expected") if card[field]
    ]
    texts += [card["command"]] if card["command"] else []
    texts += card["steps"]
    for fact in card["facts"]:
        if not action_cards.locked(fact):
            texts += [fact["label"], fact["text"]]
    texts += [item["text"] for item in card["deeper"] if not action_cards.locked(item)]
    return texts


def withheld(card):
    """Every string of a card that waits for an unlock."""
    items = [*card["facts"], *card["deeper"]]
    return [item["text"] for item in items if action_cards.locked(item)]


# --- schema ---------------------------------------------------------------------------------


@pytest.mark.parametrize("lab", LABS)
def test_each_lab_file_follows_the_rules(lab):
    document = action_cards.load(ROOT, lab)
    assert document["lab"] == lab
    assert {card["task"] for card in document["cards"]} == set(action_cards.TASKS)


def _midweek():
    return json.loads(action_cards.path_for(ROOT, "midweek").read_text(encoding="utf-8"))


def _card(document, card_id):
    return next(card for card in document["cards"] if card["id"] == card_id)


BREAKS = {
    "an unknown kind": lambda d: _card(d, "freeze").update(kind="button"),
    "a repeated id": lambda d: _card(d, "freeze").update(id="capture"),
    "a task out of order": lambda d: _card(d, "capture").update(task=3),
    "an extra key": lambda d: _card(d, "freeze").update(colour="orange"),
    "two sentences of why": lambda d: _card(d, "freeze").update(why="Locks it. Then waits."),
    "a why without a full stop": lambda d: _card(d, "freeze").update(why="Locks it"),
    "an unbalanced code span": lambda d: _card(d, "freeze").update(title="Freeze `my rubric"),
    "markup outside code": lambda d: _card(d, "freeze").update(why="Locks <b>it</b>."),
    "a relay action without a command": lambda d: _card(d, "freeze").update(command=None),
    "a command without a result line": lambda d: _card(d, "freeze").update(expected=None),
    "a command for another program": lambda d: _card(d, "freeze").update(command="psql -c 1"),
    "an action card without a button": lambda d: _card(d, "solution").update(button=None),
    "the retired terminal kind": lambda d: _card(d, "solution").update(
        kind="terminal", button=None, action=None
    ),
    "an edit card with a command": lambda d: _card(d, "write-skill").update(
        command=".venv/bin/python scripts/workshop.py lint midweek", expected="PASS lint."
    ),
    "an edit card with a button missing": lambda d: _card(d, "fix-grader").update(button=None),
    "no facts": lambda d: _card(d, "freeze").update(facts=[]),
    "an unknown unlock": lambda d: _card(d, "freeze")["deeper"][2].update(unlock="later"),
    "only locked paragraphs": lambda d: [
        paragraph.update(unlock="after_freeze") for paragraph in _card(d, "freeze")["deeper"]
    ],
    "a paragraph without sources": lambda d: _card(d, "freeze")["deeper"][0].update(sources=[]),
    "a missing path": lambda d: _card(d, "freeze")["sources"].append({"path": "docs/missing.md"}),
    "a missing heading": lambda d: _card(d, "freeze")["sources"].append(
        {"path": "labs/01-midweek-munch/runbook.md", "section": "Missing section"}
    ),
    "a path outside the repository": lambda d: _card(d, "freeze")["sources"].append(
        {"path": "../outside.md"}
    ),
    "an http link": lambda d: _card(d, "freeze")["deeper"][0]["sources"].append(
        {"url": "http://docs.aws.amazon.com/x.html", "title": "x"}
    ),
    "a link to another host": lambda d: _card(d, "freeze")["deeper"][0]["sources"].append(
        {"url": "https://example.com/x.html", "title": "x"}
    ),
    "an answer file in a shown paragraph": lambda d: _card(d, "fix-grader")["deeper"][0][
        "sources"
    ].append({"path": "labs/01-midweek-munch/reference/grader.py"}),
    "an answer file in the card's sources": lambda d: _card(d, "freeze")["sources"].append(
        {"path": "workshop/skill-study/midweek-live-rubric.json"}
    ),
    "another lab's title": lambda d: d.update(title="Friday Frenzy"),
    "five steps": lambda d: _card(d, "freeze").update(steps=["Select {Freeze my rubric}."] * 5),
    "a step without a full stop": lambda d: _card(d, "freeze")["steps"].append("Wait"),
    "an unclosed label": lambda d: _card(d, "freeze")["steps"].append("Select {Freeze."),
    "an unclosed term": lambda d: _card(d, "freeze")["steps"].append("Read the [[rubric."),
    "a term the glossary lacks": lambda d: _card(d, "freeze")["steps"].append("A [[widget]]."),
    "steps that never name the button": lambda d: _card(d, "freeze").update(
        steps=["Read the form first."]
    ),
    "markup in a step": lambda d: _card(d, "freeze")["steps"].append("Select **Freeze**."),
}


def test_a_glossary_word_defines_one_term(tmp_path):
    glossary = json.loads((ROOT / action_cards.GLOSSARY).read_text(encoding="utf-8"))
    glossary["terms"].append({"term": "Pins", "forms": [], "text": "Another meaning."})
    (tmp_path / action_cards.GLOSSARY).parent.mkdir(parents=True)
    (tmp_path / action_cards.GLOSSARY).write_text(json.dumps(glossary), encoding="utf-8")
    with pytest.raises(action_cards.CardError, match="names two terms"):
        action_cards.glossary(tmp_path)


@pytest.mark.parametrize("name", BREAKS)
def test_the_validator_refuses_each_broken_rule(name):
    document = _midweek()
    action_cards.validate(copy.deepcopy(document), ROOT, "midweek")
    BREAKS[name](document)
    with pytest.raises(action_cards.CardError):
        action_cards.validate(document, ROOT, "midweek")


# --- actions and commands -------------------------------------------------------------------


#: Actions whose button is in a panel beside the cards, not on a card of its own: the card each
#: belongs to (by its ID's start) and the button's words. Each is named in that card's facts, so
#: its page still says what the button runs.
PANEL_ACTIONS = {
    "init": ("write", "Create my files"),
    "start-over": ("reset", "Start {name} over"),
}
#: How the title row's Reset names each lab (`RESET_NAME` in `lab-reset.ts`).
RESET_NAME = {"midweek": "Midweek", "friday": "Friday", "superbowl": "Sunday"}


#: Actions only Friday's and Sunday's fast track runs, which has its own sheet, not a card.
FAST_TRACK_ACTIONS = {"solution-skill", "solution-evaluator"}


@pytest.mark.parametrize("lab", LABS)
def test_every_registered_action_has_a_card_and_every_card_action_is_registered(lab):
    used = {card["action"] for _, card in cards(lab) if card["action"]}
    fast = FAST_TRACK_ACTIONS if lab != "midweek" else set()
    assert used | set(PANEL_ACTIONS) | fast == set(REGISTRY[lab])
    assert not used & (set(PANEL_ACTIONS) | fast)


@pytest.mark.parametrize("lab", LABS)
def test_a_panel_button_is_named_by_the_card_it_belongs_to(lab):
    for action, (prefix, button) in PANEL_ACTIONS.items():
        card = next(card for _, card in cards(lab) if card["id"].startswith(prefix))
        facts = " ".join(fact["text"] for fact in card["facts"])
        button = button.format(name=RESET_NAME[lab])
        assert button in facts and f"`{action} {shown_lab(lab)}`" in facts, (lab, action)


@pytest.mark.parametrize(
    ("lab", "card_id"),
    [(lab, card["id"]) for lab, card in cards() if card["action"]],
)
def test_a_card_shows_exactly_its_actions_command(lab, card_id):
    card = _card(documents()[lab], card_id)
    action = REGISTRY[lab][card["action"]]
    argv = shlex.split(card["command"])
    assert argv[:2] == [".venv/bin/python", "scripts/workshop.py"]
    params = [arg for arg in argv[2:] if arg.startswith("--") and "=" in arg]
    assert [arg for arg in argv[2:] if arg not in params] == list(action.argv)
    assert [param[2:].split("=", 1)[0] for param in params] == list(action.params)


def parse(command, workspace):
    """Parse a card's command with the parser its terminal command uses."""
    for placeholder, value in PLACEHOLDERS.items():
        command = command.replace(placeholder, shlex.quote(value))
    rest = shlex.split(command)[2:]
    if rest[0] == "live":
        runtime = importlib.import_module(f"{lab_name(rest[1])}_runtime")
        return rest[2], runtime.parser(workspace).parse_args(rest[1:])
    if rest[0] == "loop":
        return rest[2], eval_loop.parser(workspace).parse_args(rest[1:])
    return rest[0], WORKSHOP.argument_parser(workspace).parse_args(rest)


@pytest.mark.parametrize(
    ("lab", "card_id"),
    [(lab, card["id"]) for lab, card in cards() if card["command"]],
)
def test_every_command_parses_with_the_cli_parser(lab, card_id, tmp_path):
    verb, args = parse(_card(documents()[lab], card_id)["command"], tmp_path)
    assert (getattr(args, "action", None) or args.command) == verb
    assert args.scenario == lab


# --- no early answers -----------------------------------------------------------------------


def words(text):
    return WORD.findall(text.lower())


def grams(text):
    """Every run of six words, or the whole text when it has four or five."""
    tokens = words(text)
    if len(tokens) <= GRAM:
        return {tuple(tokens)} if len(tokens) >= SHORTEST else set()
    return {tuple(tokens[i : i + GRAM]) for i in range(len(tokens) - GRAM + 1)}


def strings(value):
    """Every string inside a JSON value."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in strings(item)]
    if isinstance(value, list):
        return [text for item in value for text in strings(item)]
    return []


def answer_texts(workspace):
    """The solution files, the full lab rubrics and the calibration reasons, for every lab."""
    texts = []
    for lab in EVAL_LABS:
        folder = action_cards.path_for(ROOT, lab).parent
        texts += [
            path.read_text(encoding="utf-8")
            for path in sorted((folder / "reference").iterdir())
            if path.is_file()  # A previous test run may have left a __pycache__ directory.
        ]
        rubric = ROOT / "workshop/skill-study" / EVAL_LABS[lab]["rubric"]
        texts += strings(json.loads(rubric.read_text(encoding="utf-8")))
        texts += [case["reason"] for case in eval_loop.EvalLoop(workspace, lab).calibration_cases()]
    return texts


def public_texts():
    """What every participant reads before an attempt: each lab folder outside its answers."""
    texts = []
    for lab in EVAL_LABS:
        folder = action_cards.path_for(ROOT, lab).parent
        for path in sorted(folder.rglob("*")):
            inside = path.relative_to(folder).as_posix()
            if path.is_file() and not inside.startswith("reference/") and path.name not in UNREAD:
                texts.append(path.read_text(encoding="utf-8"))
    return texts


def answer_grams(workspace):
    public = {gram for text in public_texts() for gram in grams(text)}
    return {gram for text in answer_texts(workspace) for gram in grams(text)} - public


def leaks(text, answers):
    tokens = words(text)
    found = [gram for gram in grams(text) if gram in answers]
    short = [
        g
        for g in answers
        if len(g) < GRAM
        and any(tuple(tokens[i : i + len(g)]) == g for i in range(len(tokens) - len(g) + 1))
    ]
    return found + short


def test_no_shown_field_contains_an_answer(tmp_path):
    answers = answer_grams(tmp_path)
    assert len(answers) > 500, "the answer texts were not read"
    found = {
        (lab, card["id"], text): leaks(text, answers)
        for lab, card in cards()
        for text in shown(card)
        if leaks(text, answers)
    }
    assert not found, found


def test_the_answer_detector_finds_a_copied_answer(tmp_path):
    answers = answer_grams(tmp_path)
    reasons = [
        case["reason"] for case in eval_loop.EvalLoop(tmp_path, "friday").calibration_cases()
    ]
    assert len(words(reasons[0])) < GRAM, "a short reason must count as a whole"
    for reason in reasons[:3]:
        assert leaks(f"Remember: {reason}", answers), reason
    rubric = json.loads((ROOT / "workshop/skill-study/midweek-live-rubric.json").read_text())
    line = next(c["pass"] for c in rubric["criteria"] if c["id"] == "recovery_standard")
    assert leaks(line, answers)


@pytest.mark.parametrize("lab", LABS)
def test_each_exercise_keeps_its_answer_behind_its_unlock(lab):
    document = documents()[lab]
    for unlock, card_id in GUARDS.items():
        card = _card(document, card_id)
        assert any(item.get("unlock") == unlock for item in [*card["facts"], *card["deeper"]])
    for card in document["cards"]:
        for item in [*card["facts"], *card["deeper"]]:
            if "unlock" in item:
                assert card["id"] in (*GUARDS.values(), "reserved-case"), card["id"]


# --- plain names ----------------------------------------------------------------------------


def test_participant_text_uses_the_plain_names():
    found = []
    for lab, card in cards():
        prose = [card[f] for f in ("title", "where", "button", "why") if card[f]]
        prose += card["steps"]
        prose += [text for fact in card["facts"] for text in (fact["label"], fact["text"])]
        prose += [item["text"] for item in card["deeper"]]
        for text in prose:
            match = RETIRED.search(action_cards.CODE_SPAN.sub("", text))
            if match:
                found.append((lab, card["id"], match.group(0)))
    assert not found, found


# --- the rendered pages ---------------------------------------------------------------------


def page():
    return render.render(render.load_documents(ROOT))


def test_the_docs_page_is_the_current_rendering():
    assert PAGE.read_text(encoding="utf-8") == page(), RERENDER


def test_no_line_is_longer_than_100_characters_unless_it_cannot_break():
    long = [line for line in page().splitlines() if len(line) > 100 and " " in line]
    assert not long, long


def test_the_page_shows_no_locked_content():
    flat = " ".join(page().split())
    for _, card in cards():
        for text in withheld(card):
            assert " ".join(text.split()) not in flat, (card["id"], text)
    assert "More of this card opens in the app after your first Check my grader." in flat


def test_writing_the_page_creates_its_folder(tmp_path, monkeypatch):
    doc = tmp_path / "docs" / "behind-every-button.md"
    monkeypatch.setattr(render, "DOC", doc)
    assert render.main([]) == 0
    assert doc.read_text(encoding="utf-8") == page()


def test_check_mode_names_a_stale_page_and_writes_nothing(tmp_path, monkeypatch, capsys):
    doc = tmp_path / "behind-every-button.md"
    monkeypatch.setattr(render, "DOC", doc)
    assert render.main(["--check"]) == 1
    assert str(doc) in capsys.readouterr().err
    assert not doc.exists()
    doc.write_text(page(), encoding="utf-8")
    assert render.main(["--check"]) == 0
    stale = page().replace("Freeze my rubric", "Freeze the rubric")
    doc.write_text(stale, encoding="utf-8")
    assert render.main(["--check"]) == 1
    assert doc.read_text(encoding="utf-8") == stale
