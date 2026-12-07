"""The Evaluate step's optional callout teaches from real authored cases and real checks.

``workshop/exercises/practice-callouts.json`` copies one practice case per lab from
``workshop/exercises/cases.py`` and names the reference clause and the ``live <lab> finish``
check that reject it. The app renders it; these tests fail when any of it drifts.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/exercises"))
from cases import cases  # noqa: E402

CALLOUTS = json.loads((ROOT / "workshop/exercises/practice-callouts.json").read_text())
FOLDER = {
    json.loads(path.read_text())["lab"]: path.parent for path in (ROOT / "labs").glob("*/lab.json")
}
LANE_EVIDENCE = {
    "midweek": "workshop/live/midweek_evidence.py",
    "friday": "workshop/live/friday_evidence.py",
    "superbowl": "workshop/live/superbowl_evidence.py",
}
LABS = ["midweek", "friday", "superbowl"]


def reference_gate(lab):
    path = FOLDER[lab] / "reference/evaluator.py"
    spec = importlib.util.spec_from_file_location(f"reference_gate_{lab}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_file_covers_exactly_the_three_labs():
    assert sorted(CALLOUTS) == sorted(LABS)


@pytest.mark.parametrize("lab", LABS)
def test_the_case_is_an_authored_practice_case_that_is_not_recovered(lab):
    entry = CALLOUTS[lab]
    [case] = [item for item in cases(lab) if item["name"] == entry["case"]]
    assert case["suite"] == "practice"
    assert case["expected"] is False
    assert entry["evidence"] == case["evidence"]


@pytest.mark.parametrize("lab", LABS)
def test_the_reference_recovery_check_rejects_it_by_the_named_clause(lab):
    entry = CALLOUTS[lab]
    source = (FOLDER[lab] / "reference/evaluator.py").read_text()
    assert entry["clause"] in source
    assert reference_gate(lab).recovered(entry["evidence"]) is False


@pytest.mark.parametrize("lab", LABS)
def test_the_named_finish_check_exists_in_the_labs_evidence(lab):
    source = (ROOT / LANE_EVIDENCE[lab]).read_text()
    assert f'"{CALLOUTS[lab]["finish_check"]}"' in source


def test_each_callout_has_only_the_fields_the_app_reads():
    for entry in CALLOUTS.values():
        assert set(entry) == {"case", "finish_check", "clause", "evidence"}


CASES_FIXTURE = Path(__file__).with_name("practice-cases.json")


def test_the_pinned_practice_cases_are_what_inspect_prints():
    """The app's browser host serves these cases; they must be the CLI's own."""
    pinned = {lab: cases(lab) for lab in ("midweek", "friday", "superbowl")}
    written = json.dumps(pinned, indent=2) + "\n"
    if os.environ.get("DAT432_WRITE_CASES_FIXTURE") == "1":
        CASES_FIXTURE.write_text(written, encoding="utf-8")
    assert CASES_FIXTURE.read_text(encoding="utf-8") == written, (
        "rewrite with DAT432_WRITE_CASES_FIXTURE=1 and review the diff"
    )
