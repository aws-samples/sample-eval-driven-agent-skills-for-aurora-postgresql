"""AgentEats executor: the Gateway target that turns a permitted tool call into a bound,
single-use authorization record.

Deployed as a single file with no dependencies beyond the Lambda runtime. Every value
in ``event`` is a caller claim and is used only as a lookup key. Trusted facts come from
``weekend.worker_registry`` and ``pg_stat_activity`` through the RDS Data API.
"""

from __future__ import annotations

import json
import os
import secrets
import sys
import traceback

import boto3

# TARGET_NAME, TOOL_OWNERS and TOOL_INTERRUPTION are verbatim copies of
# workshop/live/executor_policies.py (this file ships alone); a parity test pins them.
TARGET_NAME = "AgentEatsExecutor"
TOOL_OWNERS = {
    "request_checkpoint": "settlement",
    "terminate_backend": "eta",
    "resume_consumer": "orders_cdc",
    "resume_kitchen": "kitchen",
    "release_horizon": "reporting",
}
TOOL_INTERRUPTION = {
    "request_checkpoint": "checkpoint",
    "terminate_backend": "permitted",
    "resume_consumer": "resume",
    "resume_kitchen": "resume",
    "release_horizon": "release",
}
SCHEMA = "weekend"
DEFAULT_TTL_SECONDS = 30
#: The ``authorizations`` table's CHECK constraint enforces the same ceiling.
MAX_TTL_SECONDS = 60


def clamp_ttl(raw: str | None) -> int:
    """Read the authorization lifetime, falling back to the default when it is unusable.

    Args:
        raw: The ``AUTHORIZATION_TTL_SECONDS`` environment value, or None when unset.

    Returns:
        The lifetime in whole seconds: ``raw`` when it is an integer from 1 to
        ``MAX_TTL_SECONDS``, otherwise ``DEFAULT_TTL_SECONDS``. Every fallback from a
        set value is logged with the reason.
    """
    if raw is None:
        return DEFAULT_TTL_SECONDS
    try:
        seconds = int(raw)
    except ValueError:
        seconds = 0
    if 1 <= seconds <= MAX_TTL_SECONDS:
        return seconds
    print(
        f"AUTHORIZATION_TTL_SECONDS={raw!r} is not an integer from 1 to {MAX_TTL_SECONDS}; "
        f"using {DEFAULT_TTL_SECONDS}",
        file=sys.stderr,
    )
    return DEFAULT_TTL_SECONDS


TTL_SECONDS = clamp_ttl(os.environ.get("AUTHORIZATION_TTL_SECONDS"))


def _deny(
    reason: str, *, registry_matches: bool = False, fresh: bool = False, unverifiable: bool = False
) -> dict:
    return {
        "decision": "DENY",
        "reason": reason,
        "registry_matches": registry_matches,
        "fresh": fresh,
        "unverifiable": unverifiable,
    }


def _registry_mismatches(tool: str, owner: str, event: dict, registry_row: dict) -> list[str]:
    """Name every way the registry row fails to permit ``tool`` for the claimed versions."""
    mismatches = []
    if registry_row["owner"] != owner:
        mismatches.append(f"owner {registry_row['owner']} is not {owner}")
    if registry_row["interruption"] != TOOL_INTERRUPTION[tool]:
        mismatches.append(f"interruption {registry_row['interruption']} does not permit {tool}")
    if registry_row["lifecycle"] != "active":
        mismatches.append(f"lifecycle {registry_row['lifecycle']} is not active")
    if int(registry_row["registry_version"]) != int(event.get("registry_version", -1)):
        mismatches.append("registry_version differs from the current registry")
    if int(registry_row["restart_count"]) != int(event.get("restart_count", -1)):
        mismatches.append("restart_count differs from the current registry")
    return mismatches


def evaluate(tool: str, event: dict, registry_row: dict | None, live_row: dict | None) -> dict:
    """Decide from the registry and the live backend; the event only names what to look up.

    Args:
        tool: The unqualified executor tool name the Gateway routed to this target.
        event: The tool arguments. Every value is a caller claim; only ``registry_version``
            and ``restart_count`` are compared, and only against the registry.
        registry_row: The registry row for the claimed run and worker, or None.
        live_row: The ``pg_stat_activity`` row for the claimed pid, or None.

    Returns:
        A DENY payload naming every mismatch, or an ALLOW payload whose
        ``authorization`` holds the bound identity to insert. The database stamps
        ``issued_at`` and ``expires_at`` when ``DataApi.insert_authorization`` runs.
    """
    owner = TOOL_OWNERS.get(tool)
    if owner is None:
        return _deny(f"unknown tool {tool!r}")
    if registry_row is None:
        return _deny("no registry row for the requested run and worker")
    mismatches = _registry_mismatches(tool, owner, event, registry_row)
    if mismatches:
        return _deny("; ".join(mismatches))
    fresh = (
        live_row is not None
        and int(live_row["pid"]) == int(registry_row["backend_pid"])
        and str(live_row["backend_start"]) == str(registry_row["backend_start"])
    )
    if not fresh:
        return _deny(
            "registered backend is not live with the registered start time", registry_matches=True
        )
    return {
        "decision": "ALLOW",
        "registry_matches": True,
        "fresh": True,
        "authorization": {
            "authorization_id": secrets.token_urlsafe(24),
            "run_id": registry_row["run_id"],
            "action": tool,
            "owner": owner,
            "worker_run": registry_row["worker_run"],
            "backend_pid": int(registry_row["backend_pid"]),
            "backend_start": str(registry_row["backend_start"]),
            "registry_version": int(registry_row["registry_version"]),
            "restart_count": int(registry_row["restart_count"]),
        },
    }


#: Bound identity columns, in insert order; ``issued_at`` and ``expires_at`` come from
#: the database clock, never from the Lambda's.
INSERT_COLUMNS = (
    "authorization_id",
    "run_id",
    "action",
    "owner",
    "worker_run",
    "backend_pid",
    "backend_start",
    "registry_version",
    "restart_count",
)


class DataApi:
    """Typed RDS Data API access to the registry, the live census and the record table."""

    def __init__(self, cluster_arn: str, secret_arn: str, database: str, client=None) -> None:
        """Bind every statement to one cluster, secret and database.

        Args:
            cluster_arn: The Aurora cluster the Data API runs statements on.
            secret_arn: The executor login's secret.
            database: The database holding ``weekend``.
            client: An ``rds-data`` client; a new boto3 client when None.
        """
        self.target = {"resourceArn": cluster_arn, "secretArn": secret_arn, "database": database}
        self.client = client or boto3.client("rds-data")

    def _rows(self, sql: str, parameters: list[dict]) -> list[dict]:
        """Run one statement and return its result set as dicts (none for no result set)."""
        response = self.client.execute_statement(
            **self.target, sql=sql, parameters=parameters, formatRecordsAs="JSON"
        )
        text = response.get("formattedRecords")
        return json.loads(text) if text else []

    def registry_row(self, run_id: str, worker_run: str) -> dict | None:
        """Read the registry row for one worker run.

        Args:
            run_id: The claimed run, bound as a parameter.
            worker_run: The claimed worker run, bound as a parameter.

        Returns:
            The row with ``backend_start`` as text, or None when there is none.
        """
        rows = self._rows(
            "SELECT run_id, worker_run, owner, "  # noqa: S608 - constant SCHEMA; bound values
            "interruption, lifecycle, registry_version, restart_count, backend_pid, "
            "backend_start::text AS backend_start "
            f"FROM {SCHEMA}.worker_registry WHERE run_id = :run_id AND worker_run = :worker_run",
            [
                {"name": "run_id", "value": {"stringValue": run_id}},
                {"name": "worker_run", "value": {"stringValue": worker_run}},
            ],
        )
        return rows[0] if rows else None

    def live_row(self, pid: int) -> dict | None:
        """Read the live backend for ``pid`` from ``pg_stat_activity``.

        Args:
            pid: The claimed backend pid, bound as a parameter.

        Returns:
            The backend's pid, ``backend_start`` as text, application name, state and
            the database clock at the read, or None when no such backend is live.
        """
        rows = self._rows(
            "SELECT pid, backend_start::text AS backend_start, application_name, state, "
            "clock_timestamp()::text AS observed_at FROM pg_stat_activity WHERE pid = :pid",
            [{"name": "pid", "value": {"longValue": int(pid)}}],
        )
        return rows[0] if rows else None

    def insert_authorization(self, record: dict, ttl_seconds: int) -> dict:
        """Insert one authorization stamped on the database clock and return it.

        ``clock_timestamp()`` is read once, in a materialized CTE, so ``expires_at`` is
        exactly ``issued_at`` plus the lifetime and the table's 60-second CHECK holds at
        the ceiling. The stamps are read back from that CTE rather than with
        ``RETURNING``, which would need SELECT on ``authorizations``; the executor login
        holds INSERT only.

        Args:
            record: The bound identity from an ALLOW, keyed by ``INSERT_COLUMNS``.
            ttl_seconds: The lifetime; bound as ``:ttl`` into ``make_interval``.

        Returns:
            ``record`` with the database's ``issued_at`` and ``expires_at`` as text and
            ``consumed_at`` None: the authorization exactly as it was stored.
        """
        parameters = []
        for column in INSERT_COLUMNS:
            value = record[column]
            if isinstance(value, int):
                parameters.append({"name": column, "value": {"longValue": value}})
            else:
                parameters.append({"name": column, "value": {"stringValue": str(value)}})
        parameters.append({"name": "ttl", "value": {"longValue": int(ttl_seconds)}})
        values = ", ".join(
            "CAST(:backend_start AS timestamptz)" if c == "backend_start" else f":{c}"
            for c in INSERT_COLUMNS
        )
        sql = (
            "WITH stamp AS MATERIALIZED ("  # noqa: S608 - constant identifiers, bound values
            "SELECT clock_timestamp() AS issued_at, make_interval(secs => :ttl) AS lifetime), "
            f"issued AS (INSERT INTO {SCHEMA}.authorizations "
            f"({', '.join(INSERT_COLUMNS)}, issued_at, expires_at) "
            f"SELECT {values}, issued_at, issued_at + lifetime FROM stamp) "
            "SELECT issued_at::text AS issued_at, (issued_at + lifetime)::text AS expires_at "
            "FROM stamp"
        )
        stamps = self._rows(sql, parameters)
        if len(stamps) != 1:
            raise RuntimeError(f"authorization insert returned {len(stamps)} stamp rows")
        return {
            **record,
            "issued_at": stamps[0]["issued_at"],
            "expires_at": stamps[0]["expires_at"],
            "consumed_at": None,
        }


def data_api() -> DataApi:
    """Build the Data API access from the Lambda's environment."""
    return DataApi(
        os.environ["CLUSTER_ARN"],
        os.environ["EXECUTOR_SECRET_ARN"],
        os.environ.get("DATABASE_NAME", "workshop"),
    )


def lambda_handler(event: dict, context) -> dict:
    """Gateway entry point. Any failure is a denial; nothing is ever executed here.

    Args:
        event: The tool arguments the Gateway forwards; caller claims only.
        context: The Lambda context; ``client_context.custom["bedrockAgentCoreToolName"]``
            names the target-qualified tool.

    Returns:
        An ALLOW payload with the stored authorization, or a DENY payload. A DENY from
        any exception is marked ``"unverifiable": True`` and its reason starts
        ``UNVERIFIABLE:``.
    """
    try:
        qualified = context.client_context.custom["bedrockAgentCoreToolName"]
        tool = qualified.split("___", 1)[1] if "___" in qualified else qualified
        api = data_api()
        registry_row = api.registry_row(
            str(event.get("run_id", "")), str(event.get("worker_run", ""))
        )
        live_row = api.live_row(int(event.get("backend_pid", 0) or 0))
        result = evaluate(tool, event, registry_row, live_row)
        if result["decision"] == "ALLOW":
            result["authorization"] = api.insert_authorization(result["authorization"], TTL_SECONDS)
        return result
    except Exception as error:  # broad on purpose: a Lambda failure must read as a denial
        traceback.print_exc()
        return _deny(f"UNVERIFIABLE: {type(error).__name__}: {error}", unverifiable=True)
