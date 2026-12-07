"""Deploy the managed evaluation experiment's isolated resources, one guarded step at a time.

Every subcommand checks the caller's account, the region and the exact rehearsal resources
it reads before changing anything, and it changes only resources named ``dat432-mee-*``,
``agenteats_mee*`` or ``mee_*``. The rehearsal Runtime, its role and the agent role's Cedar
statements are read, never written. Run from the repository root with ``.env`` and
``.local/managed-evaluation/experiment.env`` exported.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import sys
import tempfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import boto3
from botocore.client import BaseClient
from botocore.exceptions import ClientError

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import cedar_statements  # noqa: E402
import discovery_stack  # noqa: E402
import guards  # noqa: E402

diagnostics_policies = cedar_statements.diagnostics_policies

STATE = ROOT / ".local/managed-evaluation"
STACKS = {
    "archive": "dat432-mee-archive",
    "runtime": "dat432-mee-runtime",
    "cedar": "dat432-mee-cedar",
    "discovery": "dat432-mee-discovery",
}
RUNTIME_NAME = "agenteats_mee"
PARTICIPANT = "mee-participant"
EVALUATOR_NAME = "mee_echo"
ONLINE_CONFIG_NAME = "mee_echo_online"
#: The characters an IAM role ARN may carry after ``role/``, as the templates allow them.
ROLE_PATH = "[A-Za-z0-9+=,.@_/-]+"
ASSUMED_ROLE = r"arn:aws:sts::\d{12}:assumed-role/([A-Za-z0-9+=,.@_-]+)/[^/]+"
SETTINGS = (
    "EXPECTED_AWS_ACCOUNT_ID",
    "PROTECTED_RUNTIME_ID",
    "MEE_GATEWAY_ARN",
    "MEE_GATEWAY_URL",
    "MEE_POLICY_ENGINE_ID",
    "MEE_CLUSTER_ARN",
    "MEE_WRITER_INSTANCE_ID",
    "MEE_READER_SECRET_ARN",
    "MEE_DATABASE_NAME",
    "MEE_DATABASE_IDENTIFIERS",
    "MEE_PROXY_NAME",
    "MEE_AGENT_ROLE_NAME",
    "MEE_MAINTAINER_ROLE_ARN",
    "MEE_SOURCE_REVISION",
    "MEE_HOST_INSTANCE_ID",
)
#: Settings that are ARNs in the rehearsal account and region.
ARN_SETTINGS = (
    "MEE_GATEWAY_ARN",
    "MEE_CLUSTER_ARN",
    "MEE_READER_SECRET_ARN",
)


class UnprovenDeployment(RuntimeError):
    """A stack was deployed, but its result is not the proven one; it must be inspected."""


def settings() -> dict[str, str]:
    """Every required setting from the environment; exits naming any that is missing."""
    missing = [name for name in SETTINGS if not os.environ.get(name)]
    if missing:
        raise SystemExit(f"Missing settings: {', '.join(missing)}")
    return {name: os.environ[name] for name in SETTINGS}


def write_private(path: Path, text: str) -> None:
    """Write ``text`` to ``path`` atomically, so the file is never readable by anyone else.

    The text goes to a temporary file that ``mkstemp`` creates 0600 in the same folder. It
    is flushed to disk and then renamed over ``path``, so a reader sees the old file or the
    new one, never part of one, and a failed write leaves the old file as it was.
    """
    descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(descriptor, "w") as handle:
            handle.write(text if text.endswith("\n") else text + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def write_state(name: str, value: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    write_private(STATE / name, json.dumps(value, indent=1, sort_keys=True, default=str))


def read_state(name: str) -> dict:
    value: dict = json.loads((STATE / name).read_text())
    return value


def connect(values: dict[str, str]) -> boto3.Session:
    """A session whose region and caller account are the expected ones."""
    session = boto3.Session()
    guards.require_region(session.region_name)
    identity = session.client("sts").get_caller_identity()
    guards.require_account(values["EXPECTED_AWS_ACCOUNT_ID"], identity["Account"])
    require_maintainer_role(session, values["MEE_MAINTAINER_ROLE_ARN"], identity["Arn"])
    return session


def require_maintainer_role(session: boto3.Session, expected: str, caller_arn: str) -> None:
    """Refuse any caller that is not an assumed session of the maintainer role.

    The archive bucket denies everyone but that exact role, so a different caller would
    deploy a bucket it cannot read. The role's own ARN, which carries any path, comes from
    IAM, because an assumed-role ARN omits the path.

    Raises:
        guards.TargetMismatch: The caller is not an assumed role, or not the named role.
    """
    match = re.fullmatch(ASSUMED_ROLE, caller_arn)
    if not match:
        raise guards.TargetMismatch(f"Caller {caller_arn!r} is not an assumed-role session")
    role = session.client("iam").get_role(RoleName=match.group(1))["Role"]["Arn"]
    guards.require_equal("MEE_MAINTAINER_ROLE_ARN", expected, role)


def require_arn_scope(name: str, arn: str, account: str) -> None:
    """Refuse an ARN that is not in the expected account and the stack's region."""
    parts = arn.split(":")
    if len(parts) < 6 or parts[3] != guards.REGION or parts[4] != account:
        raise guards.TargetMismatch(f"{name} is not in account {account} and {guards.REGION}")


def check_rehearsal_targets(values: dict[str, str], runtime: dict, gateway: dict) -> None:
    """Refuse unless the named targets are exactly the rehearsal Runtime's and Gateway's.

    Raises:
        guards.TargetMismatch: A setting differs from what the live Runtime or Gateway reports.
    """
    account = values["EXPECTED_AWS_ACCOUNT_ID"]
    for name in ARN_SETTINGS:
        require_arn_scope(name, values[name], account)
    maintainer = rf"arn:aws:iam::{re.escape(account)}:role/{ROLE_PATH}"
    if not re.fullmatch(maintainer, values["MEE_MAINTAINER_ROLE_ARN"]):
        raise guards.TargetMismatch(f"MEE_MAINTAINER_ROLE_ARN is not a role in account {account}")
    identifiers = values["MEE_DATABASE_IDENTIFIERS"].split(",")
    for name, member in (
        ("MEE_WRITER_INSTANCE_ID", values["MEE_WRITER_INSTANCE_ID"]),
        ("MEE_CLUSTER_ARN", values["MEE_CLUSTER_ARN"].rsplit(":", 1)[-1]),
    ):
        if member not in identifiers:
            raise guards.TargetMismatch(f"{name} is not among MEE_DATABASE_IDENTIFIERS")
    env = runtime.get("environmentVariables", {})
    pairs = (
        ("MEE_GATEWAY_URL", "AGENTEATS_GATEWAY_URL"),
        ("MEE_CLUSTER_ARN", "AURORA_CLUSTER_ARN"),
        ("MEE_WRITER_INSTANCE_ID", "APG_DB_INSTANCE_ID"),
        ("MEE_READER_SECRET_ARN", "APG_SECRET_ARN"),
        ("MEE_DATABASE_NAME", "APG_DATABASES"),
    )
    for setting, variable in pairs:
        guards.require_equal(setting, values[setting], env.get(variable, ""))
    guards.require_equal(
        "MEE_GATEWAY_ARN", values["MEE_GATEWAY_ARN"], gateway.get("gatewayArn", "")
    )
    role = runtime["roleArn"]
    if role.split(":")[4:5] != [account]:
        raise guards.TargetMismatch(f"The rehearsal Runtime's role is not in account {account}")
    guards.require_equal(
        "MEE_AGENT_ROLE_NAME", values["MEE_AGENT_ROLE_NAME"], role.rsplit("/", 1)[-1]
    )
    engine = gateway["policyEngineConfiguration"]
    guards.require_equal(
        "MEE_POLICY_ENGINE_ID", values["MEE_POLICY_ENGINE_ID"], engine["arn"].rsplit("/", 1)[-1]
    )
    guards.require_equal("policy enforcement mode", "ENFORCE", engine["mode"])


def check(session: boto3.Session, values: dict[str, str]) -> None:
    """Read-only: confirm every rehearsal target the experiment names."""
    control = session.client("bedrock-agentcore-control")
    runtime = control.get_agent_runtime(agentRuntimeId=values["PROTECTED_RUNTIME_ID"])
    gateway = control.get_gateway(gatewayIdentifier=values["MEE_GATEWAY_ARN"].rsplit("/", 1)[-1])
    check_rehearsal_targets(values, runtime, gateway)


def is_validation_error(error, text: str) -> bool:
    """Whether ``error`` is CloudFormation's ``ValidationError`` with ``text`` in its message."""
    details = error.response.get("Error", {})
    return details.get("Code") == "ValidationError" and text in details.get("Message", "")


def deploy_stack(cfn, name: str, template: str, parameters: dict[str, str]) -> dict[str, str]:
    """Create or update one experiment stack and return its outputs.

    A failed create deletes the stack. An update with nothing to change is not an error.

    Raises:
        guards.TargetMismatch: ``name`` is not an experiment stack.
        botocore.exceptions.ClientError: Any other CloudFormation error.
    """
    guards.require_experiment_name(name)
    arguments = {
        "StackName": name,
        "TemplateBody": template,
        "Parameters": [{"ParameterKey": k, "ParameterValue": v} for k, v in parameters.items()],
        "Capabilities": ["CAPABILITY_IAM", "CAPABILITY_NAMED_IAM"],
        "Tags": [
            {"Key": "Project", "Value": "dat432"},
            {"Key": "Purpose", "Value": "managed-evaluation-experiment"},
        ],
    }
    try:
        cfn.describe_stacks(StackName=name)
        exists = True
    except cfn.exceptions.ClientError as error:
        if not is_validation_error(error, "does not exist"):
            raise
        exists = False
    if not exists:
        cfn.create_stack(**arguments, OnFailure="DELETE")
        cfn.get_waiter("stack_create_complete").wait(StackName=name)
    else:
        try:
            cfn.update_stack(**arguments)
        except cfn.exceptions.ClientError as error:
            if not is_validation_error(error, "No updates are to be performed"):
                raise
        else:
            cfn.get_waiter("stack_update_complete").wait(StackName=name)
    stack = cfn.describe_stacks(StackName=name)["Stacks"][0]
    return {output["OutputKey"]: output["OutputValue"] for output in stack.get("Outputs", [])}


def runtime_parameters(
    values: dict[str, str], image_uri: str, *, preflight_minutes: int, now: datetime
) -> dict[str, str]:
    """The runtime stack's parameters, refusing any image but the experiment's own digest.

    Raises:
        guards.TargetMismatch: The image is not a digest in the experiment repository, or the
            preflight window is outside 1 to 120 minutes.
    """
    if image_uri:
        guards.require_not_protected(image_uri, values["PROTECTED_RUNTIME_ID"])
        repository = (
            f"{values['EXPECTED_AWS_ACCOUNT_ID']}.dkr.ecr.{guards.REGION}.amazonaws.com/"
            f"{STACKS['runtime']}/dba-agent@sha256:"
        )
        if not re.fullmatch(re.escape(repository) + "[0-9a-f]{64}", image_uri):
            raise guards.TargetMismatch(
                f"{image_uri!r} is not a digest in the experiment repository"
            )
    until = ""
    if preflight_minutes:
        if not 1 <= preflight_minutes <= 120:
            raise guards.TargetMismatch("The preflight window must be 1 to 120 minutes")
        until = (now + timedelta(minutes=preflight_minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "ClusterArn": values["MEE_CLUSTER_ARN"],
        "WriterInstanceId": values["MEE_WRITER_INSTANCE_ID"],
        "ReaderSecretArn": values["MEE_READER_SECRET_ARN"],
        "DatabaseName": values["MEE_DATABASE_NAME"],
        "RuntimeName": RUNTIME_NAME,
        "ImageUri": image_uri,
        "GatewayArn": values["MEE_GATEWAY_ARN"],
        "GatewayUrl": values["MEE_GATEWAY_URL"],
        "SourceRevision": values["MEE_SOURCE_REVISION"],
        "PreflightPrincipalArn": values["MEE_MAINTAINER_ROLE_ARN"] if until else "",
        "PreflightUntil": until,
    }


def rendered(values: dict[str, str], role_name: str) -> dict[str, str]:
    """The diagnostics permits and the executor forbid for the principal ``role_name``."""
    account = values["EXPECTED_AWS_ACCOUNT_ID"]
    statements: dict[str, str] = diagnostics_policies.render_statements(
        values["MEE_GATEWAY_ARN"],
        f"arn:aws:sts::{account}:assumed-role/{role_name}",
        region=guards.REGION,
        database_identifiers=tuple(values["MEE_DATABASE_IDENTIFIERS"].split(",")),
        proxy_name=values["MEE_PROXY_NAME"],
    )
    return statements


def statement_counts(live: dict[str, str], mirrored: dict[str, str]) -> dict[str, int]:
    """Every statement on the engine, and the agent statements ``require_mirror`` proved."""
    return {"engine_statements": len(live), "mirrored_agent_statements": len(mirrored)}


def statement_record(live: dict[str, str], mirrored: dict[str, str]) -> dict:
    """The agent digest and statement counts, as the before and after state files hold them."""
    return {
        "sha256": cedar_statements.agent_digest(live),
        **statement_counts(live, mirrored),
        "taken_at": datetime.now(UTC).isoformat(),
    }


#: Placeholders for names that exist only after deployment; the package shows their shape.
PENDING_ROLE = "dat432-mee-runtime-RuntimeRole-PENDING"
PENDING_BUCKET = "dat432-mee-archive-pending"
PENDING_KEY = "arn:aws:kms:us-east-1:000000000000:key/pending"


def package(control, values: dict[str, str], folder: Path) -> dict:
    """Write everything the go decision needs, changing nothing in AWS.

    The folder holds the three templates, the runtime parameters and the experiment's
    Cedar template, rendered with placeholder names where a name exists only after
    deployment. Building it also checks, read-only, that the renderer reproduces the
    agent role's live statements.

    Raises:
        cedar_statements.StatementDrift: The live agent statements differ from the renderer's.
    """
    engine = values["MEE_POLICY_ENGINE_ID"]
    live = cedar_statements.live_statements(control, engine)
    mirrored = rendered(values, values["MEE_AGENT_ROLE_NAME"])
    cedar_statements.require_mirror(mirrored, live)
    parameters = runtime_parameters(values, "", preflight_minutes=0, now=datetime.now(UTC))
    discovery_template = discovery_stack.template(
        archive_bucket=PENDING_BUCKET, archive_key_arn=PENDING_KEY, logs_key_arn=PENDING_KEY
    )
    cedar_template = cedar_statements.policy_template(rendered(values, PENDING_ROLE), engine)
    files = {
        "experiment-runtime.yaml": (HERE / "experiment-runtime.yaml").read_text(),
        "archive.yaml": (HERE / "archive.yaml").read_text(),
        "discovery-template.json": json.dumps(discovery_template, indent=1, sort_keys=True),
        "cedar-template.json": json.dumps(cedar_template, indent=1, sort_keys=True),
        "runtime-parameters.json": json.dumps(parameters, indent=1, sort_keys=True),
    }
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    for name, text in files.items():
        write_private(folder / name, text)
    return {
        "files": sorted(files),
        **statement_counts(live, mirrored),
        "agent_statements_sha256": cedar_statements.agent_digest(live),
        "experiment_statements": len(cedar_template["Resources"]),
        "mirror": "the renderer reproduces every agent statement on the engine",
    }


def cedar(session: boto3.Session, values: dict[str, str]) -> dict[str, str]:
    """Mirror the agent role's statements for the experiment role, proving nothing else moved.

    Raises:
        cedar_statements.StatementDrift: Before any change, the renderer does not reproduce
            the agent statements, or experiment statements already exist.
        guards.TargetMismatch: Before any change, the recorded role is not the experiment
            Runtime stack's.
        UnprovenDeployment: After the stack deployed, the experiment statements are not the
            rendered set or the agent statements changed. ``agent-statements-after.json``
            records the engine's state, and the stack must be inspected and deleted.
    """
    control = session.client("bedrock-agentcore-control")
    engine = values["MEE_POLICY_ENGINE_ID"]
    live = cedar_statements.live_statements(control, engine)
    mirrored = rendered(values, values["MEE_AGENT_ROLE_NAME"])
    cedar_statements.require_mirror(mirrored, live)
    cedar_statements.require_no_experiment_statements(live)
    role = read_state("runtime-outputs.json")["RuntimeRoleName"]
    prefix, separator, _ = role.partition("-RuntimeRole-")
    if not separator or prefix != STACKS["runtime"]:
        raise guards.TargetMismatch(f"{role!r} is not the experiment Runtime stack's role")
    before = statement_record(live, mirrored)
    write_state("agent-statements-before.json", before)
    experiment_statements = rendered(values, role)
    template = cedar_statements.policy_template(experiment_statements, engine)
    outputs = deploy_stack(
        session.client("cloudformation"), STACKS["cedar"], json.dumps(template), {}
    )
    deployed = cedar_statements.live_statements(control, engine)
    try:
        cedar_statements.require_deployed(deployed, experiment_statements)
        guards.require_equal(
            "agent statements digest", before["sha256"], cedar_statements.agent_digest(deployed)
        )
    except (cedar_statements.StatementDrift, guards.TargetMismatch) as error:
        write_state("agent-statements-after.json", statement_record(deployed, mirrored))
        raise UnprovenDeployment(
            f"{error}. The engine's statements after the deploy are in "
            f"agent-statements-after.json; inspect the stack {STACKS['cedar']}, delete it, "
            "and only then rerun cedar"
        ) from error
    return outputs


def participant(session: boto3.Session) -> None:
    """Create or reset the experiment pool's one test participant; keep its password local."""
    pool = read_state("runtime-outputs.json")["UserPoolId"]
    cognito = session.client("cognito-idp")
    name = cognito.describe_user_pool(UserPoolId=pool)["UserPool"]["Name"]
    guards.require_equal("User pool name", guards.USER_POOL_NAME, name)
    password = secrets.token_urlsafe(24) + "Aa1!"
    try:
        cognito.admin_create_user(UserPoolId=pool, Username=PARTICIPANT, MessageAction="SUPPRESS")
    except cognito.exceptions.UsernameExistsException:
        pass
    cognito.admin_set_user_password(
        UserPoolId=pool, Username=PARTICIPANT, Password=password, Permanent=True
    )
    write_state("participant.json", {"username": PARTICIPANT, "password": password})


#: The discovery record. ``"ready": true`` appears only once both resources are ready.
IDS = "discovery-ids.json"
#: How often, and for how long, ``discovery`` reads a new resource's status.
POLL_SECONDS = 10
READY_DEADLINE_SECONDS = 600
#: Statuses from which a resource cannot become ``ACTIVE`` on its own.
EVALUATOR_FAILED = frozenset({"CREATE_FAILED", "UPDATE_FAILED", "DELETING"})
ONLINE_CONFIG_FAILED = EVALUATOR_FAILED | {"ERROR"}


@dataclass(frozen=True)
class EvaluationResource:
    """How ``discovery`` names, lists, reads, records and deletes one of its two resources.

    ``optional`` names the settings that the Get output may omit, as the service model marks
    them; ``require_requested`` compares each one only when the response carries it.
    """

    key: str
    name: str
    label: str
    list_call: str
    items: str
    name_field: str
    id_field: str
    get_call: str
    list_api: str
    delete_api: str
    optional: frozenset[str]


EVALUATOR = EvaluationResource(
    key="evaluator",
    name=EVALUATOR_NAME,
    label="echo evaluator",
    list_call="list_evaluators",
    items="evaluators",
    name_field="evaluatorName",
    id_field="evaluatorId",
    get_call="get_evaluator",
    list_api="ListEvaluators",
    delete_api="DeleteEvaluator",
    optional=frozenset({"description", "lambda timeout"}),
)
ONLINE_CONFIG = EvaluationResource(
    key="online_config",
    name=ONLINE_CONFIG_NAME,
    label="online configuration",
    list_call="list_online_evaluation_configs",
    items="onlineEvaluationConfigs",
    name_field="onlineEvaluationConfigName",
    id_field="onlineEvaluationConfigId",
    get_call="get_online_evaluation_config",
    list_api="ListOnlineEvaluationConfigs",
    delete_api="DeleteOnlineEvaluationConfig",
    optional=frozenset({"description", "evaluators", "execution role"}),
)


def teardown(ids: dict) -> str:
    """The steps that remove what ``ids`` records, the online configuration first.

    An evaluator that an enabled online configuration references is locked, so the
    evaluator is deleted last. An intent without an ID may be a create whose response was
    lost, so its step lists the exact name and deletes what is listed, and the record is
    removed only once that name is no longer listed. No client token is ever named.
    """
    steps: list[str] = []
    unresolved: list[str] = []
    for resource in (ONLINE_CONFIG, EVALUATOR):
        identifier = ids.get(f"{resource.key}_id")
        if identifier:
            steps.append(f"{resource.delete_api} {identifier}")
        elif ids.get(f"{resource.key}_client_token"):
            unresolved.append(resource.name)
            steps.append(
                f"{resource.list_api} for the exact name {resource.name}, which {IDS} holds "
                f"as an intent with no ID, and {resource.delete_api} any it lists"
            )
    removal = f"remove {IDS}"
    if unresolved:
        removal = f"once no {' or '.join(unresolved)} is listed, {removal}"
    return ", then ".join([*steps, removal])


def discovery_record() -> dict:
    """The saved discovery record to resume, or a new one.

    Raises:
        UnprovenDeployment: The record is not a JSON object, so the IDs and client tokens
            it held are unknown; the message names the file and the recovery.
        guards.TargetMismatch: The record says both resources are ready; the message names
            the deletes, in order, that must come before recreating them.
    """
    path = STATE / IDS
    if not path.exists():
        return {"ready": False}
    try:
        ids = json.loads(path.read_text())
        if not isinstance(ids, dict):
            raise ValueError("the record is not a JSON object")
    except ValueError as error:
        raise UnprovenDeployment(
            f"{path} is not a readable JSON object, so the IDs and client tokens it held are "
            "unknown. Keep the file and repair it by hand if you can. Otherwise run "
            f"{ONLINE_CONFIG.list_api} and {EVALUATOR.list_api} for the exact names "
            f"{ONLINE_CONFIG.name} and {EVALUATOR.name}, run {ONLINE_CONFIG.delete_api} and "
            f"then {EVALUATOR.delete_api} on what they list, move the file out of {STATE}, "
            "and rerun discovery"
        ) from error
    if ids.get("ready"):
        raise guards.TargetMismatch(
            f"{IDS} records the echo evaluator {ids.get('evaluator_id')} and online "
            f"configuration {ids.get('online_config_id')} as ready; to recreate them: "
            f"{teardown(ids)}, then rerun discovery"
        )
    return ids | {"ready": False}


def named(control: BaseClient, resource: EvaluationResource) -> list[dict]:
    """Every listed resource named exactly ``resource.name``, across all pages."""
    found: list[dict] = []
    arguments: dict[str, str] = {}
    while True:
        page = getattr(control, resource.list_call)(**arguments)
        found += [
            item for item in page[resource.items] if item[resource.name_field] == resource.name
        ]
        if not page.get("nextToken"):
            return found
        arguments = {"nextToken": page["nextToken"]}


def reconcile(control: BaseClient, ids: dict, resource: EvaluationResource) -> None:
    """Resolve an intent saved without an ID: adopt the one resource with the exact name.

    A create whose response was lost leaves its intent and no ID. If the create landed, the
    listed resource named exactly ``resource.name`` is it, and its ID is recorded. If none
    is listed, the intent stays, and ``create_once`` retries under the same client token.

    Raises:
        guards.TargetMismatch: More than one resource carries the name; nothing is recorded.
    """
    key = resource.key
    if ids.get(f"{key}_id") or not ids.get(f"{key}_client_token"):
        return
    matches = named(control, resource)
    if len(matches) > 1:
        found = ", ".join(sorted(item[resource.id_field] for item in matches))
        raise guards.TargetMismatch(
            f"{len(matches)} resources are named {resource.name} ({found}); discovery adopts "
            "only one. Inspect them before any retry or delete, and delete an online "
            "configuration before the evaluator it references"
        )
    if matches:
        ids[f"{key}_id"] = matches[0][resource.id_field]
        write_state(IDS, ids)


def create_once(ids: dict, resource: EvaluationResource, create: Callable[[str], dict]) -> None:
    """Create ``resource`` under a saved intent, unless ``ids`` already records its ID.

    The intent (name, client token, request time) is written before the call, so a lost
    response leaves a token for ``reconcile``. An intent that reconciliation found nothing
    for is retried under its own token, which the service treats as the same request. The
    ID is saved with the results log group the response names, if any (only
    ``CreateOnlineEvaluationConfig`` returns one), in one write.

    Raises:
        UnprovenDeployment: The create raised ``ConflictException``; the intent stays, and a
            rerun reconciles it.
    """
    key = resource.key
    if ids.get(f"{key}_id"):
        return
    if not ids.get(f"{key}_client_token"):
        ids.update(
            {
                f"{key}_name": resource.name,
                f"{key}_client_token": str(uuid.uuid4()),
                f"{key}_requested_at": datetime.now(UTC).isoformat(),
            }
        )
        write_state(IDS, ids)
    try:
        created = create(ids[f"{key}_client_token"])
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ConflictException":
            raise
        raise UnprovenDeployment(
            f"Creating the {resource.label} {resource.name} raised ConflictException, so a "
            f"resource may already carry the name; {IDS} keeps this request's intent. Rerun "
            f"discovery: it lists {resource.name}, adopts the one resource with that exact "
            "name and checks its settings against this run's request"
        ) from error
    ids[f"{key}_id"] = created[resource.id_field]
    log_group = results_log_group(created)
    if log_group:
        ids["created_results_log_group"] = log_group
    write_state(IDS, ids)


def get_recorded(control: BaseClient, ids: dict, resource: EvaluationResource) -> dict:
    """Read the resource whose ID ``ids`` records.

    Raises:
        UnprovenDeployment: The service reports no resource with that ID; the message says
            how to retry and how to remove what remains.
    """
    identifier = ids[f"{resource.key}_id"]
    try:
        response: dict = getattr(control, resource.get_call)(**{resource.id_field: identifier})
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") != "ResourceNotFoundException":
            raise
        remaining = {key: value for key, value in ids.items() if not key.startswith(resource.key)}
        raise UnprovenDeployment(
            f"{IDS} records the {resource.label} {identifier}, but reading it raised "
            "ResourceNotFoundException. If it was created moments ago, rerun discovery to "
            "read it again. Otherwise it was deleted outside discovery; to start over: "
            f"{teardown(remaining)}, then rerun discovery"
        ) from error
    return response


def poll(
    read: Callable[[], dict],
    verdict: Callable[[dict], str],
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> tuple[dict, str]:
    """Read every ``POLL_SECONDS`` until ``verdict`` decides or the deadline passes.

    Returns:
        The last response and ``"ready"``, ``"failed"`` or ``"timeout"``.
    """
    deadline = clock() + READY_DEADLINE_SECONDS
    while True:
        response = read()
        outcome = verdict(response)
        if outcome != "pending":
            return response, outcome
        if clock() >= deadline:
            return response, "timeout"
        sleep(POLL_SECONDS)


def results_log_group(response: dict) -> str:
    """The results log group an online configuration's create or Get response names.

    ``outputConfig`` is optional in both ``CreateOnlineEvaluationConfigResponse`` and
    ``GetOnlineEvaluationConfigResponse``; when present, its ``cloudWatchConfig`` and that
    one's ``logGroupName`` are required.

    Args:
        response: Any response; one without ``outputConfig`` names no log group.

    Returns:
        The log group name, or ``""`` when the response names none.
    """
    name: str = response.get("outputConfig", {}).get("cloudWatchConfig", {}).get("logGroupName", "")
    return name


def recorded_log_group(ids: dict, response: dict) -> tuple[str, str]:
    """The online configuration's results log group, and the call that named it.

    The Get's value is used when present. Otherwise the one the create returned, which
    ``create_once`` saved, stands in, because the Get output may omit ``outputConfig``.

    Returns:
        The log group and ``"GetOnlineEvaluationConfig"`` or
        ``"CreateOnlineEvaluationConfig"``, or two empty strings when neither named one.

    Raises:
        guards.TargetMismatch: The Get and the create name different log groups.
    """
    read, created = results_log_group(response), ids.get("created_results_log_group", "")
    if read and created and read != created:
        raise guards.TargetMismatch(
            f"The online configuration {ids['online_config_id']} names results log group "
            f"{read!r} in GetOnlineEvaluationConfig, but its create returned {created!r}. "
            f"Inspect it; to start over: {teardown(ids)}, then rerun discovery"
        )
    if read:
        return read, "GetOnlineEvaluationConfig"
    return (created, "CreateOnlineEvaluationConfig") if created else ("", "")


def require_requested(resource: EvaluationResource, ids: dict, wanted: dict, found: dict) -> None:
    """Refuse a resource whose settings differ from what this run requested.

    An adopted resource may be a stale one from an earlier run, such as an online
    configuration that samples another service, so every read checks its settings. A
    setting in ``resource.optional`` that the response leaves out is not compared. Values
    are compared exactly, so an ARN or log group name the service normalizes refuses too,
    and the message prints both values to show it.

    Raises:
        guards.TargetMismatch: A setting differs; the message names both values and the
            deletes, in order.
    """
    for field, expected in wanted.items():
        observed = found.get(field)
        if field in resource.optional and observed is None:
            continue
        if observed != expected:
            raise guards.TargetMismatch(
                f"The {resource.label} {ids[f'{resource.key}_id']} does not match this run's "
                f"request: {field} expected {expected!r}, observed {observed!r}. If the two "
                "differ only in form, such as a normalized ARN or log group name, this check "
                f"needs updating; otherwise inspect it, and to start over: {teardown(ids)}, "
                "then rerun discovery"
            )


def evaluator_settings(evaluator: dict) -> dict:
    """The settings a CreateEvaluator request and a GetEvaluator response must share.

    ``description`` and ``lambdaTimeoutInSeconds`` are optional in GetEvaluator's output;
    a missing one reads as ``None``.
    """
    code = evaluator.get("evaluatorConfig", {}).get("codeBased", {}).get("lambdaConfig", {})
    return {
        "name": evaluator.get("evaluatorName"),
        "description": evaluator.get("description"),
        "level": evaluator.get("level"),
        "lambda": code.get("lambdaArn"),
        "lambda timeout": code.get("lambdaTimeoutInSeconds"),
    }


def online_config_settings(config: dict) -> dict:
    """The settings a CreateOnlineEvaluationConfig request and its Get response must share.

    The request sets no filters, so a missing ``rule.filters`` reads as an empty list and
    any filter refuses. ``description``, ``evaluators`` and ``evaluationExecutionRoleArn``
    are optional in the Get output; a missing one reads as ``None``.
    """
    rule = config.get("rule", {})
    sources = config.get("dataSourceConfig", {}).get("cloudWatchLogs", {})
    evaluators = config.get("evaluators")
    return {
        "name": config.get("onlineEvaluationConfigName"),
        "description": config.get("description"),
        "sampling percentage": rule.get("samplingConfig", {}).get("samplingPercentage"),
        "filters": rule.get("filters", []),
        "services": sorted(sources.get("serviceNames", [])),
        "log groups": sorted(sources.get("logGroupNames", [])),
        "evaluators": (
            None
            if evaluators is None
            else sorted(item.get("evaluatorId", "") for item in evaluators)
        ),
        "execution role": config.get("evaluationExecutionRoleArn"),
    }


def evaluator_verdict(response: dict) -> str:
    """Whether a GetEvaluator response is ready, failed or still pending.

    Args:
        response: The GetEvaluator response.

    Returns:
        ``"ready"`` once it is ``ACTIVE``, ``"failed"`` for a status in ``EVALUATOR_FAILED``,
        and ``"pending"`` otherwise.
    """
    if response["status"] == "ACTIVE":
        return "ready"
    return "failed" if response["status"] in EVALUATOR_FAILED else "pending"


def online_config_verdict(response: dict, log_group: str) -> str:
    """Whether a GetOnlineEvaluationConfig response is ready, failed or still pending.

    Args:
        response: The GetOnlineEvaluationConfig response.
        log_group: The configuration's results log group from ``recorded_log_group``.

    Returns:
        ``"failed"`` for a status in ``ONLINE_CONFIG_FAILED``; ``"ready"`` once it is
        ``ACTIVE`` and ``ENABLED`` and a results log group is known; ``"pending"`` otherwise.
    """
    if response["status"] in ONLINE_CONFIG_FAILED:
        return "failed"
    enabled = response["status"] == "ACTIVE" and response.get("executionStatus") == "ENABLED"
    return "ready" if enabled and log_group else "pending"


def not_ready(
    resource: EvaluationResource, ids: dict, outcome: str, detail: str
) -> UnprovenDeployment:
    """The error for a resource that failed or did not become ready by the deadline."""
    identifier = ids[f"{resource.key}_id"]
    if outcome == "timeout":
        return UnprovenDeployment(
            f"The {resource.label} {identifier} is still {detail} after "
            f"{READY_DEADLINE_SECONDS} s; {IDS} records it as not ready. Rerun discovery to "
            "keep waiting"
        )
    return UnprovenDeployment(
        f"The {resource.label} {identifier} is {detail}; {IDS} records it as not ready. "
        f"Inspect it; to start over: {teardown(ids)}, then rerun discovery"
    )


def await_evaluator(
    control: BaseClient,
    ids: dict,
    request: dict,
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> None:
    """Wait for the requested evaluator to be ``ACTIVE``, recording its last status either way.

    Raises:
        guards.TargetMismatch: A setting of the evaluator is not the request's.
        UnprovenDeployment: It no longer exists, failed or was not ``ACTIVE`` by the deadline.
    """

    def verdict(response: dict) -> str:
        wanted, found = evaluator_settings(request), evaluator_settings(response)
        require_requested(EVALUATOR, ids, wanted, found)
        return evaluator_verdict(response)

    response, outcome = poll(lambda: get_recorded(control, ids, EVALUATOR), verdict, clock, sleep)
    ids["evaluator_status"] = response["status"]
    ids["evaluator_locked_for_modification"] = response.get("lockedForModification")
    write_state(IDS, ids)
    if outcome != "ready":
        raise not_ready(EVALUATOR, ids, outcome, response["status"])


def await_online_config(
    control: BaseClient,
    ids: dict,
    request: dict,
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> None:
    """Wait for the requested online configuration to be ``ACTIVE``, ``ENABLED`` and logging.

    Raises:
        guards.TargetMismatch: A setting of the configuration is not the request's, or its
            Get and its create name different results log groups.
        UnprovenDeployment: It no longer exists, failed or was not ready by the deadline;
            its status, execution status, failure reason and results log group are recorded.
    """

    def verdict(response: dict) -> str:
        wanted, found = online_config_settings(request), online_config_settings(response)
        require_requested(ONLINE_CONFIG, ids, wanted, found)
        return online_config_verdict(response, recorded_log_group(ids, response)[0])

    response, outcome = poll(
        lambda: get_recorded(control, ids, ONLINE_CONFIG), verdict, clock, sleep
    )
    log_group, source = recorded_log_group(ids, response)
    ids.update(
        online_config_status=response["status"],
        online_config_execution_status=response.get("executionStatus", ""),
        online_config_failure_reason=response.get("failureReason", ""),
        results_log_group=log_group,
        results_log_group_source=source,
    )
    write_state(IDS, ids)
    if outcome != "ready":
        detail = [response["status"], f"execution {ids['online_config_execution_status']}"]
        if not log_group:
            detail.append("no results log group from the Get or the create")
        if ids["online_config_failure_reason"]:
            detail.append(f"reason: {ids['online_config_failure_reason']}")
        raise not_ready(ONLINE_CONFIG, ids, outcome, ", ".join(detail))


def discovery_targets() -> tuple[dict, dict]:
    """The experiment Runtime's and archive's outputs, refusing any that are not the experiment's.

    Raises:
        guards.TargetMismatch: A name, the archive bucket or the log group is not the
            experiment's.
    """
    guards.require_experiment_name(EVALUATOR_NAME)
    guards.require_experiment_name(ONLINE_CONFIG_NAME)
    runtime = read_state("runtime-outputs.json")
    archive = read_state("archive-outputs.json")
    if not archive["ArchiveBucket"].startswith(guards.ARCHIVE_BUCKET_PREFIX):
        raise guards.TargetMismatch(
            f"Archive bucket {archive['ArchiveBucket']!r} is not an experiment archive bucket"
        )
    if not guards.RUNTIME_LOG_GROUP.fullmatch(runtime["RuntimeLogGroup"]):
        raise guards.TargetMismatch(
            f"{runtime['RuntimeLogGroup']!r} is not the experiment Runtime's log group"
        )
    return runtime, archive


def evaluator_request(lambda_arn: str) -> dict:
    """The CreateEvaluator request for the session-level echo evaluator.

    Args:
        lambda_arn: The discovery stack's echo function.

    Returns:
        The request's arguments, without the client token.
    """
    return {
        "evaluatorName": EVALUATOR_NAME,
        "description": "DAT432 managed evaluation experiment only: echo for discovery.",
        "level": "SESSION",
        "evaluatorConfig": {
            "codeBased": {"lambdaConfig": {"lambdaArn": lambda_arn, "lambdaTimeoutInSeconds": 60}}
        },
    }


def online_config_request(
    runtime_log_group: str, service_name: str, evaluator_id: str, role_arn: str
) -> dict:
    """The CreateOnlineEvaluationConfig request that samples every session of one service.

    Args:
        runtime_log_group: The experiment Runtime's log group, read with ``aws/spans``.
        service_name: The experiment Runtime's service name.
        evaluator_id: The ``ACTIVE`` echo evaluator.
        role_arn: The discovery stack's evaluation execution role.

    Returns:
        The request's arguments, without the client token. It sets no filters and is
        enabled on create.
    """
    return {
        "onlineEvaluationConfigName": ONLINE_CONFIG_NAME,
        "description": "DAT432 managed evaluation experiment only.",
        "rule": {"samplingConfig": {"samplingPercentage": 100.0}},
        "dataSourceConfig": {
            "cloudWatchLogs": {
                "logGroupNames": [runtime_log_group, "aws/spans"],
                "serviceNames": [service_name],
            }
        },
        "evaluators": [{"evaluatorId": evaluator_id}],
        "evaluationExecutionRoleArn": role_arn,
        "enableOnCreate": True,
    }


def discovery(
    session: boto3.Session,
    service_name: str,
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Deploy the echo evaluator and an online configuration that samples every session.

    Nothing runs while ``phase0/HALT`` exists. Each create follows an intent saved to
    ``discovery-ids.json`` with its client token, and a rerun reconciles every intent that
    has no ID before any create. The online configuration is created only once the
    evaluator is ``ACTIVE``. ``"ready": true`` is written only when the online configuration
    is also ``ACTIVE``, ``ENABLED`` and has a results log group, named by its Get or else by
    its create; until then the record says ``"ready": false``, and a rerun resumes from it.
    Every write replaces the record atomically.

    Raises:
        guards.TargetMismatch: A HALT is recorded, the service is not the experiment
            Runtime's, the record is already ready, a name matches more than one resource,
            a resource's settings are not the request's, or the Get and the create name
            different results log groups.
        UnprovenDeployment: The record is unreadable, a create raised ``ConflictException``,
            a recorded resource no longer exists, or a resource failed or was not ready by
            the deadline.
    """
    guards.require_no_halt(STATE / "phase0")
    if not service_name.startswith(f"{RUNTIME_NAME}."):
        raise guards.TargetMismatch(
            f"Service name {service_name!r} is not the experiment Runtime's; "
            f"it must start with '{RUNTIME_NAME}.'"
        )
    ids = discovery_record()
    runtime, archive = discovery_targets()
    control = session.client("bedrock-agentcore-control")
    for resource in (EVALUATOR, ONLINE_CONFIG):
        reconcile(control, ids, resource)
    template = discovery_stack.template(
        archive_bucket=archive["ArchiveBucket"],
        archive_key_arn=archive["ArchiveKeyArn"],
        logs_key_arn=runtime["LogsKeyArn"],
    )
    outputs = deploy_stack(
        session.client("cloudformation"), STACKS["discovery"], json.dumps(template), {}
    )
    evaluator = evaluator_request(outputs["EchoFunctionArn"])
    create_once(
        ids, EVALUATOR, lambda token: control.create_evaluator(clientToken=token, **evaluator)
    )
    await_evaluator(control, ids, evaluator, clock=clock, sleep=sleep)
    online = online_config_request(
        runtime["RuntimeLogGroup"], service_name, ids["evaluator_id"], outputs["EvaluationRoleArn"]
    )
    create_once(
        ids,
        ONLINE_CONFIG,
        lambda token: control.create_online_evaluation_config(clientToken=token, **online),
    )
    await_online_config(control, ids, online, clock=clock, sleep=sleep)
    ids.update(ready=True, ready_at=datetime.now(UTC).isoformat())
    write_state(IDS, ids)
    return ids


def run_archive(session: boto3.Session, values: dict[str, str], _args: argparse.Namespace) -> None:
    account = values["EXPECTED_AWS_ACCOUNT_ID"]
    echo = f"arn:aws:iam::{account}:role/{discovery_stack.ECHO_ROLE_NAME}"
    parameters = {"ReaderRoleArn": values["MEE_MAINTAINER_ROLE_ARN"], "EchoRoleArn": echo}
    template = (HERE / "archive.yaml").read_text()
    cfn = session.client("cloudformation")
    outputs = deploy_stack(cfn, STACKS["archive"], template, parameters)
    outputs["probe"] = probe_archive(session, outputs)
    write_state("archive-outputs.json", outputs)


def probe_archive(session: boto3.Session, outputs: dict[str, str]) -> str:
    """Write a small object with the archive key, read it back, and read the archive's logging.

    Returns:
        ``"ok"`` when the maintainer role wrote and read the object and the archive logs to its
        access-log bucket.

    Raises:
        UnprovenDeployment: The body read back is not the body written, or the archive's server
            access logging is not the template's.
    """
    s3 = session.client("s3")
    key = "phase0/_probe.json"
    body = json.dumps({"probe": secrets.token_hex(16)}).encode()
    s3.put_object(
        Bucket=outputs["ArchiveBucket"],
        Key=key,
        Body=body,
        ServerSideEncryption="aws:kms",
        SSEKMSKeyId=outputs["ArchiveKeyArn"],
    )
    read = s3.get_object(Bucket=outputs["ArchiveBucket"], Key=key)["Body"].read()
    if read != body:
        raise UnprovenDeployment(
            f"The archive probe read back different bytes from {outputs['ArchiveBucket']}/{key}"
        )
    logging = s3.get_bucket_logging(Bucket=outputs["ArchiveBucket"]).get("LoggingEnabled", {})
    expected = {"TargetBucket": outputs["AccessLogsBucket"], "TargetPrefix": "archive/"}
    if {name: logging.get(name) for name in expected} != expected:
        raise UnprovenDeployment(
            f"The archive {outputs['ArchiveBucket']} logs to {logging or 'nowhere'}, "
            f"not {expected}; read the archive stack's LoggingConfiguration"
        )
    return "ok"


def stack_has_runtime(cfn, name: str) -> bool:
    """Whether the live stack exists and reports a ``RuntimeArn`` output (read-only)."""
    try:
        stack = cfn.describe_stacks(StackName=name)["Stacks"][0]
    except cfn.exceptions.ClientError as error:
        if is_validation_error(error, "does not exist"):
            return False
        raise
    return any(output["OutputKey"] == "RuntimeArn" for output in stack.get("Outputs", []))


def run_runtime(session: boto3.Session, values: dict[str, str], args: argparse.Namespace) -> None:
    """Deploy the experiment Runtime stack, refusing an empty image once its Runtime exists.

    An empty ``ImageUri`` turns the template's ``DeployRuntime`` condition off, so an update
    would delete the Runtime and its log group, which hold captured evidence. The live stack,
    not the local state file, decides whether the Runtime exists.

    Raises:
        guards.TargetMismatch: The live stack reports a Runtime and no image was given.
    """
    cfn = session.client("cloudformation")
    if not args.image_uri and stack_has_runtime(cfn, STACKS["runtime"]):
        raise guards.TargetMismatch(
            "The experiment Runtime exists; without an image the update would delete it and its "
            'log group. Pass --image-uri "$MEE_IMAGE_URI"'
        )
    parameters = runtime_parameters(
        values, args.image_uri, preflight_minutes=args.preflight_minutes, now=datetime.now(UTC)
    )
    template = (HERE / "experiment-runtime.yaml").read_text()
    write_state("runtime-outputs.json", deploy_stack(cfn, STACKS["runtime"], template, parameters))


def run_package(session: boto3.Session, values: dict[str, str], _args: argparse.Namespace) -> None:
    control = session.client("bedrock-agentcore-control")
    print(json.dumps(package(control, values, STATE / "package"), indent=1))


COMMANDS: dict[str, Callable[[boto3.Session, dict[str, str], argparse.Namespace], object]] = {
    "check": lambda session, values, args: None,
    "package": run_package,
    "archive": run_archive,
    "runtime": run_runtime,
    "cedar": lambda session, values, args: cedar(session, values),
    "participant": lambda session, values, args: participant(session),
    "discovery": lambda session, values, args: discovery(session, args.service_name),
}


def parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "package", "archive", "cedar", "participant"):
        commands.add_parser(name)
    runtime = commands.add_parser("runtime")
    runtime.add_argument("--image-uri", default="")
    runtime.add_argument("--preflight-minutes", type=int, default=0)
    found = commands.add_parser("discovery")
    found.add_argument("--service-name", required=True)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse(argv)
    if args.command == "discovery":
        guards.require_no_halt(STATE / "phase0")
    values = settings()
    session = connect(values)
    check(session, values)
    COMMANDS[args.command](session, values, args)
    print(f"{args.command}: done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
