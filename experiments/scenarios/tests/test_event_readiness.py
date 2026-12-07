"""The event readiness check: credential files, records, fleet rows and each probe's verdict.

The probes' AWS and database calls run only on an event box; these tests hold the decisions
they feed, including the positive controls: a Cedar DENY counts only beside an ALLOW that
reached the executor, and a slot's absence counts only after the same view showed it.
"""

from __future__ import annotations

import importlib.util
import json
import ssl
import subprocess
import sys
import time
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "event_readiness", ROOT / "scripts/event_readiness.py"
)
assert SPEC and SPEC.loader
readiness = importlib.util.module_from_spec(SPEC)
sys.modules["event_readiness"] = readiness
SPEC.loader.exec_module(readiness)

NOW = datetime(2026, 12, 1, 7, 0, tzinfo=UTC)
#: URL userinfo in test hosts, kept apart so the public-identity scan does not read it as an email.
AT = "@"
REAL_HTTPS_GET = readiness.https_get
DEFAULT_PAUSE = readiness.WEB_PAUSE_SECONDS
CONSOLE_BLOCK = (
    'export AWS_ACCESS_KEY_ID="ASIAEXAMPLE"\n'
    'export AWS_SECRET_ACCESS_KEY="secret/with+chars"\n'
    'export AWS_SESSION_TOKEN="IQoJb3JpZ2luX2VjEXAMPLE+/=="'
)


def record(ready: bool = True, hours_ago: float = 1, verdict: str | None = None) -> dict:
    lines = [readiness.ok("setup", "the bootstrap's gates passed")]
    if not ready:
        lines.append(readiness.fail("wal2json", verdict or "the temporary slot failed"))
    return readiness.build_record(
        lines, "i-0123456789abcdef0", "us-east-1", NOW - timedelta(hours=hours_ago)
    )


# ── Credential files ────────────────────────────────────────────────────────


def test_a_console_block_with_a_region_appended_on_its_own_line():
    values = readiness.parse_assignments(CONSOLE_BLOCK + "\nAWS_DEFAULT_REGION=us-east-1\n")
    assert values["AWS_SESSION_TOKEN"] == "IQoJb3JpZ2luX2VjEXAMPLE+/=="
    assert values["AWS_SECRET_ACCESS_KEY"] == "secret/with+chars"
    assert values["AWS_DEFAULT_REGION"] == "us-east-1"


@pytest.mark.parametrize(
    "appended", ["AWS_DEFAULT_REGION=us-west-2", "export AWS_DEFAULT_REGION=us-west-2"]
)
def test_a_region_glued_onto_the_quoted_token_is_separated(appended):
    values = readiness.parse_assignments(CONSOLE_BLOCK + appended)
    assert values["AWS_SESSION_TOKEN"] == "IQoJb3JpZ2luX2VjEXAMPLE+/=="
    assert values["AWS_DEFAULT_REGION"] == "us-west-2"


def test_a_region_glued_onto_an_unquoted_token_is_separated():
    text = (
        "AWS_ACCESS_KEY_ID=ASIA\nAWS_SECRET_ACCESS_KEY=s\n"
        "AWS_SESSION_TOKEN=IQoJ+ab/c==AWS_DEFAULT_REGION=us-east-1"
    )
    values = readiness.parse_assignments(text)
    assert values["AWS_SESSION_TOKEN"] == "IQoJ+ab/c=="
    assert values["AWS_DEFAULT_REGION"] == "us-east-1"


def test_the_file_is_parsed_and_never_executed(tmp_path):
    marker = tmp_path / "ran"
    values = readiness.parse_assignments(f'export AWS_REGION="$(touch {marker})"\n')
    assert not marker.exists()
    assert values["AWS_REGION"] == f"$(touch {marker})"


def test_account_files_come_in_name_order_and_refuse_wider_permissions(tmp_path):
    for name in ("b.env", "a.env"):
        (tmp_path / name).write_text(CONSOLE_BLOCK)
        (tmp_path / name).chmod(0o600)
    assert [path.name for path in readiness.account_files(tmp_path)] == ["a.env", "b.env"]
    (tmp_path / "b.env").chmod(0o640)
    with pytest.raises(readiness.UsageError, match="readable by group or others"):
        readiness.account_files(tmp_path)


def test_an_empty_or_missing_folder_is_a_usage_error(tmp_path):
    with pytest.raises(readiness.UsageError, match=r"no \*\.env"):
        readiness.account_files(tmp_path)
    assert readiness.main(["--accounts", str(tmp_path / "missing")]) == 2


# ── Records and rows ────────────────────────────────────────────────────────


def test_a_record_is_ready_only_when_every_line_is_ok():
    assert record()["ready"] is True
    assert record()["verdict"] == readiness.READY
    failing = record(ready=False, verdict="decoding returned 'ERROR'")
    assert failing["ready"] is False
    assert failing["verdict"] == "wal2json: decoding returned 'ERROR'"


def test_a_warning_also_makes_the_record_not_ready():
    lines = [readiness.ok("setup", "ok"), readiness.Line("WARN", "reader endpoint", "slow")]
    assert readiness.verdict(lines) == "reader endpoint: slow"


def explain() -> str:
    return "CREATE_COMPLETE"


@pytest.mark.parametrize(
    ("given", "status", "ready"),
    [
        (record(), "✅ READY FOR LAB 1", True),
        (record(ready=False), "❌ wal2json: the temporary slot failed", False),
        (record(hours_ago=30), "⚠️ STALE (30h)", False),
        (record(hours_ago=80), "⚠️ STALE (3d 8h)", False),
        (None, "⚠️ no record (CREATE_COMPLETE)", False),
    ],
)
def test_each_kind_of_row(given, status, ready):
    row = readiness.row_from_record("111122223333", "us-east-1", given, 24, NOW, explain)
    assert (row.status, row.ready) == (status, ready)


@pytest.mark.parametrize(
    ("stack", "status"),
    [
        (
            "ROLLBACK_COMPLETE: Editor: Participant psql could NOT reach Aurora",
            "❌ setup failed: Editor: Participant psql could NOT reach Aurora",
        ),
        ("ROLLBACK_FAILED", "❌ setup failed: ROLLBACK_FAILED"),
        ("CREATE_IN_PROGRESS", "⚠️ no record (CREATE_IN_PROGRESS)"),
        ("CREATE_COMPLETE", "⚠️ no record (CREATE_COMPLETE)"),
        ("no workshop stack in this Region", "⚠️ no record (no workshop stack in this Region)"),
    ],
)
def test_a_failed_setup_is_red_even_when_its_rollback_took_the_record(stack, status):
    row = readiness.row_from_record("111122223333", "us-east-1", None, 24, NOW, lambda: stack)
    assert row.status.startswith(status)
    assert row.ready is False


def test_an_unreadable_stack_still_gives_a_row():
    def broken() -> str:
        raise PermissionError("no describe")

    row = readiness.row_from_record("111122223333", "us-east-1", None, 24, NOW, broken)
    assert row.status == "⚠️ cannot read: PermissionError"


def test_the_table_lists_rows_in_order_then_the_count():
    rows = [
        readiness.row_from_record("111122223333", "us-east-1", record(), 24, NOW, explain),
        readiness.row_from_record(
            "444455556666", "us-west-2", None, 24, NOW, lambda: "CREATE_COMPLETE"
        ),
    ]
    lines = readiness.render_table(rows)
    assert lines[0].split() == ["Account", "Region", "Instance", "Recorded", "(UTC)", "Status"]
    assert lines[1].startswith("111122223333") and lines[1].endswith("✅ READY FOR LAB 1")
    assert "2026-12-01 06:00" in lines[1]
    assert lines[2].startswith("444455556666") and "⚠️ no record" in lines[2]
    assert lines[-1] == "1 of 2 ready"


def test_the_fleet_exits_0_only_when_every_row_is_ready(tmp_path, monkeypatch, capsys):
    stale = _Account("CREATE_COMPLETE", fresh_record(hours=30), number="444455556666")
    accounts = {
        "a.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
        "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="777788889999"),
    }
    _sweep_files(tmp_path, monkeypatch, accounts)
    assert readiness.main(["--accounts", str(tmp_path)]) == 0
    _sweep_files(tmp_path, monkeypatch, {"a.env": accounts["token-a.env"], "b.env": stale})
    assert readiness.main(["--accounts", str(tmp_path)]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == "1 of 2 ready"


def test_a_file_without_keys_or_region_is_a_row_not_a_crash(tmp_path):
    path = tmp_path / "a.env"
    path.write_text(CONSOLE_BLOCK)
    row = readiness.read_account(path, live=False, max_age_hours=24, cap=180)
    assert row.status == "⚠️ cannot read: no AWS_DEFAULT_REGION (a.env)"
    path.write_text("AWS_DEFAULT_REGION=us-east-1\n")
    assert "no AWS_ACCESS_KEY_ID" in readiness.read_account(path, False, 24, 180).status


def test_expired_credentials_name_the_error_and_the_file(tmp_path, monkeypatch):
    class Expired(Exception):
        response = {"Error": {"Code": "ExpiredToken"}}

    class Session:
        def client(self, _service):
            raise Expired("token expired")

    path = tmp_path / "acct.env"
    path.write_text(CONSOLE_BLOCK + "\nAWS_DEFAULT_REGION=us-east-1\n")
    monkeypatch.setattr(readiness, "_account_session", lambda _values: Session())
    row = readiness.read_account(path, live=False, max_age_hours=24, cap=180)
    assert row.status == "⚠️ cannot read: ExpiredToken (acct.env)"
    assert row.account == "-"


# ── One bad account never hides another ─────────────────────────────────────


def test_one_key_given_two_values_is_refused_and_one_value_twice_is_not(tmp_path):
    path = tmp_path / "a.env"
    path.write_text(
        CONSOLE_BLOCK + "\nAWS_DEFAULT_REGION=us-east-1\nAWS_DEFAULT_REGION=us-west-2\n"
    )
    assert readiness.read_account(path, False, 24, 180).status == (
        "⚠️ cannot read: DuplicateKey (a.env)"
    )
    path.write_text(
        CONSOLE_BLOCK + "\nAWS_DEFAULT_REGION=us-east-1\nexport AWS_DEFAULT_REGION=us-east-1\n"
    )
    assert readiness.parse_assignments(path.read_text())["AWS_DEFAULT_REGION"] == "us-east-1"


@pytest.mark.parametrize("region", ["us-east-1x", "IQoJb3JpZ2luX2Vj", "us_east_1", "east-1"])
def test_a_region_that_is_not_one_is_refused_and_never_printed(tmp_path, region):
    path = tmp_path / "a.env"
    path.write_text(CONSOLE_BLOCK + f"\nAWS_DEFAULT_REGION={region}\n")
    row = readiness.read_account(path, False, 24, 180)
    assert row.status == "⚠️ cannot read: AWS_DEFAULT_REGION is not a Region (a.env)"
    assert region not in "\n".join(readiness.render_table([row]))


@pytest.mark.parametrize("region", ["us-east-1", "us-west-2", "ap-southeast-2", "us-gov-west-1"])
def test_a_real_region_is_accepted(region):
    assert readiness.REGION.fullmatch(region)


@pytest.mark.parametrize(
    "bad",
    [
        {**record(), "recorded_at": "2026-12-01T06:00:00"},
        {**record(), "recorded_at": (NOW + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")},
        {"verdict": "READY FOR LAB 1", "ready": True},
    ],
)
def test_a_record_with_no_usable_time_is_malformed_not_fresh(bad):
    row = readiness.row_from_record("111122223333", "us-east-1", bad, 24, NOW, explain)
    assert (row.status, row.ready) == ("⚠️ cannot read: MalformedRecord", False)


@pytest.mark.parametrize(
    "fields",
    [
        {"ready": True, "verdict": "wal2json: the temporary slot failed"},
        {"ready": "no", "verdict": "READY FOR LAB 1"},
        {"ready": False, "verdict": "READY FOR LAB 1"},
        {"ready": True, "verdict": None},
    ],
)
def test_ready_and_verdict_must_agree_or_the_record_is_malformed(fields):
    row = readiness.row_from_record("1", "us-east-1", {**record(), **fields}, 24, NOW, explain)
    assert (row.status, row.ready) == ("⚠️ cannot read: MalformedRecord", False)


@pytest.mark.parametrize(
    ("ahead", "status"), [(299, "✅ READY FOR LAB 1"), (301, "⚠️ cannot read: MalformedRecord")]
)
def test_a_record_may_be_at_most_five_minutes_ahead_of_the_laptop(ahead, status):
    ahead_of_now = {
        **record(),
        "recorded_at": (NOW + timedelta(seconds=ahead)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    assert (
        readiness.row_from_record("1", "us-east-1", ahead_of_now, 24, NOW, explain).status == status
    )


def test_record_text_is_one_bounded_line_and_odd_values_never_break_the_table():
    long = {**record(ready=False, verdict="x" * 500 + "\nsecond line")}
    row = readiness.row_from_record("1", "us-east-1", long, 24, NOW, explain)
    assert "\n" not in row.status and len(row.status) <= len("❌ ") + readiness.SHOWN_CHARS
    broken = {**record(ready=False, verdict="failed\r\nnow\x1b[31m")}
    row = readiness.row_from_record("1", "us-east-1", broken, 24, NOW, explain)
    assert row.status == "❌ wal2json: failed  now [31m"
    assert len(readiness.render_table([row])) == 3
    odd = readiness.Row("1", "us-east-1", 5, None, "⚠️ x", False)  # type: ignore[arg-type]
    assert readiness.render_table([odd])[1].split()[:4] == ["1", "us-east-1", "5", "None"]
    skipped = {"skipped": "lab in progress (Lab 1)", "previous": {**record(), "instance_id": 5}}
    row = readiness.row_from_record("1", "us-east-1", skipped, 24, NOW, explain)
    assert row.instance == "5"
    assert readiness.render_table([row])[-1] == "0 of 1 ready"


def test_only_a_credential_key_given_twice_is_refused():
    assert readiness.parse_assignments("FOO=1\nFOO=2\n")["FOO"] == "2"
    with pytest.raises(readiness.DuplicateKey):
        readiness.parse_assignments("AWS_ACCESS_KEY_ID=A\nAWS_ACCESS_KEY_ID=B\n")


class _Pages:
    """A readiness log group as ``filter_log_events`` pages it."""

    exceptions = type("Exceptions", (), {"ResourceNotFoundException": LookupError})

    def __init__(self, pages: list[dict]):
        self.pages, self.kwargs = pages, {}

    def client(self, _service):
        return self

    def get_paginator(self, _operation):
        return self

    def paginate(self, **kwargs):
        self.kwargs = kwargs
        return iter(self.pages)


def test_the_record_read_looks_back_14_days_and_stops_at_100_pages(monkeypatch):
    monkeypatch.setattr(readiness.time, "time", lambda: 1_800_000_000.0)
    logs = _Pages([{"events": [{"timestamp": 1, "message": json.dumps(record())}]}] * 3)
    assert readiness.latest_record(logs)["verdict"] == readiness.READY
    assert logs.kwargs["startTime"] == (1_800_000_000 - 14 * 86400) * 1000
    with pytest.raises(readiness.TooManyLogEvents):
        readiness.latest_record(_Pages([{"events": []}] * 101))


def test_a_message_that_is_not_a_record_is_malformed():
    for message in ("not json", "[1, 2]"):
        with pytest.raises(readiness.MalformedRecord):
            readiness.latest_record(_Pages([{"events": [{"timestamp": 1, "message": message}]}]))


def test_any_failure_becomes_that_account_s_row_and_the_sweep_goes_on(
    tmp_path, monkeypatch, capsys
):
    for name in ("a.env", "b.env"):
        (tmp_path / name).write_text(CONSOLE_BLOCK + "\nAWS_DEFAULT_REGION=us-east-1\n")
        (tmp_path / name).chmod(0o600)

    numbers = iter(["111122223333", "444455556666"])

    class Session:
        def __init__(self):
            self.number = next(numbers)

        def client(self, _service):
            return self

        def get_caller_identity(self):
            return {"Account": self.number}

        def describe_vpc_block_public_access_options(self):
            return {"VpcBlockPublicAccessOptions": dict(BPA_OFF)}

    fresh = readiness.build_record(
        [readiness.ok("setup", "ok")], "i-1", "us-east-1", datetime.now(UTC) - timedelta(hours=1)
    )

    import threading

    lock = threading.Lock()
    answered = []

    def one_of_each(_session, _instance=None):
        with lock:
            answered.append(1)
            if len(answered) == 1:
                raise RuntimeError("boom ASIAEXAMPLE")
        return fresh

    monkeypatch.setattr(readiness, "_account_session", lambda _values: Session())
    monkeypatch.setattr(readiness, "latest_record", one_of_each)
    monkeypatch.setattr(readiness.StackReader, "status", lambda _self: "CREATE_COMPLETE")
    monkeypatch.setattr(readiness.StackReader, "since", lambda _self: None)
    monkeypatch.setattr(readiness.StackReader, "editor_host", lambda _self: "i-1")
    monkeypatch.setattr(
        readiness.StackReader,
        "editor_instance",
        lambda _self: readiness.EditorInstance("i-1", "vpc-0aaa", "subnet-0bbb"),
    )
    monkeypatch.setattr(
        readiness.StackReader,
        "outputs",
        lambda _self: {"AgentEatsURL": STOREFRONT_URL, "CodeEditorURL": EDITOR_URL},
    )
    assert readiness.main(["--accounts", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "⚠️ cannot read: RuntimeError" in out and "✅ READY FOR LAB 1" in out
    assert "boom" not in out and "ASIAEXAMPLE" not in out
    assert out.splitlines()[-1] == "1 of 2 ready"


# ── The stack decides before the record ─────────────────────────────────────

FIRST_FAILURE = "Bootstrap failed near line 412"


STACK_TYPE = "AWS::CloudFormation::Stack"


def _event(
    resource: str,
    reason: str,
    minute: int,
    status: str = "CREATE_FAILED",
    physical: str = "",
    kind: str = "AWS::EC2::Instance",
) -> dict:
    return {
        "LogicalResourceId": resource,
        "PhysicalResourceId": physical,
        "ResourceType": kind,
        "ResourceStatus": status,
        "ResourceStatusReason": reason,
        "Timestamp": NOW + timedelta(minutes=minute),
    }


def _root_start(minute: int = 0, status: str = "CREATE_IN_PROGRESS") -> dict:
    return _event("eval-skills", "", minute, status, physical="root-id", kind=STACK_TYPE)


STOREFRONT_URL = "https://d1storefront.cloudfront.net/"
EDITOR_TOKEN = "test-editor-token-not-a-secret"
EDITOR_URL = f"https://d2editor.cloudfront.net/?folder=/workshop&tkn={EDITOR_TOKEN}"
COGNITO = "https://pool.auth.us-east-1.amazoncognito.com/oauth2/authorize?state=x"
HEALTHY = {
    "/login": (302, {"location": COGNITO}, b""),
    "/healthz": (200, {}, b'{"status":"alive","hasActiveConnections":false}'),
}


class _Web:
    """The laptop's HTTPS layer: scripted answers per path, every requested URL recorded."""

    def __init__(self, **answers) -> None:
        self.answers = {**HEALTHY, **{f"/{k}": v for k, v in answers.items()}}
        self.requested: list[str] = []

    def __call__(self, url: str, timeout: float):
        self.requested.append(url)
        answer = self.answers["/" + url.split("/", 3)[3]]
        outcomes = answer if isinstance(answer, list) else [answer]
        outcome = outcomes[min(len(self.requested_for(url)) - 1, len(outcomes) - 1)]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def requested_for(self, url: str) -> list[str]:
        return [item for item in self.requested if item == url]


@pytest.fixture(autouse=True)
def web(monkeypatch):
    """No test reaches the network: every account's browser path answers unless a test says not."""
    fake = _Web()
    monkeypatch.setattr(readiness, "https_get", fake)
    monkeypatch.setattr(readiness, "WEB_PAUSE_SECONDS", 0)
    return fake


def _nested(name: str, arn: str, minute: int, reason: str = "") -> dict:
    return _event(name, reason, minute, "CREATE_FAILED", physical=arn, kind=STACK_TYPE)


CREATED = NOW - timedelta(days=400)


def _stack(status: str, reason: str = "") -> dict:
    return {
        "StackName": "eval-skills",
        "StackId": "root-id",
        "StackStatus": status,
        "StackStatusReason": reason,
        "Description": f"DAT432 {readiness.STACK_DESCRIPTION} workshop",
        "CreationTime": CREATED,
        "Outputs": [
            {"OutputKey": "AgentEatsURL", "OutputValue": STOREFRONT_URL},
            {"OutputKey": "CodeEditorURL", "OutputValue": EDITOR_URL},
        ],
    }


def _editor_stack(name: str, root_id: str = "root-id") -> dict:
    """The nested editor stack as CloudFormation lists it, with the template's own output."""
    return {
        "StackId": "nested-editor-id",
        "StackName": "eval-skills-editor",
        "ParentId": "root-id",
        "RootId": root_id,
        "Outputs": [{"OutputKey": "EditorInstanceId", "OutputValue": name}],
    }


class _Client:
    """One AWS client of a fake account: logs, CloudFormation or STS."""

    def __init__(self, account: _Account, service: str) -> None:
        self.account, self.service = account, service
        self.exceptions = type("Exceptions", (), {"ResourceNotFoundException": LookupError})

    def get_caller_identity(self) -> dict:
        return {"Account": self.account.number}

    def describe_instances(
        self, Filters: list[dict] | None = None, InstanceIds: list[str] | None = None
    ) -> dict:
        if self.account.ec2_error:
            raise self.account.ec2_error
        if InstanceIds:
            return {"Reservations": [{"Instances": [self._named(InstanceIds[0])]}]}
        raise AssertionError(f"no editor is ever found by tag: {Filters}")

    def _named(self, name: str) -> dict:
        state = self.account.states.get(name)
        if state is None and name not in [host for host, _ in self.account.hosts]:

            class NotFound(Exception):
                response = {"Error": {"Code": "InvalidInstanceID.NotFound"}}

            raise NotFound(name)
        return {
            "InstanceId": name,
            "State": {"Name": state or "running"},
            "VpcId": self.account.vpc_id,
            "SubnetId": self.account.subnet_id,
        }

    def describe_vpc_block_public_access_options(self) -> dict:
        self.account.bpa_calls.append("options")
        if self.account.bpa_error:
            raise self.account.bpa_error
        return {"VpcBlockPublicAccessOptions": dict(self.account.bpa_options)}

    def describe_vpc_block_public_access_exclusions(self, **kwargs) -> dict:
        self.account.bpa_calls.append("exclusions")
        if self.account.bpa_error:
            raise self.account.bpa_error
        pages = self.account.bpa_pages
        index = int(kwargs.get("NextToken", 0))
        page = {"VpcBlockPublicAccessExclusions": pages[index]}
        if index + 1 < len(pages):
            page["NextToken"] = str(index + 1)
        return page

    def get_paginator(self, operation: str):
        if self.account.cfn_error and self.service == "cloudformation":
            raise self.account.cfn_error
        if operation == "describe_stacks":
            self.account.listings += 1
        pages = {
            "filter_log_events": [{"events": self.account.events}],
            "describe_stacks": [{"Stacks": self.account.stacks}],
        }.get(operation)
        if operation == "describe_stack_events":
            return type("Paginator", (), {"paginate": self.account.stack_pages})()
        return type("Paginator", (), {"paginate": lambda _self, **_kw: iter(pages)})()


def _endless_pages():
    for _ in range(1000):
        yield {"StackEvents": [_event("Filler", "", 1, "CREATE_COMPLETE")]}
    raise AssertionError("event paging was not bounded")


BPA_OFF = {
    "AwsAccountId": "111122223333",
    "AwsRegion": "us-east-1",
    "State": "default-state",
    "InternetGatewayBlockMode": "off",
    "ManagedBy": "account",
    "ExclusionsAllowed": "allowed",
}


class _Account:
    """An event account as the laptop sees it, with a record and a root stack."""

    def __init__(
        self,
        stack: str | None,
        given: dict | None = None,
        number: str = "111122223333",
        cfn_error: Exception | None = None,
    ) -> None:
        self.number, self.cfn_error = number, cfn_error
        self.ec2_error: Exception | None = None
        self.vpc_id, self.subnet_id = "vpc-0aaa", "subnet-0bbb"
        self.bpa_options: dict = dict(BPA_OFF)
        self.bpa_pages: list[list[dict]] = [[]]
        self.bpa_error: Exception | None = None
        self.bpa_calls: list[str] = []
        self.hosts = [("i-1", NOW - timedelta(days=10))]
        self.event_pages: dict[str, list[list[dict]]] = {}
        self.read: list[str] = []
        self.states: dict[str, str] = {}
        self.listings = 0
        self.stacks = [_stack(stack), _editor_stack("i-1")] if stack is not None else []
        self.stack_events = {"eval-skills": [_root_start(), _event("Editor", FIRST_FAILURE, 5)]}
        self.vanished: set[str] = set()
        self.endless: set[str] = set()
        self.events = [self._event_of(given)] if given else []

    @staticmethod
    def _event_of(given: dict) -> dict:
        """A log event; AWS stamps ``ingestionTime`` 5 s after the box's own time."""
        event: dict = {"timestamp": 1, "message": json.dumps(given)}
        if "recorded_at" in given:
            written = datetime.strptime(given["recorded_at"], readiness.TIME_FORMAT)
            event["ingestionTime"] = int((written.replace(tzinfo=UTC).timestamp() + 5) * 1000)
        return event

    def stack_pages(self, StackName: str):
        self.read.append(StackName)
        if StackName in self.vanished:
            raise LookupError(f"Stack {StackName} does not exist")
        if StackName in self.endless:
            return _endless_pages()
        if StackName in self.event_pages:
            return iter([{"StackEvents": page} for page in self.event_pages[StackName]])
        return iter([{"StackEvents": self.stack_events.get(StackName, [])}])

    def client(self, service: str) -> _Client:
        return _Client(self, service)


def fresh_record(ready: bool = True, hours: float = 1) -> dict:
    lines = [readiness.ok("setup", "ok")]
    if not ready:
        lines.append(readiness.fail("wal2json", "the temporary slot failed"))
    return readiness.build_record(
        lines, "i-1", "us-east-1", datetime.now(UTC) - timedelta(hours=hours)
    )


def sweep_row(tmp_path, monkeypatch, account: _Account):
    path = tmp_path / "a.env"
    path.write_text(CONSOLE_BLOCK + "\nAWS_DEFAULT_REGION=us-east-1\n")
    path.chmod(0o600)
    monkeypatch.setattr(readiness, "_account_session", lambda _values: account)
    return readiness.read_account(path, False, 24, 180)


@pytest.mark.parametrize(
    "stack",
    [
        "ROLLBACK_COMPLETE",
        "CREATE_FAILED",
        "UPDATE_ROLLBACK_COMPLETE",
        "UPDATE_ROLLBACK_FAILED",
        "ROLLBACK_IN_PROGRESS",
        "UPDATE_ROLLBACK_COMPLETE_CLEANUP_IN_PROGRESS",
    ],
)
def test_a_failed_or_rolled_back_root_beats_a_ready_record(tmp_path, monkeypatch, stack):
    row = sweep_row(tmp_path, monkeypatch, _Account(stack, fresh_record()))
    assert row.status == f"❌ setup failed: Editor: {FIRST_FAILURE}"
    assert row.ready is False


def test_the_first_failure_is_the_earliest_across_the_root_and_its_nested_stacks(
    tmp_path, monkeypatch
):
    account = _Account("ROLLBACK_COMPLETE", fresh_record())
    account.stack_events = {
        "eval-skills": [
            _root_start(),
            _nested("Database", "arn:nested", 9, "Embedded stack was not successfully created"),
            _event("Cancelled", "Resource creation cancelled", 3),
        ],
        "arn:nested": [
            _event("Database", "", 1, "CREATE_IN_PROGRESS", "arn:nested", STACK_TYPE),
            _event("Cluster", "Parameter group family mismatch", 2),
            _event("Deeper", "", 2, "CREATE_IN_PROGRESS", "arn:deeper", STACK_TYPE),
        ],
        "arn:deeper": [_event("Role", "Role limit exceeded", 1)],
    }
    row = sweep_row(tmp_path, monkeypatch, account)
    assert row.status == "❌ setup failed: Role: Role limit exceeded"


def test_only_the_current_operations_failures_count(tmp_path, monkeypatch):
    account = _Account("UPDATE_ROLLBACK_COMPLETE", fresh_record())
    account.stack_events = {
        "eval-skills": [
            _root_start(-101, "UPDATE_IN_PROGRESS"),
            _event("OldDb", "an old unrelated failure", -90, "UPDATE_FAILED"),
            _root_start(-80, "UPDATE_ROLLBACK_IN_PROGRESS"),
            _root_start(0, "UPDATE_IN_PROGRESS"),
            _event("Editor", FIRST_FAILURE, 5, "UPDATE_FAILED"),
            _root_start(6, "UPDATE_ROLLBACK_IN_PROGRESS"),
        ]
    }
    row = sweep_row(tmp_path, monkeypatch, account)
    assert row.status == f"❌ setup failed: Editor: {FIRST_FAILURE}"


def test_a_nested_stack_that_vanished_never_turns_the_failure_into_cannot_read(
    tmp_path, monkeypatch
):
    account = _Account("ROLLBACK_COMPLETE", fresh_record())
    account.stack_events = {
        "eval-skills": [_root_start(), _nested("Database", "arn:gone", 4, "Embedded stack failed")]
    }
    account.vanished = {"arn:gone"}
    row = sweep_row(tmp_path, monkeypatch, account)
    assert row.status == "❌ setup failed: Database: Embedded stack failed"


def test_event_paging_is_bounded(tmp_path, monkeypatch):
    account = _Account("ROLLBACK_COMPLETE", fresh_record())
    account.endless = {"eval-skills"}
    row = sweep_row(tmp_path, monkeypatch, account)
    assert row.status == "❌ setup failed: ROLLBACK_COMPLETE"


def test_control_characters_in_a_reason_never_reach_the_row(tmp_path, monkeypatch):
    account = _Account("ROLLBACK_COMPLETE", fresh_record())
    account.stack_events = {
        "eval-skills": [_root_start(), _event("Editor", "line one\nline two\x1b[31m\r", 5)]
    }
    row = sweep_row(tmp_path, monkeypatch, account)
    assert row.status == "❌ setup failed: Editor: line one line two [31m "
    assert not any(readiness.invisible(c) for c in row.status)


@pytest.mark.parametrize(
    "hidden",
    ["\u202e", "\u200b", "\u2066", "\x85", "\x9b", "\ufeff", "\ue000", "\U0010fffd", "\u0378"],
)
def test_every_invisible_or_unassigned_character_is_shown_as_a_space(hidden):
    assert readiness.shown(f"Team{hidden}1") == "Team 1"


def test_printable_text_and_emoji_are_kept():
    assert readiness.shown("Équipe 1 ✅ ⚠️") == "Équipe 1 ✅ ⚠️"


def test_an_empty_or_unknown_status_is_never_ready(tmp_path, monkeypatch):
    for status, shown_status in (("", "no status"), ("SOMETHING_NEW", "SOMETHING_NEW")):
        row = sweep_row(tmp_path, monkeypatch, _Account(status, fresh_record()))
        assert row.status == f"⚠️ setup not complete ({shown_status})"
        assert row.ready is False
    row = sweep_row(tmp_path, monkeypatch, _Account("", None))
    assert row.status == "⚠️ no record (no status)"


def test_a_failed_root_without_a_failed_event_gives_its_reason_then_its_status(
    tmp_path, monkeypatch
):
    account = _Account("ROLLBACK_COMPLETE", fresh_record())
    account.stack_events = {}
    account.stacks = [_stack("ROLLBACK_COMPLETE", "The user cancelled")]
    row = sweep_row(tmp_path, monkeypatch, account)
    assert row.status == "❌ setup failed: The user cancelled"
    account.stacks = [_stack("UPDATE_ROLLBACK_COMPLETE")]
    assert sweep_row(tmp_path, monkeypatch, account).status == (
        "❌ setup failed: UPDATE_ROLLBACK_COMPLETE"
    )


@pytest.mark.parametrize(
    "stack",
    ["CREATE_IN_PROGRESS", "UPDATE_IN_PROGRESS", "UPDATE_COMPLETE_CLEANUP_IN_PROGRESS"],
)
def test_a_root_still_running_beats_a_ready_record(tmp_path, monkeypatch, stack):
    row = sweep_row(tmp_path, monkeypatch, _Account(stack, fresh_record()))
    assert row.status == f"⚠️ setup still running ({stack})"
    assert row.ready is False


@pytest.mark.parametrize("stack", ["CREATE_IN_PROGRESS", "UPDATE_COMPLETE_CLEANUP_IN_PROGRESS"])
def test_a_failing_record_is_never_hidden_by_a_running_stack(tmp_path, monkeypatch, stack):
    row = sweep_row(tmp_path, monkeypatch, _Account(stack, fresh_record(ready=False)))
    assert row.status == "❌ wal2json: the temporary slot failed"


@pytest.mark.parametrize("stack", ["DELETE_IN_PROGRESS", "REVIEW_IN_PROGRESS", "DELETE_COMPLETE"])
def test_any_other_unfinished_root_reads_not_complete(tmp_path, monkeypatch, stack):
    row = sweep_row(tmp_path, monkeypatch, _Account(stack, fresh_record()))
    assert row.status == f"⚠️ setup not complete ({stack})"
    assert row.ready is False


def test_a_running_root_with_no_record_keeps_the_no_record_words(tmp_path, monkeypatch):
    row = sweep_row(tmp_path, monkeypatch, _Account("CREATE_IN_PROGRESS"))
    assert row.status == "⚠️ no record (CREATE_IN_PROGRESS)"


@pytest.mark.parametrize("stack", ["CREATE_COMPLETE", "UPDATE_COMPLETE", "IMPORT_COMPLETE"])
def test_a_complete_root_lets_the_record_decide(tmp_path, monkeypatch, stack):
    ready = sweep_row(tmp_path, monkeypatch, _Account(stack, fresh_record()))
    assert (ready.status, ready.ready) == ("✅ READY FOR LAB 1", True)
    red = sweep_row(tmp_path, monkeypatch, _Account(stack, fresh_record(ready=False)))
    assert red.status == "❌ wal2json: the temporary slot failed"
    skipped = {"skipped": "lab in progress (Lab 2)", "previous": fresh_record()}
    held = sweep_row(tmp_path, monkeypatch, _Account(stack, skipped))
    assert held.status == "⚠️ lab in progress (Lab 2), not rechecked"
    assert held.ready is False


def test_a_stack_that_cannot_be_read_is_never_ready(tmp_path, monkeypatch):
    broken = _Account("CREATE_COMPLETE", fresh_record(), cfn_error=PermissionError("no"))
    row = sweep_row(tmp_path, monkeypatch, broken)
    assert row.status == "⚠️ cannot read: PermissionError"
    assert row.ready is False


def test_no_root_stack_is_never_ready(tmp_path, monkeypatch):
    with_record = sweep_row(tmp_path, monkeypatch, _Account(None, fresh_record()))
    assert (with_record.status, with_record.ready) == ("⚠️ no workshop stack in this Region", False)
    without = sweep_row(tmp_path, monkeypatch, _Account(None))
    assert (without.status, without.ready) == (
        "⚠️ no record (no workshop stack in this Region)",
        False,
    )


def test_a_nested_stack_is_not_the_root(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record())
    account.stacks.append({**_stack("ROLLBACK_COMPLETE"), "ParentId": "arn:root"})
    assert sweep_row(tmp_path, monkeypatch, account).ready is True


def test_the_newest_root_decides(tmp_path, monkeypatch):
    account = _Account("ROLLBACK_COMPLETE", fresh_record())
    newer = CREATED + timedelta(days=1)
    account.stacks.append({**_stack("CREATE_COMPLETE"), "CreationTime": newer})
    assert sweep_row(tmp_path, monkeypatch, account).ready is True


def test_a_failed_root_with_no_record_keeps_cloudformations_reason(tmp_path, monkeypatch):
    row = sweep_row(tmp_path, monkeypatch, _Account("ROLLBACK_COMPLETE"))
    assert row.status == f"❌ setup failed: Editor: {FIRST_FAILURE}"


# ── One account, one row ────────────────────────────────────────────────────


def _sweep_files(tmp_path, monkeypatch, accounts: dict[str, _Account]) -> None:
    """One credential file per name, each file's session token naming its fake account."""
    by_token = {}
    for name, account in accounts.items():
        token = f"token-{name}"
        by_token[token] = account
        block = CONSOLE_BLOCK.replace("IQoJb3JpZ2luX2VjEXAMPLE+/==", token)
        (tmp_path / name).write_text(block + "\nAWS_DEFAULT_REGION=us-east-1\n")
        (tmp_path / name).chmod(0o600)
    monkeypatch.setattr(
        readiness, "_account_session", lambda values: by_token[values["AWS_SESSION_TOKEN"]]
    )
    accounts.update(by_token)


def test_a_second_file_for_one_account_is_marked_and_not_ready(tmp_path, monkeypatch, capsys):
    same = {
        "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
        "a.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
        "c.env": _Account("CREATE_COMPLETE", fresh_record(), number="444455556666"),
    }
    _sweep_files(tmp_path, monkeypatch, same)
    assert readiness.main(["--accounts", str(tmp_path)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith("111122223333") and lines[1].endswith("✅ READY FOR LAB 1")
    assert lines[2].startswith("111122223333") and lines[2].endswith("⚠️ same account as a.env")
    assert lines[3].startswith("444455556666") and lines[3].endswith("✅ READY FOR LAB 1")
    assert lines[-1] == "2 of 3 ready"


def test_a_repeated_account_never_gets_a_second_live_run(tmp_path, monkeypatch, capsys):
    lives = []

    def live(_session, instance, _cap):
        lives.append(instance)
        return fresh_record()

    same = {
        "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
        "a.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
    }
    _sweep_files(tmp_path, monkeypatch, same)
    monkeypatch.setattr(readiness, "live_record", live)
    assert readiness.main(["--accounts", str(tmp_path), "--live"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lives == ["i-1"]
    assert lines[1].endswith("✅ READY FOR LAB 1")
    assert lines[2].endswith("⚠️ same account as a.env")


def test_the_first_file_s_name_is_shown_as_one_bounded_line(tmp_path, monkeypatch, capsys):
    odd = "a\nb" + "x" * 200 + ".env"
    _sweep_files(
        tmp_path,
        monkeypatch,
        {
            odd: _Account("CREATE_COMPLETE", fresh_record()),
            "z.env": _Account("CREATE_COMPLETE", fresh_record()),
        },
    )
    assert readiness.main(["--accounts", str(tmp_path)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 4 and lines[2].endswith("⚠️ same account as a b" + "x" * 117)


def test_files_for_different_accounts_are_each_a_row(tmp_path, monkeypatch, capsys):
    _sweep_files(
        tmp_path,
        monkeypatch,
        {
            "a.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
            "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="444455556666"),
        },
    )
    assert readiness.main(["--accounts", str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "2 of 2 ready"


def test_the_first_file_keeps_its_own_failure_and_the_second_is_still_marked(
    tmp_path, monkeypatch, capsys
):
    _sweep_files(
        tmp_path,
        monkeypatch,
        {
            "a.env": _Account("ROLLBACK_COMPLETE", fresh_record()),
            "b.env": _Account("CREATE_COMPLETE", fresh_record()),
        },
    )
    assert readiness.main(["--accounts", str(tmp_path)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert "❌ setup failed: Editor: " in lines[1]
    assert lines[2].endswith("⚠️ same account as a.env")


# ── One account from a laptop ───────────────────────────────────────────────


def _laptop(monkeypatch, account: _Account) -> None:
    monkeypatch.setattr(readiness, "on_box", lambda: False)
    monkeypatch.setattr("boto3.Session", lambda *_a, **_k: account)


def test_the_single_account_form_reads_the_stack_too(monkeypatch, capsys):
    _laptop(monkeypatch, _Account("ROLLBACK_COMPLETE", fresh_record()))
    assert readiness.single(False, None, 24, 180) == 1
    out = capsys.readouterr().out
    assert f"❌ setup failed: Editor: {FIRST_FAILURE}" in out


def test_the_single_account_form_is_ready_only_with_a_complete_stack(monkeypatch, capsys):
    _laptop(monkeypatch, _Account("UPDATE_COMPLETE", fresh_record()))
    assert readiness.single(False, None, 24, 180) == 0
    _laptop(monkeypatch, _Account("CREATE_IN_PROGRESS", fresh_record()))
    assert readiness.single(False, None, 24, 180) == 1
    assert "⚠️ setup still running (CREATE_IN_PROGRESS)" in capsys.readouterr().out
    _laptop(monkeypatch, _Account(None, fresh_record()))
    assert readiness.single(False, None, 24, 180) == 1


# ── The probes' verdicts ────────────────────────────────────────────────────


class Refused(Exception):
    def __init__(self, kind: str, by: str | None, reason: str = "denied") -> None:
        super().__init__(reason)
        self.kind, self.by, self.reason = kind, by, reason


def test_the_cedar_deny_counts_only_beside_an_allow_that_reached_the_executor():
    allowed, denied = Refused("DENIED", "executor"), Refused("DENIED", "policy")
    assert readiness.gateway_lines(allowed, denied)[0].status == "ok"
    blind = readiness.gateway_lines(Refused("DENIED", "policy"), denied)[0]
    assert blind.status == "FAIL" and "proves nothing" in blind.detail
    unreachable = readiness.gateway_lines(Refused("UNAVAILABLE", None), denied)[0]
    assert unreachable.status == "FAIL" and "did not reach the executor" in unreachable.detail
    permissive = readiness.gateway_lines(allowed, Refused("DENIED", "executor"))[0]
    assert permissive.status == "FAIL" and "not denied by Cedar" in permissive.detail
    assert "allowed a probe" in readiness.gateway_lines({"decision": "ALLOW"}, denied)[0].detail


def completed(code: int, out: str = "", err: str = "") -> subprocess.CompletedProcess:
    return subprocess.CompletedProcess(["psql"], code, out, err)


def test_the_slot_is_gone_only_after_the_same_view_showed_it():
    gone = completed(0, "0\n")
    seen = completed(0, "eval_skills_readiness_0a1b2c3d\nwal2json|t\n0\n")
    assert readiness.wal2json_lines(seen, gone)[0].status == "ok"
    unseen = completed(0, "eval_skills_readiness_0a1b2c3d\n\n0\n")
    assert readiness.wal2json_lines(unseen, gone)[0].status == "FAIL"
    assert readiness.wal2json_lines(seen, completed(0, "1\n"))[0].status == "FAIL"
    refused = completed(3, err='ERROR:  could not access file "wal2json"')
    assert "wal2json" in readiness.wal2json_lines(refused, gone)[0].detail


def test_the_server_reads_string_literals_as_the_sql_guard_does():
    line = readiness.guard_strings_lines(completed(0, "on\nnone\n"))[0]
    assert (line.name, line.status) == ("standard_conforming_strings", "ok")
    off = readiness.guard_strings_lines(completed(0, "off\nnone\n"))[0]
    assert off.status == "FAIL" and "parameter group" in off.detail
    role = "standard_conforming_strings=off for role agent_reader in database any"
    overridden = readiness.guard_strings_lines(completed(0, f"on\n{role}\n"))[0]
    assert overridden.status == "FAIL" and "agent_reader" in overridden.detail
    explicit_on = "standard_conforming_strings=on for role any in database lab"
    assert readiness.guard_strings_lines(completed(0, f"on\n{explicit_on}\n"))[0].status == "FAIL"
    refused = readiness.guard_strings_lines(completed(2, err="FATAL: no pg_hba.conf entry"))[0]
    assert refused.status == "FAIL" and "pg_hba" in refused.detail
    assert readiness.guard_strings_lines(completed(0, "on\n"))[0].status == "FAIL"
    assert readiness.guard_strings_lines(completed(0, ""))[0].status == "FAIL"


def test_the_string_setting_is_read_on_the_writer_as_the_participant():
    sent = []

    def run(command, _timeout):
        sent.append(command)
        return completed(0, "on\nnone\n")

    env = {"PGHOST": "writer.example.internal", "PGUSER": "participant"}
    box = readiness.Box(env, time.monotonic() + 60, None, run)
    assert readiness.check_guard_strings(box)[0].status == "ok"
    (command,) = sent
    assert command[:3] == ["/usr/bin/sudo", "-u", readiness.PARTICIPANT]
    assert "PGHOST=writer.example.internal" in command
    statements = [command[i + 1] for i, part in enumerate(command) if part == "-c"]
    assert statements == readiness.GUARD_STRINGS_SQL


def test_the_string_setting_is_read_after_the_participant_reaches_the_writer():
    names = [name for name, _ in readiness.CHECKS]
    assert names.index("participant psql") < names.index("standard_conforming_strings")
    checks = dict(readiness.CHECKS)
    assert checks["standard_conforming_strings"] is readiness.check_guard_strings


def test_only_a_generated_slot_name_reaches_the_sql():
    probe, gone = readiness.slot_statements("eval_skills_readiness_0a1b2c3d")
    assert "'eval_skills_readiness_0a1b2c3d', 'wal2json', true" in probe[1]
    assert gone.endswith("slot_name = 'eval_skills_readiness_0a1b2c3d'")
    with pytest.raises(ValueError, match="not a generated slot name"):
        readiness.slot_statements("x'; DROP TABLE orders; --")


RUNTIME = {"agentRuntimeName": "ae_x", "status": "READY"}
FIX = (
    "Fix: if this Runtime's stack template sets PlatformVersion: V1, the Runtime was changed "
    "outside CloudFormation and a stack update will not move it back: ask the maintainer. If "
    "the template has no PlatformVersion, update the stack with "
    "deploy/templates/eval-skills-live-agent.yml; CloudFormation moves the Runtime to V1 in place."
)


@pytest.mark.parametrize(
    ("raw", "rendered", "ready"),
    [
        (
            {**RUNTIME, "platformVersion": "V1"},
            "ok   AgentCore Runtime ae_x: READY on platform V1",
            True,
        ),
        (
            {**RUNTIME, "platformVersion": "V2"},
            f"FAIL AgentCore Runtime ae_x: platform V2, not the pinned V1. {FIX}",
            False,
        ),
        (
            RUNTIME,
            "FAIL AgentCore Runtime ae_x: could not read the platform version "
            "(no platformVersion in the GetAgentRuntime response)",
            False,
        ),
        (
            {**RUNTIME, "status": "UPDATING", "platformVersion": "V1"},
            "FAIL AgentCore Runtime ae_x: status UPDATING, not READY",
            False,
        ),
        (
            {"platformVersion": "V1"},
            "FAIL AgentCore Runtime ae_x-AbCd: status unknown, not READY",
            False,
        ),
    ],
)
def test_the_runtime_line_is_the_text_the_three_workshops_share(raw, rendered, ready):
    """Only V1 confirmed is ok; another platform gives the fix; a missing field is not V1."""
    lines = readiness.runtime_lines(raw, "ae_x-AbCd")
    assert [line.render() for line in lines] == [rendered]
    assert (readiness.verdict(lines) == readiness.READY) is ready


class _Events:
    def register(self, *_args):
        return None


class _Control:
    """``GetAgentRuntime`` that refuses, or answers a body the check cannot handle."""

    meta = type("Meta", (), {"events": _Events()})()

    def __init__(self, error: Exception) -> None:
        self.error = error

    def get_agent_runtime(self, **_):
        raise self.error


def runtime_box(env: dict[str, str], error: Exception) -> object:
    session = type("Session", (), {"client": lambda _self, *_a, **_k: _Control(error)})()
    return readiness.Box(env, time.monotonic() + 60, session)


ARN = {"WORKSHOP_AGENTCORE_RUNTIME_ARN": "arn:aws:bedrock-agentcore:us-east-1:1:runtime/ae_x-AbCd"}


@pytest.mark.parametrize(
    ("env", "rendered"),
    [
        (
            ARN,
            "FAIL AgentCore Runtime ae_x-AbCd: could not read the platform version "
            "(AccessDeniedException)",
        ),
        (
            {},
            "FAIL AgentCore Runtime: could not read the platform version "
            "(no Runtime ARN in .env; sign-in setup did not finish)",
        ),
    ],
)
def test_a_runtime_that_cannot_be_read_is_not_ready(env, rendered):
    from botocore.exceptions import ClientError

    denied = ClientError({"Error": {"Code": "AccessDeniedException"}}, "GetAgentRuntime")
    lines = readiness.check_runtime(runtime_box(env, denied))
    assert [line.render() for line in lines] == [rendered]
    assert readiness.verdict(lines) == rendered[5:]


def test_a_runtime_check_that_crashes_or_runs_out_of_time_did_not_finish(monkeypatch):
    entry = [(name, check) for name, check in readiness.CHECKS if check is readiness.check_runtime]
    assert [name for name, _ in entry] == ["AgentCore Runtime platform check did not finish"]

    def crash(*_args):
        raise RuntimeError("body was not an object")

    monkeypatch.setattr(readiness, "raw_runtime", lambda *_args: [])
    monkeypatch.setattr(readiness, "runtime_lines", crash)
    lines = readiness.run_checks(runtime_box(ARN, RuntimeError()), entry)
    assert [line.render() for line in lines] == [
        "FAIL AgentCore Runtime platform check did not finish: RuntimeError: body was not an object"
    ]
    late = readiness.Box(ARN, time.monotonic() - 1, None)
    assert [line.render() for line in readiness.run_checks(late, entry)] == [
        "FAIL AgentCore Runtime platform check did not finish: not reached within the cap"
    ]


def test_no_participant_command_runs_the_readiness_check():
    """Only the facilitator's readiness record reads the Runtime: no lab command does."""
    roots = ["scripts/workshop.py", "backend/workshop_backend", "agenteats-app/src", "labs"]
    callers = [
        str(path.relative_to(ROOT))
        for root in roots
        for path in ([ROOT / root] if (ROOT / root).is_file() else (ROOT / root).rglob("*"))
        if path.is_file()
        and path.suffix in {".py", ".ts", ".tsx", ".json", ".sh", ".md"}
        and "event_readiness" in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert (ROOT / "backend/workshop_backend").is_dir() and (ROOT / "agenteats-app/src").is_dir()
    assert callers == []


class _Raw:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def stream(self, **_):
        yield self._body


def test_the_raw_response_keeps_platform_version_whatever_botocore_knows():
    import botocore.session
    from botocore.awsrequest import AWSResponse

    body = json.dumps(
        {
            "agentRuntimeArn": "arn:aws:bedrock-agentcore:us-east-1:111122223333:runtime/ae_x-AbCd",
            "agentRuntimeId": "ae_x-AbCd",
            "agentRuntimeName": "ae_x",
            "agentRuntimeVersion": "1",
            "status": "READY",
            "platformVersion": "V1",
        }
    ).encode()
    client = botocore.session.get_session().create_client(
        "bedrock-agentcore-control",
        region_name="us-east-1",
        aws_access_key_id="AKIDEXAMPLE",
        aws_secret_access_key="secret",
    )

    def send(request, **_):
        return AWSResponse(request.url, 200, {"Content-Type": "application/json"}, _Raw(body))

    client.meta.events.register("before-send.bedrock-agentcore-control.GetAgentRuntime", send)
    raw = readiness.raw_runtime(client, "ae_x-AbCd")
    assert raw["platformVersion"] == "V1"
    assert readiness.runtime_lines(raw, "ae_x-AbCd")[0].status == "ok"


def proxy_target(role: str, state: str = "AVAILABLE", **fields: str) -> dict:
    health = {"State": state} | ({"Reason": fields["reason"]} if "reason" in fields else {})
    return {
        "Type": fields.get("kind", "RDS_INSTANCE"),
        "Role": role,
        "RdsResourceId": fields.get("rid", "writer-1"),
        "TargetHealth": health,
    }


# As a deployed event returned them (6 October 2026): one RDS_INSTANCE per instance, with a role
# and health, and the cluster itself as a TRACKED_CLUSTER with neither.
CLUSTER = {"Type": "TRACKED_CLUSTER", "RdsResourceId": "eval-skills-e1"}
WRITER = proxy_target("READ_WRITE")
READER = proxy_target("READ_ONLY", rid="reader-1")
STARVED_READER = proxy_target(
    "READ_ONLY", "UNAVAILABLE", rid="reader-1", reason="PENDING_PROXY_CAPACITY"
)


@pytest.mark.parametrize(
    ("status", "targets", "verdict", "detail"),
    [
        (
            "available",
            [CLUSTER, WRITER, READER],
            "ok",
            "available, 2 of 2 instance targets AVAILABLE",
        ),
        ("creating", [CLUSTER, WRITER, READER], "FAIL", "eval-skills-e1-midweek is creating"),
        ("available", [CLUSTER, READER], "FAIL", "no writer instance is registered as a target"),
        (
            "available",
            [CLUSTER, WRITER, STARVED_READER],
            "FAIL",
            "target not available: reader-1 UNAVAILABLE (PENDING_PROXY_CAPACITY)",
        ),
    ],
)
def test_the_proxy_is_judged_by_its_status_and_its_instance_targets(
    status, targets, verdict, detail
):
    proxy = {"DBProxyName": "eval-skills-e1-midweek", "Status": status}
    [line] = readiness.proxy_lines(proxy, targets)
    assert (line.status, line.detail) == (verdict, detail)


class _Clients:
    """A boto3 session whose clients are the given fakes, recording which were asked for."""

    def __init__(self, **clients: object) -> None:
        self.clients = clients
        self.asked: list[str] = []

    def client(self, service: str, **_: object) -> object:
        self.asked.append(service)
        return self.clients[service]


class _FreshProxy:
    def describe_db_proxies(self, DBProxyName: str) -> dict:
        return {"DBProxies": [{"DBProxyName": DBProxyName, "Status": "available"}]}

    def describe_db_proxy_targets(self, DBProxyName: str) -> dict:
        return {"Targets": [CLUSTER, WRITER, READER]}


def test_a_fresh_proxy_with_no_metrics_yet_is_ready():
    session = _Clients(rds=_FreshProxy())
    box = readiness.Box(
        {"MIDWEEK_PROXY_NAME": "eval-skills-e1-midweek"}, time.monotonic() + 60, session
    )
    [line] = readiness.check_proxy(box)
    assert line.status == "ok"
    assert session.asked == ["rds"], "the Proxy check must not depend on CloudWatch"


class _Metrics:
    def __init__(self, values: list[float]) -> None:
        self.values = values
        self.query: dict = {}

    def get_metric_data(self, **query: object) -> dict:
        self.query = query
        return {"MetricDataResults": [{"Id": "cpu", "Values": self.values}]}


@pytest.mark.parametrize(
    ("values", "verdict", "detail"),
    [
        ([3.1, 2.9], "ok", "writer-1 CPUUtilization: 2 datapoints in 15 minutes"),
        ([], "FAIL", "no CPUUtilization datapoint for writer-1 in 15 minutes"),
    ],
)
def test_cloudwatch_must_return_the_writers_always_published_cpu(values, verdict, detail):
    metrics = _Metrics(values)
    session = _Clients(cloudwatch=metrics)
    box = readiness.Box({"AURORA_WRITER_INSTANCE_ID": "writer-1"}, time.monotonic() + 60, session)
    [line] = readiness.check_cloudwatch(box)
    assert (line.status, line.detail) == (verdict, detail)
    [query] = metrics.query["MetricDataQueries"]
    assert query["MetricStat"]["Metric"] == {
        "Namespace": "AWS/RDS",
        "MetricName": "CPUUtilization",
        "Dimensions": [{"Name": "DBInstanceIdentifier", "Value": "writer-1"}],
    }


def test_the_backend_ping_names_aurora_and_both_models():
    ping = {
        "database_ready": True,
        "checks": {
            "agent_model": {"status": "ok", "model_id": "global.anthropic.claude-opus-5"},
            "judge_model": {"status": "error", "detail": "AccessDeniedException"},
        },
    }
    lines = readiness.backend_lines(ping)
    assert [line.status for line in lines] == ["ok", "ok", "FAIL"]
    assert lines[1].detail == "global.anthropic.claude-opus-5 answered"
    assert readiness.verdict(lines) == "Bedrock judge: AccessDeniedException"


def test_the_engine_must_be_the_pinned_one():
    pinned = readiness.pinned_engine_version(ROOT / "deploy/templates/eval-skills-database.yml")
    assert pinned == "18.6"
    assert readiness.engine_lines(completed(0, "18.6\n"), pinned)[1].status == "ok"
    assert (
        readiness.engine_lines(completed(0, "18.4\n"), pinned)[1].detail
        == "18.4, not the pinned 18.6"
    )
    assert (
        readiness.engine_lines(completed(2, err="FATAL: password authentication failed"), pinned)[
            0
        ].status
        == "FAIL"
    )


def test_the_coach_pin_is_read_from_its_installer(tmp_path):
    match = readiness.COACH_PIN.search((ROOT / "scripts/install-coding-coach.sh").read_text())
    assert match and match[1] == "2.1.311"
    path = tmp_path / "coding-coach.json"
    path.write_text(json.dumps({"status": "ready", "version": "2.1.311"}))
    assert readiness.readiness_file_lines("coding coach", path, "2.1.311")[0].status == "ok"
    path.write_text(json.dumps({"status": "ready", "version": "2.1.300"}))
    assert (
        "not the pinned"
        in readiness.readiness_file_lines("coding coach", path, "2.1.311")[0].detail
    )
    path.write_text(json.dumps({"status": "failed", "step": "version check"}))
    assert (
        readiness.readiness_file_lines("executor login", path)[0].detail
        == "failed at version check"
    )


EDITOR_TEMPLATE = ROOT / "deploy/templates/eval-skills-code-editor.yml"


def test_the_pinned_image_is_read_from_the_editor_template_per_region():
    east = readiness.pinned_host_image(EDITOR_TEMPLATE, "us-east-1")
    west = readiness.pinned_host_image(EDITOR_TEMPLATE, "us-west-2")
    assert east and west and east != west
    assert readiness.pinned_host_image(EDITOR_TEMPLATE, "eu-west-1") is None
    assert readiness.pinned_host_image(ROOT / "missing.yml", "us-east-1") is None


def test_the_host_must_run_the_pinned_image_on_arm64():
    pinned = readiness.pinned_host_image(EDITOR_TEMPLATE, "us-east-1")
    assert readiness.host_image_lines(pinned, "us-east-1", "aarch64", pinned)[0].status == "ok"
    other = readiness.host_image_lines("ami-0123456789abcdef0", "us-east-1", "aarch64", pinned)
    assert other[0].detail == f"ami-0123456789abcdef0, not the pinned {pinned} for us-east-1"
    x86 = readiness.host_image_lines(pinned, "us-east-1", "x86_64", pinned)
    assert x86[0].detail == "architecture x86_64, not the pinned aarch64"
    assert readiness.host_image_lines(pinned, "eu-west-1", "aarch64", None)[0].status == "FAIL"


def test_the_jdk_must_be_the_pinned_corretto_build(tmp_path):
    match = readiness.CORRETTO_RUNTIME_PIN.search(EDITOR_TEMPLATE.read_text())
    assert match and match[1] == "21.0.13.1+2-LTS"
    (tmp_path / "release").write_text(
        'IMPLEMENTOR="Amazon.com Inc."\nJAVA_RUNTIME_VERSION="21.0.13.1+2-LTS"\n'
    )
    observed = readiness.jdk_release_runtime(tmp_path)
    assert readiness.jdk_lines(observed, match[1])[0].status == "ok"
    assert "not the pinned" in readiness.jdk_lines("21.0.14.1+1-LTS", match[1])[0].detail
    assert readiness.jdk_release_runtime(tmp_path / "absent") is None
    assert readiness.jdk_lines(None, match[1])[0].status == "FAIL"
    assert readiness.jdk_lines(observed, None)[0].status == "FAIL"


def test_the_image_and_the_jdk_are_checked_before_the_versions_line():
    names = [name for name, _ in readiness.CHECKS]
    assert names.index("host image") < names.index("JDK") < names.index("versions")


def test_a_check_that_raises_or_misses_the_cap_fails(monkeypatch):
    def boom(_box):
        raise RuntimeError("no route")

    box = readiness.Box(env={}, deadline=time.monotonic() + 60, session=None)
    lines = readiness.run_checks(
        box, [("boom", boom), ("fine", lambda _b: [readiness.ok("fine", "ok")])]
    )
    assert [line.status for line in lines] == ["FAIL", "ok"]
    assert lines[0].detail == "RuntimeError: no route"
    late = readiness.Box(env={}, deadline=time.monotonic() - 1, session=None)
    assert readiness.run_checks(late, [("fine", boom)])[0].detail == "not reached within the cap"


def test_the_ssm_output_carries_the_record():
    printed = "Recorded ...\n  ok   setup: x\nREADY FOR LAB 1\nrecord: " + json.dumps(record())
    assert readiness.parse_ssm_output(printed)["ready"] is True
    assert readiness.parse_ssm_output("no record here") is None


def test_usage_errors_exit_2():
    with pytest.raises(SystemExit) as raised:
        readiness.main(["--failed", "x"])
    assert raised.value.code == 2
    with pytest.raises(SystemExit) as raised:
        readiness.main(["--accounts", "d", "--record"])
    assert raised.value.code == 2


def test_recording_refuses_a_user_who_is_not_root(monkeypatch):
    monkeypatch.setattr(readiness.os, "geteuid", lambda: 1000)
    assert readiness.main(["--record"]) == 2


def test_the_laptop_runs_the_same_versions_as_ci():
    """The script's inline pins and its hash-locked set equal constraints-reinvent-2026.txt."""
    import re
    import tomllib

    constraints = dict(
        re.findall(
            r"^([A-Za-z0-9_.-]+)==(\S+)", (ROOT / "constraints-reinvent-2026.txt").read_text(), re.M
        )
    )
    pinned = constraints.get
    script = (ROOT / "scripts/event_readiness.py").read_text()
    inline = re.findall(r'^#\s+"([A-Za-z0-9_.-]+)==([^"]+)",?$', script, re.M)
    assert inline and all(pinned(name) == version for name, version in inline)
    lock = tomllib.loads((ROOT / "scripts/event_readiness.py.lock").read_text())
    packages = {package["name"]: package["version"] for package in lock["package"]}
    assert packages and all(pinned(name) == version for name, version in packages.items())
    assert all("hash" in package["sdist"] or package.get("wheels") for package in lock["package"])


# ── A box with a lab in progress is left alone ───────────────────────────────


def test_only_runs_that_may_be_live_keep_the_box_untouched():
    states = {"midweek": "finished", "friday": "incident", "superbowl": "unknown"}
    assert readiness.lab_in_progress(states) == "Lab 3"
    assert readiness.lab_in_progress({"midweek": "none", "friday": "expired"}) is None
    assert readiness.lab_in_progress({"midweek": "started"}) == "Lab 1"
    assert readiness.lab_in_progress({"midweek": "started", "friday": "unreadable: OSError"}) == (
        "Lab 1"
    )
    assert readiness.lab_in_progress({"midweek": "none", "friday": "unreadable: Refused"}) == (
        "lab state unreadable: Refused"
    )


def test_every_lab_has_the_number_a_refusal_names():
    from workshop_backend.workspace_files import LABS

    assert set(readiness.LAB_NUMBERS) == set(LABS)
    assert sorted(readiness.LAB_NUMBERS.values()) == [1, 2, 3]


def test_an_old_box_s_words_pass_through_unchanged():
    report = {"skipped": "lab in progress (friday)", "previous": None}
    row = readiness.row_from_record("1", "us-east-1", report, 24, NOW, explain)
    assert (row.status, row.ready) == ("⚠️ lab in progress (friday), not rechecked", False)


def test_the_run_states_come_from_the_participants_files(tmp_path, monkeypatch):
    assert set(readiness.read_lab_states(tmp_path).values()) == {"none"}
    import workshop_backend.workspace_files as files

    def unreadable(_workspace, _lab):
        raise OSError("state.json is locked")

    monkeypatch.setattr(files, "live_body", unreadable)
    assert set(readiness.read_lab_states(tmp_path).values()) == {"unreadable: OSError"}


def test_a_box_mid_lab_gets_no_session_and_no_new_record(tmp_path, monkeypatch, capsys):
    workshop = tmp_path / "workshop"
    workshop.mkdir()
    (workshop / ".env").write_text("AWS_REGION=us-east-1\n")
    previous = record()
    saved = tmp_path / "readiness.json"
    saved.write_text(json.dumps(previous))

    def untouched(*_args, **_kwargs):
        raise AssertionError("a lab is live: nothing may run or be written")

    monkeypatch.setattr(readiness.os, "geteuid", lambda: 0)
    monkeypatch.setattr(readiness, "WORKSHOP", workshop)
    monkeypatch.setattr(readiness, "RECORD_PATH", saved)
    monkeypatch.setattr(readiness, "read_lab_states", lambda _w: {"friday": "incident"})
    for name in ("run_checks", "write_local", "put_cloudwatch", "imds"):
        monkeypatch.setattr(readiness, name, untouched)
    assert readiness.main(["--record"]) == 1
    output = capsys.readouterr().out
    assert "lab in progress (Lab 2): not rechecked" in output
    report = readiness.parse_ssm_output(output)
    assert report == {"skipped": "lab in progress (Lab 2)", "previous": previous}
    assert json.loads(saved.read_text()) == previous


def test_a_box_that_cannot_read_its_runs_is_refused_in_the_shared_words(tmp_path, monkeypatch):
    def missing_backend(_workspace):
        raise ImportError("workshop_backend")

    monkeypatch.setattr(readiness, "WORKSHOP", tmp_path)
    monkeypatch.setattr(readiness, "read_lab_states", missing_backend)
    reason = readiness.busy_reason()
    assert reason == "lab in progress (lab state unreadable: ImportError)"
    row = readiness.row_from_record(
        "1", "us-east-1", {"skipped": reason, "previous": None}, 24, NOW, explain
    )
    assert row.status == "⚠️ lab in progress (lab state unreadable: ImportError), not rechecked"


def test_a_skipped_box_shows_its_previous_record_time():
    report = {"skipped": "lab in progress (Lab 2)", "previous": record()}
    row = readiness.row_from_record("111122223333", "us-east-1", report, 24, NOW, explain)
    assert row.status == "⚠️ lab in progress (Lab 2), not rechecked"
    assert (row.recorded, row.instance, row.ready) == (
        "2026-12-01 06:00",
        "i-0123456789abcdef0",
        False,
    )
    first = {"skipped": "lab in progress (Lab 1)", "previous": None}
    assert readiness.row_from_record("1", "us-east-1", first, 24, NOW, explain).recorded == "-"


class _LoginHandler(__import__("http.server").server.BaseHTTPRequestHandler):
    """Answers /login as the event's Node app does: a 302 whose header name is lower case."""

    location = ""

    def do_GET(self):
        self.send_response(302)
        self.send_header("location", self.location)
        self.end_headers()

    def log_message(self, *args):
        pass


def _serve_login(location):
    import http.server
    import threading

    handler = type("Login", (_LoginHandler,), {"location": location})
    server = http.server.HTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}/login"


def test_sign_in_reads_a_lower_case_location_header():
    """Node sends `location:`; the 8 Nov event's ready app read as not configured."""
    cognito = "https://pool.auth.us-east-1.amazoncognito.com/oauth2/authorize?client_id=a"
    server, url = _serve_login(cognito)
    try:
        lines = readiness.check_sign_in(None, url)
    finally:
        server.shutdown()
    assert [line.status for line in lines] == ["ok"]


def test_sign_in_fails_when_login_goes_anywhere_but_cognito():
    server, url = _serve_login("/")
    try:
        lines = readiness.check_sign_in(None, url)
    finally:
        server.shutdown()
    assert [line.status for line in lines] == ["FAIL"]
    assert lines[0].detail == "AgentEats sign-in is not configured (/login answered 302)"


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/oauth2/authorize?x",
        "https://x.amazoncognito.com.evil.example/oauth2/authorize",
        "http://x.auth.us-east-1.amazoncognito.com/oauth2/authorize",
        "https://x.auth.us-east-1.amazoncognito.com/other",
    ],
)
def test_sign_in_fails_on_a_redirect_to_a_host_that_is_not_cognito(location):
    server, url = _serve_login(location)
    try:
        lines = readiness.check_sign_in(None, url)
    finally:
        server.shutdown()
    assert [line.status for line in lines] == ["FAIL"]


# ── The participant's browser path ──────────────────────────────────────────


def _browser_row(tmp_path, monkeypatch, account: _Account | None = None):
    account = account or _Account("CREATE_COMPLETE", fresh_record())
    return sweep_row(tmp_path, monkeypatch, account)


def test_a_ready_row_needs_the_storefront_sign_in_and_the_editor_health(tmp_path, monkeypatch, web):
    row = _browser_row(tmp_path, monkeypatch)
    assert (row.status, row.ready) == ("✅ READY FOR LAB 1", True)
    assert web.requested == [
        "https://d1storefront.cloudfront.net/login",
        "https://d2editor.cloudfront.net/healthz",
    ]


def test_a_storefront_that_answers_502_is_red(tmp_path, monkeypatch, web):
    web.answers["/login"] = (502, {}, b"")
    row = _browser_row(tmp_path, monkeypatch)
    assert (row.status, row.ready) == ("❌ storefront does not answer (HTTP 502)", False)
    assert web.requested.count("https://d1storefront.cloudfront.net/login") == 2


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ((302, {"location": "/login?next=%2F"}, b""), "sign-in is not the Cognito page"),
        ((200, {}, b"<html></html>"), "HTTP 200"),
        ((404, {}, b""), "HTTP 404"),
        ((503, {}, b"Sign-in is required"), "HTTP 503"),
    ],
)
def test_only_the_cognito_redirect_proves_the_storefront(tmp_path, monkeypatch, web, answer, why):
    web.answers["/login"] = answer
    row = _browser_row(tmp_path, monkeypatch)
    assert row.status == f"❌ storefront does not answer ({why})"


def test_a_timeout_on_the_first_attempt_is_retried(tmp_path, monkeypatch, web):
    web.answers["/login"] = [TimeoutError("timed out"), HEALTHY["/login"]]
    row = _browser_row(tmp_path, monkeypatch)
    assert (row.status, row.ready) == ("✅ READY FOR LAB 1", True)
    assert web.requested.count("https://d1storefront.cloudfront.net/login") == 2


@pytest.mark.parametrize(
    ("error", "why"),
    [
        (TimeoutError("timed out"), "timeout"),
        (urllib.error.URLError(TimeoutError("timed out")), "timeout"),
        (urllib.error.URLError(ssl.SSLError("bad certificate")), "TLS error"),
        (urllib.error.URLError(OSError("name resolution failed")), "connection failed"),
        (ConnectionResetError("reset"), "connection failed"),
    ],
)
def test_two_failed_attempts_give_a_short_reason(tmp_path, monkeypatch, web, error, why):
    web.answers["/healthz"] = error
    row = _browser_row(tmp_path, monkeypatch)
    assert (row.status, row.ready) == (f"❌ Code Editor does not answer ({why})", False)
    assert web.requested.count("https://d2editor.cloudfront.net/healthz") == 2


def test_the_editor_health_with_a_connection_flag_is_ready_either_way(tmp_path, monkeypatch, web):
    for flag in (b"true", b"false"):
        web.answers["/healthz"] = (200, {}, b'{"hasActiveConnections":' + flag + b"}")
        assert _browser_row(tmp_path, monkeypatch).ready is True


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        ((403, {}, b""), "HTTP 403"),
        ((200, {}, b"<html></html>"), "health is not JSON"),
        ((200, {}, b'{"status":"alive"}'), "not the Code Editor's health"),
        ((200, {}, b"[1]"), "not the Code Editor's health"),
    ],
)
def test_the_editor_must_answer_its_own_health(tmp_path, monkeypatch, web, answer, why):
    web.answers["/healthz"] = answer
    row = _browser_row(tmp_path, monkeypatch)
    assert (row.status, row.ready) == (f"❌ Code Editor does not answer ({why})", False)


@pytest.mark.parametrize(
    ("key", "status"),
    [
        ("AgentEatsURL", "❌ storefront does not answer (no usable AgentEatsURL)"),
        ("CodeEditorURL", "❌ Code Editor does not answer (no usable CodeEditorURL)"),
    ],
)
def test_a_missing_output_is_red_and_asks_nothing(tmp_path, monkeypatch, web, key, status):
    account = _Account("CREATE_COMPLETE", fresh_record())
    account.stacks[0]["Outputs"] = [
        item for item in account.stacks[0]["Outputs"] if item["OutputKey"] != key
    ]
    row = _browser_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == (status, False)
    assert not [url for url in web.requested if key == "CodeEditorURL" and "d2editor" in url]


def test_a_stack_with_no_outputs_is_red(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record())
    del account.stacks[0]["Outputs"]
    row = _browser_row(tmp_path, monkeypatch, account)
    assert row.status == "❌ storefront does not answer (no usable AgentEatsURL)"


@pytest.mark.parametrize(
    "account",
    [
        _Account("CREATE_IN_PROGRESS", fresh_record()),
        _Account("ROLLBACK_COMPLETE", fresh_record()),
        _Account("CREATE_COMPLETE", fresh_record(ready=False)),
        _Account("CREATE_COMPLETE", fresh_record(hours=30)),
        _Account("CREATE_COMPLETE", {"skipped": "lab in progress (Lab 2)", "previous": {}}),
        _Account("CREATE_COMPLETE"),
        _Account(None, fresh_record()),
    ],
)
def test_a_row_that_is_not_green_is_never_probed(tmp_path, monkeypatch, web, account):
    row = _browser_row(tmp_path, monkeypatch, account)
    assert row.ready is False
    assert web.requested == []


def test_the_editor_token_never_reaches_a_row_a_request_or_the_output(
    tmp_path, monkeypatch, web, capsys
):
    web.answers["/healthz"] = [
        urllib.error.URLError(OSError(f"cannot reach {EDITOR_URL}")),
        RuntimeError(f"boom {EDITOR_URL}"),
    ]
    row = _browser_row(tmp_path, monkeypatch)
    assert row.status == "❌ Code Editor does not answer (connection failed)"
    web.answers["/login"] = (502, {}, EDITOR_TOKEN.encode())
    shown_row = _browser_row(tmp_path, monkeypatch)
    _sweep_files(tmp_path, monkeypatch, {"x.env": _Account("CREATE_COMPLETE", fresh_record())})
    readiness.fleet(tmp_path, False, 24, 180)
    everything = repr(row) + repr(shown_row) + repr(web.requested) + capsys.readouterr().out
    assert EDITOR_TOKEN not in everything
    assert "tkn=" not in everything


def test_a_probe_that_raises_becomes_that_accounts_row_and_the_sweep_goes_on(
    tmp_path, monkeypatch, capsys
):
    bad = _Account("CREATE_COMPLETE", fresh_record(), number="111122223333")
    bad.stacks[0]["Outputs"] = [{"nope": 1}]
    good = _Account("CREATE_COMPLETE", fresh_record(), number="444455556666")
    _sweep_files(tmp_path, monkeypatch, {"a.env": bad, "b.env": good})
    assert readiness.fleet(tmp_path, False, 24, 180) == 1
    lines = capsys.readouterr().out.splitlines()
    assert "⚠️ cannot read: KeyError" in lines[1]
    assert "✅ READY FOR LAB 1" in lines[2]
    assert lines[-1] == "1 of 2 ready"


COGNITO_HOST = "https://x.auth.us-east-1.amazoncognito.com/oauth2/authorize?state=x"


@pytest.mark.parametrize(
    "location",
    [
        "https://evil.example/oauth2/authorize?x",
        "https://x.amazoncognito.com.evil.example/oauth2/authorize",
        "http://x.auth.us-east-1.amazoncognito.com/oauth2/authorize",
        "https://evilamazoncognito.com/oauth2/authorize",
        "https://x.auth.us-east-1.amazoncognito.com/other",
        "https://evil.example/?next=https://x.auth.us-east-1.amazoncognito.com/oauth2/authorize",
        "https://[::1/oauth2/authorize",
        f"https://evil.example\\{AT}x.auth.us-east-1.amazoncognito.com/oauth2/authorize",
        f"https://user{AT}x.auth.us-east-1.amazoncognito.com/oauth2/authorize",
    ],
)
def test_only_the_cognito_host_proves_the_sign_in(tmp_path, monkeypatch, web, location):
    web.answers["/login"] = (302, {"location": location}, b"")
    row = _browser_row(tmp_path, monkeypatch)
    assert row.status == "❌ storefront does not answer (sign-in is not the Cognito page)"


def test_the_cognito_prefix_domain_is_accepted(tmp_path, monkeypatch, web):
    web.answers["/login"] = (302, {"location": COGNITO_HOST}, b"")
    assert _browser_row(tmp_path, monkeypatch).ready is True


@pytest.mark.parametrize(
    "value",
    [
        f"https://user:pw{AT}d1storefront.cloudfront.net/",
        "https://d1storefront.cloudfront.net:8443/",
        "http://d1storefront.cloudfront.net/",
        "d1storefront.cloudfront.net",
        "tkn-bare-token",
        "https://[::1",
        "https://d1storefront.cloudfront.net.evil.example/",
        "https://evil.example/",
        "",
    ],
)
@pytest.mark.parametrize(
    ("key", "status"),
    [
        ("AgentEatsURL", "❌ storefront does not answer (no usable AgentEatsURL)"),
        ("CodeEditorURL", "❌ Code Editor does not answer (no usable CodeEditorURL)"),
    ],
)
def test_a_malformed_output_reads_as_missing(tmp_path, monkeypatch, web, key, status, value):
    account = _Account("CREATE_COMPLETE", fresh_record())
    for item in account.stacks[0]["Outputs"]:
        if item["OutputKey"] == key:
            item["OutputValue"] = value
    row = _browser_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == (status, False)
    assert not any("evil" in url or "user" in url or "8443" in url for url in web.requested)


class _Slow:
    """A response whose body trickles in, one chunk per reading of the clock."""

    status = 200
    headers = {"Content-Type": "text/html"}

    def __init__(self, clock: list[float]) -> None:
        self.clock = clock

    def read(self, _size: int) -> bytes:
        self.clock[0] += 6
        return b"x"

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> None:
        return None


def test_a_body_that_trickles_is_cut_at_the_attempts_deadline(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(readiness.time, "monotonic", lambda: clock[0])
    opener = type("Opener", (), {"open": lambda _s, _r, timeout: _Slow(clock)})()
    monkeypatch.setattr(readiness.urllib.request, "build_opener", lambda *_a: opener)
    with pytest.raises(TimeoutError):
        REAL_HTTPS_GET("https://d1storefront.cloudfront.net/login", 15)
    assert clock[0] <= 24


def test_a_body_is_read_only_up_to_the_cap(monkeypatch):
    class Endless(_Slow):
        def read(self, size: int) -> bytes:
            return b"y" * size

    opener = type("Opener", (), {"open": lambda _s, _r, timeout: Endless([0.0])})()
    monkeypatch.setattr(readiness.urllib.request, "build_opener", lambda *_a: opener)
    _status, _headers, body = REAL_HTTPS_GET("https://d1storefront.cloudfront.net/login", 15)
    assert len(body) == readiness.WEB_BODY_BYTES


def test_the_single_account_form_probes_a_ready_record_too(monkeypatch, capsys, web):
    _laptop(monkeypatch, _Account("CREATE_COMPLETE", fresh_record()))
    assert readiness.single(False, None, 24, 180) == 0
    assert len(web.requested) == 2
    web.answers["/login"] = (502, {}, b"")
    assert readiness.single(False, None, 24, 180) == 1
    assert "❌ storefront does not answer (HTTP 502)" in capsys.readouterr().out
    web.answers["/login"] = HEALTHY["/login"]
    web.answers["/healthz"] = (403, {}, b"")
    assert readiness.single(False, None, 24, 180) == 1
    assert "❌ Code Editor does not answer (HTTP 403)" in capsys.readouterr().out


def test_the_single_account_form_probes_nothing_that_is_not_ready(monkeypatch, web):
    for account in (
        _Account("CREATE_COMPLETE", fresh_record(ready=False)),
        _Account("ROLLBACK_COMPLETE", fresh_record()),
        _Account("CREATE_IN_PROGRESS", fresh_record()),
    ):
        _laptop(monkeypatch, account)
        assert readiness.single(False, None, 24, 180) == 1
    assert web.requested == []


# ── A record must belong to the stack's current form and to the running editor ──────


def _since(account: _Account, created: datetime, updated: datetime | None = None) -> None:
    account.stacks[0]["CreationTime"] = created
    if updated is not None:
        account.stacks[0]["LastUpdatedTime"] = updated


PREDATES = "⚠️ no record (the newest record predates this stack)"
OTHER = "⚠️ no record (the newest record is from another instance)"


def test_a_fresh_create_complete_root_with_its_30_second_update_stamp_keeps_a_later_record(
    tmp_path, monkeypatch, web
):
    created = datetime.now(UTC) - timedelta(minutes=50)
    account = _Account("CREATE_COMPLETE", fresh_record(hours=0.1))
    _since(account, created, created + timedelta(seconds=31))
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == ("✅ READY FOR LAB 1", True)


def test_a_record_older_than_the_roots_creation_is_not_ready_and_never_probed(
    tmp_path, monkeypatch, web
):
    account = _Account("CREATE_COMPLETE", fresh_record(hours=1))
    _since(account, datetime.now(UTC) - timedelta(minutes=30))
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == (PREDATES, False)
    assert web.requested == []


@pytest.mark.parametrize(
    ("updated_minutes_ago", "status"),
    [(30, PREDATES), (90, "✅ READY FOR LAB 1")],
)
def test_after_an_update_the_record_must_be_newer_than_the_last_update(
    tmp_path, monkeypatch, web, updated_minutes_ago, status
):
    account = _Account("UPDATE_COMPLETE", fresh_record(hours=1))
    _since(
        account,
        datetime.now(UTC) - timedelta(days=3),
        datetime.now(UTC) - timedelta(minutes=updated_minutes_ago),
    )
    assert sweep_row(tmp_path, monkeypatch, account).status == status


def test_a_failing_or_stale_record_keeps_its_own_words_beside_a_newer_stack(tmp_path, monkeypatch):
    for given, status in (
        (fresh_record(ready=False), "❌ wal2json: the temporary slot failed"),
        (fresh_record(hours=30), "⚠️ STALE (30h)"),
    ):
        account = _Account("CREATE_COMPLETE", given)
        _since(account, datetime.now(UTC))
        assert sweep_row(tmp_path, monkeypatch, account).status == status


def test_a_record_from_another_instance_is_not_ready_and_never_probed(tmp_path, monkeypatch, web):
    account = _Account("CREATE_COMPLETE", fresh_record())
    _name_editor(account, "i-2")
    account.hosts = [("i-1", NOW), ("i-2", NOW)]
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == (OTHER, False)
    assert web.requested == []


def test_a_ready_record_with_no_instance_cannot_be_matched(tmp_path, monkeypatch):
    nameless = {k: v for k, v in fresh_record().items() if k != "instance_id"}
    row = sweep_row(tmp_path, monkeypatch, _Account("CREATE_COMPLETE", nameless))
    assert (row.status, row.ready) == (OTHER, False)


def test_no_running_editor_is_red_and_an_unreadable_call_is_cannot_read(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record())
    account.hosts = []
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == ("❌ Code Editor instance not running", False)
    account.ec2_error = PermissionError("no")
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == ("⚠️ cannot read: PermissionError", False)


def test_the_two_checks_run_only_for_a_row_that_would_be_ready(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record(ready=False))
    account.hosts = []
    assert sweep_row(tmp_path, monkeypatch, account).status.startswith("❌ wal2json")


def test_the_single_account_form_applies_both_checks(monkeypatch, capsys, web):
    account = _Account("CREATE_COMPLETE", fresh_record())
    _name_editor(account, "i-2")
    account.hosts = [("i-2", NOW)]
    _laptop(monkeypatch, account)
    assert readiness.single(False, None, 24, 180) == 1
    assert OTHER in capsys.readouterr().out
    account.hosts = []
    assert readiness.single(False, None, 24, 180) == 1
    assert "❌ Code Editor instance not running" in capsys.readouterr().out
    account.hosts = [("i-1", NOW)]
    _since(account, datetime.now(UTC))
    assert readiness.single(False, None, 24, 180) == 1
    assert PREDATES in capsys.readouterr().out
    assert web.requested == []


def test_live_runs_on_the_editor_running_now_not_on_the_one_in_the_old_record(
    tmp_path, monkeypatch
):
    seen = []

    def live(_session, instance, _cap):
        seen.append(instance)
        return {**fresh_record(), "instance_id": instance}

    account = _Account("CREATE_COMPLETE", fresh_record())
    _name_editor(account, "i-2")
    account.hosts = [("i-2", NOW)]
    monkeypatch.setattr(readiness, "live_record", live)
    path = tmp_path / "a.env"
    path.write_text(CONSOLE_BLOCK + "\nAWS_DEFAULT_REGION=us-east-1\n")
    path.chmod(0o600)
    monkeypatch.setattr(readiness, "_account_session", lambda _values: account)
    row = readiness.read_account(path, True, 24, 180)
    assert seen == ["i-2"] and row.status == "✅ READY FOR LAB 1"


# ── Bounds and wording ──────────────────────────────────────────────────────


def test_the_nested_stack_cap_is_exact(tmp_path, monkeypatch):
    account = _Account("ROLLBACK_COMPLETE", fresh_record())
    account.stack_events = {
        "eval-skills": [_root_start(), *[_nested(f"N{i}", f"arn:{i}", 1) for i in range(80)]]
    }
    sweep_row(tmp_path, monkeypatch, account)
    assert len(account.read) - 1 == readiness.MAX_NESTED_STACKS == 50


def test_a_start_and_the_first_failure_beyond_page_20_of_the_root_are_found(tmp_path, monkeypatch):
    account = _Account("ROLLBACK_COMPLETE", fresh_record())
    filler = [_event("Filler", "", 40, "CREATE_COMPLETE")]
    account.event_pages["eval-skills"] = [
        [_event("Editor", "late cascade", 50)],
        *[filler] * 19,
        [_event("Database", "root cause", 2), _root_start(0)],
        [_event("OldDb", "an older failure", -90, "UPDATE_FAILED")],
    ]
    assert (
        sweep_row(tmp_path, monkeypatch, account).status == "❌ setup failed: Database: root cause"
    )


def test_a_file_name_in_a_row_is_one_bounded_line(tmp_path):
    odd = tmp_path / ("a\nb" + "x" * 200 + ".env")
    odd.write_text("nothing\n")
    row = readiness.read_account(odd, False, 24, 180)
    assert row.status == "⚠️ cannot read: no AWS_ACCESS_KEY_ID (a b" + "x" * 117 + ")"


def test_live_flags_name_says_flags_and_only_the_first_file_of_an_account_runs_live():
    first = readiness.OpenAccount(None, "1", "us-east-1")
    again = readiness.OpenAccount(None, "1", "us-east-1")
    other = readiness.OpenAccount(None, "2", "us-east-1")
    bad = readiness._file_row(Path("x.env"), "boom")
    assert readiness.live_run_flags([first, bad, again, other], True) == [True, False, False, True]
    assert readiness.live_run_flags([first], False) == [False]
    assert not hasattr(readiness, "live_only_for_first_files")


def test_a_probe_blocked_in_dns_or_a_read_ends_at_the_hard_deadline(monkeypatch):
    import threading

    release = threading.Event()

    def blocked(_url: str, _timeout: float):
        release.wait(10)
        return HEALTHY["/login"]

    monkeypatch.setattr(readiness, "https_get", blocked)
    monkeypatch.setattr(readiness, "WEB_DEADLINE_SECONDS", 0.2)
    started = time.monotonic()
    why = readiness.web_answer("https://d1storefront.cloudfront.net/login", lambda *_a: None)
    release.set()
    assert why == "timeout"
    assert time.monotonic() - started < 2


# ── Review follow-ups: one stack read, AWS's clock, the named editor ────────


def test_the_stack_is_listed_once_per_account(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record())
    assert sweep_row(tmp_path, monkeypatch, account).ready is True
    assert account.listings == 1


def test_a_box_clock_that_runs_ahead_cannot_make_an_old_record_current(tmp_path, monkeypatch):
    account = _Account("UPDATE_COMPLETE", fresh_record(hours=0.1))
    _since(
        account, datetime.now(UTC) - timedelta(days=3), datetime.now(UTC) - timedelta(minutes=30)
    )
    account.events[0]["ingestionTime"] = int(
        (datetime.now(UTC) - timedelta(hours=2)).timestamp() * 1000
    )
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == (PREDATES, False)
    assert row.recorded != "-"


def test_a_box_clock_that_runs_behind_does_not_hide_a_record_ingested_after_the_update(
    tmp_path, monkeypatch
):
    account = _Account("UPDATE_COMPLETE", fresh_record(hours=3))
    _since(account, datetime.now(UTC) - timedelta(days=3), datetime.now(UTC) - timedelta(hours=1))
    account.events[0]["ingestionTime"] = int(
        (datetime.now(UTC) - timedelta(minutes=10)).timestamp() * 1000
    )
    assert sweep_row(tmp_path, monkeypatch, account).status == "✅ READY FOR LAB 1"


def test_a_record_with_no_ingestion_time_cannot_be_shown_current(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record())
    del account.events[0]["ingestionTime"]
    assert sweep_row(tmp_path, monkeypatch, account).status == PREDATES


def _name_editor(account: _Account, name: str | None, where: str = "nested") -> None:
    """Make the stack output name ``name`` in the nested stack or the root, or nowhere."""
    account.stacks = [item for item in account.stacks if item["StackName"] != "eval-skills-editor"]
    account.stacks[0]["Outputs"] = [
        item for item in account.stacks[0]["Outputs"] if item["OutputKey"] != "EditorInstanceId"
    ]
    if name is None:
        return
    if where == "root":
        account.stacks[0]["Outputs"].append({"OutputKey": "EditorInstanceId", "OutputValue": name})
    else:
        account.stacks.append(_editor_stack(name))


@pytest.mark.parametrize("where", ["nested", "root"])
def test_the_editor_a_stack_names_beats_a_newer_editor_of_another_stack(
    tmp_path, monkeypatch, where
):
    account = _Account("CREATE_COMPLETE", fresh_record())
    account.hosts = [("i-1", NOW - timedelta(days=2)), ("i-9", NOW)]
    _name_editor(account, "i-1", where)
    assert sweep_row(tmp_path, monkeypatch, account).status == "✅ READY FOR LAB 1"
    _name_editor(account, "i-9", where)
    assert sweep_row(tmp_path, monkeypatch, account).status == OTHER


def test_a_named_editor_that_is_stopped_or_gone_reads_not_running(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record())
    account.states = {"i-1": "stopped"}
    assert sweep_row(tmp_path, monkeypatch, account).status == "❌ Code Editor instance not running"
    account.states = {}
    account.hosts = [("i-9", NOW)]
    assert sweep_row(tmp_path, monkeypatch, account).status == "❌ Code Editor instance not running"


NO_OUTPUT = "⚠️ cannot read: NoEditorInstanceIdOutput"


def test_the_real_shape_uses_the_nested_instance_beside_a_newer_leftover_host(
    tmp_path, monkeypatch, web
):
    account = _Account("CREATE_COMPLETE", fresh_record())
    assert not any(item["OutputKey"] == "EditorInstanceId" for item in account.stacks[0]["Outputs"])
    account.hosts = [("i-1", NOW - timedelta(days=2)), ("i-9", NOW)]
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == ("✅ READY FOR LAB 1", True)


def test_a_stack_that_names_no_editor_is_never_ready_and_never_probed(tmp_path, monkeypatch, web):
    account = _Account("CREATE_COMPLETE", fresh_record())
    _name_editor(account, None)
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == (NO_OUTPUT, False)
    assert web.requested == []


def test_live_refuses_when_the_stack_names_no_editor(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record())
    _name_editor(account, None)
    monkeypatch.setattr(readiness, "live_record", lambda *_a: pytest.fail("no host to run on"))
    path = tmp_path / "a.env"
    path.write_text(CONSOLE_BLOCK + "\nAWS_DEFAULT_REGION=us-east-1\n")
    path.chmod(0o600)
    monkeypatch.setattr(readiness, "_account_session", lambda _values: account)
    assert readiness.read_account(path, True, 24, 180).status == NO_OUTPUT


def test_the_single_account_form_says_the_same_when_no_output_names_the_editor(monkeypatch, capsys):
    account = _Account("CREATE_COMPLETE", fresh_record())
    _name_editor(account, None)
    _laptop(monkeypatch, account)
    assert readiness.single(False, None, 24, 180) == 1
    assert NO_OUTPUT in capsys.readouterr().out


def test_the_newest_record_is_the_one_ingested_last_not_the_one_dated_latest():
    def event(stamp: int, ingested: int, name: str) -> dict:
        message = json.dumps({"recorded_at": "2026-12-01T06:00:00Z", "name": name})
        return {"timestamp": stamp, "ingestionTime": ingested, "message": message}

    future_dated_old = event(9_999_999_999_999, 100, "old")
    newer = event(5, 200, "new")
    for order in ([future_dated_old, newer], [newer, future_dated_old]):
        found = readiness.latest_record(_Pages([{"events": order}]))
        assert found["name"] == "new"
        assert found.ingested_at == datetime.fromtimestamp(0.2, UTC)


def test_a_nested_stack_of_another_root_does_not_name_the_editor(tmp_path, monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record())
    account.stacks.append({**_editor_stack("i-9"), "RootId": "another-root"})
    account.hosts = [("i-1", NOW)]
    assert sweep_row(tmp_path, monkeypatch, account).status == "✅ READY FOR LAB 1"


def test_each_fetch_gets_two_tries_five_seconds_apart(tmp_path, monkeypatch, web):
    pauses = []
    monkeypatch.setattr(readiness, "WEB_PAUSE_SECONDS", DEFAULT_PAUSE)
    monkeypatch.setattr(readiness.time, "sleep", pauses.append)
    web.answers["/login"] = [TimeoutError("a"), HEALTHY["/login"]]
    row = _browser_row(tmp_path, monkeypatch)
    assert (row.status, row.ready) == ("✅ READY FOR LAB 1", True)
    assert web.requested.count("https://d1storefront.cloudfront.net/login") == 2
    assert (readiness.WEB_ATTEMPTS, pauses) == (2, [5])


class _Clock:
    """A fake monotonic clock whose attempts take scripted time and give scripted answers."""

    def __init__(self, monkeypatch, script: dict[str, list]):
        self.now, self.script, self.limits = 1000.0, script, []
        monkeypatch.setattr(readiness, "WEB_PAUSE_SECONDS", DEFAULT_PAUSE)
        monkeypatch.setattr(readiness.time, "monotonic", lambda: self.now)
        monkeypatch.setattr(readiness.time, "sleep", self.sleep)
        monkeypatch.setattr(readiness, "_before_deadline", self.attempt)

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def attempt(self, url: str, limit: float):
        self.limits.append((url.rsplit("/", 1)[1], limit))
        took, answer = self.script[url.rsplit("/", 1)[1]].pop(0)
        self.now += min(took, limit)
        if isinstance(answer, BaseException) or took > limit:
            raise answer if isinstance(answer, BaseException) else TimeoutError("late")
        return answer


OUTPUTS = {
    "AgentEatsURL": "https://d1storefront.cloudfront.net/",
    "CodeEditorURL": "https://d2editor.cloudfront.net/?tkn=x",
}


def test_a_slow_storefront_leaves_the_editor_only_what_is_left_of_the_budget(monkeypatch):
    clock = _Clock(
        monkeypatch,
        {
            "login": [(20, TimeoutError("a")), (20, HEALTHY["/login"])],
            "healthz": [(15, TimeoutError("b")), (1, HEALTHY["/healthz"])],
        },
    )
    assert readiness.browser_problem(lambda: OUTPUTS) == "❌ Code Editor does not answer (timeout)"
    assert clock.limits == [("login", 20), ("login", 20), ("healthz", 15)]
    assert clock.now - 1000.0 <= readiness.WEB_BUDGET_SECONDS


def test_the_last_real_reason_is_kept_when_the_budget_runs_out(monkeypatch):
    clock = _Clock(
        monkeypatch,
        {
            "login": [(20, TimeoutError("a")), (20, HEALTHY["/login"])],
            "healthz": [(12, (503, {}, b"")), (1, HEALTHY["/healthz"])],
        },
    )
    assert readiness.browser_problem(lambda: OUTPUTS) == "❌ Code Editor does not answer (HTTP 503)"
    assert [url for url, _ in clock.limits].count("healthz") == 1


def test_no_attempt_starts_with_no_time_left():
    with pytest.raises(TimeoutError):
        readiness._before_deadline("https://d1storefront.cloudfront.net/login", 0)


def test_the_single_account_lines_show_no_invisible_character(capsys):
    record = {
        **fresh_record(),
        "instance_id": "i-1\u202e",
        "lines": ["ok   setup: fine\u200b"],
        "verdict": "READY\u2066",
    }
    readiness.print_record(record)
    printed = capsys.readouterr().out
    assert not any(readiness.invisible(c) for c in printed.replace("\n", ""))


def test_both_probes_share_one_sixty_second_budget(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(readiness.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(
        readiness.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds)
    )
    limits = []

    def slow(_url: str, limit: float):
        limits.append(limit)
        clock[0] += limit
        raise TimeoutError("the attempt did not finish in time")

    monkeypatch.setattr(readiness, "_before_deadline", slow)
    outputs = {
        "AgentEatsURL": "https://d1storefront.cloudfront.net/",
        "CodeEditorURL": "https://d2editor.cloudfront.net/?tkn=x",
    }
    healthy_login = {"https://d1storefront.cloudfront.net/login"}

    def first_ok(url: str, limit: float):
        if url in healthy_login:
            return HEALTHY["/login"]
        return slow(url, limit)

    monkeypatch.setattr(readiness, "_before_deadline", first_ok)
    why = readiness.browser_problem(lambda: outputs)
    assert why == "❌ Code Editor does not answer (timeout)"
    assert clock[0] - 1000.0 <= readiness.WEB_BUDGET_SECONDS
    assert readiness.WEB_BUDGET_SECONDS == 60 and limits == [20, 20]
    clock[0] = 1000.0
    limits.clear()
    monkeypatch.setattr(readiness, "_before_deadline", slow)
    assert readiness.browser_problem(lambda: outputs) == "❌ storefront does not answer (timeout)"
    assert clock[0] - 1000.0 <= readiness.WEB_BUDGET_SECONDS


def test_a_redirect_is_the_answer_and_is_never_followed(tmp_path, monkeypatch, web):
    web.answers["/healthz"] = (302, {"location": "https://evil.example/"}, b"")
    row = _browser_row(tmp_path, monkeypatch)
    assert row.status == "❌ Code Editor does not answer (HTTP 302)"
    assert not any("evil" in url for url in web.requested)


# ── A saved run and the credential-free morning recheck ─────────────────────

SAVED_READY = "✅ READY FOR LAB 1"
SAVED_STATUS_READY = "READY FOR LAB 1"
BOX_NOT_READY = "the box's record is not ready"
JOIN_URL = "https://join.example.test/event/JOINSECRET0123"
TEAMS_HEADER = ["Team name", "AWS account ID", "Join event URL", "Participant count"]
SECRET_STRINGS = ("tkn=", EDITOR_TOKEN, "ASIAEXAMPLE", "secret/with+chars", "IQoJb3J", "token-")


def _run_sweep(tmp_path, monkeypatch, accounts: dict[str, _Account], *extra: str):
    """``--accounts <folder> --save <file>``: the saved file's path and the exit code."""
    folder = tmp_path / "accounts"
    folder.mkdir(exist_ok=True)
    _sweep_files(folder, monkeypatch, accounts)
    target = tmp_path / "saved.json"
    code = readiness.main(["--accounts", str(folder), "--save", str(target), *extra])
    return target, code


def _two_ready() -> dict[str, _Account]:
    return {
        "a.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
        "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="444455556666"),
    }


def _edit(path, change) -> None:
    saved = json.loads(path.read_text())
    change(saved)
    path.write_text(json.dumps(saved))


def _teams(
    tmp_path, rows: list[list[str]], header=None, newline="\r\n", bom=True, mode=0o600
) -> Path:
    import csv
    import io

    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator=newline)
    writer.writerow(header or TEAMS_HEADER)
    writer.writerows(rows)
    path = tmp_path / "teams.csv"
    path.write_bytes((("﻿" if bom else "") + buffer.getvalue()).encode("utf-8"))
    path.chmod(mode)
    return path


def test_save_writes_a_private_file_with_only_the_listed_facts(tmp_path, monkeypatch, capsys):
    target, code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    assert code == 0
    assert (target.stat().st_mode & 0o777) == 0o600
    saved = json.loads(target.read_text())
    assert set(saved) == {"format", "tool", "saved_at", "accounts"}
    assert saved["format"] == 1
    datetime.strptime(saved["saved_at"], readiness.TIME_FORMAT)
    first = saved["accounts"][0]
    assert set(first) == {
        "account", "region", "ready", "status", "verdict", "recorded", "stack",
        "storefront", "editor",
    }  # fmt: skip
    assert first["account"] == "111122223333" and first["region"] == "us-east-1"
    assert (first["ready"], first["status"]) == (True, SAVED_STATUS_READY)
    assert first["verdict"] == readiness.READY and first["stack"] == "CREATE_COMPLETE"
    assert first["storefront"] == "d1storefront.cloudfront.net"
    assert first["editor"] == "d2editor.cloudfront.net"
    assert len(first["recorded"]) == 16
    out = capsys.readouterr()
    everything = target.read_text() + out.out + out.err
    for secret in (*SECRET_STRINGS, "http", ".env"):
        assert secret not in everything


def test_save_refuses_a_symlink_before_reading_any_account(tmp_path, monkeypatch):
    real = tmp_path / "real.json"
    real.write_text("keep")
    link = tmp_path / "saved.json"
    link.symlink_to(real)
    account = _Account("CREATE_COMPLETE", fresh_record())
    folder = tmp_path / "accounts"
    folder.mkdir()
    _sweep_files(folder, monkeypatch, {"a.env": account})
    assert readiness.main(["--accounts", str(folder), "--save", str(link)]) == 2
    assert real.read_text() == "keep" and account.listings == 0


def test_save_replaces_a_wider_file_with_a_private_one_and_leaves_no_temp(tmp_path, monkeypatch):
    target = tmp_path / "saved.json"
    target.write_text("old")
    target.chmod(0o644)
    _run_sweep(tmp_path, monkeypatch, _two_ready())
    assert (target.stat().st_mode & 0o777) == 0o600
    assert json.loads(target.read_text())["format"] == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["accounts", "saved.json"]


def test_save_to_a_directory_or_below_a_file_is_a_usage_error(tmp_path, monkeypatch):
    folder = tmp_path / "accounts"
    folder.mkdir()
    _sweep_files(folder, monkeypatch, {"a.env": _Account("CREATE_COMPLETE", fresh_record())})
    (tmp_path / "dir").mkdir()
    (tmp_path / "file").write_text("x")
    for bad in (tmp_path / "dir", tmp_path / "file" / "saved.json"):
        assert readiness.main(["--accounts", str(folder), "--save", str(bad)]) == 2


def test_save_needs_accounts_and_recheck_takes_no_other_mode(tmp_path):
    saved = tmp_path / "saved.json"
    for argv in (
        ["--save", str(saved)],
        ["--recheck", str(saved), "--accounts", str(tmp_path)],
        ["--recheck", str(saved), "--live"],
        ["--recheck", str(saved), "--save", str(tmp_path / "x.json")],
        ["--recheck", str(saved), "--record"],
        ["--recheck", str(saved), "--instance-id", "i-1"],
        ["--teams", str(tmp_path / "t.csv")],
    ):
        with pytest.raises(SystemExit) as stop:
            readiness.main(argv)
        assert stop.value.code == 2, argv


def test_a_failed_account_is_saved_and_a_file_name_never_is(tmp_path, monkeypatch):
    folder = tmp_path / "accounts"
    folder.mkdir()
    (folder / "c.env").write_text("AWS_DEFAULT_REGION=us-east-1\n")
    (folder / "c.env").chmod(0o600)
    accounts = {
        "a.env": _Account("ROLLBACK_COMPLETE", fresh_record(), number="111122223333"),
        "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
        "secret-name.env": _Account("CREATE_COMPLETE", fresh_record(), number="444455556666"),
    }
    target, code = _run_sweep(tmp_path, monkeypatch, accounts)
    assert code == 1
    text = target.read_text()
    for name in ("secret-name", "a.env", "b.env", "c.env"):
        assert name not in text
    saved = json.loads(text)
    statuses = [entry["status"] for entry in saved["accounts"]]
    assert statuses[0] == "setup failed"
    assert "same account as another file" in statuses
    assert "cannot read an account file" in statuses
    assert saved["accounts"][0]["ready"] is False
    assert saved["accounts"][0]["stack"] == "ROLLBACK_COMPLETE"


def _no_credentials(monkeypatch) -> None:
    """No environment, no boto3, no session or stack reader: the recheck must not need them."""
    monkeypatch.setattr(readiness.os, "environ", {})
    monkeypatch.setitem(sys.modules, "boto3", None)

    def refuse(*_args, **_kwargs):
        raise AssertionError("the recheck must not use AWS")

    monkeypatch.setattr(readiness, "_account_session", refuse)
    monkeypatch.setattr(readiness, "StackReader", refuse)


def test_recheck_needs_no_credentials_and_probes_only_the_saved_hosts(
    tmp_path, monkeypatch, capsys, web
):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    web.requested.clear()
    capsys.readouterr()
    _no_credentials(monkeypatch)
    assert readiness.main(["--recheck", str(target)]) == 0
    out = capsys.readouterr()
    lines = out.out.splitlines()
    assert lines[0].split()[:3] == ["Account", "Region", "Instance"]
    assert lines[1].startswith("111122223333") and lines[1].endswith(SAVED_READY)
    assert lines[2].startswith("444455556666") and lines[-1] == "2 of 2 ready"
    assert sorted(web.requested) == [
        "https://d1storefront.cloudfront.net/login",
        "https://d1storefront.cloudfront.net/login",
        "https://d2editor.cloudfront.net/healthz",
        "https://d2editor.cloudfront.net/healthz",
    ]
    assert out.err == ""


def test_recheck_words_for_an_account_that_was_not_ready(tmp_path, monkeypatch, capsys, web):
    accounts = _two_ready()
    accounts["b.env"] = _Account("ROLLBACK_COMPLETE", fresh_record(), number="444455556666")
    target, _code = _run_sweep(tmp_path, monkeypatch, accounts)
    web.requested.clear()
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].endswith(SAVED_READY)
    assert lines[2].endswith("⚠️ not ready at the saved run (setup failed)")
    assert lines[-1] == "1 of 2 ready"
    assert len(web.requested) == 2


def test_recheck_reads_a_saved_run_older_than_the_limit_as_stale_on_every_row(
    tmp_path, monkeypatch, capsys, web
):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    old = (datetime.now(UTC) - timedelta(hours=30)).strftime(readiness.TIME_FORMAT)
    _edit(target, lambda saved: saved.update(saved_at=old))
    web.requested.clear()
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].endswith("⚠️ saved run STALE (30h); run --accounts")
    assert lines[2].endswith("⚠️ saved run STALE (30h); run --accounts")
    assert lines[-1] == "0 of 2 ready" and web.requested == []
    assert readiness.main(["--recheck", str(target), "--max-age-hours", "48"]) == 0


@pytest.mark.parametrize(
    ("path", "words"),
    [
        ("/login", "❌ storefront does not answer (HTTP 502)"),
        ("/healthz", "❌ Code Editor does not answer (HTTP 503)"),
    ],
)
def test_recheck_probe_failures_use_the_shared_words(
    tmp_path, monkeypatch, capsys, web, path, words
):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    capsys.readouterr()
    web.answers[path] = (502 if path == "/login" else 503, {}, b"")
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].endswith(words) and lines[2].endswith(words)
    assert lines[-1] == "0 of 2 ready"


def test_a_saved_host_that_is_not_cloudfront_is_never_requested(tmp_path, monkeypatch, capsys, web):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    capsys.readouterr()
    _edit(target, lambda s: s["accounts"][0].update(storefront="evil.example.com", editor=None))
    web.requested.clear()
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].endswith("❌ storefront does not answer (no usable AgentEatsURL)")
    assert lines[2].endswith(SAVED_READY)
    assert not [url for url in web.requested if "evil" in url]


def test_one_bad_saved_row_never_hides_the_others(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    capsys.readouterr()

    def damage(saved):
        saved["accounts"][0]["region"] = "../../etc"
        saved["accounts"].insert(0, {**saved["accounts"][1], "recorded": "yesterday"})
        saved["accounts"].append({**saved["accounts"][1], "account": None, "ready": True})

    _edit(target, damage)
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 6
    assert sum("⚠️ cannot read: MalformedSavedRun" in line for line in lines) == 3
    assert lines[3].startswith("444455556666") and lines[3].endswith(SAVED_READY)
    assert lines[-1] == "1 of 4 ready"


def test_a_probe_that_raises_is_that_accounts_row_only(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    capsys.readouterr()
    real = readiness.browser_problem
    calls = []

    def flaky(read_outputs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom " + EDITOR_URL)
        return real(read_outputs)

    monkeypatch.setattr(readiness, "browser_problem", flaky)
    assert readiness.main(["--recheck", str(target)]) == 1
    out = capsys.readouterr().out
    assert "⚠️ cannot read: RuntimeError" in out and "1 of 2 ready" in out
    assert EDITOR_TOKEN not in out


@pytest.mark.parametrize(
    "content",
    ["", "not json", "[]", '{"format": 2, "accounts": []}', '{"format": 1, "accounts": []}'],
)
def test_a_saved_file_that_cannot_be_trusted_is_a_usage_error(tmp_path, capsys, content):
    path = tmp_path / "saved.json"
    path.write_text(content)
    assert readiness.main(["--recheck", str(path)]) == 2
    assert readiness.main(["--recheck", str(tmp_path / "missing.json")]) == 2
    assert capsys.readouterr().out == ""


def test_a_saved_run_dated_in_the_future_is_a_usage_error(tmp_path, monkeypatch):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    future = (datetime.now(UTC) + timedelta(hours=3)).strftime(readiness.TIME_FORMAT)
    _edit(target, lambda saved: saved.update(saved_at=future))
    assert readiness.main(["--recheck", str(target)]) == 2


def test_a_saved_run_with_no_accounts_is_not_ready(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    capsys.readouterr()
    _edit(target, lambda saved: saved.update(accounts=[]))
    assert readiness.main(["--recheck", str(target)]) == 1
    assert capsys.readouterr().out.splitlines()[-1] == "0 of 0 ready"


def test_teams_mark_both_directions_and_every_other_column_stays_unread(
    tmp_path, monkeypatch, capsys
):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    teams = _teams(
        tmp_path,
        [
            ["Team A, the first", "111122223333", JOIN_URL, "0"],
            ['Team "C"\nline two', "999900001111", JOIN_URL, "0"],
            ["", "", "", ""],
            ["No account yet", "", JOIN_URL, "0"],
            ["Typo", "12345", JOIN_URL, "0"],
        ],
    )
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target), "--teams", str(teams)]) == 1
    out = capsys.readouterr()
    lines = out.out.splitlines()
    assert lines[1].startswith("111122223333") and lines[1].endswith(SAVED_READY)
    assert lines[2].startswith("444455556666") and lines[2].endswith("⚠️ not a team of this event")
    assert lines[3].startswith("999900001111")
    assert lines[3].endswith('⚠️ not in the saved run (Team "C" line two)')
    assert lines[4].startswith("-") and lines[4].endswith(
        "⚠️ no AWS account in the Teams CSV (No account yet)"
    )
    assert lines[5].startswith("000000012345")
    assert lines[5].endswith("⚠️ not in the saved run (Typo)")
    assert lines[-1] == "1 of 5 ready"
    assert "JOINSECRET" not in out.out + out.err and "join.example" not in out.out + out.err


def test_teams_that_match_the_saved_run_exactly_are_ready(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    teams = _teams(
        tmp_path,
        [["One", "111122223333", JOIN_URL, "1"], ["Two", "444455556666", JOIN_URL, "0"]],
        newline="\n",
        bom=False,
    )
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target), "--teams", str(teams)]) == 0
    assert capsys.readouterr().out.splitlines()[-1] == "2 of 2 ready"


def test_the_teams_columns_may_come_in_any_order_with_extras(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    teams = _teams(
        tmp_path,
        [[JOIN_URL, "111122223333", "x", "One"], [JOIN_URL, "444455556666", "y", "Two"]],
        header=["Join event URL", "AWS account ID", "Notes", "Team name"],
    )
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target), "--teams", str(teams)]) == 0


@pytest.mark.parametrize(
    ("header", "named"),
    [
        (["Team name", "Join event URL"], "AWS account ID"),
        (["AWS account ID", "Join event URL"], "Team name"),
        (["Join event URL", "Participant count"], "AWS account ID"),
        (["team name", "aws account id"], "AWS account ID"),
    ],
)
def test_a_teams_csv_without_a_required_column_is_a_usage_error(
    tmp_path, monkeypatch, capsys, header, named
):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    teams = _teams(tmp_path, [["A", "111122223333", JOIN_URL, "0"]], header=header)
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target), "--teams", str(teams)]) == 2
    out = capsys.readouterr()
    assert out.out == "" and f'"{named}"' in out.err
    assert "JOINSECRET" not in out.err and "Join event URL" not in out.err


def test_an_empty_teams_file_or_a_missing_one_is_a_usage_error(tmp_path, monkeypatch):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    empty = tmp_path / "empty.csv"
    empty.write_bytes(b"")
    assert readiness.main(["--recheck", str(target), "--teams", str(empty)]) == 2
    assert readiness.main(["--recheck", str(target), "--teams", str(tmp_path / "no.csv")]) == 2


def test_a_teams_csv_that_cannot_be_read_never_echoes_a_row(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    huge = JOIN_URL + "x" * 200000
    teams = _teams(tmp_path, [["A", "111122223333", huge, "0"]])
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target), "--teams", str(teams)]) == 2
    out = capsys.readouterr()
    assert "JOINSECRET" not in out.out + out.err
    undecodable = tmp_path / "bad.csv"
    undecodable.write_bytes(b"Team name,AWS account ID\n\xff\xfe,1\n")
    assert readiness.main(["--recheck", str(target), "--teams", str(undecodable)]) == 2


def test_a_team_name_is_one_bounded_line(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    name = "a‮b\nc" + "x" * 300
    teams = _teams(tmp_path, [[name, "999900001111", JOIN_URL, "0"]])
    capsys.readouterr()
    readiness.main(["--recheck", str(target), "--teams", str(teams)])
    out = capsys.readouterr().out
    line = next(item for item in out.splitlines() if item.startswith("999900001111"))
    assert "‮" not in out
    assert line.endswith("⚠️ not in the saved run (a b c" + "x" * 115 + ")")


@pytest.mark.parametrize(
    "change",
    [
        {"status": "⚠️ saved by hand"},
        {"verdict": "wal2json: the temporary slot failed"},
        {"verdict": None},
        {"account": None},
    ],
)
def test_a_ready_saved_row_must_be_ready_in_every_field(tmp_path, monkeypatch, capsys, change):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    capsys.readouterr()
    _edit(target, lambda saved: saved["accounts"][0].update(change))
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].endswith("⚠️ cannot read: MalformedSavedRun")
    assert lines[2].endswith(SAVED_READY)


# ── Review fixes: record age, no free text, loading ─────────────────────────


def test_a_record_that_was_fresh_at_save_but_is_old_now_reads_stale(tmp_path, monkeypatch):
    accounts = {"a.env": _Account("CREATE_COMPLETE", fresh_record(hours=23))}
    target, code = _run_sweep(tmp_path, monkeypatch, accounts)
    assert code == 0
    later = datetime.now(UTC) + timedelta(hours=2)
    assert readiness.recheck(target, None, 24, now=later) == 1


def test_the_record_age_words_and_the_limit(tmp_path, monkeypatch, capsys):
    accounts = {"a.env": _Account("CREATE_COMPLETE", fresh_record(hours=23))}
    target, _code = _run_sweep(tmp_path, monkeypatch, accounts)
    capsys.readouterr()
    later = datetime.now(UTC) + timedelta(hours=2)
    readiness.recheck(target, None, 24, now=later)
    assert capsys.readouterr().out.splitlines()[1].endswith("⚠️ STALE (25h)")
    assert readiness.recheck(target, None, 30, now=later) == 0


@pytest.mark.parametrize("recorded", ["-", "yesterday", "2026-13-45 99:99", ""])
def test_a_ready_entry_needs_a_real_record_time(tmp_path, monkeypatch, capsys, recorded):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    capsys.readouterr()
    _edit(target, lambda saved: saved["accounts"][0].update(recorded=recorded))
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].endswith("⚠️ cannot read: MalformedSavedRun")
    assert lines[2].endswith(SAVED_READY)


def test_a_record_time_in_the_future_is_never_green(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    capsys.readouterr()
    future = (datetime.now(UTC) + timedelta(hours=5)).strftime("%Y-%m-%d %H:%M")
    _edit(target, lambda saved: saved["accounts"][0].update(recorded=future))
    assert readiness.main(["--recheck", str(target)]) == 1
    assert not capsys.readouterr().out.splitlines()[1].endswith(SAVED_READY)


def test_free_text_from_aws_and_the_box_never_reaches_the_saved_file(tmp_path, monkeypatch):
    reason = "password=hunter2 AKIAFAKESECRETKEY"
    failed = _Account("ROLLBACK_COMPLETE", fresh_record(), number="111122223333")
    failed.stack_events = {"eval-skills": [_root_start(), _event("Editor", reason, 5)]}
    bad = readiness.build_record(
        [readiness.fail("wal2json", f"token {reason}")], "i-1", "us-east-1", NOW
    )
    bad["recorded_at"] = (datetime.now(UTC) - timedelta(hours=1)).strftime(readiness.TIME_FORMAT)
    odd = _Account("CREATE_COMPLETE", bad, number="444455556666")
    target, _code = _run_sweep(tmp_path, monkeypatch, {"a.env": failed, "b.env": odd})
    text = target.read_text()
    assert "hunter2" not in text and "AKIAFAKE" not in text and "token" not in text
    entries = json.loads(text)["accounts"]
    assert entries[0]["status"] == "setup failed"
    assert entries[1]["status"] == BOX_NOT_READY and entries[1]["verdict"] == BOX_NOT_READY


def test_a_skipped_row_is_saved_loaded_and_keeps_its_meaning(tmp_path, monkeypatch, capsys):
    previous = {"recorded_at": "garbage" * 5, "instance_id": "i-1"}
    skipped = {"skipped": "lab in progress (Lab 1)", "previous": previous}
    target, _code = _run_sweep(
        tmp_path, monkeypatch, {"a.env": _Account("CREATE_COMPLETE", skipped)}
    )
    capsys.readouterr()
    entry = json.loads(target.read_text())["accounts"][0]
    assert entry["recorded"] == "-"
    assert readiness.main(["--recheck", str(target)]) == 1
    line = capsys.readouterr().out.splitlines()[1]
    assert line.endswith("⚠️ not ready at the saved run (lab in progress, not rechecked)")


def test_a_save_failure_prints_the_usage_errors_fixed_text(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "accounts"
    folder.mkdir()
    _sweep_files(folder, monkeypatch, {"a.env": _Account("CREATE_COMPLETE", fresh_record())})
    target = tmp_path / "saved.json"
    real = readiness.check_save_path
    calls = []

    def second_time_fails(path):
        calls.append(1)
        if len(calls) > 1:
            raise readiness.UsageError("--save: refusing a symbolic link")
        real(path)

    monkeypatch.setattr(readiness, "check_save_path", second_time_fails)
    assert readiness.main(["--accounts", str(folder), "--save", str(target)]) == 1
    assert "cannot save: --save: refusing a symbolic link" in capsys.readouterr().err


@pytest.mark.parametrize("value", [True, 1.0, "1", None])
def test_the_format_must_be_the_integer_one(tmp_path, monkeypatch, value):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda saved: saved.update(format=value))
    assert readiness.main(["--recheck", str(target)]) == 2


def test_a_saved_file_naming_an_account_twice_is_a_usage_error(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda s: s["accounts"][1].update(account=s["accounts"][0]["account"]))
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target)]) == 2
    err = capsys.readouterr().err
    assert "111122223333" not in err and "saved.json" in err


def test_a_sweep_with_a_repeated_account_still_saves_a_loadable_file(tmp_path, monkeypatch, capsys):
    same = {
        "a.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
        "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="111122223333"),
    }
    target, _code = _run_sweep(tmp_path, monkeypatch, same)
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].endswith(SAVED_READY)
    assert lines[2].endswith("⚠️ not ready at the saved run (same account as another file)")


@pytest.mark.parametrize("content", ["[" * 100000, '{"format": 1, "accounts": ' + "[" * 100000])
def test_a_hostile_or_broken_json_file_is_a_usage_error_naming_only_the_file(
    tmp_path, capsys, content
):
    path = tmp_path / "saved.json"
    path.write_text(content)
    assert readiness.main(["--recheck", str(path)]) == 2
    out = capsys.readouterr()
    assert out.out == "" and "saved.json" in out.err and "[[[" not in out.err


# ── Review fixes: the age limit and the check names ─────────────────────────


@pytest.mark.parametrize("limit", ["nan", "inf", "-inf", "0", "-1", "-0.5", "abc", ""])
@pytest.mark.parametrize("mode", ["accounts", "recheck", "single"])
def test_the_age_limit_must_be_a_finite_number_above_zero(tmp_path, mode, limit):
    modes = {
        "accounts": ["--accounts", str(tmp_path)],
        "recheck": ["--recheck", str(tmp_path / "saved.json")],
        "single": [],
    }
    with pytest.raises(SystemExit) as stop:
        readiness.main([*modes[mode], f"--max-age-hours={limit}"])
    assert stop.value.code == 2


def test_a_nine_day_old_record_is_stale_in_the_recheck(tmp_path, monkeypatch):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    later = datetime.now(UTC) + timedelta(days=9)
    assert readiness.recheck(target, None, 24, now=later) == 1
    assert readiness.main(["--recheck", str(target), "--max-age-hours", "1e-3"]) == 1


def test_a_failing_box_check_is_saved_in_fixed_words_and_rechecked_in_them(
    tmp_path, monkeypatch, capsys
):
    def failing(name: str, number: str) -> _Account:
        lines = [readiness.fail(name, "token abc123")]
        given = readiness.build_record(
            lines, "i-1", "us-east-1", datetime.now(UTC) - timedelta(hours=1)
        )
        return _Account("CREATE_COMPLETE", given, number=number)

    accounts = {
        "a.env": failing("wal2json", "111122223333"),
        "b.env": failing("token expired for user", "444455556666"),
        "c.env": failing("AgentCore Runtime private-name", "777788889999"),
    }
    target, _code = _run_sweep(tmp_path, monkeypatch, accounts)
    text = target.read_text()
    for leaked in ("token", "private-name", "abc123", "wal2json", "AgentCore"):
        assert leaked not in text
    for entry in json.loads(text)["accounts"]:
        assert (entry["status"], entry["verdict"]) == (BOX_NOT_READY, BOX_NOT_READY)
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    for line in lines[1:4]:
        assert line.endswith(f"⚠️ not ready at the saved run ({BOX_NOT_READY})")


def test_no_saved_status_starts_with_an_icon(tmp_path, monkeypatch):
    accounts = {
        "a.env": _Account("ROLLBACK_COMPLETE", fresh_record(), number="111122223333"),
        "b.env": _Account(None, number="444455556666"),
        "c.env": _Account(
            "CREATE_COMPLETE",
            {"skipped": "lab in progress (Lab 1)", "previous": None},
            number="777788889999",
        ),
        "d.env": _Account("CREATE_COMPLETE", fresh_record(), number="777788889999"),
    }
    (tmp_path / "accounts").mkdir()
    (tmp_path / "accounts" / "e.env").write_text("AWS_DEFAULT_REGION=us-east-1\n")
    (tmp_path / "accounts" / "e.env").chmod(0o600)
    target, _code = _run_sweep(tmp_path, monkeypatch, accounts)
    statuses = [entry["status"] for entry in json.loads(target.read_text())["accounts"]]
    assert "setup failed" in statuses and "lab in progress, not rechecked" in statuses
    assert "same account as another file" in statuses
    assert all(status[:1] not in "✅❌⚠" for status in statuses), statuses


# ── Aligned with DAT410 and DAT416: loading, --cap, --teams and --save ──────


def _refused_naming_only_the_file(path, capsys) -> None:
    assert readiness.main(["--recheck", str(path)]) == 2
    out = capsys.readouterr()
    assert out.out == "" and "saved.json" in out.err
    for content in ("111122223333", "us-east-1", "d1storefront", "not a row"):
        assert content not in out.err


@pytest.mark.parametrize(
    "text",
    [
        '{"format": 1, "format": 1, "saved_at": "%(t)s", "accounts": []}',
        '{"format": 1, "saved_at": "%(t)s", "saved_at": "%(t)s", "accounts": []}',
        '{"format": 1, "saved_at": "%(t)s", "accounts": [], "accounts": []}',
        '{"format": 1, "saved_at": "%(t)s", "accounts": [{"account": null, "account": null}]}',
        '{"format": 1, "saved_at": "%(t)s", "accounts": [{"region": "us-east-1", '
        '"region": "us-west-2"}]}',
    ],
)
def test_a_repeated_json_key_anywhere_is_refused_with_only_the_file_named(tmp_path, capsys, text):
    stamp = datetime.now(UTC).strftime(readiness.TIME_FORMAT)
    path = tmp_path / "saved.json"
    path.write_text(text % {"t": stamp})
    _refused_naming_only_the_file(path, capsys)


@pytest.mark.parametrize(
    "account",
    [
        "12345",
        "11112222333a",
        "1111222233334",
        "",
        111122223333,
        "\uff11\uff11\uff11\uff11\uff12\uff12\uff12\uff12\uff13\uff13\uff13\uff13",
        "111122223333\n",
    ],
)
def test_an_account_that_is_not_exactly_twelve_digits_is_refused(
    tmp_path, monkeypatch, capsys, account
):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda saved: saved["accounts"][0].update(account=account))
    capsys.readouterr()
    _refused_naming_only_the_file(target, capsys)


@pytest.mark.parametrize("entry", ["not a row", 5, None, ["a"], True])
def test_an_entry_that_is_not_an_object_is_refused(tmp_path, monkeypatch, capsys, entry):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda saved: saved["accounts"].insert(1, entry))
    capsys.readouterr()
    _refused_naming_only_the_file(target, capsys)


def test_an_unreadable_accounts_row_with_no_account_still_loads(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "accounts"
    folder.mkdir()
    (folder / "c.env").write_text("AWS_DEFAULT_REGION=us-east-1\n")
    (folder / "c.env").chmod(0o600)
    accounts = {"a.env": _Account("CREATE_COMPLETE", fresh_record())}
    _sweep_files(folder, monkeypatch, accounts)
    target = tmp_path / "saved.json"
    readiness.main(["--accounts", str(folder), "--save", str(target)])
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].endswith(SAVED_READY)
    assert lines[2].startswith("-")
    assert lines[2].endswith("⚠️ not ready at the saved run (cannot read an account file)")


def test_the_old_malformed_row_words_are_gone_everywhere():
    for relative in ("scripts/event_readiness.py", "docs/build-reference.md", "workshop.md"):
        text = (ROOT / relative).read_text(encoding="utf-8")
        assert "malformed saved row" not in text, relative
    assert readiness.BAD_SAVED_ROW == "⚠️ cannot read: MalformedSavedRun"


@pytest.mark.parametrize("limit", ["nan", "inf", "-inf", "0", "-1", "-0.5", "abc", ""])
@pytest.mark.parametrize("mode", ["accounts", "recheck", "single", "record"])
def test_the_live_cap_must_be_a_finite_number_above_zero(tmp_path, mode, limit):
    modes = {
        "accounts": ["--accounts", str(tmp_path), "--live"],
        "recheck": ["--recheck", str(tmp_path / "saved.json")],
        "single": ["--live"],
        "record": ["--record"],
    }
    with pytest.raises(SystemExit) as stop:
        readiness.main([*modes[mode], f"--cap={limit}"])
    assert stop.value.code == 2


def test_a_good_cap_is_read_as_seconds():
    assert readiness.parse_args(["--cap", "30"]).cap == 30.0
    assert readiness.parse_args([]).cap == readiness.DEFAULT_CAP_SECONDS


def _count_sessions(monkeypatch) -> list[int]:
    real = readiness._account_session
    sessions: list[int] = []

    def counted(values):
        sessions.append(1)
        return real(values)

    monkeypatch.setattr(readiness, "_account_session", counted)
    return sessions


def _accounts_folder(tmp_path, monkeypatch, accounts=None):
    folder = tmp_path / "accounts"
    folder.mkdir(exist_ok=True)
    accounts = accounts or _two_ready()
    _sweep_files(folder, monkeypatch, accounts)
    return folder, accounts


def _everything(capsys, *paths) -> str:
    out = capsys.readouterr()
    return out.out + out.err + "".join(p.read_text() for p in paths if p.exists())


@pytest.mark.parametrize("mode", [0o644, 0o640, 0o604, 0o660, 0o666, 0o707])
def test_a_wide_teams_csv_is_refused_before_any_aws_call(tmp_path, monkeypatch, capsys, mode):
    folder, accounts = _accounts_folder(tmp_path, monkeypatch)
    sessions = _count_sessions(monkeypatch)
    teams = _teams(tmp_path, [["One", "111122223333", JOIN_URL, "1"]], mode=mode)
    assert readiness.main(["--accounts", str(folder), "--teams", str(teams)]) == 2
    out = capsys.readouterr()
    assert "chmod 600" in out.err and "teams.csv" in out.err and out.out == ""
    assert "JOINSECRET" not in out.err and "One" not in out.err
    assert sessions == [] and accounts["a.env"].listings == 0


def test_a_wide_teams_csv_is_refused_in_a_recheck_too(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    teams = _teams(tmp_path, [["One", "111122223333", JOIN_URL, "1"]], mode=0o644)
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target), "--teams", str(teams)]) == 2
    out = capsys.readouterr()
    assert "chmod 600" in out.err and out.out == "" and "JOINSECRET" not in out.err


def test_a_read_only_owner_csv_is_accepted(tmp_path, monkeypatch, capsys):
    folder, _accounts = _accounts_folder(tmp_path, monkeypatch)
    teams = _teams(
        tmp_path,
        [["One", "111122223333", JOIN_URL, "1"], ["Two", "444455556666", JOIN_URL, "0"]],
        mode=0o400,
    )
    capsys.readouterr()
    assert readiness.main(["--accounts", str(folder), "--teams", str(teams)]) == 0


@pytest.mark.parametrize(
    "rows",
    [
        [],
        [["Team", "12345678901234", JOIN_URL, "0"]],
        [["Team", "11112222333x", JOIN_URL, "0"]],
        [["Team", "1111 2222 3333", JOIN_URL, "0"]],
    ],
)
def test_a_teams_csv_that_cannot_be_trusted_wastes_no_sweep(tmp_path, monkeypatch, capsys, rows):
    folder, accounts = _accounts_folder(tmp_path, monkeypatch)
    sessions = _count_sessions(monkeypatch)
    teams = _teams(tmp_path, rows)
    assert readiness.main(["--accounts", str(folder), "--teams", str(teams)]) == 2
    out = capsys.readouterr()
    assert out.out == "" and "teams.csv" in out.err
    assert "JOINSECRET" not in out.err and "1234567890" not in out.err and "Team" not in out.err
    assert sessions == [] and accounts["a.env"].listings == 0


def test_a_teams_csv_missing_a_column_wastes_no_sweep(tmp_path, monkeypatch, capsys):
    folder, accounts = _accounts_folder(tmp_path, monkeypatch)
    sessions = _count_sessions(monkeypatch)
    teams = _teams(tmp_path, [["A", JOIN_URL]], header=["Team name", "Join event URL"])
    assert readiness.main(["--accounts", str(folder), "--teams", str(teams)]) == 2
    assert "AWS account ID" in capsys.readouterr().err
    assert sessions == [] and accounts["a.env"].listings == 0


def _team_run(tmp_path, monkeypatch, capsys, rows, *extra, accounts=None):
    folder, _ = _accounts_folder(tmp_path, monkeypatch, accounts)
    teams = _teams(tmp_path, rows)
    target = tmp_path / "saved.json"
    capsys.readouterr()
    code = readiness.main(
        ["--accounts", str(folder), "--teams", str(teams), "--save", str(target), *extra]
    )
    return code, capsys.readouterr(), target


def test_accounts_with_teams_marks_both_directions_and_blank_accounts(
    tmp_path, monkeypatch, capsys
):
    code, out, _target = _team_run(
        tmp_path,
        monkeypatch,
        capsys,
        [
            ["Team A", "111122223333", JOIN_URL, "0"],
            ["Team C", "999900001111", JOIN_URL, "0"],
            ["No account yet", "", JOIN_URL, "0"],
        ],
    )
    assert code == 1
    lines = out.out.splitlines()
    assert lines[1].startswith("111122223333") and lines[1].endswith(SAVED_READY)
    assert lines[2].startswith("444455556666") and lines[2].endswith("⚠️ not a team of this event")
    assert lines[3].startswith("999900001111")
    assert lines[3].endswith("⚠️ not in this run (Team C)")
    assert lines[4].startswith("-")
    assert lines[4].endswith("⚠️ no AWS account in the Teams CSV (No account yet)")
    assert lines[5] == "1 of 4 ready" and lines[6].startswith("saved 2 rows")
    assert "JOINSECRET" not in out.out + out.err and "join.example" not in out.out + out.err


def test_accounts_with_teams_that_match_exactly_are_ready_and_save_real_rows_only(
    tmp_path, monkeypatch, capsys
):
    code, out, target = _team_run(
        tmp_path,
        monkeypatch,
        capsys,
        [["One", "111122223333", JOIN_URL, "1"], ["Two", "444455556666", JOIN_URL, "0"]],
    )
    assert code == 0 and "2 of 2 ready" in out.out
    saved = json.loads(target.read_text())
    assert [entry["account"] for entry in saved["accounts"]] == ["111122223333", "444455556666"]


def test_a_saved_run_never_holds_a_team_row_or_the_join_url(tmp_path, monkeypatch, capsys):
    _code, out, target = _team_run(
        tmp_path,
        monkeypatch,
        capsys,
        [["Team C", "999900001111", JOIN_URL, "0"], ["Blank", "", JOIN_URL, "0"]],
    )
    saved = json.loads(target.read_text())
    assert len(saved["accounts"]) == 2
    assert all(entry["status"] == SAVED_STATUS_READY for entry in saved["accounts"])
    text = target.read_text()
    for secret in ("JOINSECRET", "join.example", "Team C", "Blank", "999900001111"):
        assert secret not in text
    assert "JOINSECRET" not in out.out + out.err


def test_accounts_with_teams_zero_fills_an_account_that_lost_its_zeros(
    tmp_path, monkeypatch, capsys
):
    accounts = {
        "a.env": _Account("CREATE_COMPLETE", fresh_record(), number="000111222333"),
        "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="444455556666"),
    }
    code, out, _target = _team_run(
        tmp_path,
        monkeypatch,
        capsys,
        [["One", "111222333", JOIN_URL, "1"], ["Two", "444455556666", JOIN_URL, "0"]],
        accounts=accounts,
    )
    assert code == 0 and "2 of 2 ready" in out.out


def test_a_zero_filled_team_account_absent_from_the_run_shows_the_filled_id(
    tmp_path, monkeypatch, capsys
):
    _code, out, _target = _team_run(
        tmp_path,
        monkeypatch,
        capsys,
        [["Short", "12345", JOIN_URL, "0"]],
    )
    assert any(
        line.startswith("000000012345") and line.endswith("⚠️ not in this run (Short)")
        for line in out.out.splitlines()
    )


def test_a_blank_team_account_is_never_a_match_for_an_unopened_file(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "accounts"
    folder.mkdir()
    (folder / "c.env").write_text("AWS_DEFAULT_REGION=us-east-1\n")
    (folder / "c.env").chmod(0o600)
    _sweep_files(folder, monkeypatch, {"a.env": _Account("CREATE_COMPLETE", fresh_record())})
    teams = _teams(tmp_path, [["One", "111122223333", JOIN_URL, "1"], ["Blank", "", JOIN_URL, "0"]])
    capsys.readouterr()
    assert readiness.main(["--accounts", str(folder), "--teams", str(teams)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert any("cannot read" in line for line in lines)
    assert not any("not a team of this event" in line for line in lines)


def test_a_recheck_zero_fills_and_names_a_blank_account(tmp_path, monkeypatch, capsys):
    accounts = {
        "a.env": _Account("CREATE_COMPLETE", fresh_record(), number="000111222333"),
        "b.env": _Account("CREATE_COMPLETE", fresh_record(), number="444455556666"),
    }
    target, _code = _run_sweep(tmp_path, monkeypatch, accounts)
    teams = _teams(
        tmp_path,
        [
            ["One", "111222333", JOIN_URL, "1"],
            ["Two", "444455556666", JOIN_URL, "0"],
            ["Blank", "", JOIN_URL, "0"],
        ],
    )
    capsys.readouterr()
    assert readiness.main(["--recheck", str(target), "--teams", str(teams)]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[1].startswith("000111222333") and lines[1].endswith(SAVED_READY)
    assert lines[3].endswith("⚠️ no AWS account in the Teams CSV (Blank)")


def test_the_join_url_column_value_appears_nowhere_in_either_mode(tmp_path, monkeypatch, capsys):
    folder, _accounts = _accounts_folder(tmp_path, monkeypatch)
    teams = _teams(
        tmp_path,
        [["One", "111122223333", JOIN_URL, "1"], ["Gone", "999900001111", JOIN_URL, "0"]],
    )
    target = tmp_path / "saved.json"
    capsys.readouterr()
    readiness.main(["--accounts", str(folder), "--teams", str(teams), "--save", str(target)])
    readiness.main(["--recheck", str(target), "--teams", str(teams)])
    everything = _everything(capsys, target)
    for secret in ("JOINSECRET", "join.example", JOIN_URL, "https://join"):
        assert secret not in everything


def test_teams_goes_with_accounts_or_recheck_only(tmp_path):
    for argv in (["--teams", str(tmp_path / "t.csv")], ["--live", "--teams", "t.csv"]):
        with pytest.raises(SystemExit) as stop:
            readiness.main(argv)
        assert stop.value.code == 2
    args = readiness.parse_args(["--accounts", str(tmp_path), "--teams", "t.csv"])
    assert args.teams == "t.csv"


def test_save_creates_a_missing_folder_private_before_any_account_is_read(
    tmp_path, monkeypatch, capsys
):
    folder, _accounts = _accounts_folder(tmp_path, monkeypatch)
    target = tmp_path / "events" / "dat432" / "saved.json"
    seen: list[tuple[bool, int]] = []
    real = readiness._account_session

    def watching(values):
        seen.append((target.parent.is_dir(), target.parent.stat().st_mode & 0o777))
        return real(values)

    monkeypatch.setattr(readiness, "_account_session", watching)
    assert readiness.main(["--accounts", str(folder), "--save", str(target)]) == 0
    assert seen and all(entry == (True, 0o700) for entry in seen)
    assert (target.parent.stat().st_mode & 0o777) == 0o700
    assert (target.stat().st_mode & 0o777) == 0o600


def test_save_leaves_an_existing_folders_mode_alone(tmp_path, monkeypatch):
    folder, _accounts = _accounts_folder(tmp_path, monkeypatch)
    keep = tmp_path / "keep"
    keep.mkdir()
    keep.chmod(0o755)
    assert readiness.main(["--accounts", str(folder), "--save", str(keep / "saved.json")]) == 0
    assert (keep.stat().st_mode & 0o777) == 0o755


def test_a_refused_save_path_creates_no_folder_and_reads_no_account(tmp_path, monkeypatch):
    folder, accounts = _accounts_folder(tmp_path, monkeypatch)
    sessions = _count_sessions(monkeypatch)
    (tmp_path / "dir").mkdir()
    assert readiness.main(["--accounts", str(folder), "--save", str(tmp_path / "dir")]) == 2
    (tmp_path / "file").write_text("x")
    below = tmp_path / "file" / "sub" / "saved.json"
    assert readiness.main(["--accounts", str(folder), "--save", str(below)]) == 2
    assert sessions == [] and accounts["a.env"].listings == 0


def test_save_creates_every_missing_level_private_and_keeps_existing_modes(tmp_path, monkeypatch):
    folder, _accounts = _accounts_folder(tmp_path, monkeypatch)
    keep = tmp_path / "keep"
    keep.mkdir()
    keep.chmod(0o755)
    target = keep / "x" / "y" / "z" / "saved.json"
    assert readiness.main(["--accounts", str(folder), "--save", str(target)]) == 0
    for level in (keep / "x", keep / "x" / "y", keep / "x" / "y" / "z"):
        assert (level.stat().st_mode & 0o777) == 0o700, level
    assert (keep.stat().st_mode & 0o777) == 0o755


def test_a_teams_csv_that_is_not_a_regular_file_is_refused_without_blocking(
    tmp_path, monkeypatch, capsys
):
    import os
    import signal

    folder, accounts = _accounts_folder(tmp_path, monkeypatch)
    sessions = _count_sessions(monkeypatch)
    fifo = tmp_path / "teams.csv"
    os.mkfifo(fifo, 0o600)
    (tmp_path / "dir.csv").mkdir(mode=0o700)
    signal.alarm(10)  # a blocking open would hang the run, not fail it
    try:
        for bad in (fifo, tmp_path / "dir.csv"):
            argv = ["--accounts", str(folder), "--teams", str(bad)]
            assert readiness.main(argv) == 2
    finally:
        signal.alarm(0)
    out = capsys.readouterr()
    assert out.out == "" and "teams.csv" in out.err
    assert sessions == [] and accounts["a.env"].listings == 0


def test_a_symlinked_teams_csv_is_refused_before_any_account(tmp_path, monkeypatch, capsys):
    folder, accounts = _accounts_folder(tmp_path, monkeypatch)
    sessions = _count_sessions(monkeypatch)
    real = tmp_path / "real-teams.csv"
    real.write_text("Team name,AWS account ID\nTeam 1,111122223333\n")
    real.chmod(0o600)
    link = tmp_path / "teams.csv"
    link.symlink_to(real)
    assert readiness.main(["--accounts", str(folder), "--teams", str(link)]) == 2
    out = capsys.readouterr()
    assert out.out == "" and "teams.csv" in out.err and "symbolic link" in out.err
    assert sessions == [] and accounts["a.env"].listings == 0


def test_a_symlinked_saved_file_is_refused(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    link = tmp_path / "linked.json"
    link.symlink_to(target)
    capsys.readouterr()
    assert readiness.main(["--recheck", str(link)]) == 2
    out = capsys.readouterr()
    assert out.out == "" and "linked.json" in out.err and "symbolic link" in out.err


SAVED_TOP = ["format", "tool", "saved_at", "accounts"]
ENTRY_KEYS = [
    "account", "region", "ready", "status", "verdict", "recorded", "stack", "storefront", "editor",
]  # fmt: skip


@pytest.mark.parametrize("key", SAVED_TOP)
def test_a_saved_file_missing_a_top_level_key_is_refused(tmp_path, monkeypatch, capsys, key):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda saved: saved.pop(key))
    capsys.readouterr()
    _refused_naming_only_the_file(target, capsys)


@pytest.mark.parametrize(
    "change",
    [{"extra": 1}, {"tool": 5}, {"tool": None}, {"accounts": {}}, {"accounts": "x"}],
)
def test_a_saved_file_with_an_extra_key_or_a_wrong_type_is_refused(
    tmp_path, monkeypatch, capsys, change
):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda saved: saved.update(change))
    capsys.readouterr()
    _refused_naming_only_the_file(target, capsys)


@pytest.mark.parametrize("key", ENTRY_KEYS)
def test_an_entry_missing_a_key_is_refused(tmp_path, monkeypatch, capsys, key):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda saved: saved["accounts"][0].pop(key))
    capsys.readouterr()
    _refused_naming_only_the_file(target, capsys)


def test_an_entry_with_an_extra_key_is_refused(tmp_path, monkeypatch, capsys):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda saved: saved["accounts"][0].update(note="x"))
    capsys.readouterr()
    _refused_naming_only_the_file(target, capsys)


WRONG_TYPES = {
    "account": [5, ["x"]],
    "region": [5, True],
    "ready": ["yes", 1, None],
    "status": [5, None, ["x"]],
    "verdict": [5, True],
    "recorded": [5, None],
    "stack": [5, True],
    "storefront": [5, ["x"]],
    "editor": [5, {}],
}


@pytest.mark.parametrize(
    ("key", "value"), [(key, value) for key, values in WRONG_TYPES.items() for value in values]
)
def test_an_entry_value_of_the_wrong_type_is_refused(tmp_path, monkeypatch, capsys, key, value):
    target, _code = _run_sweep(tmp_path, monkeypatch, _two_ready())
    _edit(target, lambda saved: saved["accounts"][0].update({key: value}))
    capsys.readouterr()
    _refused_naming_only_the_file(target, capsys)


def test_the_entry_keys_the_tests_name_are_the_ones_the_reader_requires():
    assert set(ENTRY_KEYS) == set(readiness.SAVED_KEYS)


@pytest.mark.parametrize("limit", ["72.0001", "73", "100", "1e9"])
@pytest.mark.parametrize("mode", ["accounts", "recheck", "single"])
def test_the_age_limit_is_at_most_seventy_two_hours(tmp_path, mode, limit):
    modes = {
        "accounts": ["--accounts", str(tmp_path)],
        "recheck": ["--recheck", str(tmp_path / "saved.json")],
        "single": [],
    }
    with pytest.raises(SystemExit) as stop:
        readiness.main([*modes[mode], f"--max-age-hours={limit}"])
    assert stop.value.code == 2


def test_an_age_limit_of_exactly_seventy_two_hours_is_accepted():
    assert readiness.parse_args(["--max-age-hours", "72"]).max_age_hours == 72.0
    assert readiness.parse_args(["--max-age-hours", "0.5"]).max_age_hours == 0.5


def test_a_saved_file_that_is_not_a_regular_file_is_refused_without_blocking(tmp_path, capsys):
    import os
    import signal

    fifo = tmp_path / "saved.json"
    os.mkfifo(fifo, 0o600)
    folder = tmp_path / "folder.json"
    folder.mkdir()
    signal.alarm(10)  # a blocking open would hang the run, not fail it
    try:
        for bad in (fifo, folder):
            assert readiness.main(["--recheck", str(bad)]) == 2
    finally:
        signal.alarm(0)
    out = capsys.readouterr()
    assert out.out == "" and ".json" in out.err


# ── VPC Block Public Access ─────────────────────────────────────────────────

VPC_ARN = "arn:aws:ec2:us-east-1:111122223333:vpc/vpc-0aaa"
SUBNET_ARN = "arn:aws:ec2:us-east-1:111122223333:subnet/subnet-0bbb"
OTHER_VPC_ARN = "arn:aws:ec2:us-east-1:111122223333:vpc/vpc-0zzz"
OTHER_SUBNET_ARN = "arn:aws:ec2:us-east-1:111122223333:subnet/subnet-0zzz"
READY_STATUS = "✅ READY FOR LAB 1"
CUT = "CloudFront cannot reach the participant URLs."
OWNER = " Report it to the owner."


def _exclusion(arn: str, mode: str = "allow-bidirectional", state: str = "create-complete"):
    return {
        "ExclusionId": "vpcbpa-exclude-0123",
        "InternetGatewayExclusionMode": mode,
        "ResourceArn": arn,
        "State": state,
        "Reason": "kept",
    }


def _bpa_account(mode: str, *exclusions: dict, **options) -> _Account:
    account = _Account("CREATE_COMPLETE", fresh_record())
    account.bpa_options = {**BPA_OFF, "InternetGatewayBlockMode": mode, **options}
    account.bpa_pages = [list(exclusions)]
    return account


INGRESS = (
    "❌ VPC Block Public Access block-ingress in us-east-1 with no exclusion for the workshop VPC: "
)
SUBNET_ONLY = (
    "⚠️ VPC Block Public Access block-ingress in us-east-1: only a subnet exclusion covers the "
    "workshop host, so a replacement host may land in an uncovered subnet"
)


@pytest.mark.parametrize(
    ("mode", "exclusions", "status", "web_probed"),
    [
        ("off", [], READY_STATUS, True),
        ("block-ingress", [], INGRESS + CUT + OWNER, False),
        ("block-ingress", [_exclusion(VPC_ARN)], READY_STATUS, True),
        ("block-ingress", [_exclusion(VPC_ARN, state="update-complete")], READY_STATUS, True),
        (
            "block-ingress",
            [_exclusion(VPC_ARN, "allow-egress")],
            INGRESS + CUT + " An allow-egress exclusion does not let CloudFront in." + OWNER,
            False,
        ),
        ("block-bidirectional", [_exclusion(VPC_ARN)], READY_STATUS, True),
        (
            "block-ingress",
            [_exclusion(VPC_ARN, "allow-egress", "update-complete")],
            INGRESS + CUT + " An allow-egress exclusion does not let CloudFront in." + OWNER,
            False,
        ),
        (
            "block-ingress",
            [_exclusion(VPC_ARN, state="delete-in-progress")],
            INGRESS + CUT + OWNER,
            False,
        ),
        (
            "block-ingress",
            [_exclusion(VPC_ARN, state="disable-complete")],
            INGRESS + CUT + OWNER,
            False,
        ),
        ("block-ingress", [_exclusion(SUBNET_ARN)], SUBNET_ONLY, False),
        (
            "block-ingress",
            [_exclusion(OTHER_VPC_ARN), _exclusion(OTHER_SUBNET_ARN)],
            INGRESS + CUT + OWNER,
            False,
        ),
        (
            "block-ingress",
            [_exclusion(VPC_ARN, state="delete-complete")],
            INGRESS + CUT + OWNER,
            False,
        ),
        ("block-ingress", [_exclusion(SUBNET_ARN), _exclusion(VPC_ARN)], READY_STATUS, True),
    ],
)
def test_the_mode_and_the_exclusions_decide_the_row(
    tmp_path, monkeypatch, web, mode, exclusions, status, web_probed
):
    row = sweep_row(tmp_path, monkeypatch, _bpa_account(mode, *exclusions))
    assert (row.status, row.ready) == (status, status == READY_STATUS)
    assert bool(web.requested) is web_probed


def test_block_bidirectional_without_an_exclusion_also_says_what_else_is_cut(tmp_path, monkeypatch):
    row = sweep_row(tmp_path, monkeypatch, _bpa_account("block-bidirectional"))
    assert row.status == (
        "❌ VPC Block Public Access block-bidirectional in us-east-1 with no exclusion for the "
        f"workshop VPC: {CUT} Bootstrap, SSM and the agent's AWS calls are cut too.{OWNER}"
    )


@pytest.mark.parametrize(
    ("manager", "allowed", "qualifier"),
    [
        ("account", "not-allowed", " It cannot be excluded in this account."),
        ("declarative-policy", "not-allowed", " It cannot be excluded in this account."),
        ("declarative-policy", "allowed", ""),
        ("declarative-policy", None, ""),
    ],
)
def test_exclusion_guidance_uses_the_exclusion_setting(
    tmp_path, monkeypatch, manager, allowed, qualifier
):
    account = _bpa_account("block-ingress", ManagedBy=manager, ExclusionsAllowed=allowed)
    row = sweep_row(tmp_path, monkeypatch, account)
    assert row.status == f"{INGRESS}{CUT}{qualifier}{OWNER}"


def test_a_setting_that_is_changing_is_a_warning_and_asks_for_a_new_read(
    tmp_path, monkeypatch, web
):
    for mode in ("off", "block-ingress"):
        account = _bpa_account(mode, State="update-in-progress")
        row = sweep_row(tmp_path, monkeypatch, account)
        assert row.status == f"⚠️ VPC Block Public Access is changing (mode {mode}); read again"
        assert row.ready is False
    assert web.requested == []


READY_UNREAD = "✅ READY FOR LAB 1 (VPC BPA unread)"


@pytest.mark.parametrize("failing", ["AccessDenied", "UnauthorizedOperation"])
def test_a_denied_read_with_working_urls_stays_ready_and_says_it_is_unread(
    tmp_path, monkeypatch, web, failing
):
    class Denied(Exception):
        response = {"Error": {"Code": failing}}

    account = _bpa_account("off")
    account.bpa_error = Denied("ARN arn:aws:iam::111122223333:role/x is not allowed")
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == (READY_UNREAD, True)
    assert len(web.requested) == 2
    assert "arn:" not in row.status and "111122223333" not in row.status


@pytest.mark.parametrize(
    ("answers", "problem"),
    [
        ({"/login": (502, {}, b"")}, "❌ storefront does not answer (HTTP 502)"),
        ({"/healthz": (403, {}, b"")}, "❌ Code Editor does not answer (HTTP 403)"),
    ],
)
def test_a_denied_read_with_a_dead_url_fails_and_names_the_unread_cause(
    tmp_path, monkeypatch, web, answers, problem
):
    web.answers.update(answers)
    account = _bpa_account("off")
    account.bpa_error = PermissionError("no")
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == (
        f"{problem} (VPC BPA unread: PermissionError, cause unknown)",
        False,
    )


def test_a_failing_exclusion_listing_or_a_missing_mode_defers_to_the_probes(
    tmp_path, monkeypatch, web
):
    listing = _bpa_account("block-ingress")
    del listing.bpa_pages
    assert sweep_row(tmp_path, monkeypatch, listing).status == READY_UNREAD
    no_mode = _bpa_account("off")
    del no_mode.bpa_options["InternetGatewayBlockMode"]
    assert sweep_row(tmp_path, monkeypatch, no_mode).status == READY_UNREAD
    assert len(web.requested) == 4


def test_a_denied_read_cannot_hide_a_mode_because_none_was_read(tmp_path, monkeypatch, web):
    """A read that shows a mode is judged; only a read that failed defers."""
    account = _bpa_account("block-ingress")
    assert sweep_row(tmp_path, monkeypatch, account).status.startswith(INGRESS)
    account.bpa_error = PermissionError("no")
    assert sweep_row(tmp_path, monkeypatch, account).status == READY_UNREAD


UNSETTLED = ["create-in-progress", "update-in-progress", "create-failed", "update-failed"]


@pytest.mark.parametrize("state", [*UNSETTLED, "disable-in-progress"])
@pytest.mark.parametrize("arn", [VPC_ARN, SUBNET_ARN])
def test_an_unsettled_exclusion_defers_to_the_probes(tmp_path, monkeypatch, web, state, arn):
    account = _bpa_account("block-ingress", _exclusion(arn, state=state))
    row = sweep_row(tmp_path, monkeypatch, account)
    assert (row.status, row.ready) == ("✅ READY FOR LAB 1 (VPC BPA exclusion unsettled)", True)
    assert len(web.requested) == 2
    web.answers["/login"] = (502, {}, b"")
    failed = sweep_row(tmp_path, monkeypatch, account)
    assert failed.status == (
        f"❌ storefront does not answer (HTTP 502) (VPC BPA exclusion {state}, cause unknown)"
    )


def test_an_unsettled_exclusion_of_another_vpc_does_not_defer(tmp_path, monkeypatch):
    account = _bpa_account("block-ingress", _exclusion(OTHER_VPC_ARN, state="update-in-progress"))
    assert sweep_row(tmp_path, monkeypatch, account).status == INGRESS + CUT + OWNER


def test_a_settled_vpc_exclusion_wins_over_an_unsettled_one(tmp_path, monkeypatch):
    account = _bpa_account(
        "block-ingress", _exclusion(VPC_ARN, state="update-failed"), _exclusion(VPC_ARN)
    )
    assert sweep_row(tmp_path, monkeypatch, account).status == READY_STATUS


def test_a_row_that_would_not_be_ready_never_reads_block_public_access(tmp_path, monkeypatch):
    for account in (
        _Account("CREATE_COMPLETE", fresh_record(ready=False)),
        _Account("ROLLBACK_COMPLETE", fresh_record()),
        _Account("CREATE_COMPLETE", fresh_record(hours=30)),
        _Account("CREATE_COMPLETE"),
    ):
        account.bpa_options["InternetGatewayBlockMode"] = "block-ingress"
        sweep_row(tmp_path, monkeypatch, account)
        assert account.bpa_calls == []
    gone = _Account("CREATE_COMPLETE", fresh_record())
    gone.hosts = []
    assert sweep_row(tmp_path, monkeypatch, gone).status == "❌ Code Editor instance not running"
    assert gone.bpa_calls == []


def test_the_reader_makes_only_the_two_describe_calls(tmp_path, monkeypatch):
    account = _bpa_account("block-ingress")
    sweep_row(tmp_path, monkeypatch, account)
    assert account.bpa_calls == ["options", "exclusions"]
    off = _bpa_account("off")
    sweep_row(tmp_path, monkeypatch, off)
    assert off.bpa_calls == ["options"]
    calls = [name for name in dir(_Client) if "exclusion" in name or "options" in name]
    assert sorted(calls) == [
        "describe_vpc_block_public_access_exclusions",
        "describe_vpc_block_public_access_options",
    ]


def test_the_network_of_the_host_comes_from_the_one_instance_read(tmp_path, monkeypatch):
    seen = []
    account = _bpa_account("block-ingress", _exclusion(VPC_ARN))
    original = _Client.describe_instances

    def counted(self, **kwargs):
        seen.append(kwargs)
        return original(self, **kwargs)

    monkeypatch.setattr(_Client, "describe_instances", counted)
    assert sweep_row(tmp_path, monkeypatch, account).status == READY_STATUS
    assert len(seen) == 1


def test_every_page_of_exclusions_is_read(tmp_path, monkeypatch):
    account = _bpa_account("block-ingress")
    account.bpa_pages = [
        [_exclusion(OTHER_VPC_ARN)],
        [_exclusion(OTHER_SUBNET_ARN)],
        [_exclusion(VPC_ARN)],
    ]
    assert sweep_row(tmp_path, monkeypatch, account).status == READY_STATUS
    assert account.bpa_calls == ["options", "exclusions", "exclusions", "exclusions"]


def test_a_listing_that_never_ends_defers_to_the_probes(tmp_path, monkeypatch, capsys):
    account = _bpa_account("block-ingress")
    monkeypatch.setattr(
        _Client,
        "describe_vpc_block_public_access_exclusions",
        lambda _self, **_kw: {"VpcBlockPublicAccessExclusions": [], "NextToken": "again"},
    )
    assert sweep_row(tmp_path, monkeypatch, account).status == READY_UNREAD
    _laptop(monkeypatch, account)
    readiness.single(False, None, 24, 180)
    assert "WARN vpc-bpa: cannot read (BpaPagesUnbounded); the URL probes decide" in (
        capsys.readouterr().out
    )


def test_the_reason_stays_out_of_the_row_and_is_sanitized_in_the_single_form(
    tmp_path, monkeypatch, capsys
):
    reason = "epoxy\u202e\x1b[31m " + OTHER_VPC_ARN + " acct 111122223333\nline"
    account = _bpa_account("block-ingress", _exclusion(OTHER_VPC_ARN), Reason=reason)
    row = sweep_row(tmp_path, monkeypatch, account)
    assert row.status == INGRESS + CUT + OWNER
    _laptop(monkeypatch, account)
    readiness.single(False, None, 24, 180)
    out = capsys.readouterr().out
    assert "WARN vpc-bpa: Reason: epoxy" in out
    assert "\u202e" not in out and "\x1b" not in out
    assert len(row.status) == len(INGRESS + CUT + OWNER)


def test_the_single_account_form_prints_ok_when_the_mode_is_off(monkeypatch, capsys):
    _laptop(monkeypatch, _bpa_account("off"))
    assert readiness.single(False, None, 24, 180) == 0
    out = capsys.readouterr().out
    assert (
        "ok   vpc-bpa: off (State default-state, ManagedBy account, ExclusionsAllowed allowed)"
        in out
    )


def test_the_single_account_form_warns_when_a_vpc_exclusion_covers_the_host(monkeypatch, capsys):
    _laptop(monkeypatch, _bpa_account("block-ingress", _exclusion(VPC_ARN)))
    assert readiness.single(False, None, 24, 180) == 0
    out = capsys.readouterr().out
    assert (
        "WARN vpc-bpa: block-ingress in us-east-1, the workshop VPC has an exclusion "
        "(allow-bidirectional)"
    ) in out


@pytest.mark.parametrize(
    ("account", "status"),
    [
        (_bpa_account("block-ingress"), INGRESS + CUT + OWNER),
        (_bpa_account("block-ingress", _exclusion(SUBNET_ARN)), SUBNET_ONLY),
        (
            _bpa_account("block-ingress", State="update-in-progress"),
            "⚠️ VPC Block Public Access is changing (mode block-ingress); read again",
        ),
    ],
)
def test_the_single_account_form_and_the_fleet_give_the_same_status(
    tmp_path, monkeypatch, capsys, web, account, status
):
    _laptop(monkeypatch, account)
    assert readiness.single(False, None, 24, 180) == 1
    assert status in capsys.readouterr().out.splitlines()
    assert sweep_row(tmp_path, monkeypatch, account).status == status
    assert web.requested == []


def test_the_single_account_form_warns_unread_and_lets_the_probes_decide(monkeypatch, capsys, web):
    account = _bpa_account("off")
    account.bpa_error = PermissionError("no")
    _laptop(monkeypatch, account)
    assert readiness.single(False, None, 24, 180) == 0
    assert "WARN vpc-bpa: cannot read (PermissionError); the URL probes decide" in (
        capsys.readouterr().out
    )
    assert len(web.requested) == 2
    web.answers["/login"] = (502, {}, b"")
    assert readiness.single(False, None, 24, 180) == 1
    out = capsys.readouterr().out
    assert "❌ storefront does not answer (HTTP 502) (VPC BPA unread: PermissionError, cause" in out


def test_the_single_account_form_names_an_unsettled_exclusion(monkeypatch, capsys):
    _laptop(
        monkeypatch, _bpa_account("block-ingress", _exclusion(VPC_ARN, state="update-in-progress"))
    )
    assert readiness.single(False, None, 24, 180) == 0
    out = capsys.readouterr().out
    assert "WARN vpc-bpa: block-ingress, exclusion update-in-progress; the URL probes decide" in out


def test_the_single_account_form_reads_nothing_for_a_record_that_is_not_ready(monkeypatch):
    account = _Account("CREATE_COMPLETE", fresh_record(ready=False))
    _laptop(monkeypatch, account)
    assert readiness.single(False, None, 24, 180) == 1
    assert account.bpa_calls == []


def test_the_new_status_words_save_and_recheck_in_their_fixed_forms(tmp_path, monkeypatch, capsys):
    unread = _bpa_account("off")
    unread.bpa_error = PermissionError("no")
    accounts = {
        "a.env": _bpa_account("block-ingress"),
        "b.env": _bpa_account("block-ingress", _exclusion(SUBNET_ARN)),
        "c.env": _bpa_account("block-ingress", State="update-in-progress"),
        "d.env": _bpa_account("off"),
        "e.env": unread,
        "f.env": _bpa_account("block-ingress", _exclusion(VPC_ARN, state="update-failed")),
    }
    for index, name in enumerate(accounts, 1):
        accounts[name].number = str(index) * 12
    target, code = _run_sweep(tmp_path, monkeypatch, accounts)
    assert code == 1
    saved = json.loads(target.read_text())["accounts"]
    assert [entry["status"] for entry in saved] == [
        "VPC Block Public Access",
        "VPC Block Public Access",
        "VPC Block Public Access",
        readiness.READY,
        readiness.READY,
        readiness.READY,
    ]
    assert [entry["ready"] for entry in saved] == [False, False, False, True, True, True]
    capsys.readouterr()
    _no_credentials(monkeypatch)
    assert readiness.main(["--recheck", str(target)]) == 1
    lines = capsys.readouterr().out.splitlines()
    for line in lines[1:4]:
        assert line.endswith("⚠️ not ready at the saved run (VPC Block Public Access)")
    assert all(line.endswith(SAVED_READY) for line in lines[4:7])
    assert "arn:" not in target.read_text() and "vpc-0aaa" not in target.read_text()
