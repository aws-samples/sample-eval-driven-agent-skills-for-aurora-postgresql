"""A real PostgreSQL executor built on the Amazon RDS Data API.

This is the executor selected when ``AURORA_CLUSTER_ARN`` is set, including the
standalone local-preview path. The Data API is a public, IAM-authenticated HTTPS
endpoint, so it needs no VPC path or public database endpoint. Workshop Studio
instead selects ``PsycopgExecutor`` for its private Aurora PostgreSQL 18.3
connection. The Data API path needs boto3 credentials with ``rds-data``
permission plus read access to the cluster's secret.

Connection details come entirely from the environment — there are no ARNs or
secrets in this repository:

* ``AURORA_CLUSTER_ARN`` — the Aurora cluster (resource) ARN.
* ``AURORA_SECRET_ARN``  — the Secrets Manager secret holding the DB credentials.
* ``AURORA_DATABASE``    — the target database name.
* ``AWS_REGION`` / ``AWS_DEFAULT_REGION`` — the region (optional; boto3 resolves it).

See ``.env.example``. Wrap an instance in
:class:`~aurora_pg_guardrails.executor.GuardedExecutor` so the allowlist gates
every statement before it reaches the Data API.
"""

from __future__ import annotations

import os
from typing import Any

from aurora_pg_guardrails.executor import Rows


class DataApiConfigError(RuntimeError):
    """Raised when the Data API connection settings are incomplete."""


class DataApiExecutor:
    """Run one statement per call via ``rds-data:ExecuteStatement``.

    Each call is a single auto-committed statement (the Data API commits a
    standalone ``ExecuteStatement`` on success), which matches how the tools use
    the executor — one statement, get rows back. Non-transactional statements
    (VACUUM, ``CREATE INDEX CONCURRENTLY``) therefore work without special
    handling, since they are never wrapped in an explicit transaction.
    """

    def __init__(
        self,
        cluster_arn: str | None = None,
        secret_arn: str | None = None,
        database: str | None = None,
        region: str | None = None,
        client: Any = None,
    ):
        self.cluster_arn = cluster_arn or os.environ.get("AURORA_CLUSTER_ARN", "")
        self.secret_arn = secret_arn or os.environ.get("AURORA_SECRET_ARN", "")
        self.database = database or os.environ.get("AURORA_DATABASE", "")
        self.region = region or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")

        missing = [
            name
            for name, value in (
                ("AURORA_CLUSTER_ARN", self.cluster_arn),
                ("AURORA_SECRET_ARN", self.secret_arn),
                ("AURORA_DATABASE", self.database),
            )
            if not value
        ]
        if missing and client is None:
            raise DataApiConfigError(
                "RDS Data API executor is missing required settings: "
                + ", ".join(missing)
                + ". Set them in the environment (see .env.example)."
            )

        # A client can be injected for tests; otherwise build one lazily so the
        # pure core never imports boto3.
        self._client = client

    def _rds_data(self):
        if self._client is None:
            import boto3

            from aurora_pg_guardrails.boto_config import boto_config

            self._client = boto3.client("rds-data", region_name=self.region, config=boto_config())
        return self._client

    def run(self, sql: str) -> Rows:
        response = self._rds_data().execute_statement(
            resourceArn=self.cluster_arn,
            secretArn=self.secret_arn,
            database=self.database,
            sql=sql,
            includeResultMetadata=True,
            # JSON formatting gives us clean, already-typed rows; we still keep a
            # typed-record parser below for clients/regions that don't return it.
            formatRecordsAs="JSON",
            # The Data API stops a statement that is still running when its own
            # 45-second call limit expires, unless asked to let it continue. That
            # stop is the only server-side duration bound this transport has (the
            # psycopg executor issues SET statement_timeout instead), so it is
            # named here rather than left to the default.
            continueAfterTimeout=False,
        )
        return _parse_response(response)


def _parse_response(response: dict[str, Any]) -> Rows:
    """Turn an ``execute_statement`` response into a list of dict rows."""
    # Preferred path: formatRecordsAs="JSON" returns a JSON string of row objects.
    formatted = response.get("formattedRecords")
    if formatted:
        import json

        data = json.loads(formatted)
        return [dict(row) for row in data]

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
            # No/short metadata: fall back to positional keys.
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
    for key in (
        "stringValues",
        "longValues",
        "doubleValues",
        "booleanValues",
    ):
        if key in array_field:
            return list(array_field[key])
    if "arrayValues" in array_field:
        return [_array_value(a) for a in array_field["arrayValues"]]
    return []
