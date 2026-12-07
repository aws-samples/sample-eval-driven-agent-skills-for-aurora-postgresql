"""Exercise the actual runner lease program against a temporary filesystem."""

import subprocess
import sys

from runner_lease import SCRIPT


def invoke(root, owner, action):
    return subprocess.run(  # noqa: S603 - fixed interpreter and lease code against a temporary directory
        [sys.executable, "-c", SCRIPT, str(root), owner, action], capture_output=True, check=False
    )


def test_competing_controller_cannot_acquire_check_or_release(tmp_path):
    assert invoke(tmp_path, "a", "acquire").returncode == 0
    assert invoke(tmp_path, "b", "acquire").returncode != 0
    assert invoke(tmp_path, "b", "check").returncode != 0
    assert invoke(tmp_path, "b", "release").returncode != 0
    assert (tmp_path / "controller-lease/owner").read_text().strip() == "a"
    assert invoke(tmp_path, "a", "check").returncode == 0
    assert invoke(tmp_path, "a", "release").returncode == 0
    assert invoke(tmp_path, "a", "release").returncode == 0
    assert invoke(tmp_path, "b", "acquire").returncode == 0


def test_crash_before_owner_write_stays_locked(tmp_path):
    (tmp_path / "controller-lease").mkdir()
    assert invoke(tmp_path, "new", "acquire").returncode != 0
    assert invoke(tmp_path, "new", "release").returncode != 0
