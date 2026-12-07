"""The diagnostics asset is a reproducible arm64 Lambda zip plus its Gateway tool catalog.

The build downloads the diagnostics lock's manylinux2014_aarch64 wheels (pip's cache makes the
second build local), so the build tests need the package index, like CI's own install step.
Without it they skip and say why; they never pass without building. The provenance refusal
happens before any download and always runs. Reproducibility is per build host: deflate
output depends on the interpreter's zlib.
"""

import hashlib
import importlib.util
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = "scripts/build-diagnostics-asset.sh"
VENDORED = "agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py"
for path in (
    ROOT / "agents/agentcore-diagnostics",
    ROOT / "agents/agenteats-dba-agent/src/environment",
    ROOT / "mcp-server",
):
    sys.path.insert(0, str(path))
SPEC = importlib.util.spec_from_file_location(
    "diagnostics_handler", ROOT / "agents/agentcore-diagnostics/handler.py"
)
handler = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = handler
SPEC.loader.exec_module(handler)


def build(root, output, catalog=None):
    arguments = [str(output)] + ([str(catalog)] if catalog else [])
    # "bash" resolves via PATH by design, matching the script's shebang.
    return subprocess.run(  # noqa: S603 - fixed script path, test-owned arguments
        ["bash", str(root / SCRIPT), *arguments],  # noqa: S607 - PATH lookup is deliberate
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHON": sys.executable},
    )


def require_package_index():
    """Skip, naming the reason, when the index the build downloads from is unreachable."""
    host = urlsplit(os.environ.get("PIP_INDEX_URL", "https://pypi.org/simple")).hostname
    try:
        socket.create_connection((host, 443), timeout=5).close()
    except OSError as error:
        pytest.skip(f"network-dependent: the asset build downloads wheels from {host} ({error})")


@pytest.fixture(scope="module")
def two_builds(tmp_path_factory):
    """Build twice: once with the default catalog path, once with an explicit one."""
    require_package_index()
    directory = tmp_path_factory.mktemp("asset")
    (directory / "first").mkdir()
    first = build(ROOT, directory / "first/asset.zip")
    assert first.returncode == 0, first.stderr
    second = build(ROOT, directory / "second.zip", directory / "second-tools.json")
    assert second.returncode == 0, second.stderr
    return {
        "zips": (directory / "first/asset.zip", directory / "second.zip"),
        "catalogs": (directory / "first/diagnostics-tools.json", directory / "second-tools.json"),
        "printed": first.stdout,
    }


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_two_builds_are_byte_identical(two_builds):
    first, second = two_builds["zips"]

    assert sha256(first) == sha256(second)
    assert sha256(two_builds["catalogs"][0]) == sha256(two_builds["catalogs"][1])
    assert sha256(first) in two_builds["printed"]
    assert sha256(two_builds["catalogs"][0]) in two_builds["printed"]


def test_the_zip_holds_the_handler_the_vendored_module_and_the_locked_packages(two_builds):
    with zipfile.ZipFile(two_builds["zips"][0]) as archive:
        infos = archive.infolist()
        names = [info.filename for info in infos]
        assert names == sorted(names)
        for source in ("handler.py", "proxy_tools.py", "target_tools.py"):
            expected = (ROOT / "agents/agentcore-diagnostics" / source).read_bytes()
            assert archive.read(source) == expected
        assert archive.read("apg_investigation_agent.py") == (ROOT / VENDORED).read_bytes()
        assert (
            archive.read("aurora_pg_guardrails/allowlist.py")
            == (ROOT / "mcp-server/aurora_pg_guardrails/allowlist.py").read_bytes()
        )
    assert {"strands/__init__.py", "boto3/__init__.py", "pgparse.abi3.so"} <= set(names)
    assert not any(name.split("/")[0].lower().startswith("pglast") for name in names)
    assert any(name.startswith("pydantic_core/") and "aarch64" in name for name in names)
    assert not any(name.startswith("bin/") or name.endswith(".pyc") for name in names)
    assert {info.date_time for info in infos} == {(2026, 1, 1, 0, 0, 0)}
    assert {info.external_attr >> 16 for info in infos} == {0o100644}


def test_the_zip_carries_the_notices_of_everything_the_parser_links(two_builds):
    notices = (ROOT / "THIRD-PARTY-LICENSES.md").read_text()
    with zipfile.ZipFile(two_builds["zips"][0]) as archive:
        assert archive.read("THIRD-PARTY-LICENSES.md").decode() == notices
    for copyright_line in (
        "Copyright (c) 2015, Lukas Fittl",
        "Portions Copyright (c) 1996-2025, PostgreSQL Global Development Group",
        "Copyright (c) 2008-2015, Dave Benson and the protobuf-c authors.",
        "Copyright (c) 2008-2018, Dave Benson and the protobuf-c authors.",
        "Copyright (C) 2012-2020 Yann Collet",
        "Copyright (C) 2012 Zilong Tan",
        "Copyright (c) 1998 Todd C. Miller",
        "Copyright (c) 1983, 1995, 1996 Eric P. Allman",
        "Copyright (c) 1992, 1993",
        "As a special exception, you may create a larger work that contains",
    ):
        assert copyright_line in notices


def test_the_catalog_is_the_tools_own_specs_and_defaults_beside_the_zip(two_builds):
    default = two_builds["catalogs"][0]

    assert default == two_builds["zips"][0].parent / "diagnostics-tools.json"
    assert json.loads(default.read_text()) == handler.tool_catalog()


def test_a_changed_vendored_module_is_refused_before_any_download(tmp_path):
    for path in (
        SCRIPT,
        VENDORED,
        "agents/agenteats-dba-agent/PROVENANCE.json",
        "agents/agentcore-diagnostics/requirements.txt",
    ):
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / path, tmp_path / path)
    (tmp_path / VENDORED).write_text((ROOT / VENDORED).read_text() + "\n# changed\n")

    result = build(tmp_path, tmp_path / "asset.zip")

    assert result.returncode != 0
    assert "differs from its reviewed provenance" in result.stderr
    assert not (tmp_path / "asset.zip").exists()


def test_asset_stays_within_scan_budget_and_keeps_required_sdk_models(two_builds):
    with zipfile.ZipFile(two_builds["zips"][0]) as archive:
        names = archive.namelist()
    assert len(names) <= 2500
    models = {
        name.split("/")[2]
        for name in names
        if name.startswith("botocore/data/") and len(name.split("/")) > 3
    }
    assert {"rds", "rds-data", "pi", "cloudwatch", "logs", "sts"} <= models
    assert not any(name.startswith("amazon/opentelemetry/") for name in names)


@pytest.mark.skipif(
    sys.platform != "linux" or platform.machine() != "aarch64" or sys.version_info[:2] != (3, 13),
    reason="packaged native extensions require Lambda's Linux ARM64 Python 3.13; CI checks this",
)
def test_packaged_tools_load_without_site_packages(two_builds):
    result = subprocess.run(  # noqa: S603 - fixed script and test-owned archive
        [
            sys.executable,
            "-I",
            "-S",
            str(ROOT / "scripts/check-diagnostics-package.py"),
            str(two_builds["zips"][0]),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
