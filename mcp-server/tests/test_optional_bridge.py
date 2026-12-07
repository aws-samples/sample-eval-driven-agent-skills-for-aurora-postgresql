"""The workshop scenario bridge is optional, but only its absence is tolerated."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "aurora_pg_guardrails"
CHECK = (
    "import aurora_pg_guardrails.server as server; "
    "print('bridge:', server.scenario_bridge is not None)"
)


def import_server(tmp_path: Path, bridge: str | None) -> subprocess.CompletedProcess[str]:
    """Import the server from a copy of the package whose bridge is absent or is ``bridge``."""
    copy = tmp_path / "copy" / "aurora_pg_guardrails"
    shutil.copytree(PACKAGE, copy, ignore=shutil.ignore_patterns("__pycache__"))
    (copy / "scenario_bridge.py").unlink(missing_ok=True)
    if bridge is not None:
        (copy / "scenario_bridge.py").write_text(bridge)
    installed = [entry for entry in sys.path if "site-packages" in entry]
    path = os.pathsep.join([str(tmp_path / "copy"), *installed])
    return subprocess.run(  # noqa: S603 - the test interpreter, a temporary copy of the package
        [sys.executable, "-S", "-c", CHECK],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={"PATH": os.defpath, "PYTHONPATH": path, "PYTHONDONTWRITEBYTECODE": "1"},
        timeout=60,
    )


def test_a_copy_with_no_bridge_serves_without_it(tmp_path):
    result = import_server(tmp_path, None)
    assert result.returncode == 0, result.stderr
    assert "bridge: False" in result.stdout


@pytest.mark.parametrize(
    ("source", "complaint"),
    [
        ("import a_module_that_is_not_installed_anywhere\n", "a_module_that_is_not_installed"),
        ("raise ImportError('the bridge is broken')\n", "the bridge is broken"),
        ("def broken(:\n", "SyntaxError"),
    ],
)
def test_a_bridge_that_is_there_but_broken_stops_the_server(tmp_path, source, complaint):
    result = import_server(tmp_path, source)
    assert result.returncode != 0
    assert complaint in result.stderr


def test_a_working_bridge_is_used(tmp_path):
    result = import_server(tmp_path, '"""A stand-in bridge."""\n')
    assert result.returncode == 0, result.stderr
    assert "bridge: True" in result.stdout
