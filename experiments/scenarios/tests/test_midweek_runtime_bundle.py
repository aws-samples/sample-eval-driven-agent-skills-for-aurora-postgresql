"""Verify a complete JDBC payload before writing or executing any dependency."""

import hashlib
import importlib.util
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "midweek_runtime_bundle", ROOT / "scripts/prepare-midweek-runtime.py"
)
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)


@pytest.mark.parametrize("defect", ["missing", "extra", "traversal", "corrupt", "duplicate"])
def test_invalid_archive_is_rejected_before_install(tmp_path, monkeypatch, defect):
    data = b"a pinned test dependency"
    entry = {
        "name": "dependency.jar",
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    monkeypatch.setattr(bundle, "manifest", lambda: [entry])
    archive = tmp_path / "dependencies.zip"
    with zipfile.ZipFile(archive, "w") as output:
        if defect != "missing":
            output.writestr(entry["name"], b"changed" if defect == "corrupt" else data)
        if defect == "extra":
            output.writestr("extra.jar", data)
        elif defect == "traversal":
            output.writestr("../escape.jar", data)
        elif defect == "duplicate":
            with pytest.warns(UserWarning):
                output.writestr(entry["name"], data)
    destination = tmp_path / "installed"
    with pytest.raises(ValueError):
        bundle.install(archive, destination)
    assert not destination.exists()


def test_install_compiles_the_week_worker_and_lists_every_source_by_path(tmp_path, monkeypatch):
    import json
    import subprocess
    import sys
    from types import SimpleNamespace

    data = b"a pinned test dependency"
    entry = {
        "name": "dependency.jar",
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }
    monkeypatch.setattr(bundle, "manifest", lambda: [entry])
    archive = tmp_path / "dependencies.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr(entry["name"], data)
    commands = []

    def run(command, **options):
        commands.append(command)
        return SimpleNamespace(stdout="", stderr='openjdk version "21.0.11" 2026-04-21')

    monkeypatch.setattr(bundle, "executable", lambda name: f"/jdk/bin/{name}")
    monkeypatch.setattr(subprocess, "run", run)
    destination = tmp_path / "runtime"
    bundle.install(archive, destination)
    sources = [
        "experiments/scenarios/live-midweek/MidweekWorker.java",
        "experiments/scenarios/live-midweek/CheckoutProbe.java",
        "experiments/scenarios/live-midweek/TrafficDrainCheck.java",
        "experiments/scenarios/live-week/WeekCheckoutWorker.java",
    ]
    javac = next(command for command in commands if command[0] == "/jdk/bin/javac")
    assert javac[-4:] == [str(ROOT / source) for source in sources]
    manifest = json.loads((destination / "runtime-manifest.json").read_text())
    assert manifest["sources"] == {
        source: hashlib.sha256((ROOT / source).read_bytes()).hexdigest() for source in sources
    }
    sys.path.insert(0, str(ROOT / "workshop/live"))
    import lane

    assert lane.verify_runtime(destination, sources) == manifest
