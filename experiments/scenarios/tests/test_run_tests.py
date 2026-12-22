"""scripts/run-tests.py runs every test file once and fails when any group does."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("run_tests", ROOT / "scripts/run-tests.py")
run_tests = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = run_tests
SPEC.loader.exec_module(run_tests)
# Tests the runner leaves alone: they need a live server or a participant's own files, and CI's
# PostgreSQL job runs the ones it can by name.
ELSEWHERE = {"tests_live", "agenteats/acceptance"}


def test_every_tracked_test_file_runs_exactly_once():
    listed = subprocess.run(
        ["git", "ls-files", "*test_*.py"],  # noqa: S607 - PATH lookup is deliberate
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    tracked = sorted(
        name
        for name in listed
        if Path(name).name.startswith("test_")
        and not any(name.startswith(f"{place}/") for place in ELSEWHERE)
    )
    found = sorted(
        str((unit.cwd / name).relative_to(run_tests.ROOT))
        for unit in run_tests.units(list(run_tests.SUITES))
        for name in unit.files
    )

    assert len(found) == len(set(found))
    assert set(tracked) <= set(found)


def test_slow_files_run_alone_and_first_and_all_exist():
    names = [[Path(name).name for name in unit.files] for unit in run_tests.units(["repository"])]

    assert names[: len(run_tests.SLOW)] == [[name] for name in run_tests.SLOW]


@pytest.mark.parametrize("broken", [False, True])
def test_one_failing_group_fails_the_run_and_shows_why(tmp_path, monkeypatch, capsys, broken):
    tests = tmp_path / "tests"
    tests.mkdir()
    for index in range(run_tests.GROUP_FILES + 1):
        (tests / f"test_file_{index:02}.py").write_text("def test_it():\n    assert True\n")
    if broken:
        (tests / "test_file_12.py").write_text("def test_it():\n    assert 'told' == 'why'\n")
    monkeypatch.setattr(run_tests, "SUITES", {"sample": (".", "tests")})
    monkeypatch.setattr(
        run_tests, "units", lambda suites, real=run_tests.units: real(suites, tmp_path)
    )
    monkeypatch.setattr(sys, "argv", ["run-tests.py", "-n", "2"])

    status = run_tests.main()

    printed = capsys.readouterr().out
    assert status == int(broken)
    assert ("12 passed" if broken else "13 passed") in printed
    assert ("assert 'told' == 'why'" in printed) is broken
    assert ("FAILED sample: test_file_12.py" in printed) is broken


def test_a_suite_with_no_test_files_is_an_error(tmp_path):
    (tmp_path / "evals/tests").mkdir(parents=True)

    with pytest.raises(SystemExit, match="no test files"):
        run_tests.units(["evals"], tmp_path)
