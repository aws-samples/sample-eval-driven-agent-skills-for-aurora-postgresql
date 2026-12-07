"""The executor login can read the registry and the census and write authorizations only."""

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "workshop/live"))
SPEC = importlib.util.spec_from_file_location(
    "provision_executor_login", ROOT / "scripts/provision-executor-login.py"
)
module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(module)


def test_statements_create_schema_tables_and_a_least_privilege_role():
    sql = module.statements("agenteats_executor", "SCRAM-SHA-256$4096:salt$stored:server")
    text = "\n".join(sql)
    assert "CREATE SCHEMA IF NOT EXISTS weekend" in text
    assert "weekend.worker_registry" in text and "weekend.authorizations" in text
    assert (
        "CREATE ROLE agenteats_executor LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION"
        in text
    )
    assert "GRANT pg_read_all_stats TO agenteats_executor" in text
    assert "GRANT USAGE ON SCHEMA weekend TO agenteats_executor" in text
    assert "GRANT SELECT ON weekend.worker_registry TO agenteats_executor" in text
    assert "GRANT INSERT ON weekend.authorizations TO agenteats_executor" in text
    assert "SELECT ON weekend.authorizations" not in text
    assert "SELECT, INSERT ON weekend.authorizations" not in text
    assert "UPDATE ON weekend.authorizations" not in text
    assert "DELETE ON weekend.authorizations" not in text
    assert "GRANT ALL" not in text and "SUPERUSER" not in text.replace("NOSUPERUSER", "")
    assert "statement_timeout = '5s'" in text
    assert "lock_timeout = '2s'" in text
    assert "idle_in_transaction_session_timeout = '10s'" in text


def test_role_creation_uses_the_verifier_not_a_plaintext_password():
    sql = module.statements("agenteats_executor", "SCRAM-SHA-256$4096:s$k:v")
    create = [s for s in sql if s.startswith("CREATE ROLE")][0]  # noqa: RUF015
    assert "PASSWORD 'SCRAM-SHA-256$4096:s$k:v'" in create


def test_validate_executor_accepts_a_compliant_role():
    row = [
        {"booleanValue": False},  # rolsuper
        {"booleanValue": False},  # rolcreatedb
        {"booleanValue": False},  # rolcreaterole
        {"booleanValue": False},  # rolreplication
        {"booleanValue": False},  # rolbypassrls
        {"longValue": 8},  # rolconnlimit
        {"booleanValue": True},  # has_statement_timeout
        {"booleanValue": True},  # has_lock_timeout
        {"booleanValue": True},  # has_idle_timeout
        {"booleanValue": True},  # pg_read_all_stats membership
        {"booleanValue": True},  # SELECT on worker_registry
        {"booleanValue": True},  # INSERT on authorizations
        {"booleanValue": False},  # SELECT on authorizations
        {"booleanValue": False},  # UPDATE on authorizations
        {"booleanValue": False},  # DELETE on authorizations
        {"booleanValue": True},  # USAGE on schema
        {"booleanValue": False},  # pg_signal_backend membership
        {"booleanValue": False},  # rds_superuser membership
    ]
    module.validate_executor(lambda **_kwargs: {"records": [row]}, "agenteats_executor")


def test_validate_executor_names_every_drift():
    row = [
        {"booleanValue": True},  # rolsuper drifted true
        {"booleanValue": False},
        {"booleanValue": False},
        {"booleanValue": False},
        {"booleanValue": False},
        {"longValue": -1},  # rolconnlimit drifted from 8
        {"booleanValue": True},
        {"booleanValue": False},  # lock_timeout drifted missing
        {"booleanValue": True},
        {"booleanValue": True},
        {"booleanValue": True},
        {"booleanValue": True},
        {"booleanValue": True},  # SELECT on authorizations drifted granted
        {"booleanValue": True},  # UPDATE on authorizations drifted granted
        {"booleanValue": False},
        {"booleanValue": True},
        {"booleanValue": True},  # pg_signal_backend membership drifted granted
        {"booleanValue": False},  # rds_superuser membership
    ]
    with pytest.raises(RuntimeError) as excinfo:
        module.validate_executor(lambda **_kwargs: {"records": [row]}, "agenteats_executor")
    message = str(excinfo.value)
    assert "rolsuper" in message
    assert "rolconnlimit" in message
    assert "lock_timeout" in message
    assert "UPDATE" in message
    assert "SELECT on authorizations must not be granted" in message
    assert "pg_signal_backend" in message


def compliant_row():
    return [
        {"booleanValue": False},
        {"booleanValue": False},
        {"booleanValue": False},
        {"booleanValue": False},
        {"booleanValue": False},
        {"longValue": 8},
        {"booleanValue": True},
        {"booleanValue": True},
        {"booleanValue": True},
        {"booleanValue": True},
        {"booleanValue": True},
        {"booleanValue": True},
        {"booleanValue": False},
        {"booleanValue": False},
        {"booleanValue": False},
        {"booleanValue": True},
        {"booleanValue": False},
        {"booleanValue": False},
    ]


def test_validate_executor_reads_null_timeouts_as_drift_not_as_true():
    # ALTER ROLE ... RESET ALL leaves rolconfig NULL, and "x = ANY(NULL)" is NULL.
    row = compliant_row()
    row[6] = row[7] = row[8] = {"isNull": True}
    with pytest.raises(RuntimeError) as excinfo:
        module.validate_executor(lambda **_kwargs: {"records": [row]}, "agenteats_executor")
    message = str(excinfo.value)
    assert "statement_timeout must be '5s' (got NULL)" in message
    assert "lock_timeout must be '2s' (got NULL)" in message
    assert "idle_in_transaction_session_timeout must be '10s' (got NULL)" in message


@pytest.mark.parametrize("index", range(18))
def test_validate_executor_never_reads_any_null_field_as_compliant(index):
    row = compliant_row()
    row[index] = {"isNull": True}
    with pytest.raises(RuntimeError, match=r"\(got NULL\)"):
        module.validate_executor(lambda **_kwargs: {"records": [row]}, "agenteats_executor")


def test_validate_executor_coalesces_every_rolconfig_predicate_in_sql():
    captured = {}

    def api(**kwargs):
        captured.update(kwargs)
        return {"records": [compliant_row()]}

    module.validate_executor(api, "agenteats_executor")
    sql = captured["sql"]
    assert sql.count("ANY(rolconfig)") == 3
    assert sql.count("COALESCE(") == 3
    assert "has_table_privilege(:user, 'weekend.authorizations', 'SELECT')" in sql


class FakeSecrets:
    class exceptions:
        class ResourceNotFoundException(Exception):
            pass

    def __init__(self, existing):
        self.existing = existing
        self.calls = []

    def describe_secret(self, SecretId):
        self.calls.append("describe_secret")
        if self.existing is None:
            raise self.exceptions.ResourceNotFoundException(SecretId)
        return self.existing

    def get_secret_value(self, SecretId):
        self.calls.append("get_secret_value")
        return {"SecretString": '{"username": "agenteats_executor", "password": "pw"}'}

    def create_secret(self, **kwargs):
        self.calls.append("create_secret")
        return {"ARN": "arn:new"}

    def __getattr__(self, name):
        raise AssertionError(f"provisioning must not call secretsmanager.{name}")


def test_an_existing_secret_is_read_and_never_written(monkeypatch):
    cluster = "arn:aws:rds:us-east-1:123456789012:cluster:dev"
    existing = {
        "ARN": "arn:existing",
        "Tags": [
            {"Key": "Cluster", "Value": cluster},
            {"Key": "Purpose", "Value": "agenteats-executor"},
        ],
    }
    sm = FakeSecrets(existing)
    executed = []

    def execute(**kwargs):
        executed.append(kwargs["sql"])
        if kwargs["sql"].startswith("SELECT 1 FROM pg_roles"):
            return {"records": []}
        return {"records": [compliant_row()]}

    monkeypatch.setattr(module, "_scram_verifier", lambda password: f"verifier-for-{password}")
    found = module._owned_secret(sm, None, cluster)
    credentials = module._credentials(sm, found, None)
    arn = module._provision(execute, sm, found, credentials, cluster)
    assert arn == "arn:existing"
    assert sm.calls == ["describe_secret", "get_secret_value"]
    assert any("PASSWORD 'verifier-for-pw'" in sql for sql in executed)


def test_the_main_path_keeps_its_account_guard():
    session = SimpleNamespace(
        client=lambda name, config: SimpleNamespace(
            get_caller_identity=lambda: {"Account": "999999999999"}
        )
    )
    with pytest.raises(ValueError, match="not in the target cluster account"):
        module._require_account(session, None, "123456789012")


def recording_execute(reader_exists, executor_exists=False):
    executed = []

    def execute(**kwargs):
        executed.append(kwargs["sql"])
        if kwargs["sql"].startswith("SELECT 1 FROM pg_roles"):
            role = kwargs["parameters"][0]["value"]["stringValue"]
            exists = reader_exists if role == module.READER else executor_exists
            return {"records": [[{"longValue": 1}]] if exists else []}
        return {"records": [compliant_row()]}

    return execute, executed


READER_GRANTS = [
    "GRANT USAGE ON SCHEMA weekend TO agenteats_live_reader",
    "GRANT SELECT ON weekend.worker_registry TO agenteats_live_reader",
]


def owned_secret(cluster):
    return {
        "ARN": "arn:existing",
        "Tags": [
            {"Key": "Cluster", "Value": cluster},
            {"Key": "Purpose", "Value": "agenteats-executor"},
        ],
    }


@pytest.mark.parametrize("executor_exists", [False, True], ids=["new-executor", "existing"])
def test_the_reader_gets_registry_read_after_the_schema_exists(monkeypatch, executor_exists):
    cluster = "arn:aws:rds:us-east-1:123456789012:cluster:dev"
    monkeypatch.setattr(module, "_scram_verifier", lambda password: "verifier")
    execute, executed = recording_execute(reader_exists=True, executor_exists=executor_exists)
    existing = owned_secret(cluster)

    module._provision(execute, FakeSecrets(existing), existing, {"password": "pw"}, cluster)

    grants = [sql for sql in executed if "agenteats_live_reader" in sql]
    assert grants == READER_GRANTS
    schema = next(i for i, sql in enumerate(executed) if "CREATE SCHEMA IF NOT EXISTS" in sql)
    assert executed.index(READER_GRANTS[0]) > schema


def test_the_reader_grant_is_skipped_when_the_reader_login_does_not_exist(monkeypatch):
    cluster = "arn:aws:rds:us-east-1:123456789012:cluster:dev"
    monkeypatch.setattr(module, "_scram_verifier", lambda password: "verifier")
    execute, executed = recording_execute(reader_exists=False)
    existing = owned_secret(cluster)

    module._provision(execute, FakeSecrets(existing), existing, {"password": "pw"}, cluster)

    assert not [sql for sql in executed if sql.startswith("GRANT") and "live_reader" in sql]
    assert any("rolname = :role" in sql for sql in executed)


def test_the_reader_grant_reads_only_the_registry():
    assert module.reader_grants(module.READER) == READER_GRANTS
    assert module.READER == "agenteats_live_reader"


def test_an_existing_executor_gets_its_week_schema_grants_again(monkeypatch):
    """A schema recreated under a new name must be reachable by a login made before it."""
    cluster = "arn:aws:rds:us-east-1:123456789012:cluster:dev"
    monkeypatch.setattr(module, "_scram_verifier", lambda password: "verifier")
    execute, executed = recording_execute(reader_exists=False, executor_exists=True)
    existing = owned_secret(cluster)

    module._provision(execute, FakeSecrets(existing), existing, {"password": "pw"}, cluster)

    grants = module.executor_grants(module.USER)
    assert grants == [
        "GRANT USAGE ON SCHEMA weekend TO agenteats_executor",
        "GRANT SELECT ON weekend.worker_registry TO agenteats_executor",
        "GRANT INSERT ON weekend.authorizations TO agenteats_executor",
    ]
    schema = next(i for i, sql in enumerate(executed) if "CREATE SCHEMA IF NOT EXISTS" in sql)
    assert [executed.index(grant) > schema for grant in grants] == [True, True, True]
    assert not [sql for sql in executed if sql.startswith("CREATE ROLE")]
