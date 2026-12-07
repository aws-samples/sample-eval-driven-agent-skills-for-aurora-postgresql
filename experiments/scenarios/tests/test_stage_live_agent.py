"""The CodeBuild source archive holds exactly the reviewed runtime inputs, provenance-checked."""

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/stage-live-agent.py"
RUNTIME = ROOT / "agents/agentcore-runtime"
SPEC = importlib.util.spec_from_file_location("stage_live_agent", SCRIPT)
stage = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(stage)


def copy_sources() -> set[str]:
    sources: set[str] = set()
    for line in (RUNTIME / "Dockerfile").read_text().splitlines():
        words = line.split()
        if words[:1] == ["COPY"] and not any(word.startswith("--from") for word in words):
            sources.update(word for word in words[1:-1] if not word.startswith("--"))
    return sources


def test_the_archive_holds_the_build_files_and_every_copied_source():
    build_files = {
        "agents/agentcore-runtime/Dockerfile",
        "agents/agentcore-runtime/Dockerfile.dockerignore",
        "agents/agentcore-runtime/buildspec.yml",
    }

    assert set(stage.FILES) == build_files | copy_sources()


def run(root, output):
    # The script resolves its tree from its own location, so a copy stages that copy.
    return subprocess.run(  # noqa: S603 - fixed interpreter and a script copied under tmp_path
        [sys.executable, str(root / "scripts/stage-live-agent.py"), str(output)],
        capture_output=True,
        text=True,
        check=False,
    )


def test_the_archive_records_each_file_hash_and_the_upstream_pin(tmp_path):
    output = tmp_path / "runtime.zip"

    result = run(ROOT, output)

    assert result.returncode == 0, result.stderr
    with zipfile.ZipFile(output) as archive:
        manifest = json.loads(archive.read("source-manifest.json"))
        assert sorted(archive.namelist()) == sorted([*stage.FILES, "source-manifest.json"])
        for path, digest in manifest["files"].items():
            assert hashlib.sha256(archive.read(path)).hexdigest() == digest
    provenance = json.loads((ROOT / "agents/agenteats-dba-agent/PROVENANCE.json").read_text())
    assert manifest["upstream"] == provenance["upstream"]


def test_a_changed_vendored_agent_is_refused(tmp_path):
    needed = [
        *stage.FILES,
        "scripts/stage-live-agent.py",
        "agents/agenteats-dba-agent/PROVENANCE.json",
    ]
    for path in needed:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, tmp_path / path)
    vendored = tmp_path / "agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py"
    vendored.write_text(vendored.read_text() + "\n# changed\n")

    result = run(tmp_path, tmp_path / "runtime.zip")

    assert result.returncode != 0
    assert "differs from its reviewed provenance" in result.stderr
    assert not (tmp_path / "runtime.zip").exists()


def test_an_existing_archive_is_never_overwritten(tmp_path):
    output = tmp_path / "runtime.zip"
    output.write_bytes(b"retained build")

    result = run(ROOT, output)

    assert result.returncode != 0
    assert output.read_bytes() == b"retained build"
