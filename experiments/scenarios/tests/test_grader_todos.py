"""Evaluate's pick-the-condition choices for grader.py are real: calibrate each one.

``workshop/exercises/grader-todos.json`` gives each lab's grader TODO three or four candidate
conditions. These tests write grader.py with each option into a temp lab folder and run the real
calibration (``EvalLoop.calibrate``, the path Check my grader uses): the right option must agree
with every calibration example, and each wrong option must disagree with the example it names.
"""

from __future__ import annotations

import ast
import json
import os
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.path.insert(0, str(ROOT / "workshop/exercises"))
from eval_loop import EvalLoop  # noqa: E402

DATA = json.loads((ROOT / "workshop/exercises/grader-todos.json").read_text())
FOLDERS = {
    "midweek": "01-midweek-munch",
    "friday": "02-friday-frenzy",
    "superbowl": "03-super-bowl-sunday",
}
LABS = list(FOLDERS)


def render(lab: str, pick: int | None) -> str:
    """grader.py with the picked option written into the slot, or the slot left as ``False``."""
    entry = DATA[lab]
    todo = entry["todos"][0]
    lines = []
    for line in entry["template"].split("\n"):
        found = re.search(r"\{\{1\}\}", line)
        if not found:
            lines.append(line)
            continue
        prefix = line[: found.start()]
        indent = line[: len(line) - len(line.lstrip())]
        if pick is None:
            lines.append(f"{prefix}False  # TODO: {todo['comment']}")
            continue
        code = todo["options"][pick]["code"].split("\n")
        lines.append(prefix + code[0])
        lines.extend(indent + extra for extra in code[1:])
    return "\n".join(lines)


def starter_text(lab: str) -> str:
    return (ROOT / "labs" / FOLDERS[lab] / "eval" / "grader.py").read_text()


def agreement(tmp_path: Path, lab: str, grader: str, name: str) -> dict[str, bool]:
    """Each calibration example's id and whether this grader agrees with its reviewed reference."""
    workspace = tmp_path / name
    workspace.mkdir()
    loop = EvalLoop(workspace, lab)
    loop.folder.mkdir()
    (loop.folder / "SKILL.md").write_text("skill\n")
    loop.initialise()
    (loop.folder / "grader.py").write_text(grader)
    _, record = loop.calibrate()
    return {row["id"]: row["agrees"] for row in record["rows"]}


def example_ids(tmp_path: Path, lab: str) -> set[str]:
    return {case["id"] for case in EvalLoop(tmp_path, lab).calibration_cases()}


def cases_for(lab: str):
    for index in range(len(DATA[lab]["todos"][0]["options"])):
        yield pytest.param(lab, index, id=f"{lab}-option{index}")


def test_the_file_covers_exactly_the_three_labs():
    assert sorted(DATA) == sorted(LABS)


@pytest.mark.parametrize("lab", LABS)
def test_the_starter_is_the_lab_starter_grader(lab):
    assert DATA[lab]["starter"] == starter_text(lab)


@pytest.mark.parametrize("lab", LABS)
def test_every_proof_an_option_calls_is_imported_by_the_starter(lab):
    """A participant who types an option into the starter by hand must not meet a NameError."""
    starter = ast.parse(DATA[lab]["starter"])
    imported = {
        alias.name
        for node in ast.walk(starter)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }
    called = {
        name
        for todo in DATA[lab]["todos"]
        for option in todo["options"]
        for name in re.findall(r"\b(\w+_proof)\(", option["code"])
    }
    assert called <= imported, f"{lab}: the starter does not import {sorted(called - imported)}"


@pytest.mark.parametrize("lab", LABS)
def test_one_todo_with_one_right_option_and_wrong_ones_that_name_their_example(lab, tmp_path):
    todos = DATA[lab]["todos"]
    assert len(todos) == 1 and todos[0]["n"] == 1
    todo = todos[0]
    assert todo["title"] and todo["comment"] and todo["hint"]
    options = todo["options"]
    assert 3 <= len(options) <= 4
    assert [option["right"] for option in options].count(True) == 1
    assert options[0]["right"], "the solution is stored first; the app shuffles"
    known = example_ids(tmp_path, lab)
    for option in options[1:]:
        assert option["case"] in known, f"{option['case']} is not a calibration example"
        assert option["why"].startswith(
            (f"Lets through {option['case']}:", f"Rejects {option['case']}:")
        )
        assert option["why"].count(".") <= 2 and "\n" not in option["why"]
        assert not re.search("[\u2014\u2013\u00b7]", option["why"]), (
            "no em-dash, en-dash or middle dot"
        )


@pytest.mark.parametrize("lab", LABS)
def test_the_solved_sample_is_what_the_template_makes_and_valid_python(lab):
    solved = DATA[lab]["rendered"]["solved"]
    assert solved == render(lab, 0)
    tree = ast.parse(solved)
    assert any(isinstance(n, ast.FunctionDef) and n.name == "confirmed" for n in tree.body)


@pytest.mark.parametrize("lab", LABS)
def test_the_right_option_agrees_with_every_calibration_example(lab, tmp_path):
    agrees = agreement(tmp_path, lab, render(lab, 0), "solved")
    assert len(agrees) == 4 and all(agrees.values()), agrees


@pytest.mark.parametrize("lab", LABS)
def test_the_starter_grader_disagrees_with_an_example(lab, tmp_path):
    agrees = agreement(tmp_path, lab, starter_text(lab), "starter")
    assert not all(agrees.values()), agrees


@pytest.mark.parametrize(("lab", "index"), [p for lab in LABS for p in cases_for(lab)])
def test_a_wrong_option_misgrades_its_example_and_the_right_one_none(lab, index, tmp_path):
    option = DATA[lab]["todos"][0]["options"][index]
    agrees = agreement(tmp_path, lab, render(lab, index), "variant")
    wrong = sorted(name for name, agreed in agrees.items() if not agreed)
    if option["right"]:
        assert wrong == []
    else:
        assert option["case"] in wrong, f"{option['code']!r} got {wrong} wrong"
