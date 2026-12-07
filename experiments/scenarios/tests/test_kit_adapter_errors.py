"""A failing adapter tells the participant why, in the run's file and on the console.

The adapters here are real subprocesses of the harness from an extracted kit, so the test covers
what a participant sees: standard error kept in a bounded, scrubbed tail, and one summary line.
"""

import json
import os
import subprocess
import sys
import time
from zipfile import ZipFile

import pytest
from test_shared_eval_loop import ROOT, prepare
from test_shared_eval_loop import loop as shared_loop_fixture

sys.path.insert(0, str(ROOT / "workshop/exercises"))
from eval_export import create_kit

loop = shared_loop_fixture

FAILING_AGENT = """
import sys
sys.stderr.write("FIRST-LINE-OF-A-LONG-TRACEBACK\\n" + "x" * 10000 + "\\n")
sys.stderr.write("botocore.exceptions.NoRegionError: You must specify a region. "
                 "arn:aws:iam::123456789012:user/maya\\n")
sys.exit(1)
"""
LONG_LINE_AGENT = """
import sys
sys.stderr.write("early AKIA" "HEADSECRET123456 " + "x" * 200000 + " tail AKIA" "TAILSECRET123456 end\\n")
sys.exit(1)
"""
UNREAD_INPUT_AGENT = """
import sys
for index in range(20000):
    sys.stderr.write(f"line {index} the model call failed and this adapter never read its input\\n")
sys.exit(1)
"""
WORKING_AGENT = """
import json, sys
payload = json.load(sys.stdin)
json.dump({"answer": "End the idle session now.", "configuration": payload["config"]}, sys.stdout)
"""
WORKING_REVIEWER = """
import json, sys
payload = json.load(sys.stdin)
json.dump({"criteria": [
    {"id": c["id"], "grade": "PASS", "reason": "Shown.", "quotes": ["End the idle session"]}
    for c in payload["rubric"]["criteria"]]}, sys.stdout)
"""


@pytest.fixture
def kit(loop, tmp_path):
    prepare(loop)
    target = tmp_path / "kit"
    with ZipFile(create_kit(loop)) as zipped:
        zipped.extractall(target)
    cases = [
        {"id": name, "prompt": "Inspect", "evidence": {}, "scope": "Advice only"}
        for name in ("one", "two")
    ]
    (target / "agent-cases.json").write_text(json.dumps(cases))
    (target / "failing_agent.py").write_text(FAILING_AGENT)
    (target / "agent.py").write_text(WORKING_AGENT)
    (target / "reviewer.py").write_text(WORKING_REVIEWER)
    return target


def run_harness(kit, agent, timeout=120):
    return subprocess.run(  # noqa: S603 - the test interpreter and the kit's own harness
        [
            sys.executable,
            "-S",
            "harness.py",
            "run",
            "--agent",
            f"{sys.executable} {agent}",
            "--reviewer",
            f"{sys.executable} reviewer.py",
            "--output",
            "run.json",
        ],
        cwd=kit,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=timeout,
    )


def test_a_failing_adapter_leaves_its_reason_in_the_file_and_on_the_console(kit):
    result = run_harness(kit, "failing_agent.py")
    assert result.returncode == 1
    console = result.stdout.strip().splitlines()[-1]
    assert "0 of 4 runs complete, 4 errored." in console
    assert "First error (case one, Without skill)" in console
    assert "NoRegionError: You must specify a region." in console
    rows = json.loads((kit / "run.json").read_text())["rows"]
    assert [row["status"] for row in rows] == ["ERROR"] * 4
    error = rows[0]["error"]
    assert error.startswith("Adapter exited with status 1:\n")
    assert "NoRegionError" in error
    assert "FIRST-LINE-OF-A-LONG-TRACEBACK" not in error, "only the end is kept"
    assert len(error) < 2300
    assert "123456789012" not in error and "[removed]" in error


def test_a_long_single_line_of_error_output_neither_hangs_nor_leaks(kit):
    (kit / "long_agent.py").write_text(LONG_LINE_AGENT)
    started = time.monotonic()
    result = run_harness(kit, "long_agent.py", timeout=60)
    assert time.monotonic() - started < 30, "the scrub is bounded, not quadratic in the line"
    assert result.returncode == 1
    error = json.loads((kit / "run.json").read_text())["rows"][0]["error"]
    assert error.startswith("Adapter exited with status 1:\n")
    assert "AKIATAILSECRET" not in error and "[removed]" in error, "the tail is scrubbed"
    assert "AKIAHEADSECRET" not in error, "the dropped head is not shown"
    assert len(error) < 2300


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("password:", "hunter2xyz"),
        ("Authorization: Bearer", "abcdef123456"),
        ("x-api-key:", "abc123def456ghi"),
    ],
)
def test_a_value_whose_name_the_cut_removed_never_shows_after_the_scrub_shrinks_the_window(
    name, value
):
    import portable_harness

    arn = "arn:aws:iam::123456789012:role/" + "r" * 40 + " "
    body = f" {value} "
    body += arn * ((portable_harness.STDERR_SCRUB_CHARS - len(body)) // len(arn))
    body += "e" * (portable_harness.STDERR_SCRUB_CHARS - len(body))
    # The window starts right after the name, so the scrub cannot recognise the value, and the
    # ARNs shrink the window to well under the 2 KB tail.
    text = "x" * 100 + f" {name}" + body
    assert text[-portable_harness.STDERR_SCRUB_CHARS :] == body
    tail = portable_harness.stderr_tail(text)
    assert value not in tail


def test_an_adapter_that_never_reads_its_input_returns_with_its_output(kit):
    (kit / "agent-cases.json").write_text(
        json.dumps([{"id": "one", "prompt": "p" * 300_000, "evidence": {}, "scope": "Advice only"}])
    )
    (kit / "deaf_agent.py").write_text(UNREAD_INPUT_AGENT)
    started = time.monotonic()
    result = run_harness(kit, "deaf_agent.py", timeout=60)
    assert time.monotonic() - started < 30
    assert result.returncode == 1
    error = json.loads((kit / "run.json").read_text())["rows"][0]["error"]
    assert "never read its input" in error and "line 19999" in error


def test_a_run_that_works_says_so_on_the_console(kit):
    result = run_harness(kit, "agent.py")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "4 of 4 runs complete, 0 errored." in result.stdout


def test_a_run_that_stops_early_says_why(kit):
    (kit / "agent-cases.json").write_text("[]")
    result = run_harness(kit, "agent.py")
    assert result.returncode == 1
    assert "0 of 0 runs complete, 0 errored. The run stopped: Use nonempty cases" in result.stdout


@pytest.mark.parametrize("error", [KeyError(), ValueError(""), TypeError()])
def test_an_error_with_no_message_still_gets_a_summary_naming_its_type(
    kit, monkeypatch, capsys, error
):
    import portable_harness

    def broken(command, payload, timeout):
        raise error

    monkeypatch.setattr(portable_harness, "call", broken)
    monkeypatch.chdir(kit)
    monkeypatch.setattr(
        sys, "argv", ["harness.py", "run", "--agent", "a", "--reviewer", "r", "--output", "x.json"]
    )
    assert portable_harness.main() == 1
    console = capsys.readouterr().out.strip().splitlines()[-1]
    assert "0 of 4 runs complete, 4 errored." in console
    assert f"First error (case one, Without skill): {type(error).__name__}" in console


def test_a_summary_survives_an_error_that_is_empty_in_the_file():
    import portable_harness

    args = type("Args", (), {"action": "run"})()
    result = {"rows": [{"case": "c", "arm": "skill", "status": "ERROR", "error": ""}]}
    text = portable_harness.run_summary(args, result)
    assert "First error (case c, With skill): the error has no message" in text
