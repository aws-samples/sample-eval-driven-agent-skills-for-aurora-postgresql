"""Build the complete own-account asset set and the pins that bind it to this checkout.

The set is the one Workshop Studio uploads: fifteen files that the parent template reads from
``<bucket>/<prefix><name>``. Everything is built from the clean checkout at ``HEAD``, so the
source bundle, the evaluator package, the Lambda archives and the pins all describe one commit.
"""

import base64
import functools
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import release
import yaml

REPO = Path(__file__).resolve().parents[2]
TEMPLATES = REPO / "deploy/templates"
LAUNCHER_PACKAGE = REPO / "deploy/editor_launcher/package.py"
SOURCE_ARCHIVE = "eval-skills-source.zip"
SOURCE_METADATA = "eval-skills-source.json"
DIAGNOSTICS_ARCHIVE = "agentcore-diagnostics.zip"
DIAGNOSTICS_CATALOG = "diagnostics-tools.json"
EXECUTOR_ARCHIVE = "agentcore-executor.zip"
JDBC_ARCHIVE = "midweek-jdbc.zip"
PINS_FILE = "pins.json"
MARKER = ".own-account-assets"
#: Studio's thirteen fixed assets plus the parent template, which Studio serves from static/.
FIXED_ASSETS = (
    "README.md",
    DIAGNOSTICS_ARCHIVE,
    EXECUTOR_ARCHIVE,
    DIAGNOSTICS_CATALOG,
    "eval-skills-agentcore.yml",
    "eval-skills-code-editor.yml",
    "eval-skills-database.yml",
    "eval-skills-evaluations.yml",
    "eval-skills-live-agent.yml",
    SOURCE_METADATA,
    SOURCE_ARCHIVE,
    "eval-skills-vpc.yml",
    JDBC_ARCHIVE,
    "eval-skills-main.yml",
)
MAIN_TEMPLATE = release.MAIN_TEMPLATE

PIN_NAMES = (
    "SourceRevision",
    "SourceArchiveSha256",
    "InfrastructureRevision",
    "DiagnosticsCodeSha256",
    "ExecutorCodeSha256",
    "EditorLauncherArchiveName",
    "EditorLauncherCodeSha256",
)
REVISION = re.compile(r"[0-9a-f]{40}")
#: Catalog (MCP JSON Schema) keys and their GatewayTarget SchemaDefinition names.
SCHEMA_KEYS = {
    "type": "Type",
    "description": "Description",
    "properties": "Properties",
    "required": "Required",
    "items": "Items",
}

Runner = Callable[[Sequence[str], dict[str, str] | None], str]


class BuildError(Exception):
    """A step of the asset build cannot proceed; the message says what to do."""


def run(command: Sequence[str], env: dict[str, str] | None = None) -> str:
    """Run a build command in the repository and return its stdout.

    Raises:
        BuildError: The command is missing or exits non-zero, with its stderr tail.
    """
    try:
        done = subprocess.run(  # noqa: S603 - fixed argument vectors built in this module
            list(command),
            cwd=REPO,
            env={**os.environ, **(env or {})},
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError as error:
        raise BuildError(f"{command[0]} is not installed; install it and run again") from error
    if done.returncode:
        tail = "\n".join((done.stderr or done.stdout).strip().splitlines()[-15:])
        raise BuildError(f"{' '.join(map(str, command))} failed ({done.returncode}):\n{tail}")
    return done.stdout


def launcher_module():
    """Import the editor launcher packager by path; its module name is too generic to share."""
    spec = importlib.util.spec_from_file_location("editor_launcher_package", LAUNCHER_PACKAGE)
    if spec is None or spec.loader is None:
        raise BuildError(f"cannot load {LAUNCHER_PACKAGE}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def lambda_code_sha256(path: Path) -> str:
    """Return a Lambda package's CodeSha256: the base64 SHA-256 of the zip bytes."""
    return base64.b64encode(hashlib.sha256(path.read_bytes()).digest()).decode()


def head_revision(repo: Path | None = None) -> str:
    """The full SHA of the checked-out commit."""
    return run(["git", "-C", str(repo or REPO), "rev-parse", "HEAD"]).strip()


def dirty_paths(repo: Path | None = None) -> list[str]:
    """Paths that differ from HEAD, untracked files included."""
    status = run(["git", "-C", str(repo or REPO), "status", "--porcelain"])
    return [line[3:] for line in status.splitlines()]


def expected_assets(revision: str, launcher_name: str) -> set[str]:
    """Every file name the finished asset set holds (pins.json aside)."""
    return {*FIXED_ASSETS, f"agentcore-evaluator-{revision}.zip", launcher_name}


def build_source_bundle(revision: str, assets: Path) -> tuple[str, int]:
    """Archive the commit with ``git archive`` and write its metadata beside it.

    Returns:
        The archive's SHA-256 and the count of files git tracks or would add.
    """
    archive = assets / SOURCE_ARCHIVE
    run(["git", "archive", "--format=zip", f"--output={archive}", revision])
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    listing = run(["git", "ls-files", "--cached", "--others", "--exclude-standard"])
    count = len(listing.splitlines())
    metadata = {"source_revision": revision, "archive_sha256": checksum, "file_count": count}
    (assets / SOURCE_METADATA).write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
    return checksum, count


def diagnostics_python(
    environ: dict[str, str] | None = None,
    executable: str = sys.executable,
    version: tuple[int, int] = (sys.version_info[0], sys.version_info[1]),
) -> str:
    """The interpreter the diagnostics build runs under.

    Order: ``$PYTHON``; the interpreter running this tool when it is 3.13 (it holds the packages
    from requirements.txt); the checkout's ``.venv``; ``python3.13`` on PATH.
    """
    env = os.environ if environ is None else environ
    if env.get("PYTHON"):
        return env["PYTHON"]
    if version == (3, 13):
        return executable
    venv = REPO / ".venv/bin/python"
    if venv.is_file():
        return str(venv)
    found = shutil.which("python3.13")
    if not found:
        raise BuildError(
            "the diagnostics build needs Python 3.13 with the packages in "
            "deploy/own-account/requirements.txt; install python3.13 or set PYTHON to it"
        )
    return found


def load_template(path: Path) -> dict:
    """Parse a template file; see ``parse_template``."""
    return parse_template(path.read_text())


def parse_template(text: str) -> dict:
    """Parse CloudFormation YAML, keeping short-form intrinsics as long-form mappings."""

    class Loader(yaml.SafeLoader):
        """A SafeLoader that also reads CloudFormation's ``!Ref``-style tags."""

    def intrinsic(loader: yaml.SafeLoader, tag: str, node: yaml.Node) -> dict:
        """Turn ``!Tag value`` into ``{"Fn::Tag": value}``; ``Ref`` and ``Condition`` unprefixed."""
        if isinstance(node, yaml.ScalarNode):
            value = loader.construct_scalar(node)
        elif isinstance(node, yaml.SequenceNode):
            value = loader.construct_sequence(node)
        else:
            value = loader.construct_mapping(node)
        return {tag if tag in ("Ref", "Condition") else "Fn::" + tag: value}

    Loader.add_multi_constructor("!", intrinsic)
    loaded: dict = yaml.load(text, Loader=Loader)  # noqa: S506 - SafeLoader subclass
    return loaded


def _schema(node: dict, where: str) -> dict:
    unknown = sorted(set(node) - set(SCHEMA_KEYS))
    if unknown:
        raise BuildError(f"{where}: the Gateway SchemaDefinition has no {unknown}")
    converted = {}
    for key in (key for key in SCHEMA_KEYS if key in node):
        value = node[key]
        if key == "properties":
            value = {name: _schema(child, f"{where}.{name}") for name, child in value.items()}
        elif key == "items":
            value = _schema(value, f"{where}[]")
        converted[SCHEMA_KEYS[key]] = value
    return converted


def cfn_tool_schema(catalog: list[dict]) -> list[dict]:
    """Convert the built tool catalog to the GatewayTarget ``InlinePayload`` shape."""
    tools = []
    for tool in catalog:
        if set(tool) != {"name", "description", "inputSchema"}:
            raise BuildError(f"tool {tool.get('name')!r} has keys {sorted(tool)}")
        tools.append(
            {
                "Name": tool["name"],
                "Description": tool["description"],
                "InputSchema": _schema(tool["inputSchema"], tool["name"]),
            }
        )
    return tools


def check_diagnostics_schema(template: Path, catalog: Path) -> None:
    """Refuse an agentcore template whose inline tool schema differs from the built catalog.

    Raises:
        BuildError: The schema drifted; regenerate it from the catalog (Studio
            ``scripts/diagnostics_target.py``) and commit the template.
    """
    target = load_template(template)["Resources"]["DiagnosticsTarget"]["Properties"]
    payload = target["TargetConfiguration"]["Mcp"]["Lambda"]["ToolSchema"]["InlinePayload"]
    expected = cfn_tool_schema(json.loads(catalog.read_text()))
    if payload != expected:
        raise BuildError(
            f"the diagnostics tool schema in {template.name} differs from {catalog.name}; "
            "regenerate the template's InlinePayload from the catalog and commit it"
        )


def write_templates(assets: Path, revision: str, checksum: str) -> str:
    """Write the parent and nested templates, the Code Editor one stamped; return the digest."""
    stamped = release.release_templates(TEMPLATES, revision, checksum)
    for path, text in stamped.items():
        (assets / path.name).write_text(text)
    shutil.copyfile(TEMPLATES / MAIN_TEMPLATE, assets / MAIN_TEMPLATE)
    shutil.copyfile(TEMPLATES / "README.md", assets / "README.md")
    return release.template_digest(stamped, revision, checksum)


def build_launcher(assets: Path) -> tuple[str, str]:
    """Write the editor launcher package; return its name and Lambda code pin."""
    package = launcher_module()
    data = package.package()
    name = package.archive_name(data)
    (assets / name).write_bytes(data)
    return name, package.code_sha256(data)


def _timed(timings: dict[str, float], name: str, step: Callable[[], object]) -> None:
    started = time.monotonic()
    step()
    timings[name] = round(time.monotonic() - started, 1)
    print(f"  built {name} in {timings[name]} s", flush=True)


def write_marker(assets: Path, *, dirty: bool) -> None:
    """Mark a directory as written by this tool, and whether its tree had uncommitted changes."""
    (assets / MARKER).write_text(json.dumps({"tool": "own-account", "dirty": dirty}) + "\n")


def prepare_directory(assets: Path, *, dirty: bool = False) -> None:
    """Create the output directory, clearing only one an earlier build wrote.

    Raises:
        BuildError: The directory holds files but no build marker, so it is not ours to clear.
    """
    assets.mkdir(parents=True, exist_ok=True)
    entries = list(assets.iterdir())
    if entries and not (assets / MARKER).is_file():
        raise BuildError(
            f"{assets} is not empty and was not made by this tool; choose an empty --assets-dir"
        )
    for entry in entries:
        if entry.is_file():
            entry.unlink()
    write_marker(assets, dirty=dirty)


def build_steps(
    assets: Path, revision: str, diag_python: str
) -> list[tuple[str, list[str], dict | None]]:
    """The external build commands in order: (step name, argv, environment additions)."""
    py = sys.executable
    return [
        (
            "evaluator package",
            [
                py,
                "scripts/build-evaluator-package.py",
                "--output",
                str(assets / f"agentcore-evaluator-{revision}.zip"),
            ],
            None,
        ),
        (
            "executor archive",
            ["bash", "scripts/build-executor-asset.sh", str(assets / EXECUTOR_ARCHIVE)],
            None,
        ),
        (
            "diagnostics archive",
            [
                "bash",
                "scripts/build-diagnostics-asset.sh",
                str(assets / DIAGNOSTICS_ARCHIVE),
                str(assets / DIAGNOSTICS_CATALOG),
            ],
            {"PYTHON": diag_python},
        ),
        (
            "midweek jdbc archive",
            [
                py,
                "scripts/prepare-midweek-runtime.py",
                "package",
                "--output",
                str(assets / JDBC_ARCHIVE),
            ],
            None,
        ),
    ]


def collect_pins(
    assets: Path, revision: str, checksum: str, infrastructure: str, launcher: tuple[str, str]
) -> dict[str, str]:
    """The seven deploy-time pins for a finished asset directory."""
    return {
        "SourceRevision": revision,
        "SourceArchiveSha256": checksum,
        "InfrastructureRevision": infrastructure,
        "DiagnosticsCodeSha256": lambda_code_sha256(assets / DIAGNOSTICS_ARCHIVE),
        "ExecutorCodeSha256": lambda_code_sha256(assets / EXECUTOR_ARCHIVE),
        "EditorLauncherArchiveName": launcher[0],
        "EditorLauncherCodeSha256": launcher[1],
    }


def build_assets(
    assets: Path,
    revision: str,
    runner: Runner = run,
    environ: dict[str, str] | None = None,
    *,
    dirty: bool = False,
) -> tuple[dict[str, str], dict[str, float]]:
    """Build every asset into ``assets`` and write ``pins.json``.

    Args:
        assets: Empty or reusable output directory.
        revision: Full SHA of the checked-out commit.
        runner: Executes build commands; tests replace it.
        environ: Environment used to find the diagnostics interpreter.
        dirty: Whether the working tree had uncommitted changes; recorded so the result is
            never reused for a real run.

    Returns:
        The seven deploy-time pins and the seconds each step took.

    Raises:
        BuildError: A tool is missing, a step fails or the diagnostics schema drifted.
    """
    if not REVISION.fullmatch(revision):
        raise BuildError(f"source revision must be a full 40-character SHA, not {revision!r}")
    prepare_directory(assets, dirty=dirty)
    timings: dict[str, float] = {}
    state: dict[str, Any] = {}

    def source() -> None:
        """Archive the commit and keep its checksum."""
        state["checksum"], _ = build_source_bundle(revision, assets)

    def launcher() -> None:
        """Write the editor launcher package and keep its name and code pin."""
        state["launcher"] = build_launcher(assets)

    def templates() -> None:
        """Write the stamped templates and keep the infrastructure digest."""
        state["infrastructure"] = write_templates(assets, revision, state["checksum"])

    _timed(timings, "source bundle", source)
    for name, command, env in build_steps(assets, revision, diagnostics_python(environ)):
        _timed(timings, name, functools.partial(runner, command, env))
    _timed(timings, "editor launcher", launcher)
    _timed(timings, "templates", templates)
    check_diagnostics_schema(assets / "eval-skills-agentcore.yml", assets / DIAGNOSTICS_CATALOG)
    pins = collect_pins(
        assets, revision, state["checksum"], state["infrastructure"], state["launcher"]
    )
    verify_asset_set(assets, revision, state["launcher"][0])
    write_pins(assets, pins)
    return pins, timings


def verify_asset_set(assets: Path, revision: str, launcher_name: str) -> None:
    """Refuse a directory that is missing an asset, holds an extra one or an empty file."""
    expected = expected_assets(revision, launcher_name)
    actual = {path.name for path in assets.iterdir() if path.is_file()} - {PINS_FILE, MARKER}
    if actual != expected:
        raise BuildError(
            f"incomplete asset set: missing={sorted(expected - actual)}, "
            f"unexpected={sorted(actual - expected)}"
        )
    for name in sorted(expected):
        if (assets / name).stat().st_size == 0:
            raise BuildError(f"asset {name} is empty")


def write_pins(assets: Path, pins: dict[str, str]) -> None:
    """Write ``pins.json`` with the seven pins in a fixed order."""
    ordered = {name: pins[name] for name in PIN_NAMES}
    (assets / PINS_FILE).write_text(json.dumps(ordered, indent=2) + "\n")


def read_pins(assets: Path, revision: str) -> dict[str, str] | None:
    """Return the pins an assets directory holds for ``revision``, or None to rebuild.

    A directory built from a dirty tree or in a dry run is never reused.
    """
    path = assets / PINS_FILE
    marker = assets / MARKER
    if not path.is_file() or not marker.is_file():
        return None
    try:
        if json.loads(marker.read_text()).get("dirty", True):
            return None
    except ValueError:
        return None
    pins = json.loads(path.read_text())
    if set(pins) != set(PIN_NAMES) or pins["SourceRevision"] != revision:
        return None
    try:
        verify_asset_set(assets, revision, pins["EditorLauncherArchiveName"])
    except BuildError:
        return None
    return {name: str(pins[name]) for name in PIN_NAMES}
