#!/usr/bin/env python3
"""Provision the executor login the AgentCore Lambda uses through the RDS Data API.

Uses the operator's Data API secret only for provisioning. The login can read the
worker registry and pg_stat_activity and insert authorization rows; it cannot read,
update or delete them, touch application tables, signal backends or administer roles.
When the agent's reader login exists, it is granted read access to the worker registry,
so the diagnostics tools can show who owns a session. Only the executor secret's ARN is
printed.
"""

from __future__ import annotations

import functools
import importlib.util
import json
import os
import secrets
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workshop/live"))
# The ignore is needed when this file is checked alone and unused when workshop/live is
# checked with it, so both codes are listed.
from week_registry import DDL, SCHEMA  # type: ignore[import-not-found, unused-ignore]  # noqa: E402

USER = "agenteats_executor"
#: The DBA agent's reader login, created by scripts/provision-live-agent-reader.py.
READER = "agenteats_live_reader"
SECRET_NAME = "agenteats-live/executor"  # noqa: S105 - Secret resource name

Execute = Callable[..., dict[str, Any]]


def executor_grants(user: str) -> list[str]:
    """Return the executor's grants on the week schema; ``GRANT`` is idempotent.

    Args:
        user: The executor role.

    Returns:
        ``USAGE`` on the schema, ``SELECT`` on the registry and ``INSERT`` only on
        ``authorizations``. A cluster whose schema was recreated under a new name gets
        them again by re-running provisioning.
    """
    return [
        f"GRANT USAGE ON SCHEMA {SCHEMA} TO {user}",
        f"GRANT SELECT ON {SCHEMA}.worker_registry TO {user}",
        f"GRANT INSERT ON {SCHEMA}.authorizations TO {user}",
    ]


def statements(user: str, verifier: str) -> list[str]:
    """Return every statement provisioning runs, in order.

    Args:
        user: The executor role to create.
        verifier: The SCRAM-SHA-256 verifier for the role's password; the only secret
            material in the statements.

    Returns:
        The schema DDL, the role, its grants (``pg_read_all_stats``, schema usage,
        SELECT on the registry, INSERT only on authorizations) and its timeouts.
    """
    return [
        *DDL,
        f"CREATE ROLE {user} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION "
        f"CONNECTION LIMIT 8 PASSWORD '{verifier}'",
        f"GRANT pg_read_all_stats TO {user}",
        *executor_grants(user),
        f"ALTER ROLE {user} SET statement_timeout = '5s'",
        f"ALTER ROLE {user} SET lock_timeout = '2s'",
        f"ALTER ROLE {user} SET idle_in_transaction_session_timeout = '10s'",
    ]


def reader_grants(reader: str) -> list[str]:
    """Return the statements that let the reader login read the worker registry.

    Args:
        reader: The reader role to grant.

    Returns:
        ``USAGE`` on the week schema and ``SELECT`` on ``worker_registry``, nothing else.
        ``GRANT`` is idempotent, so running them again changes nothing.
    """
    return [
        f"GRANT USAGE ON SCHEMA {SCHEMA} TO {reader}",
        f"GRANT SELECT ON {SCHEMA}.worker_registry TO {reader}",
    ]


def _role_exists(execute: Execute, role: str) -> bool:
    return bool(
        execute(
            sql="SELECT 1 FROM pg_roles WHERE rolname = :role",
            parameters=[{"name": "role", "value": {"stringValue": role}}],
        )["records"]
    )


def grant_reader(execute: Execute) -> bool:
    """Grant registry read to the reader login when it exists.

    Args:
        execute: The Data API ``execute_statement`` bound to the operator's target. The
            week schema must already exist.

    Returns:
        True when the reader exists and was granted, False when there is no reader login.
    """
    if not _role_exists(execute, READER):
        print(f"{READER} does not exist; no registry grant", file=sys.stderr)
        return False
    for statement in reader_grants(READER):
        execute(sql=statement)
    return True


def _require_account(session: Any, config: Config, account: str) -> None:
    """Refuse to provision unless the operator's credentials are in the cluster's account."""
    if session.client("sts", config=config).get_caller_identity()["Account"] != account:
        raise ValueError("The operator is not in the target cluster account")


def _owned_secret(sm: Any, managed_secret: str | None, cluster: str) -> dict[str, Any] | None:
    """Describe the executor secret, requiring it to belong to this deployment.

    Args:
        sm: A Secrets Manager client.
        managed_secret: The CloudFormation-managed secret ARN, when the stack made one.
        cluster: The cluster ARN the secret must be tagged with.

    Returns:
        The ``DescribeSecret`` response, or None when no secret exists yet.

    Raises:
        ValueError: The secret exists but is not tagged for this cluster and purpose.
    """
    try:
        existing = sm.describe_secret(SecretId=managed_secret or SECRET_NAME)
    except sm.exceptions.ResourceNotFoundException:
        return None
    tags = {tag["Key"]: tag["Value"] for tag in existing.get("Tags", [])}
    if tags.get("Cluster") != cluster or tags.get("Purpose") != "agenteats-executor":
        raise ValueError("The existing executor secret is not owned by this deployment")
    return dict(existing)


def _credentials(
    sm: Any, existing: dict[str, Any] | None, managed_secret: str | None
) -> dict[str, str]:
    """Read the login's credentials from its secret, or mint new ones when there is none.

    Args:
        sm: A Secrets Manager client.
        existing: The owned secret's description, or None.
        managed_secret: The CloudFormation-managed secret ARN, when the stack made one.

    Returns:
        ``username`` and ``password`` for the executor login.

    Raises:
        ValueError: The secret does not name the dedicated login, or the stack's
            managed secret is missing.
    """
    if existing:
        credentials = json.loads(sm.get_secret_value(SecretId=existing["ARN"])["SecretString"])
        if credentials.get("username") != USER or not credentials.get("password"):
            raise ValueError("The executor secret does not identify the dedicated login")
        return dict(credentials)
    if managed_secret:
        raise ValueError("The CloudFormation-managed executor secret is missing")
    return {"username": USER, "password": secrets.token_urlsafe(36)}


def _scram_verifier(password: str) -> str:
    """Compute the SCRAM-SHA-256 verifier with the hosted-agent probe's implementation."""
    spec = importlib.util.spec_from_file_location(
        "executor_scram", ROOT / "experiments/hosted-dba-agent/probe.py"
    )
    if spec is None:
        raise RuntimeError("Failed to load probe module spec")
    module = importlib.util.module_from_spec(spec)
    if spec.loader is None:
        raise RuntimeError("Failed to get probe module loader")
    spec.loader.exec_module(module)
    return str(module.scram_verifier(password))


def _create_secret(sm: Any, credentials: dict[str, str], cluster: str) -> str:
    """Store new credentials in a secret tagged for this cluster and return its ARN."""
    created = sm.create_secret(
        Name=SECRET_NAME,
        Description="Registry-and-census login for the AgentEats executor Lambda",
        SecretString=json.dumps(credentials),
        Tags=[
            {"Key": "Project", "Value": "dat432"},
            {"Key": "Purpose", "Value": "agenteats-executor"},
            {"Key": "Cluster", "Value": cluster},
        ],
    )
    return str(created["ARN"])


def _provision(
    execute: Execute,
    sm: Any,
    existing: dict[str, Any] | None,
    credentials: dict[str, str],
    cluster: str,
) -> str:
    """Create or revalidate the login and return the ARN of the secret that holds it.

    An existing secret is never written: the role is created from the password it
    already holds. Either way the reader login, when it exists, is granted registry read.

    Args:
        execute: The Data API ``execute_statement`` bound to the operator's target.
        sm: A Secrets Manager client.
        existing: The owned secret's description, or None.
        credentials: The login's credentials, from ``_credentials``.
        cluster: The cluster ARN a newly created secret is tagged with.

    Returns:
        The executor secret's ARN.

    Raises:
        ValueError: The role exists but its owned secret does not.
        RuntimeError: The role's privileges or timeouts have drifted.
    """
    if _role_exists(execute, USER):
        if not existing:
            raise ValueError(
                "Executor role exists without its owned secret; refuse to replace credentials"
            )
        for statement in [*DDL, *executor_grants(USER)]:
            execute(sql=statement)
        grant_reader(execute)
        validate_executor(execute, USER)
        return str(existing["ARN"])
    for statement in statements(USER, _scram_verifier(credentials["password"])):
        execute(sql=statement)
    grant_reader(execute)
    arn = str(existing["ARN"]) if existing else _create_secret(sm, credentials, cluster)
    validate_executor(execute, USER)
    return arn


def main() -> int:
    """Provision the executor login and print its secret's ARN.

    Reads ``AURORA_CLUSTER_ARN``, ``AURORA_SECRET_ARN`` and optionally
    ``AURORA_DATABASE`` and ``AGENTEATS_EXECUTOR_SECRET_ARN`` from the environment.

    Returns:
        0 once the login exists with exactly the least-privilege grants.
    """
    cluster = os.environ["AURORA_CLUSTER_ARN"]
    operator_secret = os.environ["AURORA_SECRET_ARN"]
    database = os.environ.get("AURORA_DATABASE", "workshop")
    region, account = cluster.split(":")[3:5]
    session = boto3.Session(region_name=region)
    config = Config(
        connect_timeout=10, read_timeout=60, retries={"total_max_attempts": 2, "mode": "standard"}
    )
    _require_account(session, config, account)
    execute = functools.partial(
        session.client("rds-data", config=config).execute_statement,
        resourceArn=cluster,
        secretArn=operator_secret,
        database=database,
    )
    sm = session.client("secretsmanager", config=config)
    managed_secret = os.environ.get("AGENTEATS_EXECUTOR_SECRET_ARN")
    existing = _owned_secret(sm, managed_secret, cluster)
    credentials = _credentials(sm, existing, managed_secret)
    print(_provision(execute, sm, existing, credentials, cluster))
    return 0


#: Result columns of the validation query, in order, with the value each must hold and
#: the requirement a mismatch reports. A NULL never satisfies a requirement.
_REQUIREMENTS: tuple[tuple[str, object, str], ...] = (
    ("rolsuper", False, "rolsuper must be false"),
    ("rolcreatedb", False, "rolcreatedb must be false"),
    ("rolcreaterole", False, "rolcreaterole must be false"),
    ("rolreplication", False, "rolreplication must be false"),
    ("rolbypassrls", False, "rolbypassrls must be false"),
    ("rolconnlimit", 8, "rolconnlimit must be 8"),
    ("has_statement_timeout", True, "statement_timeout must be '5s'"),
    ("has_lock_timeout", True, "lock_timeout must be '2s'"),
    ("has_idle_timeout", True, "idle_in_transaction_session_timeout must be '10s'"),
    ("reads_stats", True, "pg_read_all_stats membership is required"),
    ("reads_registry", True, "SELECT on worker_registry is required"),
    ("inserts_rows", True, "INSERT on authorizations is required"),
    ("reads_rows", False, "SELECT on authorizations must not be granted"),
    ("updates_rows", False, "UPDATE on authorizations must not be granted"),
    ("deletes_rows", False, "DELETE on authorizations must not be granted"),
    ("uses_schema", True, "USAGE on schema is required"),
    ("signals_backend", False, "must not be a member of pg_signal_backend"),
    ("is_rds_superuser", False, "must not be a member of rds_superuser"),
)


def _field_value(field: dict[str, Any]) -> object:
    """Return a Data API field's value, or None when the field is SQL NULL."""
    if field.get("isNull"):
        return None
    return next(iter(field.values()))


def _observed(value: object) -> str:
    """Render an observed value for a drift message, SQL-style."""
    if value is None:
        return "NULL"
    return str(value).lower() if isinstance(value, bool) else str(value)


def validate_executor(api: Execute, user: str) -> None:
    """Refuse to proceed if the executor role's privileges or timeouts have drifted.

    ``rolconfig`` is NULL after ``ALTER ROLE ... RESET ALL``, so each timeout
    predicate is wrapped in ``COALESCE(..., false)``; any field that still comes back
    NULL is reported as drift, never read as true.

    Args:
        api: A callable already bound to the Data API's ``execute_statement`` for the
            target cluster, operator secret, and database (see ``functools.partial``
            in ``main``).
        user: The executor role name to validate.

    Raises:
        RuntimeError: Naming every attribute, timeout, and privilege that no longer
            matches the least-privilege grant ``statements`` issues.
    """
    fields = api(
        sql=f"""SELECT
            rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls, rolconnlimit,
            COALESCE('statement_timeout=5s' = ANY(rolconfig), false) AS has_statement_timeout,
            COALESCE('lock_timeout=2s' = ANY(rolconfig), false) AS has_lock_timeout,
            COALESCE('idle_in_transaction_session_timeout=10s' = ANY(rolconfig), false)
                AS has_idle_timeout,
            pg_has_role(:user, 'pg_read_all_stats', 'member') AS reads_stats,
            has_table_privilege(:user, '{SCHEMA}.worker_registry', 'SELECT') AS reads_registry,
            has_table_privilege(:user, '{SCHEMA}.authorizations', 'INSERT') AS inserts_rows,
            has_table_privilege(:user, '{SCHEMA}.authorizations', 'SELECT') AS reads_rows,
            has_table_privilege(:user, '{SCHEMA}.authorizations', 'UPDATE') AS updates_rows,
            has_table_privilege(:user, '{SCHEMA}.authorizations', 'DELETE') AS deletes_rows,
            has_schema_privilege(:user, '{SCHEMA}', 'USAGE') AS uses_schema,
            pg_has_role(:user, 'pg_signal_backend', 'member') AS signals_backend,
            CASE WHEN EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rds_superuser')
                THEN pg_has_role(:user, 'rds_superuser', 'member') ELSE false END
                AS is_rds_superuser
        FROM pg_roles WHERE rolname = :user""",  # noqa: S608 - SCHEMA is a fixed module constant
        parameters=[{"name": "user", "value": {"stringValue": user}}],
    )["records"][0]
    if len(fields) != len(_REQUIREMENTS):
        raise RuntimeError(
            f"Executor validation returned {len(fields)} fields, expected {len(_REQUIREMENTS)}"
        )
    violations = [
        f"{requirement} (got {_observed(value)})"
        for (_column, expected, requirement), value in zip(
            _REQUIREMENTS, map(_field_value, fields), strict=True
        )
        if value is None or value != expected
    ]
    if violations:
        detail = "; ".join(violations)
        raise RuntimeError(f"Executor privileges have drifted for {user}: {detail}")


if __name__ == "__main__":
    raise SystemExit(main())
