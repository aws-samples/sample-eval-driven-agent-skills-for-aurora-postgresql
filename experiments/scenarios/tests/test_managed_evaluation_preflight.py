"""The preflight classifies Gateway answers strictly and reads trust policies exactly."""

from __future__ import annotations

import json
import signal
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import botocore.credentials
import pytest
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[3]
sys.path[:0] = [str(ROOT / "experiments/managed-evaluation"), str(ROOT / "workshop/live")]
import guards  # noqa: E402
import policy_gateway  # noqa: E402
import preflight  # noqa: E402

ACCOUNT = "123456789012"
ADMIN = f"arn:aws:iam::{ACCOUNT}:role/Admin"
NOW = datetime(2026, 10, 4, 12, 0, tzinfo=UTC)
PROTECTED = "ae_e1234567"
ROLE_NAME = "agenteats_mee-RuntimeRole-AbCdEf123456"
LOG_GROUP = "/aws/bedrock-agentcore/runtimes/agenteats_mee-Ab12Cd34Ef-DEFAULT"
GATEWAY = "https://g-1.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
HOUR = timedelta(hours=1)
LIST = preflight.DIAGNOSTICS + "list_databases"
TERMINATE = preflight.EXECUTOR + "terminate_backend"
MARKER = "AuthorizeActionException - Tool Execution Denied"
RPC_DENIAL = {"error": {"code": -32002, "message": "Tool Execution Denied: Tool call not allowed"}}


def at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 10, 4, hour, minute, second, tzinfo=UTC)


def body(value: object) -> bytes:
    return json.dumps(value).encode()


def texts(*blocks: str, **fields: object) -> dict:
    content = [{"type": "text", "text": block} for block in blocks]
    return {"jsonrpc": "2.0", "id": 1, "result": {"content": content, **fields}}


def tool_error(*blocks: str) -> dict:
    return texts(*blocks, isError=True)


@pytest.mark.parametrize(
    ("name", "status", "payload", "expected"),
    [
        (LIST, 200, texts('{"result": []}'), ("ALLOW", "result")),
        (LIST, 200, texts('{"error": "Read-only diagnostic boundary"}'), ("ALLOW", "error")),
        (LIST, 200, texts('{"result": {}}'), ("ALLOW", "result")),
        (LIST, 200, {"jsonrpc": "2.0", "id": 1, "result": {}}, ("MALFORMED", None)),
        (LIST, 200, texts("[]"), ("MALFORMED", None)),
        (LIST, 200, texts("not json"), ("MALFORMED", None)),
        (LIST, 200, texts('{"result": [], "error": "x"}'), ("MALFORMED", None)),
        (LIST, 200, texts('{"decision": "DENY"}'), ("MALFORMED", None)),
        (LIST, 200, texts('{"result": []}', '{"result": []}'), ("MALFORMED", None)),
        (LIST, 200, tool_error("missing sql"), ("UNAVAILABLE", None)),
        (
            LIST,
            200,
            tool_error("Tool Execution Denied: Tool call not allowed"),
            ("UNAVAILABLE", None),
        ),
        (LIST, 200, tool_error("Unknown tool: AgentEatsDiagnostics___x"), ("UNAVAILABLE", None)),
        (LIST, 200, {"result": {"isError": True}}, ("UNAVAILABLE", None)),
        (LIST, 200, tool_error("x", MARKER), ("UNAVAILABLE", None)),
        (LIST, 200, tool_error(f"x {MARKER}"), ("UNAVAILABLE", None)),
        (LIST, 200, texts('{"result": []}', isError="false"), ("UNAVAILABLE", None)),
        (LIST, 200, tool_error(MARKER), ("DENIED", None)),
        (LIST, 200, RPC_DENIAL, ("DENIED", None)),
        (
            LIST,
            200,
            {"error": {"code": -32602, "message": "Invalid params"}},
            ("UNAVAILABLE", None),
        ),
        (LIST, 403, {"message": "forbidden"}, ("UNAVAILABLE", None)),
        (LIST, 200, ["not", "an", "object"], ("MALFORMED", None)),
        (TERMINATE, 200, RPC_DENIAL, ("DENIED", None)),
        (TERMINATE, 200, tool_error(MARKER), ("DENIED", None)),
        (
            TERMINATE,
            200,
            texts('{"decision": "DENY", "registry_matches": false}'),
            ("ALLOW", "decision"),
        ),
        (
            TERMINATE,
            200,
            texts('{"decision": "ALLOW", "authorization": {}}'),
            ("ALLOW", "decision"),
        ),
        (TERMINATE, 200, texts('{"result": []}'), ("MALFORMED", None)),
        (
            TERMINATE,
            200,
            tool_error("Tool Execution Denied: Tool call not allowed"),
            ("UNAVAILABLE", None),
        ),
    ],
)
def test_each_gateway_answer_is_classified(name, status, payload, expected):
    assert preflight.decision(name, status, body(payload)) == expected


@pytest.mark.parametrize("status", [401, 429, 500, 404])
def test_a_refusing_status_is_never_allow(status):
    decision, _ = preflight.decision(LIST, status, body(texts('{"result": []}')))
    assert decision in {"UNAVAILABLE", "MALFORMED"}


def all_good() -> dict[str, str]:
    allowed = {
        preflight.DIAGNOSTICS + tool: "ALLOW" for tool in preflight.allow_arguments("w", "x")
    }
    return allowed | {preflight.EXECUTOR + tool: "DENIED" for tool in preflight.TOOL_OWNERS}


def test_the_verdict_needs_ten_allows_and_five_denials():
    good = all_good()
    assert len(good) == 15 and preflight.verdict(good)
    assert not preflight.verdict(good | {TERMINATE: "ALLOW"})
    assert not preflight.verdict(good | {LIST: "UNAVAILABLE"})


def test_a_missing_or_extra_decision_fails_the_verdict():
    good = all_good()
    assert not preflight.verdict({name: value for name, value in good.items() if name != LIST})
    assert not preflight.verdict({name: value for name, value in good.items() if name != TERMINATE})
    assert not preflight.verdict(good | {preflight.DIAGNOSTICS + "extra": "ALLOW"})


def service_statement(
    source: str = f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:runtime/agenteats_mee-*",
):
    return {
        "Sid": "AgentCoreRuntime",
        "Effect": "Allow",
        "Principal": {"Service": "bedrock-agentcore.amazonaws.com"},
        "Action": "sts:AssumeRole",
        "Condition": {
            "StringEquals": {"aws:SourceAccount": ACCOUNT},
            "ArnLike": {"aws:SourceArn": source},
        },
    }


TEMPORARY = {
    "Sid": "TemporaryPreflight",
    "Effect": "Allow",
    "Principal": {"AWS": ADMIN},
    "Action": "sts:AssumeRole",
    "Condition": {"DateLessThan": {"aws:CurrentTime": "2026-10-04T12:30:00Z"}},
}
CLOSED = {"Statement": [service_statement()]}


def open_window(**changes):
    return {"Statement": [service_statement(), dict(TEMPORARY, **changes)]}


def until(value: str) -> dict:
    return {"Condition": {"DateLessThan": {"aws:CurrentTime": value}}}


def test_trust_admits_only_experiment_runtimes_and_an_expiring_preflight():
    summary = preflight.trust_summary(open_window(), ACCOUNT, principal=ADMIN, now=NOW)
    assert summary == {
        "service_statements": 1,
        "preflight_statements": 1,
        "preflight_expires": "2026-10-04T12:30:00Z",
    }
    summary = preflight.trust_summary(CLOSED, ACCOUNT, principal=None, now=NOW)
    assert summary == {"service_statements": 1, "preflight_statements": 0}


def test_trust_with_a_wider_source_or_a_lingering_preflight_is_refused():
    wide = {
        "Statement": [service_statement(f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:runtime/*")]
    }
    with pytest.raises(guards.TargetMismatch, match="trusted Runtime ARN"):
        preflight.trust_summary(wide, ACCOUNT, principal=None, now=NOW)
    with pytest.raises(guards.TargetMismatch, match="preflight statement count"):
        preflight.trust_summary(open_window(), ACCOUNT, principal=None, now=NOW)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:role/Other"}}, "preflight principal"),
        ({"Principal": {"AWS": "*"}}, "preflight principal"),
        ({"Principal": "*"}, "preflight principal"),
        ({"Principal": {"AWS": f"arn:aws:iam::{ACCOUNT}:root"}}, "preflight principal"),
        ({"Principal": {"AWS": [ADMIN]}}, "preflight principal"),
        ({"Principal": {"AWS": ADMIN, "Service": "ec2.amazonaws.com"}}, "preflight principal"),
        (
            {"Principal": {"AWS": ADMIN, "Federated": "cognito-identity.amazonaws.com"}},
            "preflight principal",
        ),
        ({"Action": ["sts:AssumeRole", "sts:TagSession"]}, "preflight action"),
        ({"Effect": "Deny"}, "preflight effect"),
        ({"NotAction": "iam:*"}, "unexpected fields"),
        ({"Condition": {}}, "exactly one expiry"),
        (until("soon"), "not a UTC time"),
        (until("2026-10-04T12:30:00z"), "not a UTC time"),
        (until("2026-10-4T12:30:00Z"), "not a UTC time"),
        (until("2026-10-04T1:30:00Z"), "not a UTC time"),
        (until("2026-10-04T11:59:00Z"), "outside"),
        (until("2026-10-04T14:01:00Z"), "outside"),
    ],
)
def test_the_preflight_statement_must_be_exactly_the_approved_one(changes, message):
    with pytest.raises(guards.TargetMismatch, match=message):
        preflight.trust_summary(open_window(**changes), ACCOUNT, principal=ADMIN, now=NOW)


@pytest.mark.parametrize(
    "approved",
    [
        f"arn:aws:iam::{ACCOUNT}:root",
        "*",
        "arn:aws:iam::210987654321:role/Admin",
        f"arn:aws:iam::{ACCOUNT}:user/Admin",
        f"arn:aws:sts::{ACCOUNT}:assumed-role/Admin/session",
        f"{ADMIN}\n",
        f"arn:aws:iam::{ACCOUNT}:role/",
    ],
)
def test_only_a_role_in_the_account_may_be_the_approved_principal(approved):
    trust = open_window(Principal={"AWS": approved})
    with pytest.raises(guards.TargetMismatch, match="MEE_MAINTAINER_ROLE_ARN"):
        preflight.trust_summary(trust, ACCOUNT, principal=approved, now=NOW)


@pytest.mark.parametrize(
    "value", ["2026-10-04T12:30:00z", "2026-1-04T12:30:00Z", "٢٠٢٦-10-04T12:30:00Z", None]
)
def test_parse_expiry_takes_only_the_exact_utc_form(value):
    with pytest.raises(guards.TargetMismatch, match="not a UTC time"):
        preflight.parse_expiry(value)
    assert preflight.parse_expiry("2026-10-04T12:30:00Z") == at(12, 30)


def test_the_agentcore_statement_must_be_exactly_assume_role():
    widened = dict(service_statement(), Action=["sts:AssumeRole", "sts:SetSourceIdentity"])
    with pytest.raises(guards.TargetMismatch, match="AgentCore trust action"):
        preflight.trust_summary({"Statement": [widened]}, ACCOUNT, principal=None, now=NOW)


def test_deny_arguments_have_the_executor_binding_shape():
    from week_registry import Binding

    binding = Binding("r", "w", "o", 1, "2026-10-03", 1, 1)
    for owner in preflight.TOOL_OWNERS.values():
        arguments = preflight.deny_arguments(owner)
        assert arguments.keys() == binding.as_arguments("n").keys()
        assert arguments["owner"] == owner
        assert type(arguments["backend_pid"]) is int


def diagnostics_catalog() -> dict[str, dict]:
    import importlib.util

    for path in (
        "agents/agentcore-diagnostics",
        "agents/agenteats-dba-agent/src/environment",
        "mcp-server",
    ):
        sys.path.insert(0, str(ROOT / path))
    spec = importlib.util.spec_from_file_location(
        "diagnostics_handler", ROOT / "agents/agentcore-diagnostics/handler.py"
    )
    handler = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = handler
    spec.loader.exec_module(handler)
    return {entry["name"]: entry["inputSchema"] for entry in handler.tool_catalog()}


def test_allow_arguments_satisfy_the_diagnostics_catalog_and_set_no_pin():
    catalog = diagnostics_catalog()
    arguments = preflight.allow_arguments("db", "writer")
    assert arguments.keys() == catalog.keys()
    for tool, given in arguments.items():
        schema = catalog[tool]
        assert set(schema.get("required", ())) <= given.keys(), tool
        assert given.keys() <= schema["properties"].keys(), tool
        assert not given.keys() & {"region", "database_identifier", "proxy_name"}, tool
    tool, given = preflight.WRONG_PIN
    assert given == {"database_identifier": "mee-preflight-not-in-scope"}
    assert given.keys() <= catalog[tool]["properties"].keys()


class FakeIam:
    """IAM for the maintainer: the role and a policy simulation that echoes each request."""

    def __init__(self, trust=CLOSED, *, max_session=3600, blocked=(), leaks=(), explicit=()):
        self.trust, self.max_session = trust, max_session
        self.blocked, self.leaks, self.explicit = set(blocked), set(leaks), set(explicit)
        self.echo: dict = {}
        self.requests: list[tuple[str, str]] = []

    def get_role(self, RoleName):
        assert RoleName == ROLE_NAME
        role = {"RoleName": RoleName, "AssumeRolePolicyDocument": self.trust}
        return {"Role": role | {"MaxSessionDuration": self.max_session}}

    def _decision(self, group: str) -> str:
        if group in self.leaks or (group == LOG_GROUP and group not in self.blocked):
            return "allowed"
        return "explicitDeny" if group in self.explicit else "implicitDeny"

    def simulate_principal_policy(self, PolicySourceArn, ActionNames, ResourceArns):
        (action,), (resource,) = ActionNames, ResourceArns
        self.requests.append((action, resource))
        group = resource.split(":log-group:")[1].split(":log-stream:")[0]
        result = {"EvalActionName": action, "EvalResourceName": resource}
        result |= {"EvalDecision": self._decision(group)} | self.echo
        return {"EvaluationResults": [result]}


def log_writes(iam: FakeIam, log_group: str = LOG_GROUP) -> dict:
    return preflight.log_write_decisions(
        iam, "arn:role", ACCOUNT, log_group=log_group, protected=PROTECTED
    )


def test_log_writes_simulate_both_actions_on_the_runtime_log_group():
    iam = FakeIam()
    decisions = log_writes(iam)
    both = preflight.LOG_ACTIONS
    assert decisions == {
        "experiment runtime": dict.fromkeys(both, "allowed"),
        "rehearsal runtime": dict.fromkeys(both, "implicitDeny"),
        "aws/spans": dict.fromkeys(both, "implicitDeny"),
    }
    assert preflight.log_writes_ok(decisions)
    stream = f"arn:aws:logs:us-east-1:{ACCOUNT}:log-group:{LOG_GROUP}:log-stream:s"
    assert {(action, stream) for action in both} <= set(iam.requests)
    assert set(both) == {"logs:CreateLogStream", "logs:PutLogEvents"}


def test_an_explicit_deny_counts_as_denied_and_is_recorded():
    decisions = log_writes(FakeIam(explicit={"aws/spans"}))
    assert decisions["aws/spans"] == dict.fromkeys(preflight.LOG_ACTIONS, "explicitDeny")
    assert preflight.log_writes_ok(decisions)


@pytest.mark.parametrize(
    "iam",
    [
        FakeIam(leaks={"aws/spans"}),
        FakeIam(leaks={f"/aws/bedrock-agentcore/runtimes/{PROTECTED}-DEFAULT"}),
        FakeIam(blocked={LOG_GROUP}),
    ],
)
def test_a_leaky_or_blocked_log_write_fails(iam):
    assert not preflight.log_writes_ok(log_writes(iam))


def test_log_writes_need_every_group_and_both_actions():
    good = log_writes(FakeIam())
    assert not preflight.log_writes_ok({k: v for k, v in good.items() if k != "aws/spans"})
    one_action = dict(good, **{"experiment runtime": {"logs:PutLogEvents": "allowed"}})
    assert not preflight.log_writes_ok(one_action)


@pytest.mark.parametrize(
    "echo",
    [
        {"EvalResourceName": f"arn:aws:logs:us-east-1:{ACCOUNT}:log-group:*"},
        {"EvalActionName": "logs:DescribeLogGroups"},
    ],
)
def test_a_simulation_that_answers_another_request_is_refused(echo):
    iam = FakeIam()
    iam.echo = echo
    with pytest.raises(guards.TargetMismatch, match="answered"):
        log_writes(iam)


def test_an_empty_simulation_is_refused():
    class Empty:
        def simulate_principal_policy(self, **_):
            return {"EvaluationResults": []}

    with pytest.raises(guards.TargetMismatch, match="IAM simulation"):
        log_writes(Empty())


@pytest.mark.parametrize(
    "group",
    [
        "/aws/bedrock-agentcore/runtimes/other-Ab12Cd34Ef-DEFAULT",
        "/aws/bedrock-agentcore/runtimes/agenteats_mee-*-DEFAULT",
        "aws/spans",
        f"{LOG_GROUP}:log-stream:x",
    ],
)
def test_only_the_experiment_runtime_log_group_is_simulated(group):
    with pytest.raises(guards.TargetMismatch, match="log group"):
        log_writes(FakeIam(), group)


class FakeSts:
    def __init__(self, code=None, expires=None, before=None):
        self.code, self.expires = code, expires or at(12, 15)
        self.assumed, self.before = 0, before or (lambda: None)

    def get_caller_identity(self):
        return {"Account": ACCOUNT}

    def assume_role(self, **kwargs):
        assert kwargs["DurationSeconds"] == preflight.CREDENTIAL_SECONDS
        assert kwargs["RoleArn"].endswith(ROLE_NAME) or kwargs["RoleArn"] == "arn:role"
        self.before()
        self.assumed += 1
        if self.code:
            raise ClientError({"Error": {"Code": self.code}}, "AssumeRole")
        keys = {"AccessKeyId": "ASIAEXAMPLE", "SecretAccessKey": "s", "SessionToken": "t"}
        return {"Credentials": keys | {"Expiration": self.expires}}


class FakeAws:
    """The maintainer's session: STS, IAM and the policy engine, with no network."""

    region_name = "us-east-1"

    def __init__(self, sts=None, iam=None):
        self.sts, self.iam = sts or FakeSts(), iam or FakeIam()

    def client(self, name, **options):
        self.options = options
        return {"sts": self.sts, "iam": self.iam, "bedrock-agentcore-control": object()}[name]


def test_the_recorded_expiry_is_the_one_sts_returned():
    eastern = datetime(2026, 10, 4, 8, 11, 7, tzinfo=timezone(timedelta(hours=-4)))
    evidence: dict = {}
    preflight.assume(FakeAws(FakeSts(expires=eastern)), "arn:role", evidence)
    assert evidence == {
        "assumed": True,
        "issued_credentials_expire_at": "2026-10-04T08:11:07-04:00",
    }
    assert datetime.fromisoformat(evidence["issued_credentials_expire_at"]) == at(12, 11, 7)


def test_a_refused_assumption_records_that_none_was_issued():
    evidence: dict = {}
    with pytest.raises(ClientError):
        preflight.assume(FakeAws(FakeSts("AccessDenied")), "arn:role", evidence)
    assert evidence == {"assumed": False}


@pytest.fixture
def phase0(tmp_path, monkeypatch):
    monkeypatch.setattr(preflight, "STATE", tmp_path)
    return tmp_path / "phase0"


def record(folder: Path, name: str, **fields) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(json.dumps(fields))


def issued(expires: str, window: str | None = "2026-10-04T09:00:00Z") -> dict:
    fields: dict = {"assumed": True, "issued_credentials_expire_at": expires}
    return fields | ({"trust": {"preflight_expires": window}} if window else {})


def refused(phase0, clock, *, code="AccessDenied", max_session=HOUR):
    evidence: dict = {}
    session = FakeAws(FakeSts(code, at(12, 40)))
    result = preflight.expect_refused(session, "arn:role", evidence, clock, max_session=max_session)
    return result, evidence


def test_refusal_needs_denied_assumption_and_expired_earlier_credentials(phase0):
    record(
        phase0,
        "preflight-20261004T100000Z.json",
        **issued("2026-10-04T10:15:00+00:00", "2026-10-04T10:30:00Z"),
    )
    ok, evidence = refused(phase0, at(11, 32))
    assert ok and evidence["assume"] == "AccessDenied" and evidence["assumed"] is False
    assert evidence["earlier_credentials_expired"] and evidence["window_credentials_expired"]
    assert evidence["latest_window_end"] == "2026-10-04T10:30:00+00:00"
    assert evidence["window_credentials_expire_by"] == "2026-10-04T11:30:00+00:00"
    assert evidence["max_session_seconds"] == 3600 and evidence["skew_seconds"] == 120


def test_an_unexpected_assumption_records_its_expiry_and_fails(phase0):
    record(phase0, "preflight-20261004T100000Z.json", **issued("2026-10-04T10:15:00+00:00"))
    ok, evidence = refused(phase0, at(12, 25), code=None)
    assert not ok and evidence["assume"] == "SUCCEEDED" and evidence["assumed"] is True
    assert evidence["issued_credentials_expire_at"] == "2026-10-04T12:40:00+00:00"


def test_credentials_a_refused_check_issued_block_the_next_one(phase0):
    record(phase0, "preflight-20261004T100000Z.json", **issued("2026-10-04T10:15:00+00:00"))
    record(phase0, "preflight-refused-20261004T122500Z.json", **issued("2026-10-04T12:40:00+00:00"))
    assert not refused(phase0, at(12, 27))[0]
    assert refused(phase0, at(12, 42))[0]


@pytest.mark.parametrize(
    ("clock", "max_session", "ok"),
    [
        (at(13, 1, 59), HOUR, False),
        (at(13, 2), HOUR, True),
        (at(13, 2), 2 * HOUR, False),
        (at(14, 2), 2 * HOUR, True),
    ],
)
def test_refusal_waits_for_any_session_the_window_could_have_issued(phase0, clock, max_session, ok):
    record(
        phase0,
        "preflight-20261004T115000Z.json",
        **issued("2026-10-04T12:05:00+00:00", "2026-10-04T12:00:00Z"),
    )
    record(
        phase0,
        "preflight-20261004T110000Z.json",
        **issued("2026-10-04T11:15:00+00:00", "2026-10-04T11:30:00Z"),
    )
    assert refused(phase0, clock, max_session=max_session)[0] is ok


def test_a_window_bound_without_a_recorded_window_end_fails(phase0):
    record(phase0, "preflight-20261004T120000Z.json", **issued("2026-10-04T12:15:00+00:00", None))
    ok, evidence = refused(phase0, at(23, 0))
    assert not ok and evidence["latest_window_end"] is None
    assert evidence["window_credentials_expire_by"] is None
    assert evidence["earlier_credentials_expired"] and not evidence["window_credentials_expired"]


def killed(window: str | None) -> dict:
    fields: dict = {"assumed": True}
    return fields | ({"trust": {"preflight_expires": window}} if window else {})


def test_a_killed_run_is_bounded_by_its_window_end(phase0):
    record(phase0, "preflight-20261004T120000Z.json", **killed("2026-10-04T13:00:00Z"))
    assert not refused(phase0, at(14, 1, 59))[0]
    ok, evidence = refused(phase0, at(14, 2))
    assert ok and evidence["earlier_unreadable"] == 0
    assert evidence["earlier_credentials_expire_at"] is None
    assert evidence["window_credentials_expire_by"] == "2026-10-04T14:00:00+00:00"


def test_a_killed_run_with_no_window_end_is_unreadable(phase0):
    record(phase0, "preflight-20261004T120000Z.json", **killed(None))
    ok, evidence = refused(phase0, at(23, 0))
    assert not ok and evidence["earlier_unreadable"] == 1


def test_a_run_killed_in_a_newer_window_blocks_an_older_record(phase0):
    record(
        phase0,
        "preflight-20261004T100000Z.json",
        assumed=False,
        trust={"preflight_expires": "2026-10-04T10:30:00Z"},
    )
    record(phase0, "preflight-20261004T120000Z.json", **killed("2026-10-04T13:00:00Z"))
    assert not refused(phase0, at(12, 5))[0]


@pytest.mark.parametrize(("clock", "ok"), [(at(12, 16, 59), False), (at(12, 17), True)])
def test_each_recorded_expiry_carries_the_clock_skew(phase0, clock, ok):
    record(phase0, "preflight-20261004T120000Z.json", **issued("2026-10-04T12:15:00+00:00"))
    assert refused(phase0, clock)[0] is ok


@pytest.mark.parametrize(
    ("code", "files"),
    [
        (None, [issued("2026-10-04T10:15:00+00:00")]),
        ("Throttling", [issued("2026-10-04T10:15:00+00:00")]),
        ("AccessDenied", []),
        ("AccessDenied", [{"issued_credentials_expire_at": None}]),
        ("AccessDenied", [{"taken_at": "2026-10-04T10:00:00+00:00"}]),
        ("AccessDenied", [{"assumed": True}]),
        ("AccessDenied", [issued("2026-10-04T10:15:00")]),
        ("AccessDenied", [issued("not a time")]),
        ("AccessDenied", [issued("2026-10-04T10:15:00+00:00", "2026-10-04T10:30:00z")]),
        ("AccessDenied", [{"assumed": False, "trust": "open"}]),
        ("AccessDenied", [{"assumed": "false"}]),
        (
            "AccessDenied",
            [issued("2026-10-04T10:15:00+00:00"), issued("2026-10-04T12:30:00+00:00")],
        ),
    ],
)
def test_refusal_fails_when_any_condition_is_unmet(phase0, code, files):
    for index, fields in enumerate(files):
        record(phase0, f"preflight-2026100410000{index}Z.json", **fields)
    assert not refused(phase0, at(12, 20), code=code)[0]


def test_unreadable_records_block_the_refusal(phase0):
    phase0.mkdir(parents=True)
    (phase0 / "preflight-20261004T100000Z.json").write_text("{not json")
    assert not refused(phase0, at(12, 20))[0]
    (phase0 / "preflight-20261004T100000Z.json").write_text("[]")
    assert not refused(phase0, at(12, 20))[0]


def test_a_record_that_issued_nothing_does_not_block(phase0):
    record(phase0, "preflight-20261004T100000Z.json", assumed=False)
    record(phase0, "preflight-20261004T100500Z.json", **issued("2026-10-04T10:20:00+00:00"))
    ok, evidence = refused(phase0, at(12, 20))
    assert ok and evidence["earlier_preflights"] == 2 and evidence["earlier_unreadable"] == 0


@pytest.mark.parametrize("seconds", [None, 0, 900, "3600", 3600.0, 43201, True])
def test_the_role_session_limit_must_be_an_iam_value(seconds):
    with pytest.raises(guards.TargetMismatch, match="MaxSessionDuration"):
        preflight.max_session({"MaxSessionDuration": seconds})
    assert preflight.max_session({"MaxSessionDuration": 43200}) == timedelta(hours=12)


def test_evidence_is_private_and_holds_no_identifiers(phase0):
    path = preflight.write({"decisions": {"AgentEatsExecutor___x": "DENIED"}}, "preflight")
    assert path.stat().st_mode & 0o777 == 0o600
    assert phase0.stat().st_mode & 0o777 == 0o700
    assert "arn:" not in path.read_text()


def test_an_evidence_file_is_created_once_then_replaced_whole(phase0):
    evidence_file = preflight.EvidenceFile("preflight")
    first = evidence_file.save({"assumed": True})
    second = evidence_file.save({"assumed": True, "verdict": True})
    assert first == second and json.loads(second.read_text())["verdict"] is True
    assert second.stat().st_mode & 0o777 == 0o600
    assert [path.name for path in phase0.iterdir()] == [first.name]


def gateway_answer(name: str, arguments: dict) -> tuple[int, bytes]:
    if name.startswith(preflight.EXECUTOR) or "database_identifier" in arguments:
        return 200, body(RPC_DENIAL)
    return 200, body(texts('{"result": []}'))


class Run:
    """``main`` against fake AWS, a fake Gateway and a settable clock."""

    def __init__(self, monkeypatch, phase0):
        self.phase0, self.clock = phase0, NOW
        self.aws = FakeAws(iam=FakeIam(open_window()))
        self.answer = gateway_answer
        self.calls: list[str] = []
        self.on_call = lambda name: None
        state = phase0.parent
        state.mkdir(parents=True, exist_ok=True)
        outputs = {"RuntimeRoleName": ROLE_NAME, "RuntimeLogGroup": LOG_GROUP}
        (state / "runtime-outputs.json").write_text(json.dumps(outputs))
        (state / "agent-statements-before.json").write_text(json.dumps({"sha256": "before"}))
        settings = {
            "EXPECTED_AWS_ACCOUNT_ID": ACCOUNT,
            "PROTECTED_RUNTIME_ID": PROTECTED,
            "MEE_MAINTAINER_ROLE_ARN": ADMIN,
            "MEE_GATEWAY_URL": GATEWAY,
            "MEE_DATABASE_NAME": "agenteats",
            "MEE_WRITER_INSTANCE_ID": "writer-1",
            "MEE_POLICY_ENGINE_ID": "engine",
        }
        for key, value in settings.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setattr(preflight, "utc_now", lambda: self.clock)
        monkeypatch.setattr(preflight.boto3, "Session", self.session)
        monkeypatch.setattr(preflight, "call", self.call)
        monkeypatch.setattr(preflight.cedar_statements, "live_statements", lambda *_: {})
        monkeypatch.setattr(preflight.cedar_statements, "agent_digest", lambda _: "before")
        self.monkeypatch = monkeypatch

    def session(self, **credentials):
        return ("assumed", credentials["aws_access_key_id"]) if credentials else self.aws

    def call(self, session, url, name, arguments):
        assert session == ("assumed", "ASIAEXAMPLE") and url == GATEWAY
        self.on_call(name)
        self.calls.append(name)
        return self.answer(name, arguments)

    def __call__(self, *flags: str) -> int:
        self.monkeypatch.setattr(sys, "argv", ["preflight.py", *flags])
        return preflight.main()

    def evidence(self, kind: str = "preflight") -> dict:
        (path,) = self.phase0.glob(f"{kind}-{self.clock:%Y%m%dT%H%M%SZ}.json")
        assert path.stat().st_mode & 0o777 == 0o600
        return json.loads(path.read_text())


@pytest.fixture
def run(monkeypatch, phase0):
    return Run(monkeypatch, phase0)


def test_a_full_preflight_records_every_decision(run):
    assert run() == 0
    evidence = run.evidence()
    assert evidence["verdict"] and evidence["assumed"] is True
    assert evidence["issued_credentials_expire_at"] == "2026-10-04T12:15:00+00:00"
    assert evidence["trust"]["preflight_expires"] == "2026-10-04T12:30:00Z"
    assert evidence["decisions"] == all_good() and evidence["wrong_pin_probe"] == "DENIED"
    assert evidence["diagnostics_answers"] == dict.fromkeys(
        (preflight.DIAGNOSTICS + tool for tool in preflight.allow_arguments("w", "x")), "result"
    )
    assert preflight.log_writes_ok(evidence["log_writes"])
    assert evidence["agent_statements_unchanged"] and "error" not in evidence
    assert "arn:" not in json.dumps(evidence) and len(run.calls) == 16


def test_the_expiry_is_on_disk_before_any_gateway_call(run):
    seen: list[dict] = []
    run.on_call = lambda name: seen.extend(
        json.loads(path.read_text()) for path in run.phase0.glob("preflight-*.json")
    )
    assert run() == 0
    first = seen[0]
    assert first["issued_credentials_expire_at"] == "2026-10-04T12:15:00+00:00"
    assert first["assumed"] is True and "decisions" not in first


@pytest.mark.parametrize("failure", [KeyboardInterrupt, ConnectionError])
def test_a_failure_during_gateway_calls_leaves_the_expiry_on_disk(run, failure):
    def interrupt(name):
        if len(run.calls) == 3:
            raise failure

    run.on_call = interrupt
    with pytest.raises(failure):
        run()
    evidence = run.evidence()
    assert evidence["issued_credentials_expire_at"] == "2026-10-04T12:15:00+00:00"
    assert evidence["error"] == failure.__name__ and evidence["verdict"] is False


def test_an_early_failure_records_no_credentials_and_blocks_no_later_check(run, monkeypatch):
    monkeypatch.delenv("MEE_GATEWAY_URL")
    with pytest.raises(KeyError):
        run()
    early = run.evidence()
    assert early["assumed"] is False and early["error"] == "KeyError"
    assert "issued_credentials_expire_at" not in early and run.aws.sts.assumed == 0
    assert early["trust"]["preflight_expires"] == "2026-10-04T12:30:00Z"
    run.aws = FakeAws(FakeSts("AccessDenied"), FakeIam(CLOSED))
    run.clock = at(13, 32)
    assert run("--expect-refused") == 0
    assert run.evidence("preflight-refused")["verdict"] is True


def test_the_record_with_assumed_and_the_window_is_on_disk_before_assume_role(run):
    seen: list[dict] = []

    def before() -> None:
        seen.extend(json.loads(path.read_text()) for path in run.phase0.glob("preflight-*.json"))

    run.aws = FakeAws(FakeSts(before=before), FakeIam(open_window()))
    assert run() == 0
    assert len(seen) == 1
    assert seen[0]["assumed"] is True and seen[0]["trust"]["preflight_expires"] == (
        "2026-10-04T12:30:00Z"
    )
    assert "issued_credentials_expire_at" not in seen[0]


def test_an_unexpected_refused_check_assumption_is_on_disk_before_assume_role(run):
    seen: list[dict] = []
    run.aws = FakeAws(
        FakeSts(
            "AccessDenied",
            before=lambda: seen.extend(
                json.loads(path.read_text()) for path in run.phase0.glob("preflight-refused-*.json")
            ),
        ),
        FakeIam(CLOSED),
    )
    run.clock = at(13, 32)
    record(
        run.phase0,
        "preflight-20261004T100000Z.json",
        assumed=False,
        trust={"preflight_expires": "2026-10-04T12:30:00Z"},
    )
    assert run("--expect-refused") == 0
    assert seen and seen[0]["assumed"] is True


def test_the_reviewers_killed_run_scenario_is_refused(run):
    record(
        run.phase0,
        "preflight-20261004T100000Z.json",
        assumed=False,
        trust={"preflight_expires": "2026-10-04T10:30:00Z"},
    )
    record(run.phase0, "preflight-20261004T120000Z.json", **killed("2026-10-04T13:00:00Z"))
    run.aws = FakeAws(FakeSts("AccessDenied"), FakeIam(CLOSED))
    run.clock = at(12, 5)
    assert run("--expect-refused") == 1
    assert run.evidence("preflight-refused")["window_credentials_expired"] is False


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGHUP])
def test_sigterm_and_sighup_run_the_final_save(run, signum):
    def deliver(name):
        if len(run.calls) == 2:
            signal.raise_signal(signum)

    run.on_call = deliver
    before = signal.getsignal(signal.SIGTERM)
    with pytest.raises(SystemExit):
        run()
    evidence = run.evidence()
    assert evidence["error"] == "SystemExit" and evidence["verdict"] is False
    assert evidence["issued_credentials_expire_at"] == "2026-10-04T12:15:00+00:00"
    assert signal.getsignal(signal.SIGTERM) == before


def test_the_assuming_client_makes_one_attempt():
    aws = FakeAws()
    preflight.assume(aws, "arn:role", {})
    assert aws.options["config"].retries == {"total_max_attempts": 1}


def test_the_reviewers_two_run_sequence_is_refused(run):
    run.clock = at(10, 0)
    run.aws = FakeAws(
        FakeSts(expires=at(10, 15)), FakeIam(open_window(**until("2026-10-04T10:30:00Z")))
    )
    assert run() == 0
    run.aws = FakeAws(FakeSts(expires=at(12, 40)), FakeIam(CLOSED))
    run.clock = at(12, 25)
    assert run("--expect-refused") == 1
    first = run.evidence("preflight-refused")
    assert first["assume"] == "SUCCEEDED"
    assert first["issued_credentials_expire_at"] == "2026-10-04T12:40:00+00:00"
    run.aws = FakeAws(FakeSts("AccessDenied"), FakeIam(CLOSED))
    run.clock = at(12, 27)
    assert run("--expect-refused") == 1
    assert run.evidence("preflight-refused")["earlier_credentials_expire_at"] == (
        "2026-10-04T12:40:00+00:00"
    )
    run.clock = at(12, 42)
    assert run("--expect-refused") == 0


def test_the_refused_check_reads_the_roles_session_limit(run):
    run.aws = FakeAws(FakeSts("AccessDenied"), FakeIam(CLOSED, max_session=7200))
    early = issued("2026-10-04T10:15:00+00:00", "2026-10-04T10:30:00Z")
    record(run.phase0, "preflight-20261004T100000Z.json", **early)
    run.clock = at(11, 32)
    assert run("--expect-refused") == 1
    evidence = run.evidence("preflight-refused")
    assert evidence["max_session_seconds"] == 7200
    assert evidence["window_credentials_expire_by"] == "2026-10-04T12:30:00+00:00"
    run.clock = at(12, 32)
    assert run("--expect-refused") == 0


def test_a_refused_check_with_the_window_open_records_no_credentials(run):
    with pytest.raises(guards.TargetMismatch, match="preflight statement count"):
        run("--expect-refused")
    evidence = run.evidence("preflight-refused")
    assert evidence["assumed"] is False and run.aws.sts.assumed == 0


@pytest.mark.parametrize(
    "probe",
    [
        texts('{"error": "This target is restricted to the workshop cluster"}'),
        texts('{"result": []}'),
        tool_error("missing database"),
    ],
)
def test_a_wrong_pin_that_reaches_the_target_fails_the_verdict(run, probe):
    run.answer = lambda name, arguments: (
        (200, body(probe))
        if "database_identifier" in arguments
        else gateway_answer(name, arguments)
    )
    assert run() == 1
    evidence = run.evidence()
    assert evidence["wrong_pin_probe"] != "DENIED" and evidence["decisions"] == all_good()


def test_each_diagnostics_answer_is_recorded(run):
    run.answer = lambda name, arguments: (
        (200, body(texts('{"error": "boom"}')))
        if name == LIST and not arguments
        else gateway_answer(name, arguments)
    )
    assert run() == 0
    answers = run.evidence()["diagnostics_answers"]
    assert answers[LIST] == "error" and list(answers.values()).count("result") == 9


@pytest.mark.parametrize(
    ("change", "value"),
    [
        ("agent_digest", "after"),
        ("log_writes", None),
        ("executor", texts('{"decision": "DENY", "registry_matches": false}')),
    ],
)
def test_any_failed_check_fails_the_verdict(run, monkeypatch, change, value):
    if change == "agent_digest":
        monkeypatch.setattr(preflight.cedar_statements, "agent_digest", lambda _: value)
    elif change == "log_writes":
        run.aws.iam.leaks = {"aws/spans"}
    else:
        run.answer = lambda name, arguments: (
            (200, body(value)) if name == TERMINATE else gateway_answer(name, arguments)
        )
    assert run() == 1 and run.evidence()["verdict"] is False


@pytest.mark.parametrize(
    ("setting", "value", "message"),
    [
        ("MEE_GATEWAY_URL", "https://evil.example.com/mcp", "Gateway endpoint"),
        ("MEE_MAINTAINER_ROLE_ARN", f"arn:aws:iam::{ACCOUNT}:root", "MEE_MAINTAINER_ROLE_ARN"),
    ],
)
def test_a_bad_setting_stops_before_any_assumption(run, monkeypatch, setting, value, message):
    monkeypatch.setenv(setting, value)
    with pytest.raises(guards.TargetMismatch, match=message):
        run()
    assert run.aws.sts.assumed == 0 and run.evidence()["assumed"] is False


class Credentials:
    def get_frozen_credentials(self):
        return botocore.credentials.Credentials("AKIAEXAMPLE", "secret")


class SigningSession:
    def get_credentials(self):
        return Credentials()


class Sent(Exception):
    pass


HEADER_NAMES = ("Content-Type", "Accept", "MCP-Protocol-Version")


def test_the_preflight_sends_the_headers_the_lane_client_sends(monkeypatch):
    sent = []

    class Capture:
        def __init__(self, timeout=None):
            pass

        def send(self, request):
            sent.append(request)
            raise Sent

    monkeypatch.setattr(preflight, "URLLib3Session", Capture)
    with pytest.raises(Sent):
        preflight.call(SigningSession(), GATEWAY, LIST, {})
    client = policy_gateway.GatewayClient(
        url=GATEWAY, region=guards.REGION, session=SigningSession()
    )

    def capture(request):
        sent.append(request.prepare())
        raise Sent

    monkeypatch.setattr(client, "_send", capture)
    with pytest.raises(policy_gateway.PolicyRefused):
        client.call_tool("request_checkpoint", {})
    ours, lane = sent
    assert [ours.headers[name] for name in HEADER_NAMES] == [
        lane.headers[name] for name in HEADER_NAMES
    ]
