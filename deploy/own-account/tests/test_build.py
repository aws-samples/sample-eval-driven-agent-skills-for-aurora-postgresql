"""Asset set, pins, source bundle, schema check and directory safety; no network."""

import hashlib
import json
import re
import subprocess
import zipfile
from pathlib import Path

import build
import pytest
from build import BuildError

STUDIO = (
    Path(__file__).resolve().parents[4]
    / "build-eval-driven-skills-for-aurora-postgresql-operations"
)
REVISION = "d" * 40
STUDIO_ASSETS = (
    "README.md",
    "agentcore-diagnostics.zip",
    "agentcore-executor.zip",
    "diagnostics-tools.json",
    "eval-skills-agentcore.yml",
    "eval-skills-code-editor.yml",
    "eval-skills-database.yml",
    "eval-skills-evaluations.yml",
    "eval-skills-live-agent.yml",
    "eval-skills-source.json",
    "eval-skills-source.zip",
    "eval-skills-vpc.yml",
    "midweek-jdbc.zip",
)


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    directory = tmp_path / "repo"
    directory.mkdir()
    git(directory, "init", "-q")
    (directory / "a.txt").write_text("a\n")
    git(directory, "add", "a.txt")
    git(directory, "commit", "-q", "-m", "first")
    return directory


class FakeRunner:
    """Stands in for the build scripts: writes the file each one would produce."""

    def __init__(self, catalog: str | None = None) -> None:
        self.calls: list[tuple[list[str], dict | None]] = []
        self.catalog = catalog

    def __call__(self, command, env=None) -> str:
        self.calls.append((list(command), env))
        words = [str(word) for word in command]
        if "build-diagnostics-asset.sh" in words[1]:
            Path(words[2]).write_bytes(b"diagnostics lambda")
            Path(words[3]).write_text(self.catalog or real_catalog())
        elif words[-2] == "--output":
            Path(words[-1]).write_bytes(b"zip bytes")
        else:
            Path(words[-1]).write_bytes(b"executor")
        return ""


def real_catalog() -> str:
    """A catalog equal to the schema committed in the agentcore template."""
    template = build.load_template(build.TEMPLATES / "eval-skills-agentcore.yml")
    target = template["Resources"]["DiagnosticsTarget"]["Properties"]
    payload = target["TargetConfiguration"]["Mcp"]["Lambda"]["ToolSchema"]["InlinePayload"]
    return json.dumps([_catalog_tool(tool) for tool in payload])


def _lower(schema: dict) -> dict:
    inverse = {value: key for key, value in build.SCHEMA_KEYS.items()}
    out = {}
    for key, value in schema.items():
        if key == "Properties":
            value = {name: _lower(child) for name, child in value.items()}
        elif key == "Items":
            value = _lower(value)
        out[inverse[key]] = value
    return out


def _catalog_tool(tool: dict) -> dict:
    return {
        "name": tool["Name"],
        "description": tool["Description"],
        "inputSchema": _lower(tool["InputSchema"]),
    }


def test_the_asset_set_is_studios_plus_evaluator_and_launcher() -> None:
    assert set(build.FIXED_ASSETS) == {*STUDIO_ASSETS, "eval-skills-main.yml"}
    names = build.expected_assets(REVISION, "editor-launcher-0123456789abcdef.zip")
    assert names == {
        *STUDIO_ASSETS,
        "eval-skills-main.yml",
        f"agentcore-evaluator-{REVISION}.zip",
        "editor-launcher-0123456789abcdef.zip",
    }
    assert len(names) == 16


@pytest.mark.skipif(not STUDIO.is_dir(), reason="the Studio repository is not checked out")
def test_the_asset_set_equals_studios_release_assets() -> None:
    text = (STUDIO / "scripts/release_assets.py").read_text()
    studio = set(re.findall(r'^    "([^"]+)",$', text.split("ASSETS = (")[1].split(")")[0], re.M))
    assert studio | {"eval-skills-main.yml"} == set(build.FIXED_ASSETS)


def test_the_source_bundle_is_git_archive_of_the_commit(repo: Path, tmp_path: Path, monkeypatch):
    monkeypatch.setattr(build, "REPO", repo)
    monkeypatch.setattr(build, "run", _repo_run(repo))
    revision = build.head_revision(repo)
    (repo / "untracked.txt").write_text("x")
    out = tmp_path / "out"
    out.mkdir()
    checksum, count = build.build_source_bundle(revision, out)
    metadata = json.loads((out / build.SOURCE_METADATA).read_text())
    assert metadata == {"source_revision": revision, "archive_sha256": checksum, "file_count": 2}
    assert count == 2
    assert checksum == hashlib.sha256((out / build.SOURCE_ARCHIVE).read_bytes()).hexdigest()
    assert zipfile.ZipFile(out / build.SOURCE_ARCHIVE).namelist() == ["a.txt"]


def _repo_run(repo: Path):
    original = build.run

    def run(command, env=None):
        words = [str(word) for word in command]
        assert words[0] == "git"
        return original(["git", "-C", str(repo), *words[1:]], env)

    return run


def test_dirty_paths_and_head(repo: Path) -> None:
    assert build.dirty_paths(repo) == []
    (repo / "new.txt").write_text("n")
    assert build.dirty_paths(repo) == ["new.txt"]
    assert re.fullmatch(r"[0-9a-f]{40}", build.head_revision(repo))


def test_building_writes_every_asset_and_the_pins(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(build, "diagnostics_python", lambda environ=None: "/py3.13")
    monkeypatch.setattr(
        build,
        "build_source_bundle",
        lambda revision, assets: _fake_bundle(revision, assets),
    )
    runner = FakeRunner()
    assets = tmp_path / "assets"
    pins, timings = build.build_assets(assets, REVISION, runner=runner)
    names = {p.name for p in assets.iterdir()} - {build.PINS_FILE, build.MARKER}
    assert names == build.expected_assets(REVISION, pins["EditorLauncherArchiveName"])
    assert set(pins) == set(build.PIN_NAMES)
    assert pins["SourceRevision"] == REVISION
    assert re.fullmatch(r"[0-9a-f]{64}", pins["InfrastructureRevision"])
    assert re.fullmatch(r"[A-Za-z0-9+/]{43}=", pins["DiagnosticsCodeSha256"])
    assert re.fullmatch(r"[A-Za-z0-9+/]{43}=", pins["ExecutorCodeSha256"])
    assert pins["ExecutorCodeSha256"] == build.lambda_code_sha256(assets / build.EXECUTOR_ARCHIVE)
    assert json.loads((assets / build.PINS_FILE).read_text()) == pins
    assert "templates" in timings
    diagnostics = next(c for c in runner.calls if "build-diagnostics-asset.sh" in c[0][1])
    assert diagnostics[1] == {"PYTHON": "/py3.13"}
    assert build.read_pins(assets, REVISION) == pins
    assert build.read_pins(assets, "e" * 40) is None


def _fake_bundle(revision: str, assets: Path) -> tuple[str, int]:
    (assets / build.SOURCE_ARCHIVE).write_bytes(b"source")
    (assets / build.SOURCE_METADATA).write_text("{}")
    return "f" * 64, 3


def test_the_shipped_editor_template_is_stamped_and_the_parent_is_not(tmp_path: Path) -> None:
    build.write_templates(tmp_path, REVISION, "f" * 64)
    assert re.search(
        r"CodeEditorVpcOriginRelease[0-9a-f]{16}",
        (tmp_path / "eval-skills-code-editor.yml").read_text(),
    )
    assert (tmp_path / "eval-skills-main.yml").read_bytes() == (
        build.TEMPLATES / "eval-skills-main.yml"
    ).read_bytes()
    assert (tmp_path / "README.md").exists()


def test_diagnostics_schema_drift_is_refused(tmp_path: Path) -> None:
    catalog = tmp_path / "tools.json"
    catalog.write_text(real_catalog())
    template = build.TEMPLATES / "eval-skills-agentcore.yml"
    build.check_diagnostics_schema(template, catalog)
    drifted = json.loads(catalog.read_text())
    drifted[0]["description"] += " changed"
    catalog.write_text(json.dumps(drifted))
    with pytest.raises(BuildError, match="differs"):
        build.check_diagnostics_schema(template, catalog)


def test_the_conversion_refuses_what_the_gateway_schema_cannot_hold() -> None:
    tool = {"name": "t", "description": "d", "inputSchema": {"type": "object", "oneOf": []}}
    with pytest.raises(BuildError, match="oneOf"):
        build.cfn_tool_schema([tool])
    with pytest.raises(BuildError, match="keys"):
        build.cfn_tool_schema([{"name": "t"}])


def test_a_missing_asset_or_extra_file_is_refused(tmp_path: Path) -> None:
    launcher = "editor-launcher-0123456789abcdef.zip"
    for name in build.expected_assets(REVISION, launcher):
        (tmp_path / name).write_bytes(b"x")
    build.verify_asset_set(tmp_path, REVISION, launcher)
    (tmp_path / "stray.txt").write_text("x")
    with pytest.raises(BuildError, match="unexpected"):
        build.verify_asset_set(tmp_path, REVISION, launcher)
    (tmp_path / "stray.txt").unlink()
    (tmp_path / "midweek-jdbc.zip").write_bytes(b"")
    with pytest.raises(BuildError, match="empty"):
        build.verify_asset_set(tmp_path, REVISION, launcher)


def test_an_unrelated_directory_is_not_cleared(tmp_path: Path) -> None:
    (tmp_path / "precious.txt").write_text("keep")
    with pytest.raises(BuildError, match="not empty"):
        build.prepare_directory(tmp_path)
    assert (tmp_path / "precious.txt").exists()


def test_our_own_directory_is_rebuilt_clean(tmp_path: Path) -> None:
    build.prepare_directory(tmp_path)
    (tmp_path / "old.zip").write_text("old")
    build.prepare_directory(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == [build.MARKER]


def test_a_short_revision_is_refused(tmp_path: Path) -> None:
    with pytest.raises(BuildError, match="40-character"):
        build.build_assets(tmp_path / "a", "abc123", runner=FakeRunner())


def test_the_diagnostics_interpreter_order(monkeypatch) -> None:
    assert build.diagnostics_python({"PYTHON": "/opt/py"}) == "/opt/py"
    assert build.diagnostics_python({}, executable="/me/py", version=(3, 13)) == "/me/py"
    monkeypatch.setattr(build.shutil, "which", lambda name: None)
    monkeypatch.setattr(build, "REPO", Path("/nonexistent"))
    with pytest.raises(BuildError, match=r"python3\.13"):
        build.diagnostics_python({}, executable="/me/py", version=(3, 12))


def test_a_failing_command_reports_its_tail(tmp_path: Path) -> None:
    with pytest.raises(BuildError, match="boom"):
        build.run(["bash", "-c", "echo boom >&2; exit 3"])
    with pytest.raises(BuildError, match="not installed"):
        build.run(["definitely-not-a-tool-xyz"])
