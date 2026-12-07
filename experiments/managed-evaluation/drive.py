"""Run one fresh incident and a one-pair live comparison against the experiment Runtime.

This is the experiment's second backend: the app's own ``LiveComparisons`` code, in
process, with its own store under ``.local/managed-evaluation/comparisons``, configured for
the experiment Runtime and Cognito pool. The rehearsal Runtime, its role, the agent role's
Cedar statements, the rehearsal backend's store and Aurora's configuration and schema are
never changed. The incident itself is the lab's normal lane on the rehearsal stack's Code
Editor host, driven through ``host_lane``, so it writes what a participant's run writes: its
workload rows in the rehearsal Aurora, its run folder in the host's workspace and, for
Sunday, the ``orders_cdc`` slot.

Nothing runs while ``phase0/HALT`` exists or before ``discovery-ids.json`` records
``"ready": true``. Before anything is sent to the host, every setting, the checkout's
revision and cleanliness, the account, the experiment Runtime (its identity, READY state and
source revision), the echo evaluator and its online configuration (live, enabled and reading
the Runtime's log group), the host instance (running, in the rehearsal cluster's VPC), the
participant's sign-in, the backend's readiness, the reviewer's locked digest and, once more,
the checkout are checked. The lane is then driven by run ID: ``start`` only over no run or an
ended one, ``inject`` and the wait on the run ``start`` created, one comparison, and ``stop``
of that run only. After the comparison the checkout, the report's skill and rubric digests
and the lane's state are checked again. The summary is recorded once the run is stopped, and
a failed check then refuses the incident.

Usage: ``.venv/bin/python experiments/managed-evaluation/drive.py midweek``
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import hashlib
import hmac
import importlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import traceback
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import uuid4

import boto3
from botocore.exceptions import ClientError

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import guards  # noqa: E402
import host_lane  # noqa: E402

import deploy  # noqa: E402

STATE = ROOT / ".local/managed-evaluation"
SKILLS = {
    "midweek": ROOT / "labs/01-midweek-munch/reference/SKILL.md",
    "friday": ROOT / "labs/02-friday-frenzy/reference/SKILL.md",
    "superbowl": ROOT / "labs/03-super-bowl-sunday/reference/SKILL.md",
}
#: The rubric that grades each lab's live case, as the backend's ``rubric_text`` picks it.
RUBRICS = {
    "midweek": ROOT / "workshop/skill-study/midweek-live-rubric.json",
    "friday": ROOT / "workshop/skill-study/friday-live-rubric.json",
    "superbowl": ROOT / "workshop/skill-study/superbowl-compound-rubric.json",
}
#: The judges' reviewer, which the backend loads again for every judge call, and the lock
#: whose ``artifacts`` map pins its SHA-256, both relative to the checkout.
REVIEWER = "workshop/skill-study/review.py"
LOCK = "workshop/skill-study/lock.json"
#: Python imports an extension module ahead of a ``.py`` file of the same name.
EXTENSION_SUFFIXES = frozenset({".so", ".pyd"})
#: The experiment Runtime's log group, as ``experiment-runtime.yaml`` names it.
RUNTIME_LOG_GROUP = "/aws/bedrock-agentcore/runtimes/{runtime_id}-DEFAULT"
#: How the driver reads each resource ``discovery-ids.json`` records: the record's ID key,
#: the read call, its ID parameter and the API name messages use.
RECORDED = {
    "echo evaluator": ("evaluator_id", "get_evaluator", "evaluatorId", "GetEvaluator"),
    "online configuration": (
        "online_config_id",
        "get_online_evaluation_config",
        "onlineEvaluationConfigId",
        "GetOnlineEvaluationConfig",
    ),
}
#: What to do when ``discovery-ids.json`` no longer describes the live resources.
RESTART = (
    "discovery-ids.json no longer describes the live resources. Inspect them; to start over, "
    "follow the README's discovery teardown and rerun `deploy.py discovery`"
)
RUNTIME_ARN = re.compile(
    r"arn:aws:bedrock-agentcore:([a-z0-9-]+):(\d{12}):runtime/([A-Za-z0-9_-]+)"
)
CLUSTER_ARN = re.compile(r"arn:aws:rds:([a-z0-9-]+):(\d{12}):cluster:[a-z][a-z0-9-]{0,62}")
INSTANCE_ID = re.compile(r"i-[0-9a-f]{8,17}")
USER_POOL_ID = re.compile(rf"{guards.REGION}_[0-9A-Za-z]+")
#: Each setting the driver needs and the form it must have before any AWS call.
SETTINGS = {
    "EXPECTED_AWS_ACCOUNT_ID": ("account", guards.ACCOUNT),
    "PROTECTED_RUNTIME_ID": (
        "protected",
        re.compile(rf"[A-Za-z0-9_-]{{{guards.MIN_PROTECTED_ID},}}"),
    ),
    "MEE_CLUSTER_ARN": ("cluster", CLUSTER_ARN),
    "MEE_SOURCE_REVISION": ("revision", re.compile(r"[0-9a-f]{40}")),
    "MEE_HOST_INSTANCE_ID": ("instance", INSTANCE_ID),
}
#: The code the driver imports and the experiment image contains: at ``MEE_SOURCE_REVISION``,
#: each must hold no change and no untracked file.
SOURCE_PATHS = ("backend", "workshop", "agents", "labs", "experiments/managed-evaluation")
#: The lab's current-run states a new run may start over: no run, or one that has ended.
ENDED = frozenset({"none", "stopped", "expired", "finished"})
#: The signals ``SignalGate`` handles for the driver's whole run.
GATED_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
#: ``require_expected_run`` in ``workshop/live/lane.py``: the pointer moved, nothing was created.
RUN_CHANGED = "The live run changed"
#: ``command_lock`` in ``workshop/live/lane.py``: another live command holds the lane's lock.
LOCK_BUSY = "Another live command is running"
INFER_WAIT = 30
STOP_BUSY_SECONDS = 120
BUSY_BACKOFF_START = 5
BUSY_BACKOFF_MAX = 30
pause = time.sleep
monotonic = time.monotonic


def utcnow() -> datetime:
    """The current UTC time."""
    return datetime.now(UTC)


def secret_hash(username: str, client_id: str, client_secret: str) -> str:
    """Cognito's SECRET_HASH for a client that has a secret."""
    message = (username + client_id).encode()
    digest = hmac.new(client_secret.encode(), message, hashlib.sha256).digest()
    return base64.b64encode(digest).decode()


def backend_environment(outputs: dict, client_secret: str) -> dict[str, str]:
    """The settings the second backend reads: the experiment's Runtime, pool and store."""
    return {
        "WORKSHOP_AGENTCORE_RUNTIME_ARN": outputs["RuntimeArn"],
        "COGNITO_ISSUER": outputs["CognitoIssuer"],
        "COGNITO_CLIENT_ID": outputs["CognitoClientId"],
        "COGNITO_CLIENT_SECRET": client_secret,
        "AURORA_CLUSTER_ARN": os.environ["MEE_CLUSTER_ARN"],
        "WORKSHOP_SOURCE_REVISION": os.environ["MEE_SOURCE_REVISION"],
        "AGENTEATS_COMPARISON_DIR": str(STATE / "comparisons"),
        "WORKSHOP_COMPARISON_PAIR_CONCURRENCY": "1",
        "WORKSHOP_COMPARISON_JUDGE_CONCURRENCY": "2",
    }


def required_settings(environ: Mapping[str, str]) -> dict[str, str]:
    """The driver's settings, each present and well formed, keyed by short name.

    Raises:
        guards.TargetMismatch: A setting is missing or malformed, or ``MEE_CLUSTER_ARN`` is
            not in ``us-east-1`` and the expected account.
    """
    settings = {}
    for name, (key, form) in SETTINGS.items():
        value = environ.get(name, "")
        if not form.fullmatch(value):
            raise guards.TargetMismatch(f"{name} is missing or malformed")
        settings[key] = value
    cluster = CLUSTER_ARN.fullmatch(settings["cluster"])
    if cluster is None or cluster[1] != guards.REGION or cluster[2] != settings["account"]:
        raise guards.TargetMismatch(
            f"MEE_CLUSTER_ARN is not a cluster in {guards.REGION} and the expected account"
        )
    return settings


def require_experiment_runtime(arn: str, protected: str, expected_account: str) -> None:
    """Refuse any Runtime that is the rehearsal's, or not the experiment's in us-east-1 and
    the expected account.

    Raises:
        guards.TargetMismatch: The ARN names the protected Runtime, is not an experiment
            Runtime in the expected region and account, or ``protected`` is too short to check.
    """
    guards.require_not_protected(arn, protected)
    match = RUNTIME_ARN.fullmatch(arn)
    if match is None:
        raise guards.TargetMismatch("RuntimeArn is not an AgentCore Runtime ARN")
    guards.require_equal("Runtime region", guards.REGION, match[1])
    guards.require_equal("Runtime account", expected_account, match[2])
    guards.require_experiment_name(match[3].rsplit("-", 1)[0])


def require_outputs(outputs: dict, protected: str, expected_account: str) -> None:
    """Refuse ``runtime-outputs.json`` unless it names the experiment Runtime and its own pool.

    Raises:
        guards.TargetMismatch: The Runtime is not the experiment's, or ``CognitoIssuer`` is
            not the issuer of ``UserPoolId`` in us-east-1.
    """
    require_experiment_runtime(outputs["RuntimeArn"], protected, expected_account)
    pool = outputs["UserPoolId"]
    if not USER_POOL_ID.fullmatch(pool):
        raise guards.TargetMismatch(f"UserPoolId {pool!r} is not a {guards.REGION} pool")
    issuer = f"https://cognito-idp.{guards.REGION}.amazonaws.com/{pool}"
    guards.require_equal("CognitoIssuer", issuer, outputs["CognitoIssuer"])


def cluster_vpc(rds, cluster_arn: str) -> str:
    """The VPC of the cluster ``cluster_arn`` names, through its DB subnet group.

    Raises:
        guards.TargetMismatch: The ARN does not name exactly one cluster, or its subnet group
            has no single VPC.
    """
    clusters = rds.describe_db_clusters(DBClusterIdentifier=cluster_arn)["DBClusters"]
    if len(clusters) != 1 or clusters[0]["DBClusterArn"] != cluster_arn:
        raise guards.TargetMismatch(f"{cluster_arn} does not name exactly one cluster")
    group = clusters[0]["DBSubnetGroup"]
    groups = rds.describe_db_subnet_groups(DBSubnetGroupName=group)["DBSubnetGroups"]
    if len(groups) != 1 or not groups[0].get("VpcId"):
        raise guards.TargetMismatch(f"DB subnet group {group} has no single VPC")
    vpc: str = groups[0]["VpcId"]
    return vpc


def require_lane_host(ec2, rds, instance_id: str, cluster_arn: str) -> None:
    """Refuse a lane host that is not one running instance in the rehearsal cluster's VPC.

    Only describe calls are made; nothing is sent to the instance.

    Raises:
        guards.TargetMismatch: The ID is malformed or names no instance, more than one, one
            that is not running, or one in another VPC.
    """
    if not INSTANCE_ID.fullmatch(instance_id):
        raise guards.TargetMismatch("MEE_HOST_INSTANCE_ID is not an EC2 instance ID")
    try:
        reservations = ec2.describe_instances(InstanceIds=[instance_id])["Reservations"]
    except ClientError as error:
        if error.response.get("Error", {}).get("Code", "").startswith("InvalidInstanceID"):
            raise guards.TargetMismatch(f"Instance {instance_id} does not exist") from error
        raise
    found = [each for reservation in reservations for each in reservation["Instances"]]
    if len(found) != 1 or found[0]["InstanceId"] != instance_id:
        raise guards.TargetMismatch(f"{instance_id} does not name exactly one instance")
    state = found[0]["State"]["Name"]
    if state != "running":
        raise guards.TargetMismatch(f"Instance {instance_id} is {state}, not running")
    vpc = cluster_vpc(rds, cluster_arn)
    guards.require_equal("Lane host VPC", vpc, found[0].get("VpcId", ""))


def git(root: Path, *arguments: str) -> str:
    """The standard output of one git command in ``root``, taking no optional lock.

    Raises:
        subprocess.CalledProcessError: git failed.
    """
    result = subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
        [shutil.which("git") or "git", "--no-optional-locks", *arguments],
        cwd=root,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def require_source(expected: str, root: Path = ROOT) -> str:
    """The checkout's commit, once it is ``expected`` and git vouches for ``SOURCE_PATHS``.

    The backend reports ``MEE_SOURCE_REVISION`` as the revision it runs, so the code it
    imports from this checkout must be exactly that commit. Files git ignores are not
    compared, except that any extension module refuses (``extension_modules``); and a file
    git is told not to check (``hidden_files``) refuses, because ``git status`` cannot see
    a change to it.

    Raises:
        guards.TargetMismatch: HEAD is not ``expected``, or a file under ``SOURCE_PATHS`` is
            modified, staged, deleted or untracked, marked assume-unchanged or
            skip-worktree, or an extension module.
        subprocess.CalledProcessError: git failed.
    """
    head = git(root, "rev-parse", "--verify", "HEAD").strip()
    if head != expected:
        raise guards.TargetMismatch(
            f"The checkout is at {head}, not MEE_SOURCE_REVISION {expected}; the driver runs "
            "only the commit the experiment Runtime was deployed from"
        )
    changes = git(root, "status", "--porcelain", "--untracked-files=all", "--", *SOURCE_PATHS)
    refuse_listed(
        changes.splitlines(),
        "uncommitted or untracked files",
        f"the driver runs only a clean {expected}",
    )
    refuse_listed(
        hidden_files(root),
        "files marked assume-unchanged or skip-worktree",
        "git status cannot see a change to them; clear the bits with "
        "`git update-index --no-assume-unchanged --no-skip-worktree <path>`",
    )
    refuse_listed(
        extension_modules(root),
        "extension modules",
        "Python would import them ahead of the source of the same name; remove them",
    )
    return head


def refuse_listed(found: list[str], kind: str, advice: str) -> None:
    """Refuse when ``found`` names any file under ``SOURCE_PATHS``, quoting the first.

    Raises:
        guards.TargetMismatch: ``found`` is not empty.
    """
    if found:
        raise guards.TargetMismatch(
            f"{len(found)} {kind} under {', '.join(SOURCE_PATHS)} "
            f"(first: {found[0].strip()!r}); {advice}"
        )


def hidden_files(root: Path) -> list[str]:
    """Files under ``SOURCE_PATHS`` that git is told not to check for changes.

    ``git ls-files -v`` tags a file marked assume-unchanged with a lowercase letter and one
    marked skip-worktree with ``S``.
    """
    listed = git(root, "ls-files", "-v", "-z", "--", *SOURCE_PATHS).split("\0")
    return [entry[2:] for entry in listed if entry[:1].islower() or entry[:1] == "S"]


def extension_modules(root: Path) -> list[str]:
    """Every ``*.so`` and ``*.pyd`` file under ``SOURCE_PATHS``, ignored by git or not."""
    return sorted(
        path.relative_to(root).as_posix()
        for name in SOURCE_PATHS
        for path in (root / name).rglob("*")
        if path.suffix in EXTENSION_SUFFIXES
    )


def head_digest(root: Path, revision: str, relative: str) -> str | None:
    """The SHA-256 of a file's text at ``revision``, or None when git cannot show it.

    The text is decoded as the backend decodes the files it reads, so the digest is the one
    it reports for the same file.
    """
    try:
        text = git(root, "show", f"{revision}:{relative}")
    except subprocess.CalledProcessError:
        return None
    return hashlib.sha256(text.encode()).hexdigest()


def source_findings(
    head: str, lab: str, report: Mapping, reviewer: VerifiedReviewer, root: Path = ROOT
) -> tuple[dict, list[str]]:
    """What the checkout and the report show once the comparison has returned.

    ``worktree_clean`` is whether ``require_source`` still passes. ``skill_sha256_match``
    and ``rubric_sha256_match`` are whether the report's digests are those of the lab's
    skill and rubric at ``head``. ``reviewer_sha256_match`` is whether every judge loaded
    ``review.py`` as ``lock.json`` pins it.

    Returns:
        The findings and a refusal for each one that failed.
    """
    refusals = []
    try:
        require_source(head, root)
    except (guards.TargetMismatch, subprocess.CalledProcessError) as error:
        refusals.append(f"After the comparison: {error}")
    findings = {"worktree_clean": not refusals}
    for name, path in (("skill", SKILLS[lab]), ("rubric", RUBRICS[lab])):
        relative = path.relative_to(ROOT).as_posix()
        expected, reported = head_digest(root, head, relative), report.get(f"{name}_sha256")
        findings[f"{name}_sha256_match"] = reported == expected
        if reported != expected:
            refusals.append(
                f"The report's {name}_sha256 {reported!r} is not {relative} at {head}, {expected!r}"
            )
    findings["reviewer_sha256_match"] = not reviewer.refused
    if reviewer.refused:
        refusals.append(
            f"A judge loaded {REVIEWER} while its SHA-256 was not the one {LOCK} pins; "
            "those judge calls failed"
        )
    return findings, refusals


def require_runtime_revision(control, outputs: dict, expected: str) -> str:
    """The experiment Runtime's source revision, once it is READY and ``expected``.

    One read-only ``GetAgentRuntime`` of the Runtime ``RuntimeArn`` names, after
    ``require_outputs`` has proved that ARN the experiment's.

    Raises:
        guards.TargetMismatch: ``RuntimeId`` is not the ARN's Runtime, the read names
            another Runtime, its status is not READY, or its ``WORKSHOP_SOURCE_REVISION``
            is not ``expected``.
    """
    match = RUNTIME_ARN.fullmatch(outputs["RuntimeArn"])
    if match is None:
        raise guards.TargetMismatch("RuntimeArn is not an AgentCore Runtime ARN")
    guards.require_equal("RuntimeId", match[3], outputs.get("RuntimeId", ""))
    runtime = control.get_agent_runtime(agentRuntimeId=match[3])
    guards.require_equal("Runtime read", outputs["RuntimeArn"], runtime.get("agentRuntimeArn"))
    if runtime.get("status") != "READY":
        raise guards.TargetMismatch(
            f"The experiment Runtime is {runtime.get('status')!r}, not READY"
        )
    variables = runtime.get("environmentVariables") or {}
    revision: str = variables.get("WORKSHOP_SOURCE_REVISION", "")
    guards.require_equal("The Runtime's WORKSHOP_SOURCE_REVISION", expected, revision)
    return revision


def runtime_log_group(outputs: Mapping) -> str:
    """The experiment Runtime's log group, once ``runtime-outputs.json`` names the right one.

    Raises:
        guards.TargetMismatch: ``RuntimeLogGroup`` is not the group the Runtime template
            names for ``RuntimeId``.
    """
    expected = RUNTIME_LOG_GROUP.format(runtime_id=outputs["RuntimeId"])
    guards.require_equal("RuntimeLogGroup", expected, outputs.get("RuntimeLogGroup", ""))
    return expected


def read_recorded(control, ids: Mapping, label: str) -> dict:
    """One read-only Get of the resource ``discovery-ids.json`` records under ``label``.

    Raises:
        guards.TargetMismatch: The record holds no ID for it, or the service has no
            resource with that ID.
    """
    key, call, parameter, api = RECORDED[label]
    identifier = ids.get(key)
    if not isinstance(identifier, str) or not identifier:
        raise guards.TargetMismatch(f"discovery-ids.json records no {key}; {RESTART}")
    try:
        response: dict = getattr(control, call)(**{parameter: identifier})
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
            raise
        raise guards.TargetMismatch(
            f"{api} found no {label} {identifier}, which discovery-ids.json records as "
            f"ready; {RESTART}"
        ) from error
    return response


def require_evaluation_live(control, ids: Mapping, outputs: Mapping) -> None:
    """Refuse unless the echo evaluator and its online configuration still observe the Runtime.

    ``discovery-ids.json`` can outlive what it records: the HALT procedure disables the
    online configuration and leaves ``"ready": true``. So one read-only ``GetEvaluator``
    and one ``GetOnlineEvaluationConfig`` for the recorded IDs must show the evaluator
    ``ACTIVE``, and the configuration ``ACTIVE`` and ``ENABLED``, naming the record's
    ``results_log_group`` when its Get names a results log group at all. Its settings must
    still sample every session of the experiment service without filters, from exactly
    the experiment Runtime's group and ``aws/spans``, using the recorded echo evaluator.

    Raises:
        guards.TargetMismatch: A resource is missing or not in that state; the message says
            what to do.
    """
    log_group = runtime_log_group(outputs)
    evaluator = read_recorded(control, ids, "echo evaluator")
    if evaluator.get("status") != "ACTIVE":
        raise guards.TargetMismatch(
            f"The echo evaluator {ids['evaluator_id']} is {evaluator.get('status')!r}, not "
            f"ACTIVE; {RESTART}"
        )
    config = read_recorded(control, ids, "online configuration")
    require_config_observes(config, ids, log_group)


def require_config_observes(config: Mapping, ids: Mapping, log_group: str) -> None:
    """Refuse an online configuration that would not evaluate every Runtime session.

    Raises:
        guards.TargetMismatch: It is not ``ACTIVE`` and ``ENABLED``, it writes results to a
            log group other than the record's, or its source, rule or evaluator settings
            differ from discovery's request. A missing optional Get field is not compared.
    """
    identifier, status = ids["online_config_id"], config.get("status")
    if status != "ACTIVE":
        raise guards.TargetMismatch(
            f"The online configuration {identifier} is {status!r}, not ACTIVE; {RESTART}"
        )
    if config.get("executionStatus") != "ENABLED":
        raise guards.TargetMismatch(
            f"The online configuration {identifier} is {config.get('executionStatus')!r}, not "
            "ENABLED, so the incident would run unobserved. The HALT procedure disables it "
            "and leaves discovery-ids.json ready. Re-enable it (UpdateOnlineEvaluationConfig "
            "executionStatus=ENABLED) only after the maintainer has reviewed the HALT's cause "
            "and moved the file to quarantine/"
        )
    results = config.get("outputConfig", {}).get("cloudWatchConfig", {}).get("logGroupName")
    if results and results != ids.get("results_log_group"):
        raise guards.TargetMismatch(
            f"The online configuration {identifier} writes results to {results!r}, not "
            f"discovery-ids.json's results_log_group {ids.get('results_log_group')!r}; "
            f"{RESTART}"
        )
    sources = config.get("dataSourceConfig", {}).get("cloudWatchLogs", {}).get("logGroupNames")
    if log_group not in (sources or []):
        raise guards.TargetMismatch(
            f"The online configuration {identifier} reads {sources!r}, not the experiment "
            f"Runtime's log group {log_group!r} from runtime-outputs.json, so its sessions "
            f"would go unevaluated; {RESTART}"
        )
    wanted = {
        "services": [f"{deploy.RUNTIME_NAME}.DEFAULT"],
        "log groups": sorted([log_group, "aws/spans"]),
        "sampling percentage": 100.0,
        "filters": [],
        "evaluators": [ids["evaluator_id"]],
    }
    deploy.require_requested(
        deploy.ONLINE_CONFIG, dict(ids), wanted, deploy.online_config_settings(dict(config))
    )


class VerifiedReviewer:
    """The backend's reviewer loader for the driver: ``review.py`` only as ``lock.json`` pins it.

    The backend loads the reviewer from the working tree again for every judge call. This
    loader reads the file's bytes, refuses them unless their SHA-256 is the one the lock's
    ``artifacts`` map pins for ``REVIEWER``, and runs exactly those bytes, so no cached
    bytecode and no later edit reaches a judge. A refusal sets ``refused``; the backend
    records that judge call as failed.

    Raises:
        guards.TargetMismatch: On construction, the lock pins no digest for the reviewer.
    """

    def __init__(self, root: Path = ROOT) -> None:
        self.path = root / REVIEWER
        try:
            pinned = json.loads((root / LOCK).read_text())["artifacts"][REVIEWER]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise guards.TargetMismatch(f"{LOCK} pins no SHA-256 for {REVIEWER}") from error
        self.pinned: str = pinned
        self.refused = False

    def source(self) -> bytes:
        """The reviewer's bytes, once their SHA-256 is the pinned one.

        Raises:
            guards.TargetMismatch: The file's SHA-256 is another; ``refused`` is set.
        """
        source = self.path.read_bytes()
        found = hashlib.sha256(source).hexdigest()
        if found != self.pinned:
            self.refused = True
            raise guards.TargetMismatch(
                f"{REVIEWER} has SHA-256 {found}, not {self.pinned} as {LOCK} pins it; "
                "restore it to the locked revision"
            )
        return source

    def __call__(self) -> ModuleType:
        source = self.source()
        module = ModuleType("live_comparison_reviewer")
        module.__file__ = str(self.path)
        code = compile(source, str(self.path), "exec", dont_inherit=True)
        exec(code, module.__dict__)  # noqa: S102 - only the bytes lock.json pins
        return module


def state_after_comparison(ssm, instance: str, lab: str) -> dict:
    """The lab's state and current run, read again once the comparison has returned.

    A read that fails twice is recorded with its error and no state, not raised, so the
    comparison is still recorded and its run still stopped.
    """
    try:
        current = read_status(ssm, instance, lab)
    except Exception as error:
        return {"state": None, "run_id": None, "error": str(error)}
    return {"state": current.get("state"), "run_id": current.get("run_id")}


def incident_summary(
    lab: str, lane_run_id: str, job: dict, recorded: Mapping, refusals: list[str]
) -> dict:
    """Identity, digests and checks of one incident's comparison, without answers or reviews.

    ``lane_run_id`` is the driver's own run; ``report_lane_run_id`` is the run the
    comparison's report names, and ``lane_run_id_match`` whether the two are the same.
    ``recorded`` adds the provenance checked before the incident (``driver_revision``,
    ``runtime_source_revision``), the findings after it (``worktree_clean`` and the digest
    matches) and ``state_after_comparison``. ``refusals`` names every failed check: those
    passed in, a report naming another run, and a lane that is not still that run's
    established incident.
    """
    report = job["report"]
    reported = report["live"].get("lane_run_id")
    state = recorded.get("state_after_comparison")
    refused = list(refusals)
    if reported != lane_run_id:
        refused.append(
            f"The comparison's report names lane run {reported!r}, not the driver's {lane_run_id}"
        )
    if state != {"state": "incident", "run_id": lane_run_id}:
        refused.append(
            f"After the comparison the {lab} lane shows {state!r}, not {lane_run_id} in "
            "state incident"
        )
    keys = ("id", "arm", "status", "session_id", "trace_id", "answer_sha256")
    return {
        "lab": lab,
        "lane_run_id": lane_run_id,
        "report_lane_run_id": reported,
        "lane_run_id_match": reported == lane_run_id,
        "request_id": job["id"],
        **recorded,
        "refusals": refused,
        "first_arm": report["live"]["first_arm"],
        "rows": [{key: row.get(key) for key in keys} for row in report["rows"]],
    }


def record_incident(summary: dict, failure: Exception | None, folder: Path) -> Exception | None:
    """Append ``summary`` with its stop's outcome; return a failed write instead of raising.

    The summary is appended only once the stop has run, so no record claims an incident
    without saying whether its run was stopped.
    """
    summary["lane_stopped"] = failure is None
    summary["lane_stop_error"] = None if failure is None else str(failure)
    try:
        append_summary(summary, folder)
    except Exception as error:
        return error
    return None


def conclude(summary: dict, failure: Exception | None, write_error: Exception | None) -> None:
    """Raise what went wrong once the run is stopped, the stop's own failure first.

    Raises:
        Exception: The stop failed; each refusal and a failed write are notes on it.
        RuntimeError: A check failed; the message names every refusal.
        OSError: Only the write of ``incidents.jsonl`` failed.
    """
    notes = list(summary["refusals"])
    if write_error is not None:
        notes.append(f"Recording incidents.jsonl failed: {write_error}")
    if failure is not None:
        for note in notes:
            failure.add_note(note)
        raise failure
    if summary["refusals"]:
        raise RuntimeError("The incident is refused, its run stopped: " + "; ".join(notes))
    if write_error is not None:
        raise write_error


def settle_failure(
    error: BaseException, failure: Exception | None, summary: dict | None, folder: Path
) -> None:
    """Note on ``error`` what its cleanup left undone, recording a comparison that returned.

    ``failure`` is the cleanup's own failure. A summary exists when the comparison had
    returned and been checked, so it is recorded with the stop's outcome.
    """
    if failure is not None:
        error.add_note(f"Cleanup failed: {failure}")
    if summary is not None:
        write_error = record_incident(summary, failure, folder)
        if write_error is not None:
            error.add_note(f"Recording incidents.jsonl failed: {write_error}")


def append_summary(summary: dict, folder: Path) -> None:
    """Append one summary line to ``incidents.jsonl`` in ``folder``, readable by the owner only."""
    append_jsonl(summary, folder, "incidents.jsonl")


def append_jsonl(record: dict, folder: Path, name: str) -> None:
    """Append one line to ``name`` in ``folder``, readable by the owner only."""
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / name
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(descriptor, "a") as log:
        log.write(json.dumps(record, sort_keys=True) + "\n")
    path.chmod(0o600)


@dataclass
class EstablishedRun:
    """The second backend's lane-run resolver: the driver's run, once its incident is up.

    ``run_id`` is set only from the moment the driver has seen its own run establish the
    incident until the cleanup begins, and it is named for ``lab`` only; otherwise the
    resolver answers None, so a report never names a run the driver has not verified.
    """

    lab: str
    run_id: str | None = None

    def __call__(self, lab: str) -> str | None:
        return self.run_id if lab == self.lab else None


@dataclass
class Ownership:
    """What the driver can prove about the run its ``start`` created.

    ``owned`` is the run ID the lane printed for a successful ``start``. ``refused`` is set
    when the lane refused ``start`` because its pointer had moved, so no run was created.
    ``attempted`` is set once ``start`` was sent, at ``requested_at``.
    """

    requested_at: datetime | None = None
    attempted: bool = False
    refused: bool = False
    owned: str | None = None


def started_run(lab: str, stdout: str) -> str:
    """The one run ID of ``lab`` that a successful ``start`` printed.

    Raises:
        RuntimeError: The output holds no run ID of the lab, or more than one.
    """
    found = {m[0] for m in host_lane.RUN_ID.finditer(stdout) if m[0].startswith(f"{lab}-")}
    if len(found) != 1:
        raise RuntimeError(
            f"live {lab} start printed {len(found)} {lab} run IDs, not exactly one: "
            f"{stdout[-300:]!r}"
        )
    return found.pop()


def run_started_at(run_id: str) -> datetime:
    """The UTC second a run ID names, as the lane stamps it."""
    return datetime.strptime(run_id.split("-")[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=UTC)


def read_status(ssm, instance: str, lab: str) -> dict:
    """The lab's status, retried once after a failed read."""
    try:
        return host_lane.status(ssm, instance, lab)
    except Exception:
        return host_lane.status(ssm, instance, lab)


def inferred_run(ssm, instance: str, lab: str, before: str | None, since: datetime) -> str | None:
    """The run a failed ``start`` probably created, or None when it cannot be told from another.

    Two status reads, ``INFER_WAIT`` seconds apart, must both name the same run that is not
    ``before`` and whose ID timestamp is not earlier than ``since``, the second in which the
    driver sent ``start``. A foreign run created after the failed ``start`` and before the
    first read still passes; the README accepts that under the one-operator rule.
    """
    first = read_status(ssm, instance, lab)["run_id"]
    pause(INFER_WAIT)
    second = read_status(ssm, instance, lab)["run_id"]
    if second is None or second != first or second == before:
        return None
    return second if run_started_at(second) >= since else None


def stop_owned(ssm, instance: str, lab: str, run_id: str) -> None:
    """Stop ``run_id`` under ``--expected-run``, retrying where a retry can help.

    A refusal because another live command holds the lane's command lock (a survivor of a
    cancelled SSM command) is retried with backoff for ``STOP_BUSY_SECONDS``; any other
    failure is retried once.

    Raises:
        RuntimeError: The stop still failed; the message names the run ID so the operator
            can stop it by hand.
    """
    deadline = monotonic() + STOP_BUSY_SECONDS
    delay, retried = BUSY_BACKOFF_START, False
    while True:
        try:
            host_lane.run(ssm, instance, lab, "stop", expected_run=run_id)
            return
        except Exception as error:
            busy = LOCK_BUSY in str(error)
            if busy and monotonic() + delay <= deadline:
                pause(delay)
                delay = min(delay * 2, BUSY_BACKOFF_MAX)
            elif not busy and not retried:
                retried = True
            else:
                raise RuntimeError(
                    f"Could not stop {lab} run {run_id}; stop it by hand with "
                    f"`live {lab} stop --expected-run {run_id}`: {error}"
                ) from error


class SignalGate:
    """One handler for SIGTERM, SIGHUP and SIGINT for the driver's whole run.

    Until ``deferring`` is set, the first of them sets it and then raises, so the work stops
    and the cleanup begins: ``SystemExit(128 + number)`` for SIGTERM and SIGHUP,
    ``KeyboardInterrupt`` for SIGINT. Once ``deferring`` is set, a signal is only recorded,
    the first one kept, so a repeated signal cannot cut the settling of an abandoned command
    or the cleanup short. ``run_incident`` sets it as the last statement of its incident and
    the first of its failure path, and the failure path is itself covered by an outer
    handler, so no signal can skip the stop of a run that may exist. A signal that was
    ignored on entry (``nohup`` ignores SIGHUP) stays ignored.

    On the way out the previous handlers are restored. If a signal arrived, the requested
    exit status wins: the gate raises ``SystemExit(128 + number)`` for the first one. An
    exception leaving at that moment, other than that signal's own plain ``SystemExit``, is
    first printed to standard error with a note naming the signal.
    """

    def __init__(self) -> None:
        self.deferring = False
        self.received: int | None = None
        self.previous: dict[signal.Signals, Callable | int] = {}

    def handle(self, number: int, frame: object) -> None:
        if self.received is None:
            self.received = number
        if self.deferring:
            return
        self.deferring = True
        if number == signal.SIGINT:
            raise KeyboardInterrupt
        raise SystemExit(128 + number)

    def __enter__(self) -> SignalGate:
        for number in GATED_SIGNALS:
            handler = signal.getsignal(number)
            if handler is not None and handler != signal.SIG_IGN:
                self.previous[number] = handler
        for number in self.previous:
            signal.signal(number, self.handle)
        return self

    def __exit__(self, kind: object, error: BaseException | None, trace: object) -> None:
        for number, handler in self.previous.items():
            signal.signal(number, handler)
        if self.received is None:
            return
        status = 128 + self.received
        own = isinstance(error, SystemExit) and error.code == status
        if error is not None and not (own and not getattr(error, "__notes__", None)):
            name = signal.Signals(self.received).name
            error.add_note(f"{name} arrived; the driver exits with {status} after its cleanup")
            traceback.print_exception(error, file=sys.stderr)
        raise SystemExit(status) from error


def release(
    ssm, instance: str, lab: str, before: str | None, claim: Ownership, *, folder: Path
) -> None:
    """Stop the run the driver can prove it started, or infer it when ``start`` failed.

    Nothing is stopped when ``start`` was never sent or the lane refused it because its
    pointer had moved. A run inferred rather than proven is recorded in ``ownership.jsonl``;
    if that write fails the stop is still attempted, and the write error is raised afterwards
    or attached to the stop's own failure as a note.
    """
    if not claim.attempted or claim.refused or claim.requested_at is None:
        return
    run_id = claim.owned
    if run_id is None:
        run_id = inferred_run(ssm, instance, lab, before, claim.requested_at)
        if run_id is None:
            return
        record = {"lab": lab, "lane_run_id": run_id, "ownership": "inferred"}
        write_error = _record_ownership(record, folder)
    else:
        write_error = None
    try:
        stop_owned(ssm, instance, lab, run_id)
    except Exception as stop_error:
        if write_error:
            stop_error.add_note(f"Recording ownership.jsonl failed: {write_error}")
        raise
    if write_error:
        raise write_error


def _record_ownership(record: dict, folder: Path) -> Exception | None:
    """Append ``record`` to ``ownership.jsonl``; return the failure instead of raising it."""
    try:
        append_jsonl(record, folder, "ownership.jsonl")
    except Exception as error:
        return error
    return None


def start_incident(ssm, instance: str, lab: str, before: dict, claim: Ownership) -> str:
    """Send ``start`` over ``before``'s run and return the run ID it printed.

    Raises:
        RuntimeError: ``start`` failed, or printed no single run ID of the lab.
    """
    claim.requested_at = utcnow().replace(microsecond=0)
    claim.attempted = True
    expected = before["run_id"] or host_lane.NO_RUN
    try:
        out = host_lane.run(ssm, instance, lab, "start", expected_run=expected)
    except BaseException as error:
        claim.refused = RUN_CHANGED in str(error)
        raise
    claim.owned = started_run(lab, out)
    return claim.owned


def run_incident(
    ssm,
    instance: str,
    lab: str,
    compare: Callable[[], dict],
    folder: Path,
    *,
    established: EstablishedRun,
    provenance: Mapping,
    verify: Callable[[Mapping], tuple[dict, list[str]]],
    gate: SignalGate,
) -> tuple[dict, dict]:
    """Start and induce a fresh incident, compare once, stop only that run, and record it.

    The run to stop is the one ``start`` printed. Where ``start`` failed without the lane's
    "run changed" refusal, the run is inferred (see ``inferred_run``) and that is recorded.
    Once the comparison returns, ``verify`` checks the report and the checkout, and the
    lane's status is read again (``state_after_comparison``). The summary is appended to
    ``incidents.jsonl`` only after the stop, with its outcome; a failed check then refuses
    the incident. A cleanup failure never replaces the original exception; it is attached as
    a note. ``gate.deferring`` is set as the last statement of the incident and the first of
    its failure path, so the stop, retries included, runs to its end whenever a signal
    arrives (see ``SignalGate``).

    Args:
        ssm: The SSM client for the Code Editor host.
        instance: The host's instance ID.
        lab: ``midweek``, ``friday`` or ``superbowl``.
        compare: Runs the one-pair comparison and returns its finished job.
        folder: Where ``incidents.jsonl`` and ``ownership.jsonl`` are appended.
        established: The backend's resolver; it names the run from the established
            incident until the cleanup.
        provenance: The revisions checked before the incident, recorded in the summary.
        verify: Checks the report and the checkout after the comparison (``source_findings``).
        gate: The driver's installed ``SignalGate``.

    Returns:
        The incident summary and the comparison job.

    Raises:
        RuntimeError: The lab's current run is active or unreadable, so nothing was started;
            a lane step or the comparison failed; a check after the comparison failed
            (recorded first); or the final stop failed (recorded first, when the comparison
            had returned).
    """
    before = host_lane.status(ssm, instance, lab)
    if before["state"] not in ENDED:
        raise RuntimeError(
            f"The {lab} lane's current run {before['run_id']} is {before['state']}; the "
            "driver starts only where no run is active and never stops another run"
        )
    claim = Ownership()
    summary: dict | None = None

    def cleanup() -> Exception | None:
        established.run_id = None
        try:
            release(ssm, instance, lab, before["run_id"], claim, folder=folder)
        except Exception as failure:
            return failure
        return None

    try:
        try:
            run_id = start_incident(ssm, instance, lab, before, claim)
            host_lane.run(ssm, instance, lab, "inject", expected_run=run_id)
            host_lane.wait_for_incident(ssm, instance, lab, run_id)
            established.run_id = run_id
            job = compare()
            state = state_after_comparison(ssm, instance, lab)
            findings, refusals = verify(job["report"])
            recorded = {**provenance, **findings, "state_after_comparison": state}
            summary = incident_summary(lab, run_id, job, recorded, refusals)
            gate.deferring = True
        except BaseException:
            gate.deferring = True
            raise
    except BaseException as error:
        settle_failure(error, cleanup(), summary, folder)
        raise
    failure = cleanup()
    conclude(summary, failure, record_incident(summary, failure, folder))
    return summary, job


def sign_in(cognito, outputs: dict, client_secret: str, participant: dict) -> dict:
    """The test participant's Cognito tokens, from the admin password flow."""
    username, client = participant["username"], outputs["CognitoClientId"]
    tokens: dict = cognito.admin_initiate_auth(
        UserPoolId=outputs["UserPoolId"],
        ClientId=client,
        AuthFlow="ADMIN_USER_PASSWORD_AUTH",
        AuthParameters={
            "USERNAME": username,
            "PASSWORD": participant["password"],
            "SECRET_HASH": secret_hash(username, client, client_secret),
        },
    )["AuthenticationResult"]
    return tokens


def require_checkout_backend(module: ModuleType) -> None:
    """Refuse a backend imported from anywhere but this checkout, whose revision was checked.

    Raises:
        guards.TargetMismatch: The module's file is not under this checkout's ``backend/``.
    """
    path = Path(module.__file__ or "/").resolve()
    if not path.is_relative_to(ROOT / "backend"):
        raise guards.TargetMismatch(
            f"{module.__name__} is imported from {path}, not from this checkout's backend/, "
            "whose revision the driver checked"
        )


async def open_backend(
    outputs: dict,
    client_secret: str,
    lane_runs: Callable[[str], str | None],
    reviewer: VerifiedReviewer,
):
    """Construct and initialize the second backend for the experiment Runtime.

    Its settings are in the environment before ``LiveComparisons`` is constructed, because
    the constructor reads them. ``lane_runs`` replaces the participant-workspace lookup, so a
    report names the run on the host. ``review.py`` must match ``lock.json`` now, and the
    backend's ``read_reviewer`` becomes ``reviewer``, so every judge call checks it again.
    The service is closed on any failure here.

    Raises:
        guards.TargetMismatch: The backend is not this checkout's, or ``review.py`` is not
            the locked reviewer.
        RuntimeError: ``initialize`` left the service not ready.
    """
    os.environ.update(backend_environment(outputs, client_secret))
    live: Any = importlib.import_module("workshop_backend.live_comparison")
    require_checkout_backend(live)
    reviewer.source()
    live.read_reviewer = reviewer
    service = live.LiveComparisons(lane_runs=lane_runs)
    try:
        await service.initialize()
        if not service.ready:
            raise RuntimeError("The second backend is not ready for the experiment Runtime")
    except BaseException:
        await service.close()
        raise
    return service


async def compare(service, lab: str, tokens: dict, outputs: dict) -> dict:
    """One one-pair comparison on the initialized backend, as the tokens' participant."""
    live = importlib.import_module("workshop_backend.live_comparison")
    auth = importlib.import_module("workshop_backend.agentcore_auth")
    subject = auth.access_subject(
        tokens["AccessToken"], outputs["CognitoIssuer"], outputs["CognitoClientId"]
    )
    client_id = f"auth:cognito:{subject}"
    owner = "client:" + hashlib.sha256(client_id.encode()).hexdigest()
    request = live.ComparisonRequest(
        request_id=uuid4(), scenario=lab, skill=SKILLS[lab].read_text(), pairs=1
    )
    await service.start(request, owner, client_id, tokens["AccessToken"], tokens["RefreshToken"])
    run_id = str(request.request_id)
    task = service.tasks.get(run_id)
    if task is not None:
        await task
    job: dict = service.jobs[run_id]
    return job


def require_discovery_ready(state: Path) -> dict:
    """The discovery record, once ``deploy.py discovery`` has recorded ``"ready": true``.

    The deploy script writes ``"ready": true`` only once the echo evaluator is ACTIVE and its
    online configuration is ACTIVE and ENABLED. The record can outlive that state, so
    ``require_evaluation_live`` reads both resources again before the incident.

    Raises:
        guards.TargetMismatch: ``discovery-ids.json`` is missing, unreadable, not a JSON
            object, or its ``ready`` is anything but ``true``.
    """
    path = state / "discovery-ids.json"
    advice = "run `deploy.py discovery` until it records it before driving an incident"
    try:
        record = json.loads(path.read_text())
    except FileNotFoundError:
        raise guards.TargetMismatch(
            f'{path} does not exist, so no "ready": true; {advice}'
        ) from None
    except (OSError, ValueError) as error:
        raise guards.TargetMismatch(f"{path} is not readable JSON ({error}); {advice}") from error
    if not isinstance(record, dict) or record.get("ready") is not True:
        raise guards.TargetMismatch(
            f'{path} does not record "ready": true, so the evaluator and the online '
            f"configuration are not both ready; {advice}"
        )
    return record


def read_state(name: str) -> dict:
    value: dict = json.loads((STATE / name).read_text())
    return value


def experiment(lab: str, session, gate: SignalGate) -> tuple[dict, dict]:
    """Check every target, prepare the participant and the backend, then run one incident.

    Nothing reaches the host before these pass: the settings; the checkout's revision and
    cleanliness; the account; the outputs; the experiment Runtime's state and revision; the
    echo evaluator and its online configuration; the lane host; the sign-in; the backend's
    readiness; the reviewer's locked digest; and the checkout once more, now that the
    backend is imported. The comparison signs in again, because the access tokens last 30
    minutes and the lane's start, inject and wait can take longer.

    Returns:
        The incident summary and the comparison job.
    """
    guards.require_region(session.region_name)
    settings = required_settings(os.environ)
    head = require_source(settings["revision"])
    caller = session.client("sts").get_caller_identity()["Account"]
    guards.require_account(settings["account"], caller)
    outputs = read_state("runtime-outputs.json")
    require_outputs(outputs, settings["protected"], settings["account"])
    control = session.client("bedrock-agentcore-control")
    provenance = {
        "driver_revision": head,
        "runtime_source_revision": require_runtime_revision(control, outputs, head),
    }
    require_evaluation_live(control, require_discovery_ready(STATE), outputs)
    require_lane_host(
        session.client("ec2"), session.client("rds"), settings["instance"], settings["cluster"]
    )
    participant = read_state("participant.json")
    cognito = session.client("cognito-idp")
    client_secret = cognito.describe_user_pool_client(
        UserPoolId=outputs["UserPoolId"], ClientId=outputs["CognitoClientId"]
    )["UserPoolClient"]["ClientSecret"]
    sign_in(cognito, outputs, client_secret, participant)
    established, reviewer = EstablishedRun(lab), VerifiedReviewer()
    with asyncio.Runner() as runner:
        service = runner.run(open_backend(outputs, client_secret, established, reviewer))

        def comparison() -> dict:
            tokens = sign_in(cognito, outputs, client_secret, participant)
            return runner.run(compare(service, lab, tokens, outputs))

        try:
            require_source(head)
            return run_incident(
                session.client("ssm"),
                settings["instance"],
                lab,
                comparison,
                STATE / "phase0",
                established=established,
                provenance=provenance,
                verify=lambda report: source_findings(head, lab, report, reviewer),
                gate=gate,
            )
        finally:
            runner.run(service.close())


def main() -> int:
    guards.require_no_halt(STATE / "phase0")
    require_discovery_ready(STATE)
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("lab", choices=host_lane.LABS)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mee-drive-pycache-") as cache, SignalGate() as gate:
        sys.pycache_prefix = cache
        summary, job = experiment(args.lab, boto3.Session(), gate)
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0 if job["status"] == "COMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
