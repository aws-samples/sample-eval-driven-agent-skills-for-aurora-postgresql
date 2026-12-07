"""The SecretReader hands three secrets to CloudFormation and writes none of them to its log.

It reads the Code Editor token (also the origin-verify header and API key), the AgentEats
sign-in and the database credentials. AWS's ``cfnresponse`` module prints every response body,
``Data`` included, so up to 9 November 2026 each deploy left all three in plaintext in a log
group that never expired and outlived the stack. The function now answers CloudFormation
itself, and its log group belongs to the stack. The inline code runs here with stub boto3 and a
recorded ``urlopen``.
"""

from __future__ import annotations

import io
import json
import sys
import types
import urllib.request
from pathlib import Path

import pytest
import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "deploy/templates/eval-skills-code-editor.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)
RESOURCES = TEMPLATE["Resources"]
CODE = RESOURCES["SecretReader"]["Properties"]["Code"]["ZipFile"]
SECRET = {"username": "participant", "password": "Kx7mQ2vRw9TzLp4N"}
STREAM = "2026/11/09/[$LATEST]0123456789abcdef"


def documented_cfnresponse(sent: list[dict]) -> types.ModuleType:
    """The ``cfnresponse`` Lambda provides, as its documented Python source behaves."""
    module = types.ModuleType("cfnresponse")
    module.SUCCESS, module.FAILED = "SUCCESS", "FAILED"

    def send(event, context, status, data, physical=None, noEcho=False, reason=None):
        body = {
            "Status": status,
            "Reason": reason or f"See the details in CloudWatch Log Stream: {STREAM}",
            "PhysicalResourceId": physical or context.log_stream_name,
            "NoEcho": noEcho,
            "Data": data,
        }
        print("Response body:")
        print(json.dumps(body))
        sent.append(body)

    module.send = send
    return module


def invoke(monkeypatch: pytest.MonkeyPatch, event: dict, secret: object) -> dict:
    """Run the inline handler once and return the one response CloudFormation received."""
    sent: list[dict] = []

    def get_secret_value(SecretId: str) -> dict:
        if isinstance(secret, Exception):
            raise secret
        return {"SecretString": json.dumps(secret)}

    def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        assert request.full_url == event["ResponseURL"] and request.get_method() == "PUT"
        sent.append(json.loads(request.data))
        return io.BytesIO(b"")

    boto3 = types.ModuleType("boto3")
    boto3.client = lambda name: types.SimpleNamespace(get_secret_value=get_secret_value)
    monkeypatch.setitem(sys.modules, "boto3", boto3)
    monkeypatch.setitem(sys.modules, "cfnresponse", documented_cfnresponse(sent))
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    namespace: dict = {}
    # S102: the code under test is the template's own inline Lambda source.
    exec(compile(CODE, "index.py", "exec"), namespace)  # noqa: S102
    request = {
        "ResponseURL": "https://cloudformation-custom-resource-response.example/x?X-Amz-Signature=s",
        "StackId": "stack",
        "RequestId": "request",
        "LogicalResourceId": "DatabaseSecretPlaintext",
        "ResourceProperties": {"SecretArn": "arn:aws:secretsmanager:us-east-1:0:secret:db"},
        **event,
    }
    event.update(request)
    namespace["lambda_handler"](request, types.SimpleNamespace(log_stream_name=STREAM))
    assert len(sent) == 1, "CloudFormation gets exactly one answer"
    return sent[0]


def test_a_read_secret_reaches_cloudformation_and_never_the_log(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    answer = invoke(monkeypatch, {"RequestType": "Create"}, SECRET)
    assert answer["Status"] == "SUCCESS" and answer["Data"] == SECRET
    assert answer["NoEcho"] is True
    logged = capsys.readouterr()
    for value in SECRET.values():
        assert value not in logged.out + logged.err
    assert "X-Amz-Signature" not in logged.out + logged.err


def test_a_failed_read_names_the_error_in_the_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    denied = RuntimeError("not authorized to perform secretsmanager:GetSecretValue")
    answer = invoke(monkeypatch, {"RequestType": "Create"}, denied)
    assert answer["Status"] == "FAILED"
    assert "RuntimeError" in answer["Reason"] and "GetSecretValue" in answer["Reason"]
    assert answer["PhysicalResourceId"] == STREAM, "the error text is not an identifier"


@pytest.mark.parametrize("kind", ["Update", "Delete"])
def test_update_and_delete_keep_the_physical_id(monkeypatch: pytest.MonkeyPatch, kind: str) -> None:
    answer = invoke(monkeypatch, {"RequestType": kind, "PhysicalResourceId": "first"}, SECRET)
    assert answer["Status"] == "SUCCESS"
    assert answer["PhysicalResourceId"] == "first", "a new ID would read as a replacement"


def test_the_log_group_belongs_to_the_stack() -> None:
    config = RESOURCES["SecretReader"]["Properties"]["LoggingConfig"]
    group = RESOURCES[config["LogGroup"]["Ref"]]
    assert group["Type"] == "AWS::Logs::LogGroup"
    assert group["DeletionPolicy"] == "Delete" and group["UpdateReplacePolicy"] == "Delete"
    assert group["Properties"]["RetentionInDays"] <= 30
