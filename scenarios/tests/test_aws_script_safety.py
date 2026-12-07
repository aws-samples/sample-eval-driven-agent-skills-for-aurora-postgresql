"""Fail-closed guards around scripts that can mutate AWS resources."""

from __future__ import annotations

import os
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SAFETY = ROOT / "scripts/aws-safety.sh"


def _bash(script: str, *, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    merged = dict(os.environ)
    merged.update(env or {})
    return subprocess.run(  # noqa: S603 - fixed shell runs repository-owned test snippets
        ["/bin/bash", "-c", f"source {SAFETY!s}; {script}"],
        cwd=ROOT,
        env=merged,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("value", ["", "0", "-1", "1.5", "eight", " 8"])
def test_polling_values_must_be_positive_integers(value: str) -> None:
    result = _bash(f"require_positive_integer TEST_VALUE {value!r}")
    assert result.returncode != 0
    assert "must be a positive integer" in result.stderr


def test_positive_integer_accepts_a_normal_bound() -> None:
    assert _bash("require_positive_integer TEST_VALUE 8").returncode == 0


def test_expected_resource_must_be_present_and_exact() -> None:
    missing = _bash("require_expected_value EXPECTED '' ACTUAL actual")
    both_empty = _bash("require_expected_value EXPECTED '' ACTUAL ''")
    mismatch = _bash("require_expected_value EXPECTED wanted ACTUAL actual")
    assert missing.returncode != 0
    assert both_empty.returncode != 0
    assert mismatch.returncode != 0
    assert "explicit target confirmation" in missing.stderr
    assert "does not match" in mismatch.stderr


def test_account_guard_checks_the_live_caller_value(tmp_path: pathlib.Path) -> None:
    aws = tmp_path / "aws"
    aws.write_text("#!/usr/bin/env bash\nprintf '111122223333\\n'\n")
    aws.chmod(0o755)
    path = f"{tmp_path}:{os.environ.get('PATH', '')}"

    assert _bash("require_aws_account 111122223333", env={"PATH": path}).returncode == 0
    mismatch = _bash("require_aws_account 999900001111", env={"PATH": path})
    assert mismatch.returncode != 0
    assert "does not match" in mismatch.stderr


def test_mutating_scripts_call_the_shared_account_and_resource_guards() -> None:
    deploy = (ROOT / "scripts/deploy-aurora.sh").read_text()

    assert 'require_aws_account "$EXPECTED_ACCOUNT_ID"' in deploy
    assert "EXPECTED_STACK_NAME" in deploy
