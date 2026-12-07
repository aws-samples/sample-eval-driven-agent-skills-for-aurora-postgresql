"""Participant copy keeps the split freeze order and the inspect-before-compare order."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CALIBRATE_THEN_FREEZE = re.compile(
    r"[Cc]alibrat\w*(?:[^.]|\.py){0,80}?\b(?:then|and) (?:run )?freeze"
    r"|[Cc]alibrat\w*(?:[^.]|\.py){0,120}?,\s*(?:then\s+)?freeze\b"
)
INSPECT_WHILE_RUNNING = re.compile(
    r"(?:[Ww]hile (?:it|a comparison|the comparison|the agent) runs?|[Dd]uring the comparison)"
    r"[^.]{0,120}\b[Ii]nspect",
    re.DOTALL,
)


def participant_files():
    app = ROOT / "agenteats-app/src"
    code = [
        path
        for pattern in ("*.ts", "*.tsx")
        for path in app.rglob(pattern)
        if ".test." not in path.name
    ]
    docs = [
        ROOT / "docs/skill-evaluation-playbook.md",
        ROOT / "docs/workshop-exercises.md",
        ROOT / "README.md",
        ROOT / "workshop.md",
        *(ROOT / "workshop/exercises").glob("*.md"),
        *(ROOT / "labs").rglob("*.md"),
    ]
    return sorted(code + docs)


def offenders(pattern):
    found = []
    for path in participant_files():
        text = path.read_text()
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            found.append(f"{path.relative_to(ROOT)}:{line}: {' '.join(match.group(0).split())}")
    return found


def test_no_copy_tells_participants_to_calibrate_and_then_freeze():
    assert offenders(CALIBRATE_THEN_FREEZE) == []


def test_no_copy_tells_participants_to_inspect_while_the_comparison_runs():
    assert offenders(INSPECT_WHILE_RUNNING) == []


def test_the_patterns_flag_the_old_wording():
    assert CALIBRATE_THEN_FREEZE.search("Calibrate grader.py and freeze the package.")
    assert INSPECT_WHILE_RUNNING.search("While it runs, inspect the incident with the commands")
    assert CALIBRATE_THEN_FREEZE.search("calibrate the focused `grader.py`, freeze and select")
    assert CALIBRATE_THEN_FREEZE.search("Calibrate the grader, then freeze it.")
    assert INSPECT_WHILE_RUNNING.search("During the comparison you can inspect the incident")
    assert INSPECT_WHILE_RUNNING.search("While a comparison runs, Inspect the incident")
    assert not CALIBRATE_THEN_FREEZE.search("Freeze, run the comparison, then calibrate.")
    assert not INSPECT_WHILE_RUNNING.search(
        "Inspect before you run it; while it runs, prove recovery."
    )
