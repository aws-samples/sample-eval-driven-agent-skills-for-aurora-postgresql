"""The DevOps Agent handoff registers one SigV4 remote agent, keeps the reply, and removes it."""

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "devops_handoff", ROOT / "experiments/hosted-dba-agent/devops_handoff.py"
)
handoff = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = handoff
spec.loader.exec_module(handoff)


class FakeDevOpsAgent:
    def __init__(self, events=()):
        self.calls = []
        self.events = list(events)

    def register_service(self, **kwargs):
        self.calls.append(("register_service", kwargs))
        return {"serviceId": "svc-1"}

    def associate_service(self, **kwargs):
        self.calls.append(("associate_service", kwargs))
        return {"association": {"associationId": "assoc-1"}}

    def create_chat(self, **kwargs):
        self.calls.append(("create_chat", kwargs))
        return {"executionId": "exec-1"}

    def send_message(self, **kwargs):
        self.calls.append(("send_message", kwargs))
        return {"events": iter(self.events)}

    def disassociate_service(self, **kwargs):
        self.calls.append(("disassociate_service", kwargs))

    def deregister_service(self, **kwargs):
        self.calls.append(("deregister_service", kwargs))


def test_register_uses_sigv4_for_agentcore_with_the_invoke_role():
    client = FakeDevOpsAgent()
    ids = handoff.register(client, "space-1", "https://card", "arn:role/invoke", "us-east-1")
    assert ids == {"service_id": "svc-1", "association_id": "assoc-1"}
    (_, registered), (_, associated) = client.calls
    details = registered["serviceDetails"]["remoteagentsigv4"]
    assert registered["service"] == "remoteagentsigv4"
    assert details["endpoint"] == "https://card"
    assert details["authorizationConfig"] == {
        "region": "us-east-1",
        "service": "bedrock-agentcore",
        "roleArn": "arn:role/invoke",
    }
    assert associated["agentSpaceId"] == "space-1" and associated["serviceId"] == "svc-1"


def test_ask_keeps_text_in_order_and_retains_failures():
    events = [
        {"responseCreated": {}},
        {"contentBlockDelta": {"delta": {"text": "The payout job "}}},
        {"heartbeat": {}},
        {"contentBlockDelta": {"delta": {"text": "holds the lock."}}},
        {"responseFailed": {"message": "remote agent timed out"}},
    ]
    result = handoff.ask(FakeDevOpsAgent(events), "space-1", "Why do checkouts time out?")
    assert result["answer"] == "The payout job holds the lock."
    assert result["event_kinds"] == [next(iter(e)) for e in events]
    assert result["failures"] == [{"message": "remote agent timed out"}]
    assert result["execution_id"] == "exec-1"


def test_teardown_disassociates_before_deregistering():
    client = FakeDevOpsAgent()
    handoff.teardown(client, "space-1", "svc-1", "assoc-1")
    assert [name for name, _ in client.calls] == ["disassociate_service", "deregister_service"]
