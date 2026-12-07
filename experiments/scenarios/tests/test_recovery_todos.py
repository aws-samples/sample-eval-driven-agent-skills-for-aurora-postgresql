"""Prove recovery's pick-the-condition choices are real: run each one through the practice check.

``workshop/exercises/recovery-todos.json`` gives every TODO in a lab's starter recovery check three
or four candidate conditions. These tests write the starter with each option into a temp folder and
run the real practice check (``gate.run_suite``, the path ``check`` uses): the right option must
get every practice case right, and each wrong option must get at least one wrong and say which.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.path.insert(0, str(ROOT / "workshop/exercises"))
import gate  # noqa: E402

DATA = json.loads((ROOT / "workshop/exercises/recovery-todos.json").read_text())
FOLDERS = {
    "midweek": "01-midweek-munch",
    "friday": "02-friday-frenzy",
    "superbowl": "03-super-bowl-sunday",
}
LABS = list(FOLDERS)
START = "        # WORKSHOP START"
END = "        # WORKSHOP END"


def render(lab: str, picks: dict[int, int | None]) -> str:
    """The block with each picked option written in and each other TODO left as ``False``."""
    entry = DATA[lab]
    lines = []
    for line in entry["template"].split("\n"):
        found = re.search(r"\{\{(\d+)\}\}", line)
        if not found:
            lines.append(line)
            continue
        number = int(found.group(1))
        todo = entry["todos"][number - 1]
        prefix = line[: found.start()]
        indent = line[: len(line) - len(line.lstrip())]
        if picks.get(number) is None:
            label = f"TODO {number}" if len(entry["todos"]) > 1 else "TODO"
            lines.append(f"{prefix}False  # {label}: {todo['comment']}")
            continue
        code = todo["options"][picks[number]]["code"].split("\n")
        lines.append(prefix + code[0])
        lines.extend(indent + extra for extra in code[1:])
    return "\n".join(lines)


def starter_text(lab: str) -> str:
    return (ROOT / "labs" / FOLDERS[lab] / "evaluator-starter.py").read_text()


def with_block(lab: str, block: str) -> str:
    text = starter_text(lab)
    head, rest = text.split(START + "\n")
    _, tail = rest.split(END)
    return head + START + "\n" + block + "\n" + END + tail


def run(tmp_path: Path, lab: str, block: str, suite: str, name: str) -> dict[str, bool]:
    folder = tmp_path / name
    folder.mkdir()
    (folder / "evaluator.py").write_text(with_block(lab, block))
    (folder / "SKILL.md").write_text("skill\n")
    _, record = gate.run_suite(ROOT, folder, lab, suite, None)
    return {row["case"]: row["passed"] for row in record["outcomes"]}


def solved(lab: str) -> dict[int, int | None]:
    return {todo["n"]: 0 for todo in DATA[lab]["todos"]}


def cases_for(lab: str):
    for todo in DATA[lab]["todos"]:
        for index in range(len(todo["options"])):
            yield pytest.param(lab, todo["n"], index, id=f"{lab}-todo{todo['n']}-option{index}")


def test_the_file_covers_exactly_the_three_labs():
    assert sorted(DATA) == sorted(LABS)


@pytest.mark.parametrize("lab", LABS)
def test_the_starter_block_is_the_block_in_the_starter(lab):
    text = starter_text(lab)
    block = text.split(START + "\n")[1].split(END)[0].rstrip("\n")
    assert DATA[lab]["starter_block"] == block


@pytest.mark.parametrize("lab", LABS)
def test_the_rendered_samples_are_what_the_template_makes(lab):
    assert DATA[lab]["rendered"]["unpicked"] == render(lab, {})
    assert DATA[lab]["rendered"]["solved"] == render(lab, solved(lab))


@pytest.mark.parametrize("lab", LABS)
def test_every_todo_has_one_right_option_and_wrong_ones_that_say_why(lab):
    for todo in DATA[lab]["todos"]:
        options = todo["options"]
        assert 3 <= len(options) <= 4
        assert [option["right"] for option in options].count(True) == 1
        assert options[0]["right"], "the solution is stored first; the app shuffles"
        assert todo["hint"]
        for option in options[1:]:
            assert option["case"] in option["why"], "a wrong option's reason names its case"
            assert option["why"].count(".") <= 2 and "\n" not in option["why"]


@pytest.mark.parametrize("lab", LABS)
def test_the_right_options_together_pass_every_practice_and_regression_case(lab, tmp_path):
    block = render(lab, solved(lab))
    for suite in ("practice", "regression"):
        results = run(tmp_path, lab, block, suite, suite)
        assert results and all(results.values()), [k for k, v in results.items() if not v]


@pytest.mark.parametrize("lab", LABS)
def test_the_unfilled_starter_block_fails_the_recovery_it_should_accept(lab, tmp_path):
    results = run(tmp_path, lab, DATA[lab]["starter_block"], "practice", "starter")
    assert results["complete_recovery"] is False


@pytest.mark.parametrize(("lab", "number", "index"), [p for lab in LABS for p in cases_for(lab)])
def test_a_wrong_option_gets_a_practice_case_wrong_and_the_right_one_none(
    lab, number, index, tmp_path
):
    option = DATA[lab]["todos"][number - 1]["options"][index]
    picks = {**solved(lab), number: index}
    results = run(tmp_path, lab, render(lab, picks), "practice", "variant")
    wrong = sorted(name for name, passed in results.items() if not passed)
    if option["right"]:
        assert wrong == []
    else:
        assert option["case"] in wrong, f"{option['code']!r} got {wrong} wrong"
