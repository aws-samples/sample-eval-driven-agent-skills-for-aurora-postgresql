"""A real StatementRunner backed by the Amazon RDS Data API.

This is the runner selected when ``AURORA_CLUSTER_ARN`` is set, including the
standalone local-preview path. Like ``PsycopgRunner`` it is intentionally
UNguarded — scenario setup issues the DDL/DML that builds a fault (CREATE TABLE,
INSERT, UPDATE, DELETE) and is trusted operator tooling, never wired to anything
the agent drives.

The Data API is a public, IAM-authenticated HTTPS endpoint, so standalone use
needs no VPC path or public database endpoint. Workshop Studio instead selects
``PsycopgRunner`` for its private Aurora PostgreSQL connection. Data API
connection details come from the environment; there are no ARNs or secrets in
this repository:

* ``AURORA_CLUSTER_ARN`` / ``AURORA_SECRET_ARN`` / ``AURORA_DATABASE``
* ``AWS_REGION`` / ``AWS_DEFAULT_REGION`` (optional; boto3 resolves it)

See ``.env.example``. Kept out of ``base`` so the pure scenario definitions
import no driver or SDK.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from contextlib import contextmanager
from typing import Any

from aurora_pg_scenarios.base import Rows

Params = Mapping[str, str | int | float | bool | None]
_PLACEHOLDER = re.compile(r"%\((?P<name>[A-Za-z_][A-Za-z0-9_]*)\)s(?P<glued>[A-Za-z0-9_])?|%%|%")
#: Text the Data API would read as a placeholder of its own. ``::`` casts are refused apart.
_DATA_API_NAME = re.compile(r"(?<!:):[A-Za-z_]")


class DataApiConfigError(RuntimeError):
    """Raised when the Data API connection settings are incomplete."""


def resolve_settings(
    cluster_arn: str | None = None,
    secret_arn: str | None = None,
    database: str | None = None,
    region: str | None = None,
    *,
    require: bool = True,
) -> tuple[str, str, str, str | None]:
    """Resolve Data API connection settings from arguments then the environment.

    Raises :class:`DataApiConfigError` when ``require`` is set and any of the
    three required values (cluster ARN, secret ARN, database) is missing. The
    region is optional — boto3 resolves it from the environment/profile.
    """
    cluster_arn = cluster_arn or os.environ.get("AURORA_CLUSTER_ARN", "")
    secret_arn = secret_arn or os.environ.get("AURORA_SECRET_ARN", "")
    database = database or os.environ.get("AURORA_DATABASE", "")
    region = region or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
    if require:
        missing = [
            name
            for name, value in (
                ("AURORA_CLUSTER_ARN", cluster_arn),
                ("AURORA_SECRET_ARN", secret_arn),
                ("AURORA_DATABASE", database),
            )
            if not value
        ]
        if missing:
            raise DataApiConfigError(
                "RDS Data API is missing required settings: "
                + ", ".join(missing)
                + ". Set them in the environment (see .env.example)."
            )
    return cluster_arn, secret_arn, database, region


def build_client(region: str | None = None):
    """Build a boto3 ``rds-data`` client with bounded timeouts and retries.

    Imported lazily so the pure scenario core never imports boto3/botocore.
    """
    import boto3
    from botocore.config import Config

    # StorefrontService creates a runner per checkout. Avoid boto3's process-global
    # default session so a renewed local credential profile is picked up per runner.
    return boto3.Session().client(
        "rds-data",
        region_name=region,
        config=Config(
            connect_timeout=5,
            read_timeout=60,
            retries={"max_attempts": 4, "mode": "adaptive"},
            user_agent_extra="aurora-pg-scenarios-workshop",
        ),
    )


class DataApiRunner:
    """Run scenario setup/reset statements via ``rds-data:ExecuteStatement``.

    Each call is a single auto-committed statement, which is exactly what
    scenario setup needs: independent statements, several of which (VACUUM,
    ``CREATE INDEX CONCURRENTLY``) cannot run inside a transaction.
    """

    def __init__(
        self,
        cluster_arn: str | None = None,
        secret_arn: str | None = None,
        database: str | None = None,
        region: str | None = None,
        client: Any = None,
    ):
        self.cluster_arn, self.secret_arn, self.database, self.region = resolve_settings(
            cluster_arn, secret_arn, database, region, require=(client is None)
        )
        # A client can be injected for tests; otherwise build one lazily so the
        # pure core never imports boto3.
        self._client = client

    def _rds_data(self):
        if self._client is None:
            self._client = build_client(self.region)
        return self._client

    def execute(self, sql: str, params: Params | None = None) -> Rows:
        """Run one auto-committed statement, with ``%(name)s`` values bound by the Data API."""
        response = self._rds_data().execute_statement(
            resourceArn=self.cluster_arn,
            secretArn=self.secret_arn,
            database=self.database,
            includeResultMetadata=True,
            # JSON formatting gives us clean, already-typed rows; we keep a
            # typed-record parser below for clients/regions that don't return it.
            formatRecordsAs="JSON",
            **statement_arguments(sql, params),
        )
        return _parse_response(response)

    @contextmanager
    def transaction(self):
        """Yield a runner bound to one RDS Data API transaction."""
        client = self._rds_data()
        begun = client.begin_transaction(
            resourceArn=self.cluster_arn,
            secretArn=self.secret_arn,
            database=self.database,
        )
        transaction = _DataApiTransactionRunner(self, str(begun["transactionId"]))
        try:
            yield transaction
        except Exception:
            client.rollback_transaction(
                resourceArn=self.cluster_arn,
                secretArn=self.secret_arn,
                transactionId=transaction.transaction_id,
            )
            raise
        else:
            operation = (
                client.rollback_transaction
                if transaction.rollback_only
                else client.commit_transaction
            )
            operation(
                resourceArn=self.cluster_arn,
                secretArn=self.secret_arn,
                transactionId=transaction.transaction_id,
            )


class _DataApiTransactionRunner:
    """Statements tied to one server-side Data API transaction."""

    def __init__(self, parent: DataApiRunner, transaction_id: str):
        self._parent = parent
        self.transaction_id = transaction_id
        self.rollback_only = False

    def execute(self, sql: str, params: Params | None = None) -> Rows:
        response = self._parent._rds_data().execute_statement(
            resourceArn=self._parent.cluster_arn,
            secretArn=self._parent.secret_arn,
            database=self._parent.database,
            transactionId=self.transaction_id,
            includeResultMetadata=True,
            formatRecordsAs="JSON",
            **statement_arguments(sql, params),
        )
        return _parse_response(response)

    def mark_rollback_only(self) -> None:
        self.rollback_only = True


def statement_arguments(sql: str, params: Params | None) -> dict[str, Any]:
    """The ``sql`` and ``parameters`` for ``ExecuteStatement`` from psycopg-style SQL.

    Callers write ``%(name)s`` placeholders, as psycopg expects, so one statement serves both
    runners. The Data API names its placeholders ``:name`` and takes typed values, so each
    placeholder is renamed and each value typed here. A literal ``%`` in parameterized SQL must be
    written ``%%``, again as psycopg expects. Casts are written ``CAST(x AS type)``: ``:name::type``
    is a form the Data API's placeholder parser is not proven to read. SQL with params must not
    already hold ``:name`` text, even inside a string literal, because the Data API would read it
    as a placeholder. Without ``params`` the SQL is sent unchanged.

    Raises:
        ValueError: when a placeholder has no value or runs into the next word, a value has no
            placeholder, a ``%`` is not escaped, the SQL holds ``::`` or ``:name`` text, or a value
            is not a str, int, float, bool or None.
    """
    if params is None:
        return {"sql": sql}
    if _DATA_API_NAME.search(sql):
        raise ValueError(
            "SQL with params must not hold :name text; the Data API reads it as a placeholder"
        )
    used: set[str] = set()

    def rename(match: re.Match[str]) -> str:
        name = match.group("name")
        if name is not None:
            if name not in params:
                raise ValueError(f"SQL placeholder %({name})s has no value in params")
            if match.group("glued"):
                raise ValueError(f"SQL placeholder %({name})s runs into the next word")
            used.add(name)
            return f":{name}"
        if match.group(0) == "%%":
            return "%"
        raise ValueError("a literal % in parameterized SQL must be written %%")

    translated = _PLACEHOLDER.sub(rename, sql)
    if "::" in translated:
        raise ValueError("write CAST(value AS type), not ::, in SQL that has params")
    unused = sorted(set(params) - used)
    if unused:
        raise ValueError(f"params {unused} have no %(name)s placeholder in the SQL")
    return {
        "sql": translated,
        "parameters": [_typed_parameter(name, params[name]) for name in sorted(used)],
    }


def _typed_parameter(name: str, value: str | int | float | bool | None) -> dict[str, Any]:
    if value is None:
        typed: dict[str, Any] = {"isNull": True}
    elif isinstance(value, bool):
        typed = {"booleanValue": value}
    elif isinstance(value, int):
        typed = {"longValue": value}
    elif isinstance(value, float):
        typed = {"doubleValue": value}
    elif isinstance(value, str):
        typed = {"stringValue": value}
    else:
        raise ValueError(
            f"param {name} is a {type(value).__name__}; pass str, int, float, bool or None"
        )
    return {"name": name, "value": typed}


def _parse_response(response: dict[str, Any]) -> Rows:
    """Turn an ``execute_statement`` response into a list of dict rows."""
    # Preferred path: formatRecordsAs="JSON" returns a JSON string of row objects.
    formatted = response.get("formattedRecords")
    if formatted:
        import json

        return [dict(row) for row in json.loads(formatted)]

    # Fallback: parse the typed ``records`` against ``columnMetadata``.
    records = response.get("records")
    if not records:
        return []
    columns = [
        col.get("label") or col.get("name") or f"col_{i}"
        for i, col in enumerate(response.get("columnMetadata", []))
    ]
    rows: Rows = []
    for record in records:
        values = [_field_value(field) for field in record]
        if columns and len(columns) == len(values):
            rows.append(dict(zip(columns, values, strict=True)))
        else:
            rows.append({f"col_{i}": v for i, v in enumerate(values)})
    return rows


def _field_value(field: dict[str, Any]):
    """Extract the Python value from one Data API typed field."""
    if field.get("isNull"):
        return None
    for key in ("stringValue", "longValue", "doubleValue", "booleanValue", "blobValue"):
        if key in field:
            return field[key]
    if "arrayValue" in field:
        return _array_value(field["arrayValue"])
    return None


def _array_value(array_field: dict[str, Any]) -> list[Any]:
    """Extract a Python list from a Data API arrayValue."""
    for key in ("stringValues", "longValues", "doubleValues", "booleanValues"):
        if key in array_field:
            return list(array_field[key])
    if "arrayValues" in array_field:
        return [_array_value(a) for a in array_field["arrayValues"]]
    return []
