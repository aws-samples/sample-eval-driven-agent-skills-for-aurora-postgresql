"""The worked examples shown before grader.py and the recovery check teach from real code.

``workshop/labs/worked-examples.json`` holds, for each lab, a tiny grader for a different
question (run here, so its agreement and its two failure modes are facts) and one condition read
against one authored case: a condition of the starter recovery check outside its TODOs, or, where the
starter has none (Midweek), a short check for a question the TODOs do not ask, run here too. The app renders it; these tests fail when
any claim drifts, and when an example repeats a line of a solution.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/exercises"))
from cases import cases  # noqa: E402
from workshop_backend import week_proof  # noqa: E402

EXAMPLES = json.loads((ROOT / "workshop/labs/worked-examples.json").read_text())
FOLDER = {
    json.loads(path.read_text())["lab"]: path.parent for path in (ROOT / "labs").glob("*/lab.json")
}
TODOS = json.loads((ROOT / "workshop/exercises/recovery-todos.json").read_text())
LABS = ["midweek", "friday", "superbowl"]
BANNED = re.compile("[" + "".join(chr(code) for code in (0xB7, 0x2013, 0x2014)) + "]")
BOILERPLATE = {
    "try:",
    "return False",
    "def confirmed(evidence: dict) -> bool:",
    "except (KeyError, TypeError, ValueError):",
}


def grader(code: str):
    scope: dict = {}
    exec(code, scope)  # noqa: S102 - the repository's own example text
    return scope["confirmed"]


def lines(text: str) -> set[str]:
    return {line.strip() for line in text.splitlines() if line.strip()}


def texts(value) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [text for item in value for text in texts(item)]
    if isinstance(value, dict):
        return [text for item in value.values() for text in texts(item)]
    return []


def test_the_file_covers_exactly_the_three_labs_twice():
    assert sorted(EXAMPLES["grader"]) == sorted(LABS)
    assert sorted(EXAMPLES["recovery"]) == sorted(LABS)


@pytest.mark.parametrize("lab", LABS)
def test_the_grader_agrees_with_its_labelled_record(lab):
    entry = EXAMPLES["grader"][lab]
    assert grader(entry["code"])(entry["record"]) is entry["workshop_answer"]
    assert json.loads(entry["record_shown"]) == entry["record"]


@pytest.mark.parametrize("lab", LABS)
def test_missing_evidence_is_a_no_not_an_error(lab):
    entry = EXAMPLES["grader"][lab]
    assert entry["missing_key"] in entry["code"]
    assert grader(entry["code"])({}) is False


@pytest.mark.parametrize("lab", LABS)
def test_the_false_pass_says_yes_where_the_workshop_says_no(lab):
    entry = EXAMPLES["grader"][lab]["false_pass"]
    assert grader(entry["code"])(entry["record"]) is True
    assert entry["shown"] in entry["text"]
    assert grader(EXAMPLES["grader"][lab]["code"])(entry["record"]) is False


@pytest.mark.parametrize("lab", LABS)
def test_the_false_fail_says_no_where_the_workshop_says_yes(lab):
    entry = EXAMPLES["grader"][lab]
    assert grader(entry["false_fail"]["code"])(entry["record"]) is False
    assert entry["workshop_answer"] is True


@pytest.mark.parametrize("lab", LABS)
def test_the_grader_example_repeats_no_line_of_the_solution_grader(lab):
    entry = EXAMPLES["grader"][lab]
    reference = lines((FOLDER[lab] / "reference/grader.py").read_text())
    starter = lines((FOLDER[lab] / "eval/grader.py").read_text())
    for code in (entry["code"], entry["false_pass"]["code"], entry["false_fail"]["code"]):
        for line in lines(code) - BOILERPLATE:
            assert line not in reference, line
            assert line not in starter, line
    assert "checkout_proof" not in json.dumps(entry)


@pytest.mark.parametrize("lab", LABS)
def test_the_recovery_example_quotes_the_starter_or_asks_another_question(lab):
    entry = EXAMPLES["recovery"][lab]
    starter = (FOLDER[lab] / "evaluator-starter.py").read_text()
    choices = set()
    for todo in TODOS[lab]["todos"]:
        for option in todo["options"]:
            choices |= lines(option["code"])
    if entry["from_starter"]:
        assert entry["code"] in starter
    else:
        assert entry["code"] not in starter
        assert not choices & lines(entry["code"])
    assert not any("TODO" in line for line in entry["code"].splitlines())
    answers = set()
    for todo in TODOS[lab]["todos"]:
        for option in todo["options"]:
            if option.get("right"):
                answers |= lines(option["code"])
    assert not answers & lines(entry["code"])
    assert not answers & lines(json.dumps(entry["facts"] + entry["notes"]))
    reference = lines((FOLDER[lab] / "reference/evaluator.py").read_text())
    new_in_reference = reference - lines(starter)
    assert not new_in_reference & lines(entry["code"])


@pytest.mark.parametrize("lab", LABS)
def test_the_case_is_authored_and_the_named_proofs_decide_it(lab):
    entry = EXAMPLES["recovery"][lab]
    [case] = [item for item in cases(lab) if item["name"] == entry["case"]]
    assert case["suite"] == entry["suite"]
    assert case["expected"] is False
    for proof in entry.get("proofs", []):
        run = getattr(week_proof, proof["fn"])
        assert run(case["evidence"][proof["arg"]])["passed"] is proof["passed"]
        assert proof["fn"] in entry["result"] or proof["passed"]


def test_midweek_check_rejects_the_committed_timeout_and_accepts_a_recovery():
    entry = EXAMPLES["recovery"]["midweek"]
    scope: dict = {}
    exec(entry["code"], scope)  # noqa: S102 - the repository's own example text
    recovered = scope["recovered"]
    by_name = {item["name"]: item for item in cases("midweek")}
    checkout = by_name[entry["case"]]["evidence"]["checkout"]
    assert recovered(by_name[entry["case"]]["evidence"]) is False
    assert recovered(by_name["complete_recovery"]["evidence"]) is True
    assert recovered({}) is False
    assert checkout["accepted_order_ids"] == ["order-1", "order-2"]
    assert checkout["failed_order_ids"] == ["order-timeout"]
    assert "order-timeout" in checkout["committed_order_ids"]


def test_friday_facts_match_the_case_evidence():
    entry = EXAMPLES["recovery"]["friday"]
    [case] = [item for item in cases("friday") if item["name"] == entry["case"]]
    settlement = case["evidence"]["settlement"]
    assert len(settlement["obligations"]) == 1
    owed = settlement["obligations"][0]
    assert owed["amount_minor"] == 12500
    # A minor-unit amount reads in major units, with the stored minor units beside it.
    shown = (
        f"{owed['currency']} {owed['amount_minor'] // 100}.{owed['amount_minor'] % 100:02d} "
        f"({owed['amount_minor']:,} minor units)"
    )
    assert any(shown in fact for fact in entry["facts"]), shown
    assert [row["provider_receipt_id"] for row in settlement["payments"]] == [
        "payment-1",
        "payment-2",
    ]
    assert case["evidence"]["checkout"]["committed_order_ids"] == ["order-1", "order-2"]


def test_sunday_facts_match_the_case_evidence():
    entry = EXAMPLES["recovery"]["superbowl"]
    [case] = [item for item in cases("superbowl") if item["name"] == entry["case"]]
    kitchen = case["evidence"]["kitchen"]
    assert len(kitchen["orders"]) == 2
    assert [row["kitchen_receipt_id"] for row in kitchen["acknowledgements"]] == [
        "ticket-1",
        "ticket-2",
        "second-ticket",
    ]
    assert case["evidence"]["checkout"]["committed_order_ids"] == ["order-1", "order-2"]


def test_every_text_is_plain_and_short():
    for text in texts(EXAMPLES):
        assert not BANNED.search(text), text
    for lab in LABS:
        for note in EXAMPLES["recovery"][lab]["notes"]:
            assert len(note) <= 140, note
        assert len(EXAMPLES["recovery"][lab]["notes"]) <= 3
        grader_entry = EXAMPLES["grader"][lab]
        for text in (grader_entry["false_pass"]["text"], grader_entry["false_fail"]["text"]):
            assert len(text) <= 160, text
