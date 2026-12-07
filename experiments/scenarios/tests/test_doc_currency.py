"""Documents describe the build as it stands: no removed script and no retired command.

A guide that sends a reader to a deleted script fails in the room, with a participant
waiting. Every tracked file is scanned on purpose: a reference in a test, a workflow or a
guide is the same defect.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from test_render import RETIRED

REPO = Path(__file__).resolve().parents[3]

#: Scripts the build superseded, each with what replaced it. An entry stays after the file
#: is gone, so no later edit brings a reference back.
REMOVED_SCRIPTS = {
    "scripts/start-friday-comparison.py": "live friday start and live friday inject",
}

#: The guides beyond README.md and workshop.md (see test_render) that describe today's CLI.
CURRENT_GUIDES = (
    "AGENTS.md",
    "docs/README.md",
    "docs/build-reference.md",
    "docs/repository-guide.md",
    "docs/agent-platform-status.md",
    "docs/design/friday-sunday-mechanics-map.md",
    "docs/evaluation-methodology.md",
    "docs/evaluation-metrics.md",
    "labs/02-friday-frenzy/live-operations.md",
    "docs/incident-lab.md",
    "docs/live-agent-comparison.md",
    "labs/01-midweek-munch/live-operations.md",
    "docs/midweek-participant-readiness.md",
    "docs/participant-ui-contract.md",
    "docs/roadmap.md",
    "docs/scenario-integration.md",
    "docs/skill-comparison.md",
    "labs/03-super-bowl-sunday/live-operations.md",
    "docs/workshop-exercises.md",
    "docs/workshop-setup.md",
)


def _repository_files() -> list[Path]:
    git = shutil.which("git")
    assert git is not None, "git is required to enumerate the repository's files"
    listing = subprocess.run(  # noqa: S603 - fixed argv; git resolved through shutil.which
        [git, "ls-files", "-z", "--cached"],
        cwd=REPO,
        capture_output=True,
        check=True,
    ).stdout
    return [REPO / name for name in listing.decode().split("\0") if name]


@pytest.mark.parametrize("script", sorted(REMOVED_SCRIPTS))
def test_a_removed_script_stays_removed(script: str) -> None:
    assert not (REPO / script).exists(), f"{script} was replaced by {REMOVED_SCRIPTS[script]}"


def test_no_file_names_a_removed_script() -> None:
    this_file = Path(__file__).resolve()
    names = {Path(script).name.encode(): script for script in REMOVED_SCRIPTS}
    found = []
    for path in _repository_files():
        if path == this_file or not path.is_file():
            continue
        content = path.read_bytes()
        found += [
            f"{path.relative_to(REPO)} names {script}; use {REMOVED_SCRIPTS[script]}"
            for name, script in names.items()
            if name in content
        ]
    assert not found, "\n".join(found)


@pytest.mark.parametrize("name", CURRENT_GUIDES)
def test_current_guides_name_no_retired_commands(name: str) -> None:
    text = (REPO / name).read_text(encoding="utf-8")
    found = [match.group(0) for match in RETIRED.finditer(text)]
    assert not found, f"{name} still sends readers to retired commands: {found}"
