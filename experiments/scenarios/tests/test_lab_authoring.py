"""Participant authoring commands through the CLI: init, lint and the refused retired verbs."""

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = json.loads((ROOT / "labs/01-midweek-munch/lab.json").read_text())
CANDIDATE = ROOT / MANIFEST["reference_candidate"]["path"]
#: The folder ``init`` writes for each lab: the lab's folder name under ``labs/``.
FOLDER = {
    json.loads(path.read_text())["lab"]: path.parent.name
    for path in (ROOT / "labs").glob("*/lab.json")
}
BOUNDARY = "Lint checks structure and control tags only; passing says nothing about correctness."
TAGS = "A control tag grants no permission and executes nothing."
RETIRED_VERBS = ("eval", "promote", "use-reference")


def workshop(workspace, *arguments):
    return subprocess.run(  # noqa: S603 - fixed repository runner and test-owned arguments
        [
            sys.executable,
            str(ROOT / "scripts/workshop.py"),
            *arguments,
            "--workspace",
            str(workspace),
        ],
        capture_output=True,
        text=True,
    )


def files(workspace):
    """Every participant file, without the run journal that each command adds to."""
    return sorted(
        (path.relative_to(workspace), path.read_bytes())
        for path in workspace.rglob("*")
        if path.is_file() and "journal" not in path.relative_to(workspace).parts
    )


def test_init_writes_scaffold_and_lint_reports_it_unfinished(tmp_path):
    init = workshop(tmp_path, "init", "midweek")
    assert init.returncode == 0, init.stderr
    assert "labs/01-midweek-munch/runbook.md" in init.stdout
    skill = (tmp_path / "01-midweek-munch/SKILL.md").read_bytes()
    assert skill == (ROOT / MANIFEST["scaffold"]["path"]).read_bytes()
    worksheet = (tmp_path / "01-midweek-munch/worksheet.md").read_text()
    assert "Runbook to skill" in worksheet
    assert "## 1 Customer impact" in worksheet and "both order IDs" in worksheet
    assert "checkout outcomes and independent Aurora row" in worksheet
    assert "## 6 Return to customer" in worksheet and "not run or unavailable" in worksheet
    assert "did not execute your edited skill" in worksheet
    assert "Which incomplete fix does your recovery check reject?" in worksheet
    lint = workshop(tmp_path, "lint", "midweek")
    assert lint.returncode == 1, lint.stderr
    lines = lint.stdout.splitlines()
    assert sum("TODO" in line for line in lines) == len(MANIFEST["authored_sections"])
    assert lines[-2:] == [f"FAIL lint. {BOUNDARY}", TAGS]


def test_lint_passes_the_reference_candidate(tmp_path):
    workshop(tmp_path, "init", "midweek")
    shutil.copyfile(CANDIDATE, tmp_path / "01-midweek-munch/SKILL.md")
    lint = workshop(tmp_path, "lint", "midweek")
    assert lint.returncode == 0, lint.stdout + lint.stderr
    assert not any(line.startswith("ERROR") for line in lint.stdout.splitlines())
    assert lint.stdout.splitlines()[-2:] == [f"PASS lint. {BOUNDARY}", TAGS]


def test_lint_before_init_stops_and_writes_nothing(tmp_path):
    lint = workshop(tmp_path, "lint", "midweek")
    assert lint.returncode == 2
    assert lint.stderr.startswith("STOP: Run init midweek first: ")
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("verb", RETIRED_VERBS)
def test_each_retired_verb_is_refused_with_a_pointer_to_the_live_comparison(tmp_path, verb):
    assert workshop(tmp_path, "init", "midweek").returncode == 0
    before = files(tmp_path)
    result = workshop(tmp_path, verb, "midweek")
    assert result.returncode == 2
    assert result.stdout == ""
    assert result.stderr == (
        f"STOP: {verb} belongs to the retired evidence-replay workflow. "
        "Upload SKILL.md in the AgentEats Incident Lab and run a live comparison. "
        "Use check and submit for recovery check practice.\n"
    )
    assert files(tmp_path) == before
    journal = sorted((tmp_path / "01-midweek-munch/journal").glob("*.json"))
    assert json.loads(journal[-1].read_text())["argv"] == [verb, "midweek"]


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_each_worksheet_follows_the_six_tasks_in_order(tmp_path, lab):
    assert workshop(tmp_path, "init", lab).returncode == 0
    worksheet = (tmp_path / FOLDER[lab] / "worksheet.md").read_text()
    headings = [line for line in worksheet.splitlines() if line.startswith("## ")]
    assert headings == [
        "## 1 Customer impact",
        "## 2 Write skill: Runbook to skill",
        "## 3 Evaluate",
        "## 4 Prove recovery: Recovery check",
        "## 5 Operate: Your live Aurora operation",
        "## 6 Return to customer",
        "## Remaining proof",
    ]
    evaluate = worksheet.split("## 3 Evaluate\n", 1)[1].split("\n## ", 1)[0]
    subsections = [line for line in evaluate.splitlines() if line.startswith("### ")]
    assert [line.split(":")[0] for line in subsections] == [
        "### Database diagnosis",
        "### Comparison result",
        "### Evaluation feedback",
    ]
    assert "Follow docs/" not in worksheet, "the Studio guide is the one procedure"


@pytest.mark.parametrize("lab", ["midweek", "friday", "superbowl"])
def test_lint_does_not_warn_about_the_starters_own_text(tmp_path, lab):
    assert workshop(tmp_path, "init", lab).returncode == 0
    lint = workshop(tmp_path, "lint", lab)
    assert not [line for line in lint.stdout.splitlines() if line.startswith("WARNING")]


def test_a_mention_in_a_prefilled_section_says_where_it_came_from(tmp_path):
    assert workshop(tmp_path, "init", "midweek").returncode == 0
    skill = tmp_path / "01-midweek-munch/SKILL.md"
    written = (
        skill.read_text()
        .replace("TODO", "- [collect_acknowledgements] Wait for every service to confirm.", 1)
        .replace("TODO", "A settled window of committed checkouts from both services.", 1)
    )
    skill.write_text(written)
    lint = workshop(tmp_path, "lint", "midweek")
    assert lint.returncode == 0, lint.stdout
    assert not [line for line in lint.stdout.splitlines() if line.startswith("WARNING")]
    # Editing the starter's own line brings its warning back, still naming its section.
    mention = next(line for line in written.splitlines() if "EXCLUDE_VARIABLE_SETS" in line)
    skill.write_text(written.replace(mention, mention + " Change it when you need to."))
    warnings = [
        line
        for line in workshop(tmp_path, "lint", "midweek").stdout.splitlines()
        if line.startswith("WARNING")
    ]
    assert len(warnings) == 1
    assert ", a section that arrived prefilled. Warning only" in warnings[0]
    assert "'EXCLUDE_VARIABLE_SETS' in " in warnings[0]
    # The same phrase in a section the participant writes is a plain warning.
    skill.write_text(written.replace("from both services.", "from both, never Proxy eviction."))
    lines = workshop(tmp_path, "lint", "midweek").stdout.splitlines()
    assert any(
        line.endswith(
            "Mentions 'Proxy eviction'. Warning only: check the skill does not recommend it."
        )
        for line in lines
    )


def test_the_starters_constant_answer_is_named(tmp_path):
    assert workshop(tmp_path, "init", "midweek").returncode == 0
    check = workshop(tmp_path, "check", "midweek")
    assert check.returncode == 1
    lines = check.stdout.splitlines()
    assert lines[-3].startswith("FAIL 6/7 cases; result: ")
    assert lines[-2] == (
        "Your recovery check returned False for every case, so the cases expecting False pass "
        "trivially. It must return True when recovery is complete."
    )
    assert lines[-1] == (
        "These cases test your recovery check only, not the skill, the agent or a live recovery."
    )


def test_a_recovery_check_that_says_yes_to_everything_is_named(tmp_path):
    assert workshop(tmp_path, "init", "midweek").returncode == 0
    evaluator = tmp_path / "01-midweek-munch/evaluator.py"
    evaluator.write_text(
        evaluator.read_text().replace(
            "        return False\n        # WORKSHOP END",
            "        return True\n        # WORKSHOP END",
        )
    )
    lines = workshop(tmp_path, "check", "midweek").stdout.splitlines()
    assert "Your recovery check returned True for every case" in lines[-2]


def test_report_points_to_the_submit_card(tmp_path):
    assert workshop(tmp_path, "init", "midweek").returncode == 0
    assert workshop(tmp_path, "solution", "midweek").returncode == 0
    report = workshop(tmp_path, "submit", "midweek")
    assert report.returncode == 0, report.stderr
    assert report.stdout.splitlines()[-1] == (
        "In AgentEats, Submit shows this report in its card by itself. "
        "Or add --app-url to print a return link."
    )
