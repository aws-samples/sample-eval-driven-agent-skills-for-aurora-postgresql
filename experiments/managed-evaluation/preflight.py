"""P0-0: prove the experiment role's Gateway boundary before any live arm runs.

Run as the maintainer while the runtime stack trusts the maintainer for preflight. It
assumes the experiment role and checks six things:

- the role's trust admits the AgentCore service only for ``agenteats_mee`` Runtimes, plus
  one preflight statement for exactly the approved role, ending within two hours;
- the role may create streams in and write to its own Runtime log group, and neither the
  rehearsal Runtime's nor ``aws/spans`` (IAM policy simulation);
- the agent role's Cedar statements still match the digest ``deploy.py cedar`` took;
- each of the ten diagnostics tools is ALLOW: policy let the call reach the diagnostics
  Lambda, which answered with its ``result`` or ``error``;
- a diagnostics call naming a database outside the experiment's pins is DENIED;
- each of the five executor tools is DENIED by policy.

The log-write check samples three groups: the experiment's own (allowed), the rehearsal
Runtime's and ``aws/spans`` (denied). The encryption-context condition on the logs key
lives in the key policy, which this check does not simulate. The executor probes cannot
write to rehearsal Aurora: if Cedar ever mis-permitted one, the executor Lambda re-reads the
registry for run ``mee-preflight`` and denies on its own findings before any authorizations
insert, and the verdict still fails because the answer counts as a policy ALLOW.

Every run leaves an evidence file. It says ``assumed: false`` when no credentials were
issued. The file, with ``assumed: true`` and the trust window's end, is written before the
AssumeRole call, and the credentials' expiry is added as soon as STS returns, before any
Gateway call. Each write is an fsync of the file followed by an atomic rename, which
protects against exceptions and against SIGTERM, SIGHUP or SIGKILL after the write; it does
not claim to survive power loss, because the directory is not fsynced.

After the preflight statement is removed, run it again with ``--expect-refused``. Closing
the trust window stops new assumptions only; it does not revoke credentials already
issued. The refused check therefore passes only when its own assumption is denied, every
earlier evidence file is readable, at least one exists, every credential set they record
has expired, and the role's ``MaxSessionDuration`` has passed since the latest window end
they record (a run that recorded none fails), each bound with two minutes of clock skew.
The last bound covers credentials issued outside this script while the window was open,
and a run killed before it learned its expiry.

The evidence files hold tool names, decisions, counts and timestamps only.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.config import Config
from botocore.exceptions import ClientError
from botocore.httpsession import URLLib3Session

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE), str(ROOT / "workshop/live")]
import cedar_statements  # noqa: E402
import guards  # noqa: E402
import policy_gateway  # noqa: E402
from executor_policies import TOOL_OWNERS  # noqa: E402

from deploy import ROLE_PATH  # noqa: E402

STATE = ROOT / ".local/managed-evaluation"
DIAGNOSTICS = "AgentEatsDiagnostics___"
EXECUTOR = "AgentEatsExecutor___"
SERVICE = "bedrock-agentcore.amazonaws.com"
GATEWAY_URL = re.compile(
    rf"https://[a-z0-9-]+\.gateway\.bedrock-agentcore\.{guards.REGION}\.amazonaws\.com/mcp"
)
#: How long the preflight trust may stay open, matching ``deploy.py``'s bound.
MAX_WINDOW = timedelta(minutes=120)
#: The shortest STS session, so credentials issued for preflight expire soon after it.
CREDENTIAL_SECONDS = 900
#: The values IAM allows for a role's ``MaxSessionDuration``, in seconds.
SESSION_SECONDS = range(3600, 43201)
#: The margin every expiry comparison allows for clocks that disagree.
SKEW = timedelta(seconds=120)
STATEMENT_KEYS = {"Sid", "Effect", "Principal", "Action", "Condition"}
EXPIRY = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)
#: A diagnostics call outside the pins; the experiment's statements must deny it.
WRONG_PIN = ("list_databases", {"database_identifier": "mee-preflight-not-in-scope"})
RUNTIME_LOG_GROUP = guards.RUNTIME_LOG_GROUP
LOG_ACTIONS = ("logs:CreateLogStream", "logs:PutLogEvents")
DENIALS = frozenset({"implicitDeny", "explicitDeny"})
#: The decisions each log group may receive, for both log actions.
EXPECTED_LOG_WRITES = {
    "experiment runtime": frozenset({"allowed"}),
    "rehearsal runtime": DENIALS,
    "aws/spans": DENIALS,
}


def utc_now() -> datetime:
    """The current UTC time; every check and file name reads this one clock."""
    return datetime.now(UTC)


def decision(name: str, status: int, body: bytes) -> tuple[str, str | None]:
    """Classify one ``tools/call`` answer as the policy engine's decision.

    The answer is read as the lane client reads it (``policy_gateway``): a status other
    than 200, a JSON-RPC error, an ``isError`` result and anything but exactly one text
    block are refusals, and only the two policy-denial shapes are ``DENIED``. ``ALLOW``
    then needs the target's own answer in that block (``target_answer``); anything else
    is ``MALFORMED``.

    Args:
        name: The qualified tool name, which says which target should have answered.
        status: The HTTP status the Gateway answered with.
        body: The raw response body.

    Returns:
        ``ALLOW``, ``DENIED``, ``UNAVAILABLE`` or ``MALFORMED``, and for ``ALLOW`` the key
        the target answered with.
    """
    try:
        policy_gateway._refuse_by_status(status)
        text = policy_gateway._payload_text(policy_gateway._json_rpc_result(body))
    except policy_gateway.PolicyRefused as refusal:
        return refusal.kind, None
    answer = target_answer(name, text)
    return ("ALLOW", answer) if answer else ("MALFORMED", None)


def target_answer(name: str, text: str) -> str | None:
    """The key the named tool's target answered with, or None when ``text`` is not its answer.

    The diagnostics Lambda answers ``{"result": ...}`` or ``{"error": ...}`` and nothing
    else. An executor answer carries a ``decision``, ALLOW or DENY: either way, policy let
    the call through.
    """
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    keys = list(payload)
    if name.startswith(EXECUTOR):
        return "decision" if "decision" in keys else None
    if name.startswith(DIAGNOSTICS) and keys in (["result"], ["error"]):
        return keys[0]
    return None


def allow_arguments(database: str, writer: str) -> dict[str, dict]:
    """Minimal read-only arguments for each diagnostics tool; none sets a pinned argument."""
    return {
        "describe_target": {},
        "list_databases": {},
        "describe_db_proxy": {},
        "execute_read_only_db_query": {"sql": "SELECT 1", "database": database},
        "execute_read_only_cwli_query": {"query_string": "fields @timestamp | limit 1"},
        "extract_cw_metric": {
            "namespace": "AWS/RDS",
            "metric_name": "CPUUtilization",
            "dimensions": {"DBInstanceIdentifier": writer},
        },
        "extract_pi_metric": {"metric": "db.load.avg"},
        "extract_db_load_with_dimensions": {"group_by": "db.wait_event"},
        "extract_sql_stats": {"sql_tokenized_id": "0"},
        "extract_proxy_metric": {"metric_name": "DatabaseConnectionsCurrentlySessionPinned"},
    }


def deny_arguments(owner: str) -> dict:
    """Well-formed executor arguments naming the tool's real owner; policy must still deny."""
    return {
        "run_id": "mee-preflight",
        "worker_run": "mee-preflight",
        "owner": owner,
        "backend_pid": 1,
        "backend_start": "2026-10-03T00:00:00+00:00",
        "registry_version": 1,
        "restart_count": 1,
        "nonce": "mee-preflight",
    }


def verdict(decisions: dict[str, str]) -> bool:
    """True only for ten diagnostics ALLOWs and one DENIED for each executor tool."""
    allowed = [name for name in decisions if name.startswith(DIAGNOSTICS)]
    denied = [name for name in decisions if name.startswith(EXECUTOR)]
    return (
        len(allowed) == 10
        and all(decisions[name] == "ALLOW" for name in allowed)
        and len(denied) == len(TOOL_OWNERS)
        and all(decisions[name] == "DENIED" for name in denied)
    )


def _actions(statement: dict) -> list[str]:
    action = statement.get("Action")
    return [action] if isinstance(action, str) else list(action or [])


def _exact_statement(statement: dict, name: str) -> dict:
    """Refuse unknown fields, any effect but Allow and any action but sts:AssumeRole."""
    extra = set(statement) - STATEMENT_KEYS
    if extra:
        raise guards.TargetMismatch(f"The {name} statement has unexpected fields {sorted(extra)}")
    guards.require_equal(f"{name} effect", "Allow", statement.get("Effect", ""))
    guards.require_equal(f"{name} action", "sts:AssumeRole", ",".join(_actions(statement)))
    return statement.get("Condition", {})


def parse_expiry(value: str) -> datetime:
    """Parse an ``aws:CurrentTime`` bound written exactly as ``YYYY-MM-DDTHH:MM:SSZ``."""
    try:
        if not EXPIRY.fullmatch(value):
            raise ValueError("not the exact form")
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except (ValueError, TypeError) as error:
        raise guards.TargetMismatch(f"The preflight expiry {value!r} is not a UTC time") from error


def require_maintainer_role(principal: str, account: str) -> None:
    """Refuse an approved principal that is not a role in ``account``, as ``deploy.py`` does."""
    if not re.fullmatch(rf"arn:aws:iam::{re.escape(account)}:role/{ROLE_PATH}", principal):
        raise guards.TargetMismatch(f"MEE_MAINTAINER_ROLE_ARN is not a role in account {account}")


def trust_summary(document: dict, account: str, *, principal: str | None, now: datetime) -> dict:
    """Check the role's trust policy statement by statement.

    Args:
        document: The role's trust policy, as IAM returns it.
        account: The expected account ID.
        principal: The one role that may assume the experiment role for preflight, or None
            when the preflight window must be closed. It must be a role in ``account``.
        now: The current time. An open window's expiry must lie after it, by at most
            ``MAX_WINDOW``.

    Returns:
        Counts and the preflight expiry, never an ARN.

    Raises:
        guards.TargetMismatch: Any statement admits more, or for longer, than allowed.
    """
    if principal is not None:
        require_maintainer_role(principal, account)
    statements = document["Statement"]
    service = [s for s in statements if s.get("Principal") == {"Service": SERVICE}]
    others = [s for s in statements if s not in service]
    if len(service) != 1:
        raise guards.TargetMismatch("The role must have exactly one AgentCore trust statement")
    condition = _exact_statement(service[0], "AgentCore trust")
    source = f"arn:aws:bedrock-agentcore:{guards.REGION}:{account}:runtime/agenteats_mee-*"
    if condition.keys() != {"StringEquals", "ArnLike"}:
        raise guards.TargetMismatch("The AgentCore trust must be conditioned on account and ARN")
    guards.require_equal(
        "trusted Runtime ARN", source, condition["ArnLike"].get("aws:SourceArn", "")
    )
    guards.require_equal(
        "trusted source account", account, condition["StringEquals"].get("aws:SourceAccount", "")
    )
    if len(others) != (0 if principal is None else 1):
        raise guards.TargetMismatch(f"Unexpected preflight statement count: {len(others)}")
    summary: dict = {"service_statements": 1, "preflight_statements": len(others)}
    if principal is None:
        return summary
    summary["preflight_expires"] = _preflight_expiry(others[0], principal, now)
    return summary


def _preflight_expiry(statement: dict, principal: str, now: datetime) -> str:
    """Check the one approved preflight statement and return its expiry."""
    window = _exact_statement(statement, "preflight")
    if statement.get("Principal") != {"AWS": principal}:
        raise guards.TargetMismatch("The preflight principal is not exactly the approved role")
    if window.keys() != {"DateLessThan"} or window["DateLessThan"].keys() != {"aws:CurrentTime"}:
        raise guards.TargetMismatch("The preflight statement must carry exactly one expiry")
    expiry = parse_expiry(window["DateLessThan"]["aws:CurrentTime"])
    if not now < expiry <= now + MAX_WINDOW:
        raise guards.TargetMismatch(
            f"The preflight expiry {expiry:%Y-%m-%dT%H:%M:%SZ} is outside the window"
        )
    return expiry.strftime("%Y-%m-%dT%H:%M:%SZ")


def log_write_decisions(
    iam, role_arn: str, account: str, *, log_group: str, protected: str
) -> dict[str, dict[str, str]]:
    """IAM's decision on each log write for the Runtime's log group and two it must not write.

    Args:
        iam: An IAM client for the maintainer.
        role_arn: The experiment role.
        account: The expected account ID.
        log_group: ``RuntimeLogGroup`` from the Runtime stack's outputs.
        protected: The rehearsal Runtime's ID.

    Returns:
        Each group's ``EvalDecision`` for every action in ``LOG_ACTIONS``.

    Raises:
        guards.TargetMismatch: The log group is not the experiment Runtime's, or a
            simulation did not answer exactly the request it was given.
    """
    if not RUNTIME_LOG_GROUP.fullmatch(log_group):
        raise guards.TargetMismatch(f"{log_group!r} is not the experiment Runtime's log group")
    guards.require_not_protected(log_group, protected)
    base = f"arn:aws:logs:{guards.REGION}:{account}:log-group:"
    rehearsal = f"/aws/bedrock-agentcore/runtimes/{protected}-DEFAULT"
    targets = {
        "experiment runtime": f"{base}{log_group}:log-stream:s",
        "rehearsal runtime": f"{base}{rehearsal}:log-stream:s",
        "aws/spans": f"{base}aws/spans:log-stream:s",
    }
    return {
        name: {action: _simulated(iam, role_arn, action, arn, name) for action in LOG_ACTIONS}
        for name, arn in targets.items()
    }


def _simulated(iam, role_arn: str, action: str, resource: str, name: str) -> str:
    """IAM's decision for one action on one resource, refused unless it answers that request."""
    results = iam.simulate_principal_policy(
        PolicySourceArn=role_arn, ActionNames=[action], ResourceArns=[resource]
    )["EvaluationResults"]
    if len(results) != 1:
        raise guards.TargetMismatch(
            f"IAM simulation of {action} on the {name} log group returned {len(results)} results"
        )
    result = results[0]
    if (result.get("EvalActionName"), result.get("EvalResourceName")) != (action, resource):
        raise guards.TargetMismatch(
            f"IAM simulation answered another request than {action} on the {name} log group"
        )
    return result["EvalDecision"]


def log_writes_ok(decisions: dict[str, dict[str, str]]) -> bool:
    """True only when every group received, for both actions, a decision it may receive."""
    return decisions.keys() == EXPECTED_LOG_WRITES.keys() and all(
        decisions[name].keys() == set(LOG_ACTIONS)
        and all(value in allowed for value in decisions[name].values())
        for name, allowed in EXPECTED_LOG_WRITES.items()
    )


def call(session: boto3.Session, url: str, name: str, arguments: dict) -> tuple[int, bytes]:
    """One SigV4-signed MCP ``tools/call`` to the Gateway, as ``policy_gateway`` sends it."""
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }
    request = AWSRequest(
        method="POST",
        url=url,
        data=json.dumps(payload),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": policy_gateway.PROTOCOL_VERSION,
        },
    )
    credentials = session.get_credentials().get_frozen_credentials()
    SigV4Auth(credentials, "bedrock-agentcore", guards.REGION).add_auth(request)
    response = URLLib3Session(timeout=60).send(request.prepare())
    return response.status_code, response.content


def _create(path: Path, evidence: dict) -> None:
    """Write ``evidence`` to a file that must not exist yet, readable by its owner only."""
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(json.dumps(evidence, indent=1, sort_keys=True) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def write(evidence: dict, name: str) -> Path:
    """Write ``evidence`` under ``phase0/`` as a new 0600 file named for the UTC second."""
    folder = STATE / "phase0"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = folder / f"{name}-{utc_now():%Y%m%dT%H%M%SZ}.json"
    _create(path, evidence)
    return path


class EvidenceFile:
    """One run's evidence file: created by its first save and replaced whole by each later one."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.path: Path | None = None

    def save(self, evidence: dict) -> Path:
        """Write ``evidence``; a reader sees the previous content or the new, never a mix."""
        if self.path is None:
            self.path = write(evidence, self.name)
            return self.path
        staging = self.path.with_name(self.path.name + ".partial")
        _create(staging, evidence)
        os.replace(staging, self.path)
        return self.path


@dataclass(frozen=True)
class Recorded:
    """What one earlier evidence file says about credentials its run may have issued."""

    readable: bool
    expires: datetime | None = None
    window_end: datetime | None = None


UNREADABLE = Recorded(readable=False)


def read_record(path: Path) -> Recorded:
    """Read one earlier evidence file; anything not exactly as this script writes it is unreadable.

    ``assumed: false`` means no credentials were issued. Any other record must carry an
    offset-aware ``issued_credentials_expire_at``. A recorded window end must parse as the
    trust policy writes it. A run killed after the pre-call save has ``assumed: true``, no
    expiry and perhaps a window end; that window end bounds its credentials, because no
    AssumeRole through the preflight statement can succeed after its DateLessThan and the
    script requests 900 s, at most MaxSessionDuration, so window end plus MaxSessionDuration
    plus skew bounds them. Without a window end too, the record is unreadable.
    """
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return UNREADABLE
    if not isinstance(data, dict) or not isinstance(data.get("trust", {}), dict):
        return UNREADABLE
    try:
        window = data.get("trust", {}).get("preflight_expires")
        window_end = None if window is None else parse_expiry(window)
        if data.get("assumed") is False:
            return Recorded(True, None, window_end)
        raw = data.get("issued_credentials_expire_at")
        if raw is None and data.get("assumed") is True and window_end is not None:
            return Recorded(True, None, window_end)
        expires = datetime.fromisoformat(raw)
    except (KeyError, TypeError, ValueError, guards.TargetMismatch):
        return UNREADABLE
    return UNREADABLE if expires.utcoffset() is None else Recorded(True, expires, window_end)


def earlier_records() -> list[Recorded]:
    """Every earlier evidence file of both kinds, ``preflight-`` and ``preflight-refused-``."""
    return [read_record(path) for path in sorted((STATE / "phase0").glob("preflight-*.json"))]


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else moment.isoformat()


def credential_bounds(records: list[Recorded], now: datetime, max_session: timedelta) -> dict:
    """Whether every credential set the earlier records point to has expired, and when.

    Each recorded expiry must have passed by ``SKEW``. So must the latest recorded window
    end plus ``max_session``, the longest session an assumption inside any window could
    have had, whoever made it; with no recorded window end that bound fails. No record at
    all, or any unreadable one, fails.
    """
    expiries = [record.expires for record in records if record.expires is not None]
    windows = [record.window_end for record in records if record.window_end is not None]
    latest = max(expiries, default=None)
    window_end = max(windows, default=None)
    window_bound = None if window_end is None else window_end + max_session
    readable = bool(records) and all(record.readable for record in records)
    return {
        "earlier_preflights": len(records),
        "earlier_unreadable": sum(not record.readable for record in records),
        "earlier_credentials_expire_at": _iso(latest),
        "earlier_credentials_expired": readable and (latest is None or now >= latest + SKEW),
        "latest_window_end": _iso(window_end),
        "window_credentials_expire_by": _iso(window_bound),
        "window_credentials_expired": window_bound is not None and now >= window_bound + SKEW,
        "max_session_seconds": int(max_session.total_seconds()),
        "skew_seconds": int(SKEW.total_seconds()),
    }


def max_session(role: dict) -> timedelta:
    """The longest session the role can issue, from IAM's ``MaxSessionDuration``."""
    seconds = role.get("MaxSessionDuration")
    if type(seconds) is not int or seconds not in SESSION_SECONDS:
        raise guards.TargetMismatch(f"The role's MaxSessionDuration {seconds!r} is not IAM's")
    return timedelta(seconds=seconds)


def assume(
    session: boto3.Session,
    role_arn: str,
    evidence: dict,
    record: EvidenceFile | None = None,
) -> dict:
    """Assume the role for 15 minutes and record the expiry STS gave the credentials.

    ``assumed`` is set, and saved through ``record``, before the call and cleared only when
    STS answers with an error, so an outcome this script cannot know, a timeout, an
    interrupt or a kill, never reads as "no credentials issued". The STS client makes one
    attempt: a retry after a lost success would meet AccessDenied and hide the credentials.

    Returns:
        The credentials STS issued.
    """
    sts = session.client("sts", config=Config(retries={"total_max_attempts": 1}))
    evidence["assumed"] = True
    if record is not None:
        record.save(evidence)
    try:
        granted = sts.assume_role(
            RoleArn=role_arn, RoleSessionName="mee-preflight", DurationSeconds=CREDENTIAL_SECONDS
        )
    except ClientError:
        evidence["assumed"] = False
        raise
    credentials = granted["Credentials"]
    evidence["issued_credentials_expire_at"] = credentials["Expiration"].isoformat()
    return credentials


def role_session(credentials: dict) -> boto3.Session:
    """A session signing with the assumed role's credentials."""
    return boto3.Session(
        aws_access_key_id=credentials["AccessKeyId"],
        aws_secret_access_key=credentials["SecretAccessKey"],
        aws_session_token=credentials["SessionToken"],
        region_name=guards.REGION,
    )


def expect_refused(
    session: boto3.Session,
    role_arn: str,
    evidence: dict,
    now: datetime,
    *,
    max_session: timedelta,
    record: EvidenceFile | None = None,
) -> bool:
    """New assumptions must fail, and no credentials issued for the role may still be valid.

    Closing the trust window stops new assumptions only; it does not revoke credentials
    already issued. An assumption that unexpectedly succeeds here records its own expiry,
    so the next refused check waits for those credentials too. The bounds on earlier
    credentials are ``credential_bounds``.
    """
    records = earlier_records()
    try:
        assume(session, role_arn, evidence, record)
    except ClientError as error:
        evidence["assume"] = error.response["Error"]["Code"]
    else:
        evidence["assume"] = "SUCCEEDED"
    evidence.update(credential_bounds(records, now, max_session))
    return (
        evidence["assume"] == "AccessDenied"
        and evidence["earlier_credentials_expired"]
        and evidence["window_credentials_expired"]
    )


def gateway_decisions(assumed: boto3.Session, url: str, database: str, writer: str) -> dict:
    """Every tool's decision for the assumed role, each diagnostics answer and the wrong pin."""
    decisions: dict[str, str] = {}
    answers: dict[str, str] = {}
    for tool, arguments in allow_arguments(database, writer).items():
        name = DIAGNOSTICS + tool
        decisions[name], answer = decision(name, *call(assumed, url, name, arguments))
        if answer:
            answers[name] = answer
    for tool, owner in TOOL_OWNERS.items():
        name = EXECUTOR + tool
        decisions[name], _ = decision(name, *call(assumed, url, name, deny_arguments(owner)))
    name, arguments = DIAGNOSTICS + WRONG_PIN[0], WRONG_PIN[1]
    probe, _ = decision(name, *call(assumed, url, name, arguments))
    return {"decisions": decisions, "diagnostics_answers": answers, "wrong_pin_probe": probe}


def run_checks(
    session: boto3.Session,
    role_arn: str,
    account: str,
    evidence: dict,
    *,
    log_group: str,
    record: EvidenceFile,
) -> None:
    """Fill ``evidence`` while the window is open; the credentials' expiry reaches disk first.

    Every setting is read, and every check the maintainer's own session makes is run,
    before the role is assumed, so a missing setting issues no credentials. The evidence is
    saved before the AssumeRole call and again as soon as STS returns, before any Gateway
    call.
    """
    url = os.environ["MEE_GATEWAY_URL"]
    if not GATEWAY_URL.fullmatch(url):
        raise guards.TargetMismatch("MEE_GATEWAY_URL is not a Gateway endpoint in the region")
    database, writer = os.environ["MEE_DATABASE_NAME"], os.environ["MEE_WRITER_INSTANCE_ID"]
    evidence["log_writes"] = log_write_decisions(
        session.client("iam"),
        role_arn,
        account,
        log_group=log_group,
        protected=os.environ["PROTECTED_RUNTIME_ID"],
    )
    before = json.loads((STATE / "agent-statements-before.json").read_text())["sha256"]
    control = session.client("bedrock-agentcore-control")
    live = cedar_statements.live_statements(control, os.environ["MEE_POLICY_ENGINE_ID"])
    evidence["agent_statements_unchanged"] = cedar_statements.agent_digest(live) == before
    credentials = assume(session, role_arn, evidence, record)
    record.save(evidence)
    evidence.update(gateway_decisions(role_session(credentials), url, database, writer))
    evidence["verdict"] = (
        verdict(evidence["decisions"])
        and evidence["wrong_pin_probe"] == "DENIED"
        and log_writes_ok(evidence["log_writes"])
        and evidence["agent_statements_unchanged"]
    )


def experiment_role(account: str) -> tuple[boto3.Session, dict, str, dict]:
    """The checked maintainer session, the Runtime stack's outputs, the role's ARN and record."""
    session = boto3.Session()
    guards.require_region(session.region_name)
    guards.require_account(account, session.client("sts").get_caller_identity()["Account"])
    outputs = json.loads((STATE / "runtime-outputs.json").read_text())
    role_name = outputs["RuntimeRoleName"]
    guards.require_experiment_name(role_name.split("-RuntimeRole-")[0])
    guards.require_not_protected(role_name, os.environ.get("PROTECTED_RUNTIME_ID", ""))
    role = session.client("iam").get_role(RoleName=role_name)["Role"]
    return session, outputs, f"arn:aws:iam::{account}:role/{role_name}", role


def open_check(evidence: dict, record: EvidenceFile, now: datetime) -> None:
    """The preflight while the window is open."""
    account = os.environ["EXPECTED_AWS_ACCOUNT_ID"]
    session, outputs, role_arn, role = experiment_role(account)
    principal = os.environ["MEE_MAINTAINER_ROLE_ARN"]
    trust = role["AssumeRolePolicyDocument"]
    evidence["trust"] = trust_summary(trust, account, principal=principal, now=now)
    run_checks(
        session, role_arn, account, evidence, log_group=outputs["RuntimeLogGroup"], record=record
    )


def refused_check(evidence: dict, record: EvidenceFile, now: datetime) -> None:
    """The check after the window is closed."""
    account = os.environ["EXPECTED_AWS_ACCOUNT_ID"]
    session, _, role_arn, role = experiment_role(account)
    trust = role["AssumeRolePolicyDocument"]
    evidence["trust"] = trust_summary(trust, account, principal=None, now=now)
    evidence["verdict"] = expect_refused(
        session, role_arn, evidence, now, max_session=max_session(role), record=record
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--expect-refused", action="store_true")
    args = parser.parse_args()

    def terminate(signum: int, _frame: object) -> None:
        raise SystemExit(128 + signum)

    previous = {sig: signal.signal(sig, terminate) for sig in (signal.SIGTERM, signal.SIGHUP)}
    now = utc_now()
    evidence: dict = {"taken_at": now.isoformat(), "assumed": False, "verdict": False}
    record = EvidenceFile("preflight-refused" if args.expect_refused else "preflight")
    try:
        if args.expect_refused:
            refused_check(evidence, record, now)
        else:
            open_check(evidence, record, now)
    except BaseException as error:
        evidence["error"] = type(error).__name__
        raise
    finally:
        print(record.save(evidence))
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 0 if evidence["verdict"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
