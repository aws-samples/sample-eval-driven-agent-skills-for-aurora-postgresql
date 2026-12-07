"""The workshop is Aurora PostgreSQL. Full stop.

The brief's hard rule: no user-facing string anywhere in the repository may
say "Aurora MySQL" — one wrong engine name on a slide-facing surface undoes
the credibility of every PostgreSQL number around it. Scanning every tracked
file is deliberate: a "non-user-facing" comment has a way of getting pasted
into a panel string later.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
FORBIDDEN = re.compile(rb"aurora[\s_-]*mysql", re.IGNORECASE)


def tracked_files() -> list[Path]:
    git = shutil.which("git")
    assert git is not None, "git is required to enumerate tracked files"
    # S603: fixed argv, git path resolved via shutil.which — nothing untrusted.
    out = subprocess.run(  # noqa: S603
        [git, "ls-files", "-z"],
        cwd=REPO_ROOT,
        capture_output=True,
        check=True,
    ).stdout
    return [REPO_ROOT / name for name in out.decode().split("\0") if name]


def test_no_tracked_file_says_aurora_mysql() -> None:
    this_file = Path(__file__).resolve()
    offenders = []
    for path in tracked_files():
        if path == this_file or not path.is_file():
            continue
        if FORBIDDEN.search(path.read_bytes()):
            offenders.append(str(path.relative_to(REPO_ROOT)))
    assert offenders == [], (
        f"'Aurora MySQL' found in {offenders} — this workshop is Aurora "
        "PostgreSQL everywhere a human can read"
    )
