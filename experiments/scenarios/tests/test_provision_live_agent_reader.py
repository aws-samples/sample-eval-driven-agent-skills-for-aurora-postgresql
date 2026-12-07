"""The agent's reader login is created with, or raised to, the current connection limit."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location(
    "provision_live_agent_reader", ROOT / "scripts/provision-live-agent-reader.py"
)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)

CLUSTER = "arn:aws:rds:us-east-1:111122223333:cluster:fixture"
OPERATOR = "arn:aws:secretsmanager:us-east-1:111122223333:secret:operator"
READER = "arn:aws:secretsmanager:us-east-1:111122223333:secret:reader"


class NotFoundError(Exception):
    pass


class FakeData:
    def __init__(self, role_exists: bool, valid: bool = True):
        self.role_exists = role_exists
        self.valid = valid
        self.sql: list[str] = []
        self.limit: int | None = None

    def execute_statement(self, **call):
        sql = call["sql"]
        self.sql.append(sql)
        if sql.startswith("SELECT 1 FROM pg_roles"):
            return {"records": [[{"longValue": 1}]] if self.role_exists else []}
        if "current_user = 'agenteats_live_reader'" in sql:
            self.limit = call["parameters"][0]["value"]["longValue"]
            return {"records": [[{"booleanValue": self.valid}]]}
        return {"records": []}


class FakeSecrets:
    exceptions = type("Exceptions", (), {"ResourceNotFoundException": NotFoundError})

    def __init__(self, exists: bool):
        self.exists = exists

    def describe_secret(self, SecretId):
        if not self.exists:
            raise NotFoundError(SecretId)
        tags = {"Cluster": CLUSTER, "Purpose": "agenteats-live-agent"}
        return {"ARN": READER, "Tags": [{"Key": k, "Value": v} for k, v in tags.items()]}

    def get_secret_value(self, SecretId):
        return {"SecretString": json.dumps({"username": module.USER, "password": "fixture"})}

    def create_secret(self, **_call):
        return {"ARN": READER}


class FakeSession:
    def __init__(self, data: FakeData, secrets: FakeSecrets):
        self.clients = {
            "sts": type(
                "Sts", (), {"get_caller_identity": lambda _self: {"Account": "111122223333"}}
            )(),
            "rds-data": data,
            "secretsmanager": secrets,
        }

    def client(self, name, config=None):
        return self.clients[name]


@pytest.fixture
def environment(monkeypatch):
    monkeypatch.setenv("AURORA_CLUSTER_ARN", CLUSTER)
    monkeypatch.setenv("AURORA_SECRET_ARN", OPERATOR)
    monkeypatch.delenv("AGENTEATS_READER_SECRET_ARN", raising=False)


def run(monkeypatch, data: FakeData, secrets: FakeSecrets) -> int:
    monkeypatch.setattr(module.boto3, "Session", lambda region_name: FakeSession(data, secrets))
    return module.main()


def test_the_limit_allows_both_runs_of_a_pair():
    assert module.CONNECTION_LIMIT == 24


def test_a_new_login_is_created_with_the_limit(monkeypatch, environment, capsys):
    data = FakeData(role_exists=False)
    assert run(monkeypatch, data, FakeSecrets(exists=False)) == 0
    create = next(sql for sql in data.sql if sql.startswith("CREATE ROLE"))
    assert "CONNECTION LIMIT 24 PASSWORD 'SCRAM-SHA-256$" in create
    assert data.limit == 24
    assert capsys.readouterr().out.strip() == READER


def test_an_earlier_login_is_raised_to_the_limit_before_it_is_validated(monkeypatch, environment):
    data = FakeData(role_exists=True)
    assert run(monkeypatch, data, FakeSecrets(exists=True)) == 0
    assert data.sql[-2] == "ALTER ROLE agenteats_live_reader CONNECTION LIMIT 24"
    assert "rolconnlimit = :limit" in data.sql[-1] and data.limit == 24
    assert not any(sql.startswith(("CREATE ROLE", "GRANT")) for sql in data.sql)


def test_other_drift_still_refuses(monkeypatch, environment):
    with pytest.raises(ValueError, match="drifted"):
        run(monkeypatch, FakeData(role_exists=True, valid=False), FakeSecrets(exists=True))
