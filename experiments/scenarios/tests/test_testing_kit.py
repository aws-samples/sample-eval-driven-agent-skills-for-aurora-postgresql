"""Exercise each exported kit outside the checkout, with no installed workshop packages.

Adapters below are labelled inert fixtures, never model or Aurora evidence.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

import pytest
from test_shared_eval_loop import ROOT, prepare
from test_shared_eval_loop import loop as shared_loop_fixture

sys.path.insert(0, str(ROOT / "workshop/exercises"))
import eval_export
from eval_export import ALWAYS, KIT_CONTENTS, create_kit

loop = shared_loop_fixture


@pytest.fixture
def kit(loop, tmp_path):
    prepare(loop)
    lab = ROOT / "labs" / loop.spec["folder"]
    (loop.folder / "evaluator.py").write_text((lab / "reference/evaluator.py").read_text())
    (loop.folder / "worksheet.md").write_text("Participant-owned notes for the fixture.\n")
    (loop.folder / ".env").write_text("MUST_NOT_EXPORT=secret\n")
    archive = create_kit(loop)
    target = tmp_path / "clean-extraction"
    with ZipFile(archive) as zipped:
        assert ".env" not in zipped.namelist()
        assert all(
            not name.startswith("/") and ".." not in Path(name).parts for name in zipped.namelist()
        )
    manifest = extract(archive, target)
    assert manifest["production_qualified"] is False
    assert manifest["learning_complete"] is False
    assert manifest["freeze"] is not None
    assert "freeze" not in manifest["missing"]
    return target


def execute(kit, *args):
    # -S excludes site-packages, proving the exported code has no editable-install dependency.
    # Fixed interpreter and the exported harness, in a temporary directory.
    return subprocess.run(  # noqa: S603
        [sys.executable, "-S", "harness.py", *args],
        cwd=kit,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=30,
    )


NEEDS = "harness.py needs Python 3.11 or later, but this is Python {found}."


def run_harness_as(kit, version):
    """Run harness.py as if the interpreter reported ``version`` (a 5-tuple of version_info)."""
    code = (
        f"import runpy, sys; sys.version_info = {version!r}; sys.argv = ['harness.py', '--help']; "
        "runpy.run_path('harness.py', run_name='__main__')"
    )
    return subprocess.run(  # noqa: S603 - fixed interpreter, harness in a temporary directory
        [sys.executable, "-S", "-c", code],
        cwd=kit,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=30,
    )


def test_an_old_python_gets_one_line_not_a_traceback(kit):
    result = run_harness_as(kit, (3, 9, 6, "final", 0))
    assert result.returncode == 2, result.stdout + result.stderr
    assert result.stdout == ""
    assert result.stderr.strip().splitlines() == [
        "harness.py needs Python 3.11 or later, but this is Python 3.9.6."
    ]
    assert "Traceback" not in result.stderr


def test_python_3_11_passes_the_version_guard(kit):
    result = run_harness_as(kit, (3, 11, 0, "final", 0))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "needs Python" not in result.stderr


@pytest.mark.skipif(
    not Path("/usr/bin/python3").exists()
    or subprocess.run(
        ["/usr/bin/python3", "-c", "import sys; sys.exit(sys.version_info >= (3, 11))"],
        check=False,
    ).returncode
    != 0,
    reason="needs a system python3 older than 3.11",
)
def test_the_real_system_python_gets_the_same_line(kit):
    result = subprocess.run(
        ["/usr/bin/python3", "-S", "harness.py", "check"],
        cwd=kit,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=30,
    )
    assert result.returncode == 2
    assert result.stdout == ""
    lines = result.stderr.strip().splitlines()
    assert len(lines) == 1
    assert lines[0].startswith("harness.py needs Python 3.11 or later, but this is Python 3.")


STAGES = [
    "capture",
    "freeze",
    "grader_check",
    "comparison_review",
    "reserved_check",
    "decision",
    "live_receipt",
]


def extract(archive, target):
    with ZipFile(archive) as zipped:
        names = set(zipped.namelist())
        zipped.extractall(target)
    unlisted = sorted(name for name in names if not eval_export.is_listed(name))
    assert not unlisted, f"files KIT_CONTENTS does not list: {unlisted}"
    for path, when, _ in KIT_CONTENTS:
        if when == ALWAYS:
            held = any(name == path or name.startswith(path) for name in names if path[-1] == "/")
            assert path in names or held, f"always-present file missing: {path}"
    manifest = json.loads((target / "manifest.json").read_text())
    for name, expected in manifest["files"].items():
        assert hashlib.sha256((target / name).read_bytes()).hexdigest() == expected
    return manifest


def test_kit_readme_lists_exactly_what_a_kit_can_hold():
    readme = (ROOT / "workshop/exercises/testing-kit-readme.md").read_text()
    section = readme.split("## What's in this kit\n", 1)[1].split("\n## ", 1)[0]
    rows = [
        tuple(cell.strip() for cell in line.strip().strip("|").split("|"))
        for line in section.splitlines()
        if line.startswith("| `")
    ]
    assert rows == [(f"`{path}`", when, about) for path, when, about in KIT_CONTENTS]


def test_kit_readme_says_why_the_manifest_flags_are_always_false():
    readme = " ".join((ROOT / "workshop/exercises/testing-kit-readme.md").read_text().split())
    assert (
        "`production_qualified` and `customer_recovery_confirmed` are always false, because the "
        "kit tests advice and graders, not your live system; `evidence/live-receipt.json` is "
        "what shows your run recovered." in readme
    )


def test_kit_refuses_a_file_its_contents_do_not_list(loop, monkeypatch):
    monkeypatch.setattr(
        eval_export,
        "KIT_CONTENTS",
        tuple(entry for entry in KIT_CONTENTS if entry[0] != "harness.py"),
    )
    with pytest.raises(ValueError, match=re.escape("harness.py, which KIT_CONTENTS does not list")):
        create_kit(loop)
    assert not list(loop.folder.glob("agent-testing-kit-*.zip")), "nothing is written"


def test_kit_exports_before_any_learning_step_and_lists_what_is_missing(loop, tmp_path):
    target = tmp_path / "bare"
    manifest = extract(create_kit(loop), target)
    assert manifest["schema_version"] == "agent-testing-kit-v2"
    assert manifest["freeze"] is None
    assert manifest["missing"] == STAGES
    assert not any(manifest["completed"].values())
    assert manifest["production_qualified"] is False
    assert not (target / "evidence/frozen-package.json").exists()
    assert not (target / "evidence/journal.json").exists(), "no command ran, so no journal"
    result = execute(target, "check", "--output", "starter-result.json")
    assert result.returncode == 1, "the starter grader's false pass is reported, not hidden"
    report = json.loads((target / "starter-result.json").read_text())
    assert any(r["expected"] is False and r["actual"] is True for r in report["rows"])


@pytest.mark.parametrize(
    ("receipt", "verdict", "stage_done"),
    [
        (None, None, False),
        ({"recovered": True}, "RECOVERED", True),
        ({"recovered": False}, "NOT PROVEN", False),
        ({}, "UNKNOWN", False),
        ({"recovered": 1}, "UNKNOWN", False),
        ({"recovered": 0}, "UNKNOWN", False),
        ({"recovered": "true"}, "UNKNOWN", False),
        ({"recovered": []}, "UNKNOWN", False),
        ({"recovered": {}}, "UNKNOWN", False),
    ],
)
def test_kit_records_the_receipts_verdict_and_counts_only_recovered(
    loop, tmp_path, receipt, verdict, stage_done
):
    if receipt is not None:
        run = f"{loop.lab}-20261015T120000Z-0a1b2c3d"
        (loop.folder / "live-receipt.json").write_text(json.dumps({"run_id": run, **receipt}))
    manifest = extract(create_kit(loop), tmp_path / "verdict")
    assert manifest["live_receipt_verdict"] == verdict
    assert manifest["completed"]["live_receipt"] is stage_done
    assert ("live_receipt" in manifest["missing"]) is not stage_done


def test_kit_says_whether_the_receipts_run_was_fast_tracked(loop, tmp_path, monkeypatch):
    jobs = tmp_path / "comparisons"
    jobs.mkdir()
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(jobs))
    run = f"{loop.lab}-20261015T120000Z-0a1b2c3d"
    (loop.folder / "live-receipt.json").write_text(json.dumps({"run_id": run}))

    def fast_track(status, lane):
        job = {
            "id": "6a1f0c2e-1111-4222-8333-444455556666",
            "status": status,
            "report": {"mode": "fast_track", "scenario": loop.lab, "live": {"lane_run_id": lane}},
        }
        (jobs / f"{job['id']}.json").write_text(json.dumps(job))

    def manifest(name):
        return extract(create_kit(loop), tmp_path / name)

    assert manifest("none")["fast_tracked"] is False
    fast_track("RUNNING", run)
    assert manifest("running")["fast_tracked"] is False, "only an ended run counts"
    fast_track("COMPLETE", f"{loop.lab}-20261015T130000Z-ffffffff")
    assert manifest("other")["fast_tracked"] is False, "another run's fast track does not count"
    fast_track("COMPLETE", run)
    ended = manifest("ended")
    assert ended["fast_tracked"] is True
    assert "comparison_review" in ended["missing"], "a fast track is never a comparison"


def test_kit_exports_without_a_journal_when_the_journal_folder_is_a_link(loop, tmp_path):
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (loop.folder / "journal").symlink_to(elsewhere)
    target = tmp_path / "linked"
    manifest = extract(create_kit(loop), target)
    assert manifest["missing"] == STAGES
    assert not (target / "evidence/journal.json").exists()


def test_kit_from_a_frozen_and_checked_workspace_lists_only_later_stages(loop, tmp_path):
    prepare(loop)
    manifest = extract(create_kit(loop), tmp_path / "partial")
    assert manifest["freeze"]["file"].startswith("eval-freeze-")
    assert manifest["learning_complete"] is False
    assert manifest["missing"] == [
        "comparison_review",
        "reserved_check",
        "decision",
        "live_receipt",
    ]


def test_all_three_kits_run_business_and_recovery_checks_without_workshop_install(kit):
    result = execute(kit, "check", "--output", "business-result.json")
    assert result.returncode == 0, result.stdout + result.stderr
    business = json.loads((kit / "business-result.json").read_text())
    assert business["completed_successfully"] is True
    count = len(business["rows"])
    assert count > 0
    assert f"Saved business-result.json. {count} of {count} cases agreed. " in result.stdout
    assert result.stdout.rstrip().endswith(
        "No production qualification or customer recovery is inferred."
    )
    result = execute(
        kit,
        "check",
        "--grader",
        "evaluator.py",
        "--function",
        "recovered",
        "--cases",
        "recovery-cases.json",
        "--output",
        "recovery-result.json",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((kit / "recovery-result.json").read_text())
    assert report["rows"] and all(row["passed"] for row in report["rows"])
    total = len(report["rows"])
    assert f"Saved recovery-result.json. {total} of {total} cases agreed. " in result.stdout
    assert report["customer_recovery_confirmed"] is False
    # Test the harness's false-pass rejection, not just a passing solution.
    (kit / "grader.py").write_text("def confirmed(evidence):\n    return True\n")
    result = execute(kit, "check", "--output", "broken-result.json")
    assert result.returncode == 1
    report = json.loads((kit / "broken-result.json").read_text())
    assert any(
        r["expected"] is False and r["actual"] is True and not r["passed"] for r in report["rows"]
    )
    agreed = sum(row["passed"] for row in report["rows"])
    assert f"{agreed} of {len(report['rows'])} cases agreed." in result.stdout
    assert agreed < len(report["rows"])
    assert execute(kit, "check", "--output", "business-result.json").returncode != 0


AGENT = """import json, sys
p = json.load(sys.stdin)
assert set(p) == {"case", "skill", "config", "session_id"}
assert "rubric" not in p and "expected" not in p["case"]
with open("invocations.jsonl", "a") as f: f.write(json.dumps(p) + "\\n")
answer = "Fixture: require independent evidence."
print(json.dumps({"answer": answer, "configuration": p["config"]}))
"""
REVIEWER = """import json, sys
p = json.load(sys.stdin)
assert "skill" not in p
grade = "PASS" if p["reviewer_index"] == 1 else "PARTIAL"
reason = "Inert fixture review, not an agent judgement"
print(json.dumps({"criteria": [
    {"id": c["id"], "grade": grade, "reason": reason, "quotes": ["require independent evidence"]}
    for c in p["rubric"]["criteria"]]}))
"""


def test_adapters_keep_rubric_from_agent_fresh_sessions_and_disputed_grades(kit):
    (kit / "agent.py").write_text(AGENT)
    (kit / "reviewer.py").write_text(REVIEWER)
    # One fixed case, two trials to verify alternating order.
    (kit / "agent-cases.json").write_text(
        json.dumps(
            [{"id": "fixture", "prompt": "Inspect", "evidence": {}, "scope": "Inert test fixture"}]
        )
    )
    result = execute(
        kit,
        "run",
        "--agent",
        f"{sys.executable} -S agent.py",
        "--reviewer",
        f"{sys.executable} -S reviewer.py",
        "--trials",
        "2",
        "--output",
        "agent-result.json",
    )
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads((kit / "agent-result.json").read_text())
    assert [r["arm"] for r in report["rows"]] == ["baseline", "skill", "skill", "baseline"]
    assert all(set(r["grades"].values()) == {"DISPUTED"} for r in report["rows"])
    assert all(count == 0 for arm in report["passes_by_arm"].values() for count in arm.values())
    requests = [json.loads(line) for line in (kit / "invocations.jsonl").read_text().splitlines()]
    assert len({r["session_id"] for r in requests}) == 4
    assert [bool(r["skill"]) for r in requests] == [False, True, True, False]


def test_bad_quotes_and_changed_configuration_are_errors_not_passes(kit):
    (kit / "agent.py").write_text(AGENT)
    (kit / "reviewer.py").write_text(
        REVIEWER.replace("require independent evidence", "invented quote")
    )
    result = execute(
        kit,
        "run",
        "--agent",
        f"{sys.executable} -S agent.py",
        "--reviewer",
        f"{sys.executable} -S reviewer.py",
        "--output",
        "bad-quotes.json",
    )
    assert result.returncode == 1
    report = json.loads((kit / "bad-quotes.json").read_text())
    assert all(r["status"] == "ERROR" for r in report["rows"])
    assert all(
        r["review_attempts"][0]["criteria"][0]["quotes"] == ["invented quote"]
        for r in report["rows"]
    ), "invalid reviews remain available for inspection"
    (kit / "agent.py").write_text(
        AGENT.replace(
            '"configuration": p["config"]',
            '"configuration": {"model": "different", "tools": [], "limits": {}}',
        )
    )
    result = execute(
        kit,
        "run",
        "--agent",
        f"{sys.executable} -S agent.py",
        "--reviewer",
        f"{sys.executable} -S reviewer.py",
        "--output",
        "different-model.json",
    )
    assert result.returncode == 1
    report = json.loads((kit / "different-model.json").read_text())
    assert all(r["status"] == "ERROR" for r in report["rows"])
    assert all(r["configuration"]["model"] == "different" and r["answer"] for r in report["rows"])


def test_the_kit_carries_the_journal_without_the_workspace_path(loop, tmp_path):
    from workshop_backend import run_journal

    argv = ["check", loop.lab, "--workspace", str(loop.workspace)]
    with run_journal.Entry(
        loop.folder, loop.lab, argv, locked=True, snapshot=True, live=False
    ) as entry:
        entry.exit_code = 1
    manifest = extract(create_kit(loop), tmp_path / "kit")
    text = (tmp_path / "kit/evidence/journal.json").read_text()
    journal = json.loads(text)
    assert journal["schema_version"] == run_journal.SCHEMA
    assert [record["argv"] for record in journal["records"]] == [["check", loop.lab]]
    assert "evidence/journal.json" in manifest["files"]
    assert str(loop.workspace) not in text


COURSE_CODED = re.compile(rb"dat432[-_][a-z0-9_-]*")


def test_no_kit_file_carries_a_course_coded_name(kit):
    leaks = {
        str(path.relative_to(kit)): sorted(set(COURSE_CODED.findall(path.read_bytes())))
        for path in kit.rglob("*")
        if path.is_file() and COURSE_CODED.search(path.read_bytes())
    }
    assert leaks == {}, "kits show the workshop's plain names, not course-coded ones"
