"""Result words are coloured only on a terminal, and every other reader sees plain text."""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
for folder in ("workshop/exercises", "workshop/live", "backend"):
    sys.path.insert(0, str(ROOT / folder))

import result_color  # noqa: E402
from result_color import paint_result  # noqa: E402

GREEN = "\x1b[38;2;48;209;88m"
RED = "\x1b[38;2;255;105;97m"
RESET = "\x1b[0m"


class Terminal(io.StringIO):
    def isatty(self) -> bool:
        return True


LINES = [
    (
        "PASS lint. Lint checks structure only.",
        f"{GREEN}PASS{RESET} lint. Lint checks structure only.",
    ),
    ("FAIL lint. Read the problems.", f"{RED}FAIL{RESET} lint. Read the problems."),
    ("PASS practice_case_1", f"{GREEN}PASS{RESET} practice_case_1"),
    ("RECOVERED", f"{GREEN}RECOVERED{RESET}"),
    ("NOT PROVEN: no ticket", f"{RED}NOT PROVEN{RESET}: no ticket"),
    ("Your recovery check: PASS", f"Your recovery check: {GREEN}PASS{RESET}"),
    ("Your recovery check: FAIL (boom)", f"Your recovery check: {RED}FAIL{RESET} (boom)"),
]


@pytest.mark.parametrize(("plain_text", "coloured"), LINES)
def test_a_terminal_colours_only_the_result_word(plain_text, coloured):
    assert paint_result(plain_text, stream=Terminal(), environ={}) == coloured


@pytest.mark.parametrize(("plain_text", "coloured"), LINES)
def test_the_coloured_line_is_the_plain_line_plus_codes(plain_text, coloured):
    stripped = coloured.replace(GREEN, "").replace(RED, "").replace(RESET, "")
    assert stripped == plain_text


@pytest.mark.parametrize(("plain_text", "coloured"), LINES)
def test_no_colour_off_a_terminal(plain_text, coloured):
    assert paint_result(plain_text, stream=io.StringIO(), environ={}) == plain_text


@pytest.mark.parametrize(("plain_text", "coloured"), LINES)
def test_no_colour_with_no_color_set_or_plain_asked(plain_text, coloured):
    assert paint_result(plain_text, stream=Terminal(), environ={"NO_COLOR": "1"}) == plain_text
    assert paint_result(plain_text, plain=True, stream=Terminal(), environ={}) == plain_text


@pytest.mark.parametrize(
    "line",
    [
        "Refused by policy",
        "STOP: choose a live lab",
        "PASSED nothing",
        "Receipt: /x/PASS",
        "  PASS x",
    ],
)
def test_other_lines_are_never_touched(line):
    assert paint_result(line, stream=Terminal(), environ={}) == line


def test_a_stream_without_isatty_is_plain():
    class Bare:
        pass

    assert paint_result("PASS x", stream=Bare(), environ={}) == "PASS x"  # type: ignore[arg-type]


def test_check_prints_plain_lines_when_captured(tmp_path, capsys, monkeypatch):
    import gate

    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setattr(
        gate,
        "_outcome",
        lambda evaluator, case: {"passed": case["name"] != "bad"},
    )
    monkeypatch.setattr(gate, "check_loadable", lambda path: None)
    monkeypatch.setattr(
        gate,
        "cases",
        lambda scenario: [
            {"suite": "practice", "name": "good"},
            {"suite": "practice", "name": "bad"},
        ],
    )
    monkeypatch.setattr(gate, "artifacts", lambda folder: {})
    monkeypatch.setattr(gate, "engine", lambda root: {})
    monkeypatch.setattr(gate, "write_json", lambda path, value: None)
    gate.run_suite(tmp_path, tmp_path, "midweek", "practice", None)
    assert capsys.readouterr().out.splitlines()[:2] == ["PASS good", "FAIL bad"]


def test_the_module_reuses_watchs_colour_rule():
    import observe

    assert result_color.observe.use_color is observe.use_color
