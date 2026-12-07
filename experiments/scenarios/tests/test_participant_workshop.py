"""Exercise real participant commands, preserving proof and recovery boundaries."""

import argparse
import base64
import hashlib
import json
import os
import runpy
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from workshop_backend.lab_names import shown_lab

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
import lane  # noqa: E402

SCRIPT = ROOT / "scripts/workshop.py"
#: The folder ``init`` writes for each lab: the lab's folder name under ``labs/``.
FOLDER = {
    json.loads(path.read_text())["lab"]: path.parent.name
    for path in (ROOT / "labs").glob("*/lab.json")
}


def comparisons(workspace):
    """Where the test's retained comparisons live: its own folder, never the checkout's."""
    return workspace / ".comparisons"


def command(workspace, action, scenario="midweek", *args):
    return subprocess.run(  # noqa: S603 - fixed repository runner and test-owned arguments
        [sys.executable, str(SCRIPT), action, scenario, "--workspace", str(workspace), *args],
        capture_output=True,
        text=True,
        env={**os.environ, "AGENTEATS_COMPARISON_DIR": str(comparisons(workspace))},
    )


@pytest.mark.parametrize("scenario", ["midweek", "friday", "superbowl"])
def test_participant_path_retains_failures_and_requires_exact_frozen_artifacts(tmp_path, scenario):
    assert command(tmp_path, "init", scenario).returncode == 0
    folder = tmp_path / FOLDER[scenario]
    skill_before = (folder / "SKILL.md").read_bytes()
    assert command(tmp_path, "check", scenario).returncode == 1
    assert command(tmp_path, "solution", scenario).returncode == 0
    assert (folder / "SKILL.md").read_bytes() != skill_before
    assert len(list(folder.glob("evaluator.before-solution-*.py"))) == 1
    assert command(tmp_path, "check", scenario).returncode == 0
    assert command(tmp_path, "submit", scenario).returncode == 0
    receipts = [json.loads(p.read_text()) for p in folder.glob("result-*.json")]
    assert len(receipts) == 4 and sum(r["passed"] for r in receipts) == 3
    assert all(
        r["evidence_kind"] == "authored_practice"
        and not r["skill_semantics_evaluated"]
        and not r["agent_invoked"]
        and not r["live_recovery"]
        for r in receipts
    )
    (folder / "SKILL.md").write_text("Participant revision\n")
    assert command(tmp_path, "init", scenario).returncode == 0
    assert (folder / "SKILL.md").read_text() == "Participant revision\n"
    # Submitting again freezes the revised files and passes under the new freeze.
    assert command(tmp_path, "submit", scenario).returncode == 0
    assert len(list(folder.glob("freeze-*.json"))) == 2


def test_solution_preserves_edits_outside_block_and_rejects_missing_markers(tmp_path):
    command(tmp_path, "init")
    path = tmp_path / "01-midweek-munch/evaluator.py"
    path.write_text("# Keep my notes\n" + path.read_text())
    assert command(tmp_path, "solution").returncode == 0
    assert path.read_text().startswith("# Keep my notes\n")
    path.write_text("participant content without markers\n")
    skill = (tmp_path / "01-midweek-munch/SKILL.md").read_bytes()
    before = sorted(p.name for p in path.parent.iterdir())
    refused = command(tmp_path, "solution")
    assert refused.returncode == 2
    assert "WORKSHOP START/END marker pair" in refused.stderr
    assert path.read_text() == "participant content without markers\n"
    assert (path.parent / "SKILL.md").read_bytes() == skill
    assert sorted(p.name for p in path.parent.iterdir()) == before


def test_solution_only_replaces_one_broken_file_and_keeps_a_copy(tmp_path):
    command(tmp_path, "init")
    path = tmp_path / "01-midweek-munch/evaluator.py"
    skill = (tmp_path / "01-midweek-munch/SKILL.md").read_bytes()
    path.write_text("def recovered(:\n    broken, no markers\n")
    applied = command(tmp_path, "solution", "midweek", "--only", "evaluator")
    assert applied.returncode == 0, applied.stderr
    assert "WORKSHOP START" in path.read_text()
    assert compile(path.read_text(), "evaluator.py", "exec")
    copies = list(path.parent.glob("evaluator.before-solution-*.py"))
    assert [c.read_text() for c in copies] == ["def recovered(:\n    broken, no markers\n"]
    assert (path.parent / "SKILL.md").read_bytes() == skill


@pytest.mark.parametrize("missing", ["SKILL.md", "evaluator.py", "grader.py"])
def test_solution_before_init_or_with_a_missing_file_changes_nothing(tmp_path, missing):
    refused = command(tmp_path, "solution")
    assert refused.returncode == 2
    assert "Run init midweek first: " in refused.stderr
    assert refused.stderr.endswith("No files changed.\n")
    assert not (tmp_path / "01-midweek-munch").exists()
    command(tmp_path, "init")
    folder = tmp_path / "01-midweek-munch"
    (folder / missing).unlink()
    bookkeeping = {"journal", "live"}
    before = sorted(p.name for p in folder.iterdir() if p.name not in bookkeeping)
    assert command(tmp_path, "solution").returncode == 2
    assert sorted(p.name for p in folder.iterdir() if p.name not in bookkeeping) == before
    last = sorted((folder / "journal").glob("*.json"))[-1]
    assert json.loads(last.read_text())["argv"][0] == "solution"


@pytest.mark.parametrize("scenario", ["midweek", "friday", "superbowl"])
def test_solution_installs_the_reference_and_saves_the_participants_files(tmp_path, scenario):
    command(tmp_path, "init", scenario)
    folder = tmp_path / FOLDER[scenario]
    names = ("SKILL.md", "evaluator.py", "grader.py")
    mine = {name: (folder / name).read_bytes() for name in names}
    applied = command(tmp_path, "solution", scenario)
    assert applied.returncode == 0, applied.stderr
    reference = ROOT / "labs" / FOLDER[scenario] / "reference"
    assert (folder / "SKILL.md").read_bytes() == (reference / "SKILL.md").read_bytes()
    assert (folder / "grader.py").read_bytes() == (reference / "grader.py").read_bytes()
    saved = {p.name.split("-")[-1].split(".")[0] for p in folder.glob("*.before-solution-*")}
    assert len(saved) == 1
    (identifier,) = saved
    copies = [f"SKILL.before-solution-{identifier}.md"] + [
        f"{stem}.before-solution-{identifier}.py" for stem in ("evaluator", "grader")
    ]
    for name, copy in zip(names, copies, strict=True):
        assert (folder / copy).read_bytes() == mine[name], copy
    folder_name = FOLDER[scenario]
    assert applied.stdout.splitlines() == [
        "Applied the solution recovery check.",
        "Applied the solution skill.",
        "Applied the solution grader.",
        "Your previous files: " + ", ".join(f"my-work/{folder_name}/{copy}" for copy in copies),
        "Run check next.",
    ]
    reference_check = (reference / "evaluator.py").read_text()
    start, end = "        # WORKSHOP START", "        # WORKSHOP END"
    installed = (folder / "evaluator.py").read_text()
    starter = mine["evaluator.py"].decode()
    assert installed.split(start, 1)[0] == starter.split(start, 1)[0]
    assert installed.split(end, 1)[1] == starter.split(end, 1)[1]
    assert (
        installed.split(start, 1)[1].split(end, 1)[0]
        == (reference_check.split(start, 1)[1].split(end, 1)[0])
    )
    assert command(tmp_path, "check", scenario).returncode == 0


def retain_comparison(workspace, scenario, skill, comparison_id, status="RUNNING", mode=None):
    """A comparison job as the backend retains it from the moment it starts; ``mode`` set to
    ``fast_track`` makes it a fast-track run instead."""
    folder = comparisons(workspace)
    folder.mkdir(exist_ok=True)
    digest = hashlib.sha256(skill.read_bytes()).hexdigest()
    report = {"scenario": scenario, "skill_sha256": digest, "comparison_id": comparison_id}
    if mode:
        report["mode"] = mode
    (folder / f"{comparison_id}.json").write_text(json.dumps({"status": status, "report": report}))


def test_a_fast_track_run_of_the_skill_is_not_a_comparison_that_keeps_it(tmp_path):
    """A fast-track run is one ungraded run, so the solution still replaces the skill it used."""
    command(tmp_path, "init", "friday")
    folder = tmp_path / "02-friday-frenzy"
    (folder / "SKILL.md").write_text("My skill, which only a fast-track run used.\n")
    retain_comparison(
        tmp_path,
        "friday",
        folder / "SKILL.md",
        "3" * 8 + "-0000-4000-8000-" + "0" * 12,
        status="COMPLETE",
        mode="fast_track",
    )
    applied = command(tmp_path, "solution", "friday")
    assert applied.returncode == 0, applied.stderr
    reference = ROOT / "labs/02-friday-frenzy/reference/SKILL.md"
    assert (folder / "SKILL.md").read_bytes() == reference.read_bytes()


def test_solution_keeps_the_skill_a_comparison_used_and_a_grader_that_passed(tmp_path):
    command(tmp_path, "init")
    folder = tmp_path / "01-midweek-munch"
    reference = ROOT / "labs/01-midweek-munch/reference"
    (folder / "SKILL.md").write_text("My skill, which my comparison ran with.\n")
    # Another lab's comparison of the same text, and one of an earlier text, do not count.
    retain_comparison(
        tmp_path, "friday", folder / "SKILL.md", "1" * 8 + "-0000-4000-8000-" + "0" * 12
    )
    (folder / "grader.py").write_bytes((reference / "grader.py").read_bytes())
    (folder / "grader.py").write_text((folder / "grader.py").read_text() + "\n# mine\n")
    labels = json.loads((folder / "calibration-labels.json").read_text())
    (folder / "calibration-labels.json").write_text(json.dumps(dict.fromkeys(labels, True)))
    assert command(tmp_path, "loop", "midweek", "calibrate").returncode == 0
    retain_comparison(
        tmp_path, "midweek", folder / "SKILL.md", "2" * 8 + "-0000-4000-8000-" + "0" * 12
    )
    mine = {name: (folder / name).read_bytes() for name in ("SKILL.md", "grader.py")}
    applied = command(tmp_path, "solution")
    assert applied.returncode == 0, applied.stderr
    assert {name: (folder / name).read_bytes() for name in mine} == mine
    assert applied.stdout.splitlines()[:3] == [
        "Applied the solution recovery check.",
        "Kept your SKILL.md: comparison 22222222-0000-4000-8000-000000000000 used it, and a new "
        "skill would need a new comparison.",
        "Kept your grader.py: Check my grader passed with it.",
    ]
    assert [p.name.split(".")[0] for p in folder.glob("*.before-solution-*")] == ["evaluator"]
    # Once the grader changes, its passing check no longer counts, so the solution replaces it.
    (folder / "grader.py").write_text("def confirmed(evidence):\n    return True\n")
    applied = command(tmp_path, "solution")
    assert "Applied the solution grader." in applied.stdout.splitlines()
    assert (folder / "grader.py").read_bytes() == (reference / "grader.py").read_bytes()
    assert (folder / "SKILL.md").read_bytes() == mine["SKILL.md"]


def test_solution_only_grader_replaces_the_grader_whole_and_keeps_a_copy(tmp_path):
    command(tmp_path, "init")
    folder = tmp_path / "01-midweek-munch"
    untouched = {name: (folder / name).read_bytes() for name in ("SKILL.md", "evaluator.py")}
    (folder / "grader.py").write_text("def confirmed(evidence:\n")
    applied = command(tmp_path, "solution", "midweek", "--only", "grader")
    assert applied.returncode == 0, applied.stderr
    reference = ROOT / "labs/01-midweek-munch/reference/grader.py"
    assert (folder / "grader.py").read_bytes() == reference.read_bytes()
    (copy,) = folder.glob("grader.before-solution-*.py")
    assert copy.read_text() == "def confirmed(evidence:\n"
    assert applied.stdout.splitlines()[-1] == "Run loop midweek check-grader next."
    assert {name: (folder / name).read_bytes() for name in untouched} == untouched


def test_exception_and_truthy_string_fail_checks(tmp_path):
    command(tmp_path, "init")
    path = tmp_path / "01-midweek-munch/evaluator.py"
    for body in ['return "yes"', 'raise RuntimeError("unfinished")']:
        path.write_text("def recovered(evidence):\n    " + body + "\n")
        assert command(tmp_path, "check").returncode == 1
        latest = max(
            (tmp_path / "01-midweek-munch").glob("result-*.json"),
            key=lambda p: p.stat().st_mtime_ns,
        )
        assert not any(case["passed"] for case in json.loads(latest.read_text())["outcomes"])


def test_command_preserves_explicit_workspace(tmp_path):
    script = ROOT / "scripts/workshop.py"
    result = subprocess.run(  # noqa: S603 - fixed participant entry point
        [sys.executable, str(script), "init", "friday", "--workspace", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert (tmp_path / "02-friday-frenzy/evaluator.py").is_file()


def test_default_workspace_migration_preserves_original_and_never_overwrites(tmp_path):
    entry = runpy.run_path(str(SCRIPT))
    run = entry["run"]
    run.__globals__["ROOT"] = tmp_path
    (tmp_path / "workshop").symlink_to(ROOT / "workshop", target_is_directory=True)
    (tmp_path / "experiments").symlink_to(ROOT / "experiments", target_is_directory=True)
    (tmp_path / "labs").symlink_to(ROOT / "labs", target_is_directory=True)
    old = tmp_path / ".local/participant/midweek"
    (old / "live/midweek-run").mkdir(parents=True)
    (old / "evaluator.py").write_text("# My edited evaluator\n")
    (old / "result-existing.json").write_text('{"passed": false}\n')
    args = argparse.Namespace(command="init", scenario="midweek", workspace=tmp_path / "my-work")
    assert run(args) == 0
    new = args.workspace / "01-midweek-munch"
    assert (new / "evaluator.py").read_bytes() == (old / "evaluator.py").read_bytes()
    assert (new / "result-existing.json").read_bytes() == (
        old / "result-existing.json"
    ).read_bytes()
    assert not (new / "live").exists(), "a live run stays where its workers write"
    (new / "evaluator.py").write_text("# More work\n")
    assert run(args) == 0
    assert (new / "evaluator.py").read_text() == "# More work\n"
    assert (old / "evaluator.py").read_text() == "# My edited evaluator\n"


@pytest.mark.parametrize("scenario", ["midweek", "friday", "superbowl"])
def test_submit_writes_the_report_and_its_link(tmp_path, scenario):
    command(tmp_path, "init", scenario)
    command(tmp_path, "check", scenario)
    command(tmp_path, "solution", scenario)
    command(tmp_path, "check", scenario)
    folder = tmp_path / FOLDER[scenario]
    exported = command(tmp_path, "submit", scenario, "--app-url", "http://127.0.0.1:18300/track")
    assert exported.returncode == 0, exported.stderr
    link = exported.stdout.splitlines()[-1]
    assert link.startswith(f"http://127.0.0.1:18300/lab/{scenario}#exercise=")
    encoded = link.split("#exercise=", 1)[1]
    report = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    assert report["history"] == {"results": 4, "failed": 1}
    assert len(report["suites"]) == 2 and all(suite["passed"] for suite in report["suites"])
    assert report["live_recovery"] is False and report["agent_invoked"] is False
    assert report["skill_semantics_evaluated"] is False
    assert len(list(folder.glob("result-*.json"))) == 4


@pytest.mark.parametrize("scenario", ["midweek", "friday", "superbowl"])
def test_submit_runs_the_steps_in_order_and_prints_the_plain_lines(tmp_path, scenario):
    command(tmp_path, "init", scenario)
    command(tmp_path, "solution", scenario)
    done = command(tmp_path, "submit", scenario)
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    summary = [i for i, line in enumerate(lines) if " cases; result: " in line]
    frozen = [i for i, line in enumerate(lines) if line.startswith("FROZEN ")]
    reported = [i for i, line in enumerate(lines) if line.startswith("REPORT ")]
    assert len(summary) == 2 and len(frozen) == 1 and len(reported) == 1
    assert summary[0] < frozen[0] < summary[1] < reported[0]
    assert lines[-2] == "Your own practice results. This report is not live recovery evidence."
    assert lines[-1] == (
        "In AgentEats, Submit shows this report in its card by itself. "
        "Or add --app-url to print a return link."
    )


def test_submit_stops_after_a_failing_practice_check_without_freezing(tmp_path):
    command(tmp_path, "init")
    failed = command(tmp_path, "submit")
    assert failed.returncode == 1
    assert failed.stdout.splitlines()[-1] == (
        "Fix your recovery check, then run submit midweek again."
    )
    folder = tmp_path / "01-midweek-munch"
    assert not list(folder.glob("freeze-*.json")) and not (folder / "current-freeze.txt").exists()
    assert not list(folder.glob("report-*.json"))
    assert len(list(folder.glob("result-*.json"))) == 1


@pytest.mark.parametrize("scenario", ["midweek", "friday", "superbowl"])
def test_a_check_that_always_returns_false_fails_submit_at_practice(tmp_path, scenario):
    """The regression suites hold no complete-recovery case: practice does, and ``submit`` runs it
    first. An always-False check therefore stops there, before a freeze or a regression run."""
    command(tmp_path, "init", scenario)
    folder = tmp_path / FOLDER[scenario]
    (folder / "evaluator.py").write_text("def recovered(evidence):\n    return False\n")
    failed = command(tmp_path, "submit", scenario)
    assert failed.returncode == 1
    lines = failed.stdout.splitlines()
    assert lines[-1] == f"Fix your recovery check, then run submit {shown_lab(scenario)} again."
    assert not any(line.startswith("FROZEN ") for line in lines)
    assert not list(folder.glob("freeze-*.json")) and not (folder / "current-freeze.txt").exists()
    assert not list(folder.glob("result-regression-*.json"))
    assert not list(folder.glob("report-*.json"))
    assert len(list(folder.glob("result-*.json"))) == 1


#: A plausible incomplete check accepts an empty recovery window. Practice passes, but the
#: empty-window regression fails. It needs no persistent state across isolated invocations.
FAILS_REGRESSION = """
_real = recovered
def recovered(evidence):
    if evidence.get("checkout", {}).get("accepted_order_ids") == []:
        return True
    return _real(evidence)
"""


def test_submit_stops_after_a_failing_regression_without_writing_a_report(tmp_path):
    command(tmp_path, "init")
    command(tmp_path, "solution")
    folder = tmp_path / "01-midweek-munch"
    with (folder / "evaluator.py").open("a") as handle:
        handle.write(FAILS_REGRESSION)
    failed = command(tmp_path, "submit")
    assert failed.returncode == 1
    lines = failed.stdout.splitlines()
    assert lines[-1] == "Fix your recovery check, then run submit midweek again."
    assert any(line.startswith("FROZEN ") for line in lines)
    assert not list(folder.glob("report-*.json"))
    regression = [json.loads(p.read_text()) for p in folder.glob("result-regression-*.json")]
    assert [row["passed"] for row in regression] == [False]


def test_finish_accepts_the_recovery_check_submit_froze(tmp_path):
    command(tmp_path, "init", "friday")
    command(tmp_path, "solution", "friday")
    assert command(tmp_path, "submit", "friday").returncode == 0
    lane.require_frozen(tmp_path, "friday")
    path = tmp_path / FOLDER["friday"] / "evaluator.py"
    path.write_text(path.read_text() + "\n# edited after submit\n")
    with pytest.raises(ValueError, match=r"workshop\.py submit friday"):
        lane.require_frozen(tmp_path, "friday")


@pytest.mark.parametrize(
    "arguments",
    [["freeze", "midweek"], ["report", "midweek"], ["check", "midweek", "--suite", "regression"]],
)
def test_the_commands_submit_replaced_are_rejected(tmp_path, arguments):
    command(tmp_path, "init")
    before = sorted(p.name for p in (tmp_path / "01-midweek-munch").iterdir())
    rejected = subprocess.run(  # noqa: S603 - fixed repository runner and test-owned arguments
        [sys.executable, str(SCRIPT), *arguments, "--workspace", str(tmp_path)],
        capture_output=True,
        text=True,
    )
    assert rejected.returncode == 2
    assert "invalid choice" in rejected.stderr or "unrecognized arguments" in rejected.stderr
    assert sorted(p.name for p in (tmp_path / "01-midweek-munch").iterdir()) == before


@pytest.mark.parametrize(
    "url",
    [
        "https://user:password@example.com",
        "http://public.example",
        "javascript:alert(1)",
        "https://example.com?token=secret",
        "https://example.com/#token",
        "https://exa mple.com",
    ],
)
def test_submit_rejects_unsafe_app_urls_before_doing_anything(tmp_path, url):
    command(tmp_path, "init")
    command(tmp_path, "solution")
    assert command(tmp_path, "submit", "midweek", "--app-url", url).returncode == 2
    folder = tmp_path / "01-midweek-munch"
    assert not list(folder.glob("report-*.json")) and not list(folder.glob("freeze-*.json"))


def test_browser_case_contract_matches_the_executable_case_bank():
    entry = runpy.run_path(str(SCRIPT))
    contract = json.loads((ROOT / "workshop/exercises/report-contract.json").read_text())
    expected = {
        scenario: {
            suite: [case["name"] for case in entry["cases"](scenario) if case["suite"] == suite]
            for suite in ("practice", "regression")
        }
        for scenario in entry["SKILLS"]
    }
    assert contract == expected


#: Writes the report of a submitted lab alone, so that exceeding the file size limit kills the
#: process, as a crash would, instead of raising: CPython ignores SIGXFSZ unless told otherwise.
EXPORT_REPORT = """
import runpy, signal, sys
from pathlib import Path
if sys.argv[3] == "kill":
    signal.signal(signal.SIGXFSZ, signal.SIG_DFL)
script, workspace = sys.argv[1:3]
entry = runpy.run_path(script)
folder = Path(workspace) / "01-midweek-munch"
gate = entry["gate"]
entry["export_report"](
    folder, "midweek", gate.artifacts(folder), gate.engine(entry["ROOT"]), entry["cases"]("midweek")
)
"""


def limit_file_size():
    import resource

    resource.setrlimit(resource.RLIMIT_FSIZE, (256, 256))


#: Under the file size limit the report must be the only file the child writes, so it may
#: write no bytecode: a cold cache would otherwise stop it during import.
NO_BYTECODE = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}


def submitted_without_a_report(tmp_path):
    """A lab that passed submit, with its report removed so only the report write remains."""
    assert command(tmp_path, "init").returncode == 0
    assert command(tmp_path, "solution").returncode == 0
    assert command(tmp_path, "submit").returncode == 0
    folder = tmp_path / "01-midweek-munch"
    for report in folder.glob("report-*.json"):
        report.unlink()
    return folder


def export_under_limit(tmp_path, mode):
    return subprocess.run(  # noqa: S603 - fixed repository runner and test-owned arguments
        [sys.executable, "-c", EXPORT_REPORT, str(SCRIPT), str(tmp_path), mode],
        capture_output=True,
        text=True,
        env=NO_BYTECODE,
        preexec_fn=limit_file_size,
    )


@pytest.mark.skipif(not hasattr(signal, "SIGXFSZ"), reason="needs POSIX file size limits")
def test_a_report_killed_mid_write_leaves_only_a_hidden_temporary_file(tmp_path):
    folder = submitted_without_a_report(tmp_path)
    killed = export_under_limit(tmp_path, "kill")
    assert killed.returncode == -signal.SIGXFSZ, killed.stderr
    assert not list(folder.glob("report-*.json")), "a partial report must never be visible"
    leftovers = [path for path in folder.iterdir() if path.name.startswith(".report-")]
    assert len(leftovers) == 1 and leftovers[0].name.endswith(".tmp")
    assert 0 < leftovers[0].stat().st_size <= 256

    assert command(tmp_path, "submit").returncode == 0
    (published,) = folder.glob("report-*.json")
    report = json.loads(published.read_text())
    assert published.read_text() == json.dumps(report, indent=2) + "\n"


@pytest.mark.skipif(not hasattr(signal, "SIGXFSZ"), reason="needs POSIX file size limits")
def test_a_report_whose_write_fails_leaves_no_file(tmp_path):
    folder = submitted_without_a_report(tmp_path)
    failed = export_under_limit(tmp_path, "raise")
    assert failed.returncode != 0 and "OSError" in failed.stderr
    assert not list(folder.glob("report-*.json"))
    assert not [path.name for path in folder.iterdir() if path.name.startswith(".report-")]


def synthetic_practice(folder, cases):
    """One passing Midweek practice result over ``cases`` synthetic case names, and its case bank."""
    artifacts = {"evaluator.py": "a" * 64, "SKILL.md": "b" * 64}
    engine = {"scripts/workshop.py": "c" * 64}
    names = [f"case-{index:04d}" for index in range(cases)]
    row = {
        "evidence_kind": "authored_practice",
        "scenario": "midweek",
        "suite": "practice",
        "completed_at": "2026-09-28T00:00:00+00:00",
        "artifacts": artifacts,
        "engine": engine,
        "freeze": None,
        "skill_semantics_evaluated": False,
        "agent_invoked": False,
        "live_recovery": False,
        "passed": True,
        "outcomes": [{"case": name, "passed": True} for name in names],
    }
    folder.mkdir()
    (folder / "result-practice-000000000000.json").write_text(json.dumps(row))
    bank = [{"name": name, "suite": "practice"} for name in names]
    return artifacts, engine, bank


@pytest.mark.parametrize(("cases", "written"), [(250, True), (400, False)])
def test_report_never_writes_a_file_larger_than_agenteats_loads(tmp_path, cases, written):
    export_report = runpy.run_path(str(SCRIPT))["export_report"]
    folder = tmp_path / "01-midweek-munch"
    artifacts, engine, bank = synthetic_practice(folder, cases)

    if written:
        assert export_report(folder, "midweek", artifacts, engine, bank) == 0
        (report,) = folder.glob("report-*.json")
        assert report.stat().st_size <= 24_000
        return
    with pytest.raises(ValueError, match="24,000 bytes"):
        export_report(folder, "midweek", artifacts, engine, bank)
    assert not list(folder.glob("report-*.json"))
    assert not [path for path in folder.iterdir() if path.name.startswith(".report-")]


#: Every file ``init`` writes into a lab's folder, each from the lab's shipped starter.
STARTING = (
    "SKILL.md",
    "evaluator.py",
    "worksheet.md",
    "expected-behavior.json",
    "rubric.json",
    "grader.py",
    "calibration-labels.json",
    "response-grades.json",
)
INIT = ".venv/bin/python scripts/workshop.py init"


def test_init_writes_exactly_the_starting_files_status_checks(tmp_path):
    command(tmp_path, "init")
    folder = tmp_path / FOLDER["midweek"]
    written = {p.name for p in folder.iterdir() if p.is_file()}
    assert written == set(STARTING)
    assert set(STARTING) == set(runpy.run_path(str(SCRIPT))["STARTING_FILES"])


@pytest.mark.parametrize("scenario", ["midweek", "friday", "superbowl"])
def test_a_deleted_file_is_named_and_init_puts_back_its_starting_code(tmp_path, scenario):
    command(tmp_path, "init", scenario)
    folder = tmp_path / FOLDER[scenario]
    path = folder / "evaluator.py"
    path.write_text(path.read_text() + "# my edit\n")
    path.unlink()
    status = command(tmp_path, "status", scenario)
    assert status.returncode == 0, status.stderr
    shown = shown_lab(scenario)
    assert status.stdout.splitlines()[0] == (
        f"{shown}: FILE MISSING ({path}). Next: run {INIT} {shown} to put back its starting "
        "code; your edits to that file are gone either way."
    )
    for verb in ("check", "submit"):
        stop = command(tmp_path, verb, scenario)
        assert stop.returncode == 2
        assert stop.stderr == (
            f"STOP: {path} is missing. Run {INIT} {shown} to put back its starting code; your "
            "edits to that file are gone either way.\n"
        )
    assert command(tmp_path, "init", scenario).returncode == 0
    manifest = json.loads((ROOT / "labs" / FOLDER[scenario] / "lab.json").read_text())
    assert path.read_text() == (ROOT / manifest["gate"]["starter"]["path"]).read_text()
    assert not command(tmp_path, "status", scenario).stdout.startswith(f"{shown}: FILE")


def test_a_deleted_skill_is_named_by_lint_loop_and_solution(tmp_path):
    command(tmp_path, "init")
    path = tmp_path / FOLDER["midweek"] / "SKILL.md"
    path.unlink()
    named = f"{path} is missing. Run {INIT} midweek to put back its starting code"
    assert named in command(tmp_path, "lint").stderr
    assert named in command(tmp_path, "solution").stderr
    loop = subprocess.run(  # noqa: S603 - fixed repository runner and test-owned arguments
        [sys.executable, str(SCRIPT), "loop", "--workspace", str(tmp_path), "midweek", "status"],
        capture_output=True,
        text=True,
    )
    assert loop.returncode == 2 and named in loop.stderr


def test_a_deleted_folder_is_named_and_init_puts_back_every_starting_file(tmp_path):
    command(tmp_path, "init")
    folder = tmp_path / FOLDER["midweek"]
    for child in sorted(folder.rglob("*"), reverse=True):
        child.rmdir() if child.is_dir() else child.unlink()
    folder.rmdir()
    status = command(tmp_path, "status")
    assert status.stdout.splitlines()[0] == (
        f"midweek: FOLDER MISSING ({folder}/). Next: run {INIT} midweek to put back its starting "
        "files; work that was in it is gone either way."
    )
    assert command(tmp_path, "init").returncode == 0
    assert all((folder / name).is_file() for name in STARTING)
    manifest = json.loads((ROOT / "labs" / FOLDER["midweek"] / "lab.json").read_text())
    assert (folder / "SKILL.md").read_text() == (ROOT / manifest["scaffold"]["path"]).read_text()


def test_status_adds_nothing_while_every_starting_file_is_there(tmp_path):
    command(tmp_path, "init")
    status = command(tmp_path, "status")
    assert status.stdout.splitlines() == [
        "No live run for midweek. Start one in the Incident Lab's 1 Customer impact, or run live "
        "midweek start, then live midweek inject."
    ]
