"""The hosted-agent probe stays inside its schema and login, and always cleans up."""

import base64
import hashlib
import hmac
import importlib.util
import json
import re
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location(
    "hosted_probe", ROOT / "experiments/hosted-dba-agent/probe.py"
)
probe = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = probe
spec.loader.exec_module(probe)


class FakeRdsData:
    def __init__(self, fail_on=None):
        self.statements = []
        self.rolled_back = []
        self.fail_on = fail_on or ()
        self.lock = threading.Lock()
        self.count = 0

    def begin_transaction(self, **_):
        with self.lock:
            self.count += 1
            return {"transactionId": f"tx-{self.count}"}

    def execute_statement(self, sql, **kwargs):
        with self.lock:
            self.statements.append((kwargs.get("transactionId"), sql))
        if any(fragment in sql for fragment in self.fail_on):
            raise RuntimeError(f"refused: {sql[:20]}")
        return {}

    def rollback_transaction(self, transactionId, **_):
        with self.lock:
            self.rolled_back.append(transactionId)


class FakeSecrets:
    class exceptions:  # Mirrors the boto3 client attribute.
        class ResourceNotFoundException(Exception):
            pass

    def __init__(self):
        self.created = []
        self.deleted = []

    def create_secret(self, **kwargs):
        self.created.append(kwargs)
        return {"ARN": "arn:aws:secretsmanager:us-east-1:000000000000:secret:probe"}

    def delete_secret(self, **kwargs):
        self.deleted.append(kwargs)


def api(client):
    return probe.DataApi(client, "cluster-arn", "admin-secret-arn", "workshop")


def test_every_statement_targets_only_the_probe_schema_or_login():
    client = FakeRdsData()
    secrets_client = FakeSecrets()
    probe.provision(api(client), secrets_client, "cluster-arn")
    probe.teardown(api(client), secrets_client)
    assert client.statements
    for _, sql in client.statements:
        for schema in re.findall(r"\b([a-z_][\w]*)\.[a-z_]\w*", sql):
            assert schema == probe.SCHEMA, sql
        if sql.startswith(("GRANT", "REVOKE", "CREATE ROLE", "DROP ROLE")):
            assert probe.READER in sql, sql
        if sql.startswith(("CREATE SCHEMA", "DROP SCHEMA")):
            assert probe.SCHEMA in sql, sql


def test_a_database_name_is_one_quoted_identifier_in_grant_and_revoke():
    name = 'odd"name; DROP ROLE x'
    connect = [
        sql
        for sql in (
            *probe.reader_statements(name, "verifier"),
            *probe.teardown_statements(name),
        )
        if "CONNECT ON DATABASE" in sql
    ]
    assert connect == [
        f'GRANT CONNECT ON DATABASE "odd""name; DROP ROLE x" TO {probe.READER}',
        f'REVOKE CONNECT ON DATABASE "odd""name; DROP ROLE x" FROM {probe.READER}',
    ]


def test_the_reader_password_never_appears_in_sql():
    client = FakeRdsData()
    secrets_client = FakeSecrets()
    probe.provision(api(client), secrets_client, "cluster-arn")
    password = json.loads(secrets_client.created[0]["SecretString"])["password"]
    assert all(password not in sql for _, sql in client.statements)
    assert any("PASSWORD 'SCRAM-SHA-256$4096:" in sql for _, sql in client.statements)


def test_scram_verifier_matches_the_postgresql_format():
    salt = b"0123456789abcdef"
    verifier = probe.scram_verifier("correct horse", salt)
    method, rest = verifier.split("$", 1)
    iterations_salt, keys = rest.split("$")
    iterations, encoded_salt = iterations_salt.split(":")
    stored, server = (base64.b64decode(part) for part in keys.split(":"))
    assert (method, int(iterations), base64.b64decode(encoded_salt)) == (
        "SCRAM-SHA-256",
        4096,
        salt,
    )
    salted = hashlib.pbkdf2_hmac("sha256", b"correct horse", salt, 4096)
    client_key = hmac.new(salted, b"Client Key", hashlib.sha256).digest()
    assert stored == hashlib.sha256(client_key).digest()
    assert server == hmac.new(salted, b"Server Key", hashlib.sha256).digest()


def test_hold_releases_the_lock_even_when_the_keepalive_fails():
    client = FakeRdsData(fail_on=("SELECT 1",))
    with pytest.raises(RuntimeError):
        probe.hold(api(client), seconds=1, checkouts=1, log=lambda _: None)
    assert "tx-1" in client.rolled_back
    payout = [sql for tx, sql in client.statements if tx == "tx-1"]
    assert payout[0] == "SET application_name = 'payout-job:weekly'"
    assert "SET payout_state = 'paying'" in payout[1]


@pytest.mark.parametrize("statement", ["SET application_name", "SET payout_state"])
def test_hold_rolls_back_if_incident_setup_fails(statement):
    client = FakeRdsData(fail_on=(statement,))
    with pytest.raises(RuntimeError):
        probe.hold(api(client), seconds=1, checkouts=1, log=lambda _: None)
    assert client.rolled_back == ["tx-1"]
    assert client.count == 1


def test_teardown_continues_after_a_failed_step_and_removes_the_secret(capsys):
    client = FakeRdsData(fail_on=("REVOKE CONNECT",))
    secrets_client = FakeSecrets()
    probe.teardown(api(client), secrets_client)
    executed = [sql for _, sql in client.statements]
    assert executed[0].startswith(f"DROP SCHEMA IF EXISTS {probe.SCHEMA}")
    assert executed[-1] == f"DROP ROLE IF EXISTS {probe.READER}"
    assert secrets_client.deleted == [
        {"SecretId": probe.SECRET_NAME, "ForceDeleteWithoutRecovery": True}
    ]
    assert "teardown step failed" in capsys.readouterr().err
