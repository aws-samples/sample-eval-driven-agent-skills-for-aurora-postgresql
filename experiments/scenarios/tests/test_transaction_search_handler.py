"""The Transaction Search handler never asks X-Ray to switch while a switch is PENDING.

X-Ray refuses ``UpdateTraceSegmentDestination`` with "Updates are not allowed while the
current status is PENDING". The handler waits for the pending state to settle first, within
the Lambda's remaining time, then switches only when the destination is not CloudWatch Logs.
The template's inline source runs with stub AWS clients and a fake clock.
"""

from __future__ import annotations

import json
import sys
import types
from pathlib import Path

import pytest
import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "deploy/templates/eval-skills-agentcore.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)
CODE = TEMPLATE["Resources"]["TransactionSearchFunction"]["Properties"]["Code"]["ZipFile"]
FUNCTION_ARN = "arn:aws:lambda:us-east-1:111122223333:function:f"
XRAY, LOGS = "XRay", "CloudWatchLogs"


class PendingError(Exception):
    """What X-Ray raises when asked to switch during a switch."""


class FakeXray:
    """Answers ``get_trace_segment_destination`` from a script; refuses updates while PENDING."""

    def __init__(self, states: list[tuple[str, str]]) -> None:
        self.states = list(states)
        self.current = self.states[0]
        self.calls: list[str] = []

    def get_trace_segment_destination(self) -> dict:
        self.calls.append("get")
        self.current = self.states[0]
        if len(self.states) > 1:
            self.states.pop(0)
        return {"Destination": self.current[0], "Status": self.current[1]}

    def update_trace_segment_destination(self, Destination: str) -> dict:
        self.calls.append("update")
        if self.current[1] == "PENDING":
            raise PendingError("Updates are not allowed while the current status is PENDING")
        self.states = [(Destination, "PENDING"), (Destination, "ACTIVE")]
        return {}


class FakeLogs:
    def describe_resource_policies(self, **_: object) -> dict:
        policy = {
            "Statement": [
                {
                    "Effect": "Allow",
                    "Principal": {"Service": "xray.amazonaws.com"},
                    "Action": "logs:PutLogEvents",
                    "Resource": ["arn:aws:logs:us-east-1:1:log-group:aws/spans:*"],
                }
            ]
        }
        return {"resourcePolicies": [{"policyName": "x", "policyDocument": json.dumps(policy)}]}


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept += seconds
        self.now += seconds


def namespace(monkeypatch: pytest.MonkeyPatch, clock: Clock) -> dict:
    boto3 = types.ModuleType("boto3")
    cfnresponse = types.ModuleType("cfnresponse")
    botocore = types.ModuleType("botocore")
    config = types.ModuleType("botocore.config")
    config.Config = lambda **_: None
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "cfnresponse", cfnresponse)
    monkeypatch.setitem(sys.modules, "botocore", botocore)
    monkeypatch.setitem(sys.modules, "botocore.config", config)
    scope: dict = {}
    exec(compile(CODE, "index.py", "exec"), scope)  # noqa: S102 - the template's own inline source
    scope["time"] = clock
    return scope


def enable(monkeypatch: pytest.MonkeyPatch, states: list[tuple[str, str]], budget: float = 600):
    clock = Clock()
    scope = namespace(monkeypatch, clock)
    xray = FakeXray(states)
    result = scope["enable"](FakeLogs(), xray, FUNCTION_ARN, "p", clock.now + budget)
    return result, xray, clock


def test_a_pending_switch_to_xray_settles_before_the_update(monkeypatch) -> None:
    result, xray, clock = enable(
        monkeypatch, [(XRAY, "PENDING"), (XRAY, "PENDING"), (XRAY, "ACTIVE")]
    )
    assert result["Destination"] == LOGS and result["Status"] == "ACTIVE"
    assert xray.calls.index("update") > 1, "no update before the first reads settled"
    assert clock.slept > 0


def test_an_active_xray_destination_is_updated_at_once(monkeypatch) -> None:
    result, xray, _ = enable(monkeypatch, [(XRAY, "ACTIVE")])
    assert result["Destination"] == LOGS
    assert xray.calls[:2] == ["get", "update"]


def test_a_destination_already_pending_to_cloudwatch_logs_is_not_updated(monkeypatch) -> None:
    result, xray, _ = enable(monkeypatch, [(LOGS, "PENDING"), (LOGS, "ACTIVE")])
    assert result["Status"] == "ACTIVE" and "update" not in xray.calls


def test_a_destination_already_active_on_cloudwatch_logs_is_left_alone(monkeypatch) -> None:
    result, xray, clock = enable(monkeypatch, [(LOGS, "ACTIVE")])
    assert result["Status"] == "ACTIVE" and "update" not in xray.calls and clock.slept == 0


def test_a_switch_that_stays_pending_times_out_without_an_update(monkeypatch) -> None:
    clock = Clock()
    scope = namespace(monkeypatch, clock)
    xray = FakeXray([(XRAY, "PENDING")])
    with pytest.raises(TimeoutError):
        scope["enable"](FakeLogs(), xray, FUNCTION_ARN, "p", clock.now + 30)
    assert "update" not in xray.calls
    assert clock.slept <= 30
