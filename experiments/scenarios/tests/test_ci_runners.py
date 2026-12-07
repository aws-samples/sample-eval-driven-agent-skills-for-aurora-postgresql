"""CI runs on named runner images, and a container job's host matches its container's release.

`ubuntu-latest` moves on GitHub's calendar. A container with a different release from its
host cannot use setup-python's host-built interpreter reliably. Browser jobs now run directly
on the disposable host so the real authored-code sandbox needs no privileged container.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = ROOT / ".github/workflows/ci.yml"
NAMED_IMAGE = re.compile(r"ubuntu-(\d\d\.\d\d)(-arm)?")
UBUNTU_RELEASES = {"noble": "24.04"}


def unpinned_runners(jobs: dict) -> list[str]:
    """Jobs whose runner is not a named Ubuntu image."""
    return [name for name, job in jobs.items() if not NAMED_IMAGE.fullmatch(str(job["runs-on"]))]


def mismatched_containers(jobs: dict) -> list[str]:
    """Container jobs whose host release differs from the container image's Ubuntu release."""
    mismatched = []
    for name, job in jobs.items():
        container = job.get("container")
        if not container:
            continue
        image = container["image"] if isinstance(container, dict) else container
        codename = image.rsplit("-", 1)[-1]
        assert codename in UBUNTU_RELEASES, f"{name}: unknown Ubuntu release in {image}"
        host = NAMED_IMAGE.fullmatch(str(job["runs-on"]))
        if not host or host.group(1) != UBUNTU_RELEASES[codename]:
            mismatched.append(f"{name}: {job['runs-on']} hosts {image}")
    return mismatched


def jobs() -> dict:
    found = yaml.safe_load(WORKFLOW.read_text())["jobs"]
    assert len(found) >= 8, "the CI workflow lost its jobs"
    return found


def test_every_job_names_its_runner_image():
    assert not unpinned_runners(jobs()), "runs-on must name an image, never ubuntu-latest"


def test_a_container_job_runs_on_its_containers_release():
    found = jobs()
    assert not mismatched_containers(found)


def test_browser_jobs_can_run_the_real_sandbox_without_a_privileged_container():
    browser = jobs()["agenteats-browser"]
    assert "container" not in browser
    commands = "\n".join(step.get("run", "") for step in browser["steps"])
    assert "scripts/check-python-sandbox.py" in commands
    assert "playwright install --with-deps chromium" in commands
    assert "apparmor_parser" in commands


def test_the_checks_catch_the_default_runner_and_a_mismatched_host():
    browser = {"runs-on": "ubuntu-24.04", "container": {"image": "playwright:v1.62.1-noble"}}
    assert unpinned_runners({"lint": {"runs-on": "ubuntu-latest"}}) == ["lint"]
    assert mismatched_containers({"browser": browser}) == []
    browser["runs-on"] = "ubuntu-26.04"
    assert mismatched_containers({"browser": browser}) == [
        "browser: ubuntu-26.04 hosts playwright:v1.62.1-noble"
    ]
