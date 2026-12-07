"""One lock pins every Python package CI, a laptop or an event installs, at the version installed.

``constraints-reinvent-2026.txt`` holds the event runtime, then the development and CI tools.
Every ``pip install`` in CI and in CONTRIBUTING reads it, and so does the event's
``requirements-workshop.txt``. The walk below follows the installed requirements of the five
workshop packages, with every extra CI or the event installs, and of pre-commit and the live-week
requirements. A package it reaches with no pin fails, and so does an installed package whose
version differs from its pin: on 19 November 2026 a laptop's pytest 9.1.1 passed a test that
CI's unpinned 9.2.0 rejected. CI's Python and Node come from ``.python-version`` and ``.nvmrc``,
and the interpreter running these tests must be that Python.
"""

from __future__ import annotations

import platform
import re
import tomllib
from importlib import metadata
from pathlib import Path

import yaml
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from test_host_image_pins import jdk_pins

ROOT = Path(__file__).resolve().parents[3]
LOCK = ROOT / "constraints-reinvent-2026.txt"
PACKAGES = ("mcp-server", "scenarios", "evals", "agenteats", "backend")
INSTALLS = (".github/workflows/ci.yml", "requirements-workshop.txt", "CONTRIBUTING.md")
LIVE_WEEK = ROOT / "experiments/scenarios/live-week/requirements.txt"


def pins(text: str) -> dict[str, str]:
    """The lock's ``name==version`` lines, by normalized name."""
    found = re.findall(r"^([A-Za-z0-9_.-]+)(?:\[[^\]]*\])?==(\S+)", text, re.M)
    return {canonicalize_name(name): version for name, version in found}


def project_name(package: str) -> str:
    """The distribution name a workshop package's pyproject.toml declares."""
    return tomllib.loads((ROOT / package / "pyproject.toml").read_text())["project"]["name"]


def extras_installed() -> dict[str, set[str]]:
    """Every extra of each workshop package that CI, CONTRIBUTING or the event installs."""
    wanted: dict[str, set[str]] = {package: set() for package in PACKAGES}
    pattern = r'-e\s+"?(?:\./)?(mcp-server|scenarios|evals|agenteats|backend)(?:\[([^\]]*)\])?'
    for source in INSTALLS:
        for package, extras in re.findall(pattern, (ROOT / source).read_text()):
            wanted[package].update(item.strip() for item in extras.split(",") if item.strip())
    return wanted


def reached() -> dict[str, set[str]]:
    """Each package the installs reach through installed metadata, with the extras asked of it."""
    roots = [(project_name(package), extras) for package, extras in extras_installed().items()]
    roots.append(("pre-commit", set()))
    for line in LIVE_WEEK.read_text().splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            requirement = Requirement(line)
            roots.append((requirement.name, set(requirement.extras)))
    seen: dict[str, set[str]] = {}
    queue = list(roots)
    while queue:
        name, extras = queue.pop()
        key = canonicalize_name(name)
        if key in seen and extras <= seen[key]:
            continue
        seen[key] = seen.get(key, set()) | extras
        try:
            requires = metadata.distribution(name).requires or []
        except metadata.PackageNotFoundError:
            continue
        for line in requires:
            requirement = Requirement(line)
            marker = requirement.marker
            if marker is None or any(
                marker.evaluate({"extra": extra}) for extra in (seen[key] or {""})
            ):
                queue.append((requirement.name, set(requirement.extras)))
    return seen


def test_every_package_reached_is_pinned_at_its_installed_version() -> None:
    lock = pins(LOCK.read_text())
    own = {canonicalize_name(project_name(package)) for package in PACKAGES}
    names = set(reached())
    assert {"pytest", "mypy", "boto3", "fastapi"} <= names, "the walk reached the installs"
    missing = sorted(names - own - set(lock))
    assert not missing, f"not pinned in {LOCK.name}: {missing}"
    differ = []
    for name in sorted(names - own):
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
        if installed != lock[name]:
            differ.append(f"{name} {installed} (pinned {lock[name]})")
    assert not differ, (
        f"installed versions differ from {LOCK.name}; run CI's constrained install again: {differ}"
    )


def test_ruff_is_the_pre_commit_hooks_version() -> None:
    config = (ROOT / ".pre-commit-config.yaml").read_text()
    rev = re.search(r"ruff-pre-commit\n\s+rev: v(\S+)", config)
    assert rev, "the ruff hook's rev"
    assert pins(LOCK.read_text())["ruff"] == rev[1]


def test_ci_and_this_interpreter_run_the_pinned_python_and_node() -> None:
    python = (ROOT / ".python-version").read_text().strip()
    node = (ROOT / ".nvmrc").read_text().strip()
    assert re.fullmatch(r"3\.13\.\d+", python), f".python-version names {python!r}"
    assert re.fullmatch(r"22\.\d+\.\d+", node), f".nvmrc names {node!r}"
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    assert "python-version:" not in ci and "node-version:" not in ci, "CI names its own version"
    assert ci.count("python-version-file: .python-version") == ci.count("actions/setup-python@")
    assert ci.count("node-version-file: .nvmrc") == ci.count("actions/setup-node@")
    assert platform.python_version() == python, (
        f"this interpreter is Python {platform.python_version()}, not {python}: rebuild .venv "
        f'with `"$(uv python find {python})" -m venv .venv` and run CI\'s install again'
    )


def test_every_pip_install_in_ci_and_contributing_reads_the_lock() -> None:
    for source in (".github/workflows/ci.yml", "CONTRIBUTING.md"):
        text = (ROOT / source).read_text()
        commands = re.findall(r"pip install(?:[^\n]*\\\n)*[^\n]*", text)
        assert commands, f"{source} installs something"
        loose = [command for command in commands if f"--constraint {LOCK.name}" not in command]
        assert not loose, f"{source} installs without the lock: {loose}"


CI = ROOT / ".github/workflows/ci.yml"
POSTGRES_IMAGE = (
    "postgres:18.6@sha256:e3d24f6906d0760bf4da0dae872415391ededefad23fd471c47dc53b0ddf3c42"
)


def ci_jobs() -> dict[str, dict]:
    return yaml.safe_load(CI.read_text())["jobs"]


def test_every_ci_action_is_pinned_by_commit() -> None:
    uses = re.findall(r"^\s*-?\s*uses: (\S+)", CI.read_text(), flags=re.MULTILINE)
    assert uses, "CI uses actions"
    loose = [use for use in uses if not re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", use)]
    assert not loose, f"actions pinned by tag or branch, not a commit SHA: {loose}"


def test_every_ci_container_image_is_pinned_by_digest() -> None:
    text = CI.read_text()
    images = re.findall(r"^\s*image: (\S+)", text, flags=re.MULTILINE)
    images += re.findall(r"^\s*(postgres:\S+)", text, flags=re.MULTILINE)
    assert len(images) == 2, f"expected the service image and the docker run image: {images}"
    wrong = [image for image in images if image != POSTGRES_IMAGE]
    assert not wrong, (
        f"CI's PostgreSQL images must be exactly {POSTGRES_IMAGE} (the registry's index digest "
        f"for the 18.6 tag, read on 22 November 2026); found {wrong}"
    )


def test_every_job_that_compiles_java_installs_the_hosts_jdk() -> None:
    """The jobs that compile Java install the Corretto build the event hosts run.

    The build and its read-back string come from the Code Editor template's bootstrap, the one
    place the version lives (test_host_image_pins.py).
    """
    pins = jdk_pins()
    needs_jdk = {
        name
        for name, job in ci_jobs().items()
        if re.search(r"check-java-workloads|JAVA_HOME_21_X64", yaml.safe_dump(job))
    }
    assert needs_jdk == {"python", "pg18-psycopg"}, f"jobs that need the JDK: {needs_jdk}"
    for name in sorted(needs_jdk):
        steps = [
            s
            for s in ci_jobs()[name]["steps"]
            if str(s.get("uses", "")).startswith("actions/setup-java@")
        ]
        assert len(steps) == 1, f"job {name} needs exactly one actions/setup-java step"
        with_ = steps[0]["with"]
        assert with_["distribution"] == "corretto", f"job {name}: {with_}"
        assert str(with_["java-version"]) == pins["CORRETTO_VERSION"], (
            f"job {name} installs {with_['java-version']}, not the hosts' {pins['CORRETTO_VERSION']}"
        )
        asserted = [s for s in ci_jobs()[name]["steps"] if s.get("name") == "Assert the pinned JDK"]
        assert len(asserted) == 1, f"job {name} never reads back the JDK it installed"
        runtime = f'JAVA_RUNTIME_VERSION="{pins["CORRETTO_RUNTIME"]}"'
        assert runtime in asserted[0]["run"], f"job {name} asserts another JDK than {runtime}"
        assert "$JAVA_HOME_21_X64/release" in asserted[0]["run"], f"job {name} reads no release"
