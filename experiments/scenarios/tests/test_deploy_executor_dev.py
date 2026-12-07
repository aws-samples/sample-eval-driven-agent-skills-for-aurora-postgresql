"""The dev deploy verifies the asset digest and pins every AWS call to the cluster region.

A stub ``aws`` on PATH records each call instead of reaching AWS.
"""

import base64
import hashlib
import os
import re
import shlex
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPT = ROOT / "scripts/deploy-executor-dev.sh"
TEMPLATE = ROOT / "deploy/templates/eval-skills-agentcore.yml"
CLUSTER = "arn:aws:rds:eu-west-2:123456789012:cluster:dev"

STUB = """#!/usr/bin/env bash
printf '%s\\n' "$*" >> "$AWS_STUB_LOG"
case "$*" in
  *"--output text"*GatewayUrl*|*GatewayUrl*"--output text"*) echo "https://gw.example/mcp" ;;
  *"--output text"*PolicyEnforcementMode*|*PolicyEnforcementMode*"--output text"*) echo ENFORCE ;;
esac
"""


def declared_parameters(text):
    """Every parameter the template declares, with whether it has a Default."""
    section = text.split("\nParameters:\n", 1)[1].split("\nResources:\n", 1)[0]
    declared, current = {}, None
    for line in section.splitlines():
        if re.match(r"  [A-Za-z0-9]+:$", line):
            current = line.strip().rstrip(":")
            declared[current] = False
        elif current and line.startswith("    Default:"):
            declared[current] = True
    return declared


def studio_with(tmp_path, *, listed_digest=None, template=None):
    studio = tmp_path / "studio"
    (studio / "assets").mkdir(parents=True)
    listing = [f"{'0' * 64}  assets/README.md"]
    digests = {}
    for name in ("agentcore-executor.zip", "agentcore-diagnostics.zip"):
        zip_path = studio / "assets" / name
        zip_path.write_bytes(name.encode() + b" bytes")
        digests[name] = hashlib.sha256(zip_path.read_bytes()).hexdigest()
        listed = (
            listed_digest if listed_digest and name == "agentcore-executor.zip" else digests[name]
        )
        listing.append(f"{listed}  assets/{name}")
    (studio / "RELEASE_ASSETS.sha256").write_text("\n".join(listing) + "\n")
    (studio / "assets/eval-skills-agentcore.yml").write_text(template or TEMPLATE.read_text())
    return studio, digests["agentcore-executor.zip"]


def deploy(tmp_path, studio, *, drop=None, missing=()):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "aws"
    stub.write_text(STUB)
    stub.chmod(0o755)
    for tool in missing:  # a tool this machine lacks answers as an absent command would
        absent = bin_dir / tool
        absent.write_text(f"#!/bin/sh\necho '{tool}: command not found' >&2\nexit 127\n")
        absent.chmod(0o755)
    log = tmp_path / "aws.log"
    env = {
        **os.environ,
        "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
        "AWS_STUB_LOG": str(log),
        "STUDIO": str(studio),
        "DEV_PROOF_ENV": str(tmp_path / "proof.env"),
        "DEV_ASSETS_BUCKET": "dev-assets",
        "DEV_CLUSTER_ARN": CLUSTER,
        "DEV_EXECUTOR_SECRET_ARN": "arn:aws:secretsmanager:eu-west-2:123456789012:secret:x",
        "DEV_CALLER_ROLE_NAME": "eval-skills-e1234567-participant",
        "DEV_AGENT_ROLE_NAME": "eval-skills-e1234567-agent",
        "DEV_READER_SECRET_ARN": "arn:aws:secretsmanager:eu-west-2:123456789012:secret:r",
        "DEV_WRITER_INSTANCE_ID": "writer-1",
        "DEV_READER_INSTANCE_ID": "reader-1",
        "DEV_CLUSTER_IDENTIFIER": "cluster-1",
        "DEV_PROXY_NAME": "proxy-1",
        "DEV_WRITER_DBI_RESOURCE_ID": "db-WRITER",
        "DEV_READER_DBI_RESOURCE_ID": "db-READER",
    }
    if drop is not None:
        del env[drop]
    # "bash" resolves via PATH by design, matching the script's shebang.
    result = subprocess.run(  # noqa: S603 - fixed script path under ROOT, not untrusted input
        ["bash", str(SCRIPT)],  # noqa: S607 - PATH lookup is deliberate
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return result, [shlex.split(call) for call in calls]


def test_a_digest_mismatch_refuses_before_any_aws_call(tmp_path):
    studio, _ = studio_with(tmp_path, listed_digest="f" * 64)
    result, calls = deploy(tmp_path, studio)
    assert result.returncode != 0
    assert "rebuild the asset or the manifest" in result.stderr
    assert calls == []


def test_every_call_runs_in_the_cluster_region_with_a_digest_named_archive(tmp_path):
    studio, digest = studio_with(tmp_path)
    result, calls = deploy(tmp_path, studio)
    assert result.returncode == 0, result.stderr
    assert calls, "the stub saw no AWS call"
    for call in calls:
        assert call[call.index("--region") + 1] == "eu-west-2", call
    archive = f"agentcore-executor-{digest[:8]}.zip"
    uploads = [call[-1] for call in calls if call[:2] == ["s3", "cp"]]
    diagnostics = hashlib.sha256((studio / "assets/agentcore-diagnostics.zip").read_bytes())
    assert uploads == [
        f"s3://dev-assets/{archive}",
        f"s3://dev-assets/agentcore-diagnostics-{diagnostics.hexdigest()[:8]}.zip",
    ]
    deploy_call = next(call for call in calls if call[:2] == ["cloudformation", "deploy"])
    assert f"ExecutorArchiveName={archive}" in deploy_call
    code_sha256 = base64.b64encode(bytes.fromhex(digest)).decode()
    assert f"ExecutorCodeSha256={code_sha256}" in deploy_call
    diagnostics_code = base64.b64encode(diagnostics.digest()).decode()
    assert f"DiagnosticsCodeSha256={diagnostics_code}" in deploy_call
    assert "PolicyEnforcementMode=ENFORCE" in deploy_call


def test_the_proof_environment_is_written_for_the_runner(tmp_path):
    studio, digest = studio_with(tmp_path)
    result, _ = deploy(tmp_path, studio)
    assert result.returncode == 0, result.stderr
    exported = {}
    for line in (tmp_path / "proof.env").read_text().splitlines():
        name, _, value = line.removeprefix("export ").partition("=")
        exported[name] = shlex.split(value)[0]
    assert exported == {
        "AWS_REGION": "eu-west-2",
        "AGENTEATS_GATEWAY_URL": "https://gw.example/mcp",
        "AGENTEATS_POLICY_MODE": "ENFORCE",
        "EXECUTOR_ASSET_SHA256": digest,
    }


@pytest.mark.parametrize(
    "missing",
    [
        "DEV_CLUSTER_ARN",
        "DEV_ASSETS_BUCKET",
        "DEV_EXECUTOR_SECRET_ARN",
        "DEV_CALLER_ROLE_NAME",
        "DEV_AGENT_ROLE_NAME",
        "DEV_PROXY_NAME",
    ],
)
def test_a_missing_input_stops_the_deploy_before_any_aws_call(tmp_path, missing):
    studio, _ = studio_with(tmp_path)
    result, calls = deploy(tmp_path, studio, drop=missing)
    assert result.returncode != 0 and missing in result.stderr
    assert calls == []


def test_the_parameters_the_script_passes_are_the_ones_the_template_declares(tmp_path):
    """No unknown parameter is passed, and none the template requires is left out."""
    studio, _ = studio_with(tmp_path)
    result, calls = deploy(tmp_path, studio)
    assert result.returncode == 0, result.stderr
    deploy_call = next(call for call in calls if call[:2] == ["cloudformation", "deploy"])
    passed = {
        item.split("=", 1)[0]
        for item in deploy_call[deploy_call.index("--parameter-overrides") + 1 :]
    }
    declared = declared_parameters(TEMPLATE.read_text())
    assert passed - set(declared) == set(), "the script passes a parameter the template lacks"
    required = {name for name, has_default in declared.items() if not has_default}
    assert required - passed == set(), "the template requires a parameter the script omits"


def test_a_template_that_does_not_declare_a_passed_parameter_is_refused(tmp_path):
    """The Studio copy of the template changes only at a repin."""
    old = re.sub(r"\n  ExecutorCodeSha256:\n(?:    [^\n]*\n)+", "\n", TEMPLATE.read_text(), count=1)
    assert "ExecutorCodeSha256:" not in old
    studio, _ = studio_with(tmp_path, template=old)
    result, calls = deploy(tmp_path, studio)
    assert result.returncode != 0
    assert "does not declare ExecutorCodeSha256" in result.stderr
    assert calls == []


def test_the_code_digest_needs_no_xxd(tmp_path):
    """CodeSha256 is computed with tools every host has, not xxd (absent from some images)."""
    studio, digest = studio_with(tmp_path)
    result, calls = deploy(tmp_path, studio, missing=("xxd",))
    assert result.returncode == 0, result.stderr
    deploy_call = next(call for call in calls if call[:2] == ["cloudformation", "deploy"])
    code_sha256 = base64.b64encode(bytes.fromhex(digest)).decode()
    assert f"ExecutorCodeSha256={code_sha256}" in deploy_call
