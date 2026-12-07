"""Private runner identity and exact secret targeting without an internet route."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1] / "live-week"))
import database


@pytest.fixture
def target(monkeypatch):
    config = {
        "account": "123456789012",
        "region": "us-east-1",
        "runner_id": "i-owned",
        "endpoint": "owned.us-east-1.rds.amazonaws.com",
        "secret_arn": "arn:aws:secretsmanager:us-east-1:123456789012:secret:owned",
    }
    identity = {
        "accountId": config["account"],
        "region": config["region"],
        "instanceId": config["runner_id"],
    }
    response = {
        "ARN": config["secret_arn"],
        "SecretString": '{"username":"test","password":"fixture-only"}',
    }
    calls = []

    def client(service, **kwargs):
        assert service == "secretsmanager", "The private subnet has no public STS route"
        return SimpleNamespace(get_secret_value=lambda **kwargs: calls.append(kwargs) or response)

    monkeypatch.setattr(database, "runner_identity", lambda: identity)
    monkeypatch.setattr(database.boto3, "Session", lambda **kwargs: SimpleNamespace(client=client))
    return config, identity, response, calls


def test_private_identity_and_exact_secret_read(target):
    config, _, _, calls = target
    assert database.credentials(config)["user"] == "test"
    assert calls == [{"SecretId": config["secret_arn"]}]


@pytest.mark.parametrize("field", ["accountId", "region", "instanceId"])
def test_wrong_host_is_rejected_before_secret_read(target, field):
    config, identity, _, calls = target
    identity[field] = "other"
    with pytest.raises(ValueError, match="authorized private runner"):
        database.credentials(config)
    assert not calls


def test_secret_response_must_identify_the_requested_resource(target):
    config, _, response, _ = target
    response["ARN"] += "-other"
    with pytest.raises(ValueError, match="different resource"):
        database.credentials(config)
