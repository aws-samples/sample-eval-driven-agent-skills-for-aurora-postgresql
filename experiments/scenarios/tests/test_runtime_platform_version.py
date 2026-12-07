"""Every AgentCore Runtime the repository creates pins platform version V1.

From 12 November 2026 a Runtime created without ``PlatformVersion`` gets V2, which starts each
session from a snapshot of the process taken after startup. Python's ``random`` state is part of
that snapshot, and OpenTelemetry draws trace and span IDs from it, so the two concurrent sessions
of a comparison pair could report the same IDs. Every recorded run, event and proof used V1, and
the Runtime stays on V1 until AWS retires it (``docs/build-reference.md``, *Open items*).
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
RUNTIME = "AWS::BedrockAgentCore::Runtime"
PINNED = "V1"
#: The templates known to create a Runtime; the scan must find each of them.
KNOWN = {
    "deploy/templates/eval-skills-live-agent.yml",
    "templates/agentcore-live.yaml",
    "experiments/managed-evaluation/experiment-runtime.yaml",
}


def _templates() -> list[str]:
    git = shutil.which("git")
    assert git is not None, "git is required to list the repository's templates"
    listing = subprocess.run(  # noqa: S603 - fixed argv; git resolved through shutil.which
        [git, "ls-files", "*.yml", "*.yaml"], cwd=ROOT, capture_output=True, check=True, text=True
    ).stdout
    return [name for name in listing.splitlines() if RUNTIME in (ROOT / name).read_text()]


def unpinned(text: str) -> list[str]:
    """The logical IDs of Runtime resources in a template that do not pin ``PINNED``."""
    # S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
    template = yaml.load(text, Loader=TemplateLoader)  # noqa: S506
    return [
        logical_id
        for logical_id, resource in (template.get("Resources") or {}).items()
        if resource.get("Type") == RUNTIME
        and (resource.get("Properties") or {}).get("PlatformVersion") != PINNED
    ]


def test_the_scan_finds_every_known_runtime_template() -> None:
    assert set(_templates()) == KNOWN


@pytest.mark.parametrize("name", sorted(KNOWN))
def test_every_runtime_pins_v1(name: str) -> None:
    missing = unpinned((ROOT / name).read_text())
    assert not missing, f"{name}: {missing} must set PlatformVersion: {PINNED}"


def test_the_check_catches_a_runtime_without_the_pin() -> None:
    template = (
        f"Resources:\n  Agent:\n    Type: {RUNTIME}\n    Properties:\n      RoleArn: !Ref Role\n"
    )
    assert unpinned(template) == ["Agent"]
    assert unpinned(template + "      PlatformVersion: V2\n") == ["Agent"]
    assert unpinned(template + f"      PlatformVersion: {PINNED}\n") == []
