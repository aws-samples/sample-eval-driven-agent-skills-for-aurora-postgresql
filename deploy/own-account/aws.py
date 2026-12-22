"""Thin boto3 layer for the own-account deployment: preflight, publish, deploy, status, teardown.

Every AWS call goes through ``Aws.call``. With ``dry_run`` it prints the call and returns an empty
response, so a dry run shows the whole plan and changes nothing. Tests inject ``session_factory``
to replace boto3.
"""

import hashlib
import json
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from botocore.exceptions import ClientError
from record import StackRecord, load_record, save_record

REGIONS = ("us-east-1", "us-west-2")
S3_HOSTS = {"us-east-1": "s3.amazonaws.com", "us-west-2": "s3.us-west-2.amazonaws.com"}
#: Service-linked roles the stack needs, by the service that owns each.
SERVICE_LINKED_ROLES = {
    "rds.amazonaws.com": "AWSServiceRoleForRDS",
    "vpcorigin.cloudfront.amazonaws.com": "AWSServiceRoleForCloudFrontVPCOrigin",
    "application-signals.cloudwatch.amazonaws.com": "AWSServiceRoleForCloudWatchApplicationSignals",
}
MODELS = ("global.anthropic.claude-opus-5", "global.anthropic.claude-sonnet-5")
CAPABILITIES = ["CAPABILITY_IAM", "CAPABILITY_NAMED_IAM", "CAPABILITY_AUTO_EXPAND"]
CONTENT_TYPES = {
    ".yml": "application/x-yaml",
    ".json": "application/json",
    ".zip": "application/zip",
    ".md": "text/markdown",
}
MAIN_TEMPLATE = "eval-skills-main.yml"
DEFAULT_STACK = "eval-skills-own-account"
POLL_SECONDS = 30
STACK_TIMEOUT_MINUTES = 120
KMS_WINDOW_DAYS = 7
BUCKET_RULE = re.compile(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]")
CREATE_TIMEOUT_MINUTES = 120
DELETE_TIMEOUT_MINUTES = 60
EMBEDDED_STACK = re.compile(r"Embedded stack (arn:\S+) was not successfully")
#: Logical IDs of the resources a stack delete leaves behind, in the nested stacks that own them.
RETAINED = {"Images": "ecr", "ResultsKey": "kms", "ResultsBucket": "s3"}

Say = Callable[[str], None]
Sleep = Callable[[float], None]


class AwsError(Exception):
    """An AWS precondition or operation failed; the message says what to do."""


@dataclass
class Finding:
    """One preflight result: ``status`` is ``ok``, ``warn`` or ``fail``."""

    name: str
    status: str
    detail: str


@dataclass
class Retained:
    """What a stack delete leaves behind, resolved before the delete."""

    workshop_id: str
    repositories: list[str]
    keys: list[str]
    buckets: list[str]
    log_group: str
    policy_name: str
    unresolved: list[str] = field(default_factory=list)


def bucket_name(account: str, region: str) -> str:
    """The default assets bucket: ``eval-skills-own-account-<account>-<region>``."""
    return validated_bucket(f"eval-skills-own-account-{account}-{region}")


def validated_bucket(name: str) -> str:
    """Return ``name`` if S3 accepts it as a bucket name, else raise."""
    if len(name) > 63 or not BUCKET_RULE.fullmatch(name) or ".." in name:
        raise AwsError(
            f"bucket name {name!r} is not a valid S3 name (3 to 63 lowercase letters, digits, "
            "hyphens or dots); pass a shorter --bucket"
        )
    return name


def parent_template_url(bucket: str, region: str, prefix: str) -> str:
    """The URL CloudFormation reads the parent template from, as the template maps the host."""
    return f"https://{bucket}.{S3_HOSTS[region]}/{prefix}{MAIN_TEMPLATE}"


def workshop_id(stack_id: str) -> str:
    """The template's WorkshopId: ``e`` plus the first eight hex digits of the stack UUID."""
    uuid = stack_id.rsplit("/", 1)[-1]
    if not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f-]{27}", uuid):
        raise AwsError(f"cannot read a stack UUID from {stack_id!r}")
    return "e" + uuid.split("-")[0]


def error_code(error: ClientError) -> str:
    """The AWS error code of a botocore ClientError."""
    return str(error.response.get("Error", {}).get("Code", ""))


class Aws:
    """Client cache plus the dry-run switch."""

    def __init__(
        self,
        region: str,
        profile: str | None = None,
        *,
        dry_run: bool = False,
        session_factory: Callable[..., Any] | None = None,
        say: Say = print,
        sleep: Sleep = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if region not in REGIONS:
            raise AwsError(f"Region {region} is not supported; use one of {', '.join(REGIONS)}")
        self.region = region
        self.profile = profile
        self.dry_run = dry_run
        self.say = say
        self.sleep = sleep
        self.clock = clock
        self._session_factory = session_factory
        self._session: Any = None
        self._clients: dict[str, Any] = {}

    def client(self, service: str) -> Any:
        """The boto3 client for ``service``, created on first use."""
        if service not in self._clients:
            if self._session is None:
                factory = self._session_factory
                if factory is None:
                    import boto3

                    factory = boto3.Session
                self._session = factory(profile_name=self.profile, region_name=self.region)
            self._clients[service] = self._session.client(service)
        return self._clients[service]

    def call(self, service: str, operation: str, **params: Any) -> dict[str, Any]:
        """Run one API call, or print it and return ``{}`` in a dry run."""
        if self.dry_run:
            shown = {k: ("<bytes>" if isinstance(v, bytes) else v) for k, v in params.items()}
            self.say(f"[dry-run] {service}.{operation}({json.dumps(shown, default=str)})")
            return {}
        return getattr(self.client(service), operation)(**params)  # type: ignore[no-any-return]

    def identity(self) -> dict[str, Any]:
        """STS caller identity; a placeholder account in a dry run."""
        found = self.call("sts", "get_caller_identity")
        return found or {"Account": "000000000000", "Arn": "<caller-arn>"}


def check_service_linked_roles(aws: Aws) -> list[Finding]:
    """Make sure each service-linked role exists: look first, create only when absent."""
    return [check_role(aws, service, role) for service, role in SERVICE_LINKED_ROLES.items()]


def check_role(aws: Aws, service: str, role: str) -> Finding:
    """One role: present, created, or the exact permission that is missing."""
    label = f"role {role}"
    if aws.dry_run:
        aws.call("iam", "get_role", RoleName=role)
        aws.call("iam", "create_service_linked_role", AWSServiceName=service)
        return Finding(label, "ok", "would create if missing (dry run)")
    readable = True
    try:
        aws.call("iam", "get_role", RoleName=role)
        return Finding(label, "ok", "present")
    except ClientError as error:
        code = error_code(error)
        if code in ("AccessDenied", "AccessDeniedException"):
            readable = False
        elif code != "NoSuchEntity":
            return Finding(label, "fail", str(error))
    return create_role(aws, service, label, readable=readable)


def create_role(aws: Aws, service: str, label: str, *, readable: bool) -> Finding:
    """Create the role. ``readable`` is False when iam:GetRole was denied, so absence is unknown."""
    try:
        aws.call("iam", "create_service_linked_role", AWSServiceName=service)
    except ClientError as error:
        if error_code(error) == "InvalidInput" and "has been taken" in str(error):
            return Finding(label, "ok" if readable else "warn", "present")
        if error_code(error) not in ("AccessDenied", "AccessDeniedException"):
            return Finding(label, "fail", str(error))
        hint = (
            f"allow iam:CreateServiceLinkedRole for {service} on your identity, "
            "or create the role once in the IAM console"
        )
        return Finding(label, "fail" if readable else "warn", hint)
    return Finding(label, "ok" if readable else "warn", "created")


def check_models(aws: Aws) -> list[Finding]:
    """Check Bedrock model access where the API exists; otherwise say it was not checked."""
    findings = []
    for model in MODELS:
        foundation = model.split(".", 1)[1]
        try:
            found = aws.call("bedrock", "get_foundation_model_availability", modelId=foundation)
        except (ClientError, AttributeError) as error:
            findings.append(Finding(f"model {model}", "warn", f"could not be checked: {error}"))
            continue
        unavailable = {
            key: found.get(key)
            for key in ("authorizationStatus", "entitlementAvailability", "regionAvailability")
            if found.get(key) in ("NOT_AUTHORIZED", "NOT_AVAILABLE")
        }
        if unavailable:
            findings.append(
                Finding(f"model {model}", "fail", f"{unavailable}; enable it in Bedrock")
            )
        else:
            findings.append(
                Finding(
                    f"model {model}",
                    "ok",
                    "not checked (dry run)" if aws.dry_run else "access reported",
                )
            )
    return findings


def check_stack_absent(aws: Aws, stack: str) -> Finding:
    """Refuse when a stack of this name already exists."""
    try:
        found = aws.call("cloudformation", "describe_stacks", StackName=stack)
    except ClientError as error:
        if "does not exist" in str(error):
            return Finding(f"stack {stack}", "ok", "absent")
        raise
    if found.get("Stacks"):
        status = found["Stacks"][0]["StackStatus"]
        return Finding(f"stack {stack}", "fail", f"exists ({status}); run teardown or --stack-name")
    return Finding(f"stack {stack}", "ok", "absent")


def check_aws(aws: Aws, stack: str) -> tuple[list[Finding], str]:
    """Run every AWS-side preflight check; return findings and the account ID."""
    who = aws.identity()
    account = str(who["Account"])
    findings = [Finding("identity", "ok", f"{who['Arn']} in {aws.region}")]
    findings += check_service_linked_roles(aws)
    findings += check_models(aws)
    findings.append(check_stack_absent(aws, stack))
    return findings, account


def bucket_exists(aws: Aws, bucket: str) -> bool:
    """Whether the bucket exists and is ours to read; a dry run reports it missing."""
    try:
        aws.call("s3", "head_bucket", Bucket=bucket)
    except ClientError as error:
        if error_code(error) in ("404", "NoSuchBucket", "NotFound"):
            return False
        raise AwsError(f"cannot use bucket {bucket}: {error}") from error
    return not aws.dry_run


def verify_public_access_block(aws: Aws, bucket: str) -> None:
    """Refuse an existing bucket that does not block all public access."""
    try:
        found = aws.call("s3", "get_public_access_block", Bucket=bucket)
    except ClientError as error:
        if error_code(error) != "NoSuchPublicAccessBlockConfiguration":
            raise
        found = {}
    settings = found.get("PublicAccessBlockConfiguration", {})
    keys = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
    if not all(settings.get(key) for key in keys):
        raise AwsError(
            f"bucket {bucket} exists but Block Public Access is not fully on; turn on all four "
            "settings or pass a different --bucket. Its policy was not changed."
        )


#: The tag on every assets bucket this tool created. Teardown empties and deletes no other.
BUCKET_TAG = {"Key": "Workshop", "Value": "eval-skills-own-account"}


def created_bucket(aws: Aws, bucket: str) -> bool:
    """Whether this tool created ``bucket``, by the tag it puts on each one it creates.

    Raises:
        ClientError: The tags cannot be read; NoSuchBucket when the bucket is gone.
    """
    try:
        found = aws.call("s3", "get_bucket_tagging", Bucket=bucket)
    except ClientError as error:
        if error_code(error) != "NoSuchTagSet":
            raise
        return False
    return aws.dry_run or BUCKET_TAG in found.get("TagSet", [])


def configure_new_bucket(aws: Aws, bucket: str, revision: str) -> None:
    """Block public access, encrypt, require TLS and tag a bucket this run created.

    The tag goes on first: a run that fails after it still leaves a bucket teardown may delete.
    """
    aws.call(
        "s3",
        "put_bucket_tagging",
        Bucket=bucket,
        Tagging={
            "TagSet": [
                BUCKET_TAG,
                {"Key": "SourceRevision", "Value": revision},
            ]
        },
    )
    aws.call(
        "s3",
        "put_public_access_block",
        Bucket=bucket,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )
    aws.call(
        "s3",
        "put_bucket_encryption",
        Bucket=bucket,
        ServerSideEncryptionConfiguration={
            "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
        },
    )
    aws.call("s3", "put_bucket_policy", Bucket=bucket, Policy=json.dumps(tls_only_policy(bucket)))


def ensure_bucket(aws: Aws, bucket: str, revision: str) -> bool:
    """Create and configure the assets bucket, or verify an existing one.

    Returns:
        True when this run created the bucket. An existing bucket only has its Block Public
        Access checked; its policy and encryption are never overwritten.

    Raises:
        AwsError: An existing bucket does not block all public access.
    """
    if bucket_exists(aws, bucket):
        verify_public_access_block(aws, bucket)
        aws.say(f"bucket {bucket} exists; Block Public Access verified, nothing changed")
        return False
    params: dict[str, Any] = {"Bucket": bucket}
    if aws.region != "us-east-1":
        params["CreateBucketConfiguration"] = {"LocationConstraint": aws.region}
    aws.call("s3", "create_bucket", **params)
    configure_new_bucket(aws, bucket, revision)
    return True


def tls_only_policy(bucket: str) -> dict[str, Any]:
    """A bucket policy that denies every request not made over TLS."""
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "DenyInsecureTransport",
                "Effect": "Deny",
                "Principal": "*",
                "Action": "s3:*",
                "Resource": [f"arn:aws:s3:::{bucket}", f"arn:aws:s3:::{bucket}/*"],
                "Condition": {"Bool": {"aws:SecureTransport": "false"}},
            }
        ],
    }


def upload_assets(aws: Aws, bucket: str, prefix: str, files: list[Path]) -> None:
    """Upload each file under ``prefix``, read it back and compare SHA-256.

    Raises:
        AwsError: A read-back object differs from the local file.
    """
    for path in sorted(files):
        data = path.read_bytes()
        key = prefix + path.name
        content_type = CONTENT_TYPES.get(path.suffix)
        if content_type is None:
            raise AwsError(f"no content type for {path.name}; add its suffix to CONTENT_TYPES")
        aws.call("s3", "put_object", Bucket=bucket, Key=key, Body=data, ContentType=content_type)
        stored = aws.call("s3", "get_object", Bucket=bucket, Key=key)
        if aws.dry_run:
            continue
        digest = hashlib.sha256(stored["Body"].read()).hexdigest()
        if digest != hashlib.sha256(data).hexdigest():
            raise AwsError(f"s3://{bucket}/{key} does not match {path.name} after upload; retry")
        aws.say(f"  uploaded {key} ({len(data):,} bytes, hash verified)")


def stack_parameters(bucket: str, prefix: str, pins: dict[str, str]) -> list[dict[str, str]]:
    """The parent template's parameters: the assets location, the archive name and seven pins."""
    values = {
        "AssetsBucketName": bucket,
        "AssetsBucketPrefix": prefix,
        "SourceArchiveName": "eval-skills-source.zip",
        **pins,
    }
    return [{"ParameterKey": k, "ParameterValue": v} for k, v in values.items()]


def create_stack(aws: Aws, stack: str, url: str, parameters: list[dict[str, str]]) -> str:
    """Start the stack creation and return its StackId."""
    created = aws.call(
        "cloudformation",
        "create_stack",
        StackName=stack,
        TemplateURL=url,
        Parameters=parameters,
        Capabilities=CAPABILITIES,
        TimeoutInMinutes=STACK_TIMEOUT_MINUTES,
        Tags=[{"Key": "Workshop", "Value": "eval-skills-own-account"}],
    )
    return str(created.get("StackId", "<StackId>"))


def stack_events(aws: Aws, stack: str, seen: set[str]) -> list[dict[str, Any]]:
    """Events not yet printed, oldest first."""
    found = aws.call("cloudformation", "describe_stack_events", StackName=stack)
    fresh = [e for e in found.get("StackEvents", []) if e["EventId"] not in seen]
    seen.update(e["EventId"] for e in fresh)
    return sorted(fresh, key=lambda e: e["Timestamp"])


def format_event(event: dict[str, Any]) -> str:
    """One line per event: time, resource, status and reason."""
    reason = event.get("ResourceStatusReason", "")
    stamp = event["Timestamp"].strftime("%H:%M:%S")
    line = f"  {stamp} {event['LogicalResourceId']} {event['ResourceStatus']}"
    return f"{line}: {reason}" if reason else line


def poll_stack(aws: Aws, stack: str, seen: set[str], done: str) -> str:
    """Print new events and return the stack's status (``done`` once a deleted stack is gone)."""
    try:
        for event in stack_events(aws, stack, seen):
            aws.say(format_event(event))
        current = aws.call("cloudformation", "describe_stacks", StackName=stack)
        return str(current["Stacks"][0]["StackStatus"])
    except ClientError as error:
        if done == "DELETE_COMPLETE" and "does not exist" in str(error):
            return done
        raise


def wait_for_stack(aws: Aws, stack: str, done: str, timeout_minutes: int) -> str:
    """Poll every 30 seconds, printing new events, until the stack stops changing.

    Every ``*_IN_PROGRESS`` status keeps the wait going, so a rollback is awaited to its end.

    Returns:
        The final status; callers decide what a failed one means.

    Raises:
        AwsError: The stack is still changing after ``timeout_minutes``. The stack keeps going.
    """
    if aws.dry_run:
        aws.say(f"[dry-run] would wait for {stack} to reach {done}, polling every {POLL_SECONDS} s")
        return done
    seen: set[str] = set()
    deadline = aws.clock() + timeout_minutes * 60
    while True:
        status = poll_stack(aws, stack, seen, done)
        if status == done or not status.endswith("_IN_PROGRESS"):
            return status
        if aws.clock() >= deadline:
            raise AwsError(
                f"stack {stack} is still {status} after {timeout_minutes} minutes. It keeps going "
                f"in CloudFormation; run `deploy.py status --region {aws.region} "
                f"--stack-name {stack}` to watch it."
            )
        aws.sleep(POLL_SECONDS)


def all_events(aws: Aws, stack: str) -> list[dict[str, Any]]:
    """Every event of a stack, newest first, across pages."""
    events: list[dict[str, Any]] = []
    token: str | None = None
    while True:
        params: dict[str, Any] = {"StackName": stack}
        if token:
            params["NextToken"] = token
        page = aws.call("cloudformation", "describe_stack_events", **params)
        events.extend(page.get("StackEvents", []))
        token = page.get("NextToken")
        if not token:
            return events


def failed_resources(aws: Aws, stack: str, depth: int = 0) -> list[str]:
    """First real failure per failed resource, following nested stacks down to their cause."""
    lines = []
    for event in reversed(all_events(aws, stack)):
        reason = event.get("ResourceStatusReason", "")
        if not event["ResourceStatus"].endswith("_FAILED"):
            continue
        if reason.startswith("Resource creation cancelled"):
            continue
        embedded = EMBEDDED_STACK.search(reason)
        if embedded and depth < 4:
            nested = failed_resources(aws, embedded[1], depth + 1)
            if nested:
                lines.append(f"{event['LogicalResourceId']} > {nested[0]}")
                continue
        lines.append(f"{event['LogicalResourceId']}: {reason}")
    return lines


def stack_outputs(aws: Aws, stack: str) -> dict[str, str]:
    """The stack's Outputs as a name to value map."""
    found = aws.call("cloudformation", "describe_stacks", StackName=stack)
    stacks = found.get("Stacks") or [{}]
    return {o["OutputKey"]: o["OutputValue"] for o in stacks[0].get("Outputs", [])}


def report_outputs(aws: Aws, outputs: dict[str, str]) -> None:
    """Print the Outputs, never the password."""
    for name, value in outputs.items():
        if "Password" in name:
            aws.say(f"  {name}: read it from the stack's Outputs tab in the CloudFormation console")
        else:
            aws.say(f"  {name}: {value}")


def initial_record(
    stack: str, stack_id: str, bucket: str, prefix: str, revision: str, region: str
) -> StackRecord:
    """The record written the moment the stack exists, with the names that are fixed by the id."""
    wid = workshop_id(stack_id)
    return StackRecord(
        stack_id=stack_id,
        workshop_id=wid,
        stack_name=stack,
        region=region,
        bucket=bucket,
        prefix=prefix,
        revision=revision,
        retained={
            "repositories": [],
            "keys": [],
            "buckets": [],
            "log_group": f"/aws/rds/cluster/eval-skills-{wid}/postgresql",
            "policy_name": f"TransactionSearchXRayAccess-{wid}",
        },
    )


def remember_retained(aws: Aws, record: StackRecord, path: Path) -> None:
    """Add the retained resources the live stack now has to the record, if they can be read."""
    try:
        kept = resolve_retained(aws, record.stack_name, record.stack_id)
    except ClientError as error:
        aws.say(f"could not read the stack's resources for {path.name}: {error}")
        return
    record.retained = {
        "repositories": kept.repositories,
        "keys": kept.keys,
        "buckets": kept.buckets,
        "log_group": kept.log_group,
        "policy_name": kept.policy_name,
    }
    save_record(record, path)


def earlier_retained(stack: str, path: Path) -> list[dict[str, Any]]:
    """What the record of an earlier stack of this name still lists, oldest first.

    A new deploy replaces that record, and the names in it are known nowhere else once the stack
    is gone.

    Raises:
        AwsError: The record exists but cannot be read; nothing was created.
    """
    try:
        found = load_record(path)
    except ValueError as error:
        raise AwsError(str(error)) from error
    if found is None or found.stack_name != stack:
        return []
    return [*found.earlier, found.retained]


def deploy_stack(
    aws: Aws,
    stack: str,
    bucket: str,
    prefix: str,
    pins: dict[str, str],
    *,
    revision: str = "",
    record_path: Path | None = None,
    diagnose: Callable[[str], str] | None = None,
) -> dict[str, str]:
    """Create the stack, wait for it and return its Outputs.

    When ``record_path`` is given, the stack's identity is saved as soon as it exists and the
    retained resource names are added when the wait ends, however it ends. When the host's
    setup fails, ``diagnose`` is called with the WorkshopId and its sentence is added.

    Raises:
        AwsError: The stack did not reach CREATE_COMPLETE; the failed resources are listed.
    """
    url = parent_template_url(bucket, aws.region, prefix)
    earlier = [] if record_path is None else earlier_retained(stack, record_path)
    stack_id = create_stack(aws, stack, url, stack_parameters(bucket, prefix, pins))
    record = None
    if record_path is not None and not aws.dry_run:
        record = initial_record(stack, stack_id, bucket, prefix, revision, aws.region)
        record.earlier = earlier
        save_record(record, record_path)
    try:
        status = wait_for_stack(aws, stack, "CREATE_COMPLETE", CREATE_TIMEOUT_MINUTES)
    finally:
        if record is not None and record_path is not None:
            remember_retained(aws, record, record_path)
    if status != "CREATE_COMPLETE":
        lines = failed_resources(aws, stack)
        failures = "\n  ".join(lines[:10])
        note = ""
        if diagnose is not None and any("BootstrapWaitCondition" in line for line in lines):
            reboot = diagnose(workshop_id(stack_id))
            note = f"\n{reboot}" if reboot else ""
        raise AwsError(
            f"stack {stack} ended {status}. First failures:\n  {failures}{note}\n"
            f"Run teardown to remove what is left, then deploy again."
        )
    outputs = stack_outputs(aws, stack)
    report_outputs(aws, outputs)
    return outputs


def stack_status(aws: Aws, stack: str, bucket: str) -> dict[str, Any]:
    """Status, output names, bucket presence and seconds since the stack was created."""
    try:
        found = aws.call("cloudformation", "describe_stacks", StackName=stack)
        record = (found.get("Stacks") or [{}])[0]
    except ClientError as error:
        if "does not exist" not in str(error):
            raise
        record = {}
    try:
        bucket_present = bucket_exists(aws, bucket)
    except AwsError:
        bucket_present = False
    created = record.get("CreationTime")
    elapsed = (datetime.now(UTC) - created).total_seconds() if created else None
    return {
        "stack": record.get("StackStatus", "absent"),
        "outputs": [o["OutputKey"] for o in record.get("Outputs", [])],
        "bucket": bucket_present,
        "elapsed_seconds": elapsed,
    }


def nested_resources(aws: Aws, stack: str) -> Iterator[tuple[str, str, str]]:
    """Yield (logical ID, type, physical ID) for a stack and every stack nested in it."""
    token: str | None = None
    while True:
        params: dict[str, Any] = {"StackName": stack}
        if token:
            params["NextToken"] = token
        page = aws.call("cloudformation", "list_stack_resources", **params)
        for item in page.get("StackResourceSummaries", []):
            logical = item["LogicalResourceId"]
            kind = item["ResourceType"]
            physical = item.get("PhysicalResourceId", "")
            yield logical, kind, physical
            if kind == "AWS::CloudFormation::Stack" and physical:
                yield from nested_resources(aws, physical)
        token = page.get("NextToken")
        if not token:
            return


def resolve_retained(aws: Aws, stack: str, stack_id: str) -> Retained:
    """Find what a delete leaves behind. Must run while the stack still exists."""
    wid = "<WorkshopId>" if aws.dry_run else workshop_id(stack_id)
    kept: dict[str, list[str]] = {"ecr": [], "kms": [], "s3": []}
    cluster = f"eval-skills-{wid}"
    for logical, kind, physical in nested_resources(aws, stack):
        if kind == "AWS::RDS::DBCluster" and physical:
            cluster = physical
        elif logical in RETAINED and physical:
            kept[RETAINED[logical]].append(physical)
    return Retained(
        workshop_id=wid,
        repositories=kept["ecr"],
        keys=kept["kms"],
        buckets=kept["s3"],
        log_group=f"/aws/rds/cluster/{cluster}/postgresql",
        policy_name=f"TransactionSearchXRayAccess-{wid}",
    )


def empty_bucket(aws: Aws, bucket: str) -> None:
    """Delete every object version and delete marker in ``bucket``.

    Raises:
        AwsError: S3 reports that some objects could not be deleted.
    """
    token: dict[str, str] = {}
    while True:
        page = aws.call("s3", "list_object_versions", Bucket=bucket, **token)
        items = [
            {"Key": item["Key"], "VersionId": item["VersionId"]}
            for item in page.get("Versions", []) + page.get("DeleteMarkers", [])
        ]
        for start in range(0, len(items), 1000):
            deleted = aws.call(
                "s3",
                "delete_objects",
                Bucket=bucket,
                Delete={"Objects": items[start : start + 1000], "Quiet": True},
            )
            errors = deleted.get("Errors") or []
            if errors:
                first = errors[0]
                raise AwsError(
                    f"could not delete {len(errors)} object(s) from {bucket}; first: "
                    f"{first.get('Key')}: {first.get('Code')} {first.get('Message', '')}".strip()
                )
        if not page.get("IsTruncated"):
            return
        token = {"KeyMarker": page["NextKeyMarker"], "VersionIdMarker": page["NextVersionIdMarker"]}


def attempt(aws: Aws, service: str, operation: str, codes: tuple[str, ...], **params: Any) -> bool:
    """Make one call; return False when AWS says the target is already gone."""
    try:
        aws.call(service, operation, **params)
    except ClientError as error:
        if error_code(error) in codes:
            return False
        raise
    return True


def purge_bucket(aws: Aws, bucket: str) -> bool:
    """Empty then delete ``bucket``; return False when it is already gone."""
    try:
        empty_bucket(aws, bucket)
    except ClientError as error:
        if error_code(error) != "NoSuchBucket":
            raise
        return False
    return attempt(aws, "s3", "delete_bucket", ("NoSuchBucket",), Bucket=bucket)


def remove_assets_bucket(aws: Aws, bucket: str) -> str:
    """Empty and delete the assets bucket when this tool created it; say what happened.

    ``--bucket`` may name a bucket that existed before the deploy. Everything else in it is
    someone's, so it is left whole.
    """
    try:
        ours = created_bucket(aws, bucket)
    except ClientError as error:
        if error_code(error) != "NoSuchBucket":
            raise
        return f"assets bucket {bucket}: already gone"
    if not ours:
        return (
            f"assets bucket {bucket}: left as it is, because this tool did not create it; delete "
            f"its releases/ folder yourself if nothing else uses it"
        )
    gone = purge_bucket(aws, bucket)
    return f"assets bucket {bucket}: {'emptied and deleted' if gone else 'already gone'}"


def remove_retained(aws: Aws, kept: Retained) -> list[str]:
    """Delete what the stack delete left. Returns a line for each thing removed or absent."""
    log = []
    for repo in kept.repositories:
        gone = attempt(
            aws,
            "ecr",
            "delete_repository",
            ("RepositoryNotFoundException",),
            repositoryName=repo,
            force=True,
        )
        log.append(f"ECR repository {repo}: {'deleted' if gone else 'already gone'}")
    for bucket in kept.buckets:
        gone = purge_bucket(aws, bucket)
        log.append(f"results bucket {bucket}: {'emptied and deleted' if gone else 'already gone'}")
    for key in kept.keys:
        done = attempt(
            aws,
            "kms",
            "schedule_key_deletion",
            ("NotFoundException", "KMSInvalidStateException"),
            KeyId=key,
            PendingWindowInDays=KMS_WINDOW_DAYS,
        )
        log.append(
            f"KMS key {key}: {'deletion scheduled in 7 days' if done else 'already pending'}"
        )
    if kept.policy_name:
        removed = attempt(
            aws,
            "logs",
            "delete_resource_policy",
            ("ResourceNotFoundException",),
            policyName=kept.policy_name,
        )
        log.append(f"Logs resource policy {kept.policy_name}: {'deleted' if removed else 'absent'}")
    if kept.log_group:
        group = attempt(
            aws,
            "logs",
            "delete_log_group",
            ("ResourceNotFoundException",),
            logGroupName=kept.log_group,
        )
        log.append(f"log group {kept.log_group}: {'deleted' if group else 'absent'}")
    return log


def resolve_live(aws: Aws, stack: str) -> Retained | None:
    """Resolve retained resources from the live stack, or None when the stack is gone."""
    try:
        found = aws.call("cloudformation", "describe_stacks", StackName=stack)
        stacks = found.get("Stacks")
        if not stacks and not aws.dry_run:
            return None
        stack_id = stacks[0]["StackId"] if stacks else "<StackId>"
        return resolve_retained(aws, stack, stack_id)
    except ClientError as error:
        if "does not exist" in str(error):
            return None
        raise


def unique(*groups: list[str]) -> list[str]:
    """The items of all groups, first occurrence only, in order."""
    return list(dict.fromkeys(item for group in groups for item in group))


def merged_retained(live: Retained | None, record: StackRecord | None) -> Retained:
    """Combine what the live stack shows with what deploy recorded; record what is unknown."""
    stored = record.retained if record else {}
    wid = (live.workshop_id if live else "") or (record.workshop_id if record else "")
    repos = unique(live.repositories if live else [], stored.get("repositories", []))
    unresolved = []
    if not wid:
        unresolved = [
            "ECR repository",
            "results bucket and KMS key",
            "Logs resource policy",
            "Aurora log group",
        ]
    elif not repos:
        unresolved = ["ECR repository"]
    return Retained(
        workshop_id=wid,
        repositories=repos,
        keys=unique(live.keys if live else [], stored.get("keys", [])),
        buckets=unique(live.buckets if live else [], stored.get("buckets", [])),
        log_group=(live.log_group if live else "") or stored.get("log_group", ""),
        policy_name=(live.policy_name if live else "") or stored.get("policy_name", ""),
        unresolved=unresolved,
    )


def leftover_lines(stacks: list[Retained], bucket: str, rerun: str) -> list[str]:
    """What outlives this stack, and earlier ones of its name, and the command that removes it."""
    lines = ["Left in your account (a stack delete does not remove these):"]
    for kept in stacks:
        lines += [f"ECR repository {name}" for name in kept.repositories]
        lines += [f"results bucket {name}" for name in kept.buckets]
        lines += [f"results KMS key {name}" for name in kept.keys]
        if kept.policy_name:
            lines.append(f"CloudWatch Logs resource policy {kept.policy_name}")
        if kept.log_group:
            lines.append(f"Aurora PostgreSQL log group {kept.log_group}")
    lines.append(f"assets bucket {bucket} (removed only when this tool created it)")
    lines.append(f"Remove all of them with: {rerun}")
    return lines


def teardown(
    aws: Aws,
    stack: str,
    bucket: str,
    *,
    delete_bucket: bool,
    record: StackRecord | None = None,
    rerun: str = "",
) -> list[str]:
    """Delete the stack; then remove (``delete_bucket``) or list what it leaves behind.

    Names come from the live stack when it exists and from ``record`` when it does not, so a
    teardown after a half-finished delete still finds them.

    Returns:
        Lines describing what was removed or left, and what could not be resolved.

    Raises:
        AwsError: The stack delete failed or timed out; nothing else is removed.
    """
    live = resolve_live(aws, stack)
    kept = merged_retained(live, record)
    earlier = [Retained(workshop_id="", **left) for left in (record.earlier if record else [])]
    if live is None and not aws.dry_run:
        aws.say(f"stack {stack} does not exist; using the names in stack.json where there are any")
    else:
        aws.call("cloudformation", "delete_stack", StackName=stack)
        status = wait_for_stack(aws, stack, "DELETE_COMPLETE", DELETE_TIMEOUT_MINUTES)
        if status != "DELETE_COMPLETE":
            failures = "\n  ".join(failed_resources(aws, stack)[:10])
            raise AwsError(f"stack {stack} ended {status}. Failed resources:\n  {failures}")
    if delete_bucket:
        lines = [line for left in (kept, *earlier) for line in remove_retained(aws, left)]
        lines.append(remove_assets_bucket(aws, bucket))
    else:
        lines = leftover_lines([kept, *earlier], bucket, rerun)
    if kept.unresolved and not aws.dry_run:
        lines.append(
            f"could not resolve: {', '.join(kept.unresolved)} (the stack is gone and there is no "
            "stack.json for it); find and remove them by hand"
        )
    lines.append("The CloudWatch Transaction Search account setting stays on by design.")
    return lines


def print_findings(findings: list[Finding], out: Say = print) -> bool:
    """Print findings; return True when none failed."""
    for item in findings:
        out(f"  [{item.status.upper():4}] {item.name}: {item.detail}")
    return all(item.status != "fail" for item in findings)
