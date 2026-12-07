"""The executor asset is a deterministic single-file zip."""

import hashlib
import os
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/build-executor-asset.sh"


def build(tmp_path, name, *, cwd=None, env=None):
    out = tmp_path / name
    arg = name if cwd is not None else str(out)
    # "bash" resolves via PATH by design, matching the deployed script's shebang.
    result = subprocess.run(  # noqa: S603 - fixed script path under ROOT, not untrusted input
        ["bash", str(SCRIPT), arg],  # noqa: S607 - PATH lookup is deliberate
        capture_output=True,
        text=True,
        check=True,
        cwd=cwd,
        env=env,
    )
    return out, result.stdout.strip()


def test_zip_holds_only_the_handler_and_is_reproducible(tmp_path):
    first, printed = build(tmp_path, "a.zip")
    second, _ = build(tmp_path, "b.zip")
    assert zipfile.ZipFile(first).namelist() == ["handler.py"]
    assert (
        hashlib.sha256(first.read_bytes()).hexdigest()
        == hashlib.sha256(second.read_bytes()).hexdigest()
    )
    assert printed.split()[0] == hashlib.sha256(first.read_bytes()).hexdigest()


def test_archive_hash_is_independent_of_the_callers_time_zone(tmp_path):
    west, printed_west = build(
        tmp_path, "west.zip", env={**os.environ, "TZ": "America/Los_Angeles"}
    )
    kolkata, printed_kolkata = build(
        tmp_path, "kolkata.zip", env={**os.environ, "TZ": "Asia/Kolkata"}
    )
    west_hash = hashlib.sha256(west.read_bytes()).hexdigest()
    kolkata_hash = hashlib.sha256(kolkata.read_bytes()).hexdigest()
    assert west_hash == kolkata_hash
    assert printed_west.split()[0] == west_hash
    assert printed_kolkata.split()[0] == kolkata_hash


def test_relative_output_path_lands_in_the_callers_directory(tmp_path):
    out, printed = build(tmp_path, "relative.zip", cwd=tmp_path)
    assert out.exists()
    assert zipfile.ZipFile(out).namelist() == ["handler.py"]
    assert printed.split()[0] == hashlib.sha256(out.read_bytes()).hexdigest()
