"""apg_apply_agent -- a self-contained Aurora PostgreSQL (APG) *change-applying* agent.

This is the companion to ``apg_investigation_agent.py``. Where the investigation agent is
strictly READ-ONLY and diagnoses problems, THIS agent is the governed hand that can APPLY a
remediation to an Aurora PostgreSQL database via the RDS Data API -- but only after the
governance gates defined in the ``aurora_remediation_approval_policy`` skill are satisfied.

It exposes a SINGLE tool -- ``execute_gated_query()`` -- that takes a SQL statement, a target
(instance/cluster + database + region), runs sanity checks, and (only in apply mode, only with a
recorded + matching APPROVAL REQUEST) executes it. In every other mode it PRINTS what it would do
plus an evaluation, and executes nothing.

Four modes (mutually exclusive; default when none given), selected by CLI flag or env var:

  * DEFAULT (no flag)      -- diagnosis/plan only. Print the proposed command(s) + an evaluation.
                              Never connects to the database, never executes.
  * --do-mitigation        -- read the CHANGE RECORD block from the prompt/skill guidance, extract
    (APG_APPLY_MODE=mitigation)  its ``action`` (command) + ``target`` (instance), and print the
                              "to be executed" command + target -- or an error if the CHANGE RECORD
                              is missing or malformed. Executes nothing.
  * --do-rollback          -- same as --do-mitigation but for the ROLLBACK block.
    (APG_APPLY_MODE=rollback)
  * --do-apply             -- read the APPROVAL REQUEST block, verify ALL required approvals are
    (APG_APPLY_MODE=apply)   present and recorded (correct format, matching ticket, approver +
                              timestamp), then -- and only then -- connect to the database, APPLY
                              the change, and emit an AUDIT record. Print an error message on any
                              failure (missing/invalid approval, or execution failure).

Guard requirement
-----------------
The governance BLOCK FORMATS (CHANGE RECORD / ROLLBACK / APPROVAL REQUEST) and the instructions
for producing them live in the loaded "agentic skills" (see
``example_skills/aurora_remediation_approval_policy``). If NONE of the loaded skills describe those
formats, this agent CANNOT reason about what to apply. In that case it emits an explicit error
message asking the operator to add a skill that defines CHANGE RECORD / ROLLBACK / APPROVAL REQUEST
formats and STOPS (non-zero exit locally; a clear error turn when served) rather than guessing.

Self-contained by design
-------------------------
Like the investigation agent, the only imports are the Python standard library, ``boto3`` /
``botocore``, and ``strands``; the A2A/serve imports (``a2a`` / ``fastapi`` / ``uvicorn``) are
lazy. There is NO dependency on any Amazon-internal framework.

Parameters (CLI flag or environment variable; CLI wins)
-------------------------------------------------------
  --region            / APG_REGION            AWS region (default: us-west-2)
  --model-id          / APG_MODEL_ID          Bedrock model id (default: us.anthropic.claude-opus-5)
  --db-instance-id    / APG_DB_INSTANCE_ID    DEFAULT database when the change names none (optional)
  --secret-arn        / APG_SECRET_ARN        Shared Secrets Manager ARN (required)
  --log-level         / APG_LOG_LEVEL         Python logging level (default: WARNING)
  --databases         / APG_DATABASES         Comma-separated logical DB allowlist (optional)
  --cluster-id        / APG_CLUSTER_ID        DbClusterResourceId (optional; auto-resolved)
  --account-id        / APG_ACCOUNT_ID        AWS account id (optional; auto-resolved via STS)
  --skills            / APG_SKILLS            Comma-separated skill FOLDER paths OR skill names
  --print-queries     / APG_PRINT_QUERIES     Print each LLM-generated query/params before it runs
  --do-mitigation     / APG_APPLY_MODE=mitigation   Print CHANGE RECORD command + target
  --do-rollback       / APG_APPLY_MODE=rollback     Print ROLLBACK command + target
  --do-apply          / APG_APPLY_MODE=apply        Verify APPROVAL REQUEST, APPLY, emit AUDIT
  --require-approval-ticket / APG_REQUIRE_APPROVAL_TICKET  Require a change ticket in --do-apply
  --enable-otel       / APG_ENABLE_OTEL       Emit OpenTelemetry traces (default: on in --serve)
  --serve             / APG_SERVE=1           Run as an A2A server (AgentCore mode) instead of CLI

Usage
-----
  # Local, print-only (no execution): "what would you apply, and is it safe?"
  python apg_apply_agent.py --secret-arn arn:... \
      --skills example_skills/aurora_remediation_approval_policy \
      --prompt "<diagnosis + CHANGE RECORD ...>" --non-interactive

  # Extract + print the CHANGE RECORD command/target (still no execution)
  python apg_apply_agent.py --do-mitigation --skills ... --prompt "<...>" --non-interactive

  # APPLY the change (requires a valid, recorded APPROVAL REQUEST in the prompt)
  python apg_apply_agent.py --do-apply --skills ... --prompt "<... APPROVAL REQUEST ...>" \
      --non-interactive

  # A2A server (what AgentCore Runtime launches)
  APG_SECRET_ARN=arn:... APG_SKILLS=... python apg_apply_agent.py --serve
"""

from __future__ import annotations

import argparse
import asyncio
import functools
import logging
import os
import re
import time
from collections.abc import AsyncIterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from strands import Agent, tool
from strands.models import BedrockModel
from strands.plugins import Plugin, hook
from strands.hooks import BeforeToolCallEvent
from strands.tools.executors import SequentialToolExecutor
from strands.types.exceptions import MaxTokensReachedException, ModelThrottledException

logger = logging.getLogger("apg_apply_agent")

# ======================================================================================
# Defaults -- every one is overridable via a CLI flag or an environment variable.
# ======================================================================================

DEFAULT_REGION = "us-west-2"
DEFAULT_MODEL_ID = "us.anthropic.claude-opus-5"
DEFAULT_LOG_LEVEL = "WARNING"
DEFAULT_AGENT_NAME = "apg_apply_agent"

# The A2A/AgentCore contract: serve on port 9000, host 0.0.0.0.
DEFAULT_PORT = 9000

# Boto retry config shared by every client.
_RETRY_CONFIG = BotoConfig(retries={"max_attempts": 4, "mode": "adaptive"})

# Bedrock model calls can take much longer than botocore's default 60s read timeout.
_DEFAULT_BEDROCK_READ_TIMEOUT = 300


def _env(name: str, default: str | None = None) -> str | None:
    """Read an APG_* environment variable, treating blank as unset."""
    value = os.environ.get(name, "")
    value = value.strip() if value else value
    return value or default


def _csv(value: str | None) -> tuple[str, ...]:
    """Parse a comma-separated string into a tuple of trimmed, non-empty items."""
    if not value:
        return ()
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _bedrock_config() -> BotoConfig:
    """Botocore config for the Bedrock model client: long read timeout + retries."""
    try:
        read_timeout = int(
            _env("APG_BEDROCK_READ_TIMEOUT", str(_DEFAULT_BEDROCK_READ_TIMEOUT))
            or _DEFAULT_BEDROCK_READ_TIMEOUT
        )
    except ValueError:
        read_timeout = _DEFAULT_BEDROCK_READ_TIMEOUT
    return BotoConfig(
        connect_timeout=10,
        read_timeout=read_timeout,
        retries={"max_attempts": 4, "mode": "adaptive"},
    )


# ======================================================================================
# Apply mode.
# ======================================================================================


class ApplyMode(str, Enum):
    """The four operating modes of the apply agent (see module docstring)."""

    DEFAULT = "default"       # print proposed command(s) + evaluation only; execute nothing
    MITIGATION = "mitigation"  # extract + print the CHANGE RECORD command + target
    ROLLBACK = "rollback"      # extract + print the ROLLBACK command + target
    APPLY = "apply"            # verify APPROVAL REQUEST, apply the change, emit AUDIT


# ======================================================================================
# Configuration.
# ======================================================================================


@dataclass(frozen=True)
class AgentConfig:
    """Everything the agent needs to run, resolved from flags/env once at startup."""

    region: str
    model_id: str
    db_instance_id: str | None
    secret_arn: str
    log_level: str
    databases: tuple[str, ...]
    cluster_id: str | None
    account_id: str | None
    skills: tuple[str, ...]
    enable_otel: bool
    agent_name: str
    print_queries: bool
    mode: ApplyMode
    require_approval_ticket: bool


def build_config(args: argparse.Namespace | None = None) -> AgentConfig:
    """Resolve configuration from CLI args (if given) then environment, then defaults.

    CLI flag wins over env var wins over the built-in default. This single resolver is used by
    all modes so parameters are supplied identically everywhere.
    """
    a = args or argparse.Namespace()

    def pick(attr: str, env_name: str, default: str | None = None) -> str | None:
        cli_value = getattr(a, attr, None)
        if cli_value:
            return str(cli_value).strip()
        return _env(env_name, default)

    region = pick("region", "APG_REGION", DEFAULT_REGION)
    model_id = pick("model_id", "APG_MODEL_ID", DEFAULT_MODEL_ID)
    db_instance_id = pick("db_instance_id", "APG_DB_INSTANCE_ID")
    secret_arn = pick("secret_arn", "APG_SECRET_ARN")
    log_level = pick("log_level", "APG_LOG_LEVEL", DEFAULT_LOG_LEVEL)
    cluster_id = pick("cluster_id", "APG_CLUSTER_ID")
    account_id = pick("account_id", "APG_ACCOUNT_ID")
    agent_name = pick("agent_name", "APG_AGENT_NAME", DEFAULT_AGENT_NAME)

    databases = _csv(getattr(a, "databases", None)) or _csv(_env("APG_DATABASES"))
    skills = _csv(getattr(a, "skills", None)) or _csv(_env("APG_SKILLS"))

    serve = bool(getattr(a, "serve", False)) or _env("APG_SERVE") in ("1", "true", "True")
    enable_otel_cli = getattr(a, "enable_otel", None)
    if enable_otel_cli is not None:
        enable_otel = bool(enable_otel_cli)
    else:
        enable_otel = _env("APG_ENABLE_OTEL", "1" if serve else "0") in ("1", "true", "True")

    print_queries_cli = getattr(a, "print_queries", None)
    if print_queries_cli is not None:
        print_queries = bool(print_queries_cli)
    else:
        print_queries = _env("APG_PRINT_QUERIES", "1") not in ("0", "false", "False")

    mode = _resolve_mode(a)

    require_ticket_cli = getattr(a, "require_approval_ticket", None)
    if require_ticket_cli is not None:
        require_approval_ticket = bool(require_ticket_cli)
    else:
        require_approval_ticket = _env("APG_REQUIRE_APPROVAL_TICKET", "1") not in (
            "0", "false", "False",
        )

    if not secret_arn:
        raise ValueError(
            "secret-arn is required (pass --secret-arn or set APG_SECRET_ARN). "
            "It is the Secrets Manager ARN with the shared DB user/password used to connect to "
            "any target database via the RDS Data API."
        )

    return AgentConfig(
        region=region or DEFAULT_REGION,
        model_id=model_id or DEFAULT_MODEL_ID,
        db_instance_id=db_instance_id or None,
        secret_arn=secret_arn,
        log_level=(log_level or DEFAULT_LOG_LEVEL).upper(),
        databases=databases,
        cluster_id=cluster_id,
        account_id=account_id,
        skills=skills,
        enable_otel=enable_otel,
        agent_name=agent_name or DEFAULT_AGENT_NAME,
        print_queries=print_queries,
        mode=mode,
        require_approval_ticket=require_approval_ticket,
    )


def _resolve_mode(a: argparse.Namespace) -> ApplyMode:
    """Resolve the operating mode from the mutually-exclusive CLI flags, then APG_APPLY_MODE.

    The three CLI flags (--do-mitigation / --do-rollback / --do-apply) are mutually exclusive;
    supplying more than one is an error. When none is given, fall back to APG_APPLY_MODE (env),
    else DEFAULT (print + evaluate only).
    """
    selected: list[ApplyMode] = []
    if getattr(a, "do_mitigation", False):
        selected.append(ApplyMode.MITIGATION)
    if getattr(a, "do_rollback", False):
        selected.append(ApplyMode.ROLLBACK)
    if getattr(a, "do_apply", False):
        selected.append(ApplyMode.APPLY)
    if len(selected) > 1:
        names = ", ".join(f"--do-{m.value}" for m in selected)
        raise ValueError(
            f"only one of --do-mitigation / --do-rollback / --do-apply may be given (got {names})."
        )
    if selected:
        return selected[0]

    env_mode = (_env("APG_APPLY_MODE", "") or "").lower()
    if env_mode in ("mitigation", "mitigate"):
        return ApplyMode.MITIGATION
    if env_mode in ("rollback", "roll-back"):
        return ApplyMode.ROLLBACK
    if env_mode in ("apply", "do-apply"):
        return ApplyMode.APPLY
    if env_mode in ("", "default", "print", "evaluate", "eval"):
        return ApplyMode.DEFAULT
    raise ValueError(
        f"APG_APPLY_MODE={env_mode!r} is not recognized. Use one of: default, mitigation, "
        "rollback, apply."
    )


# ======================================================================================
# Resolved target -- the single database a change is applied to.
# ======================================================================================


@dataclass(frozen=True)
class ResolvedTarget:
    """A resolved Aurora PostgreSQL target after one-shot resolution against the RDS APIs."""

    region: str
    account_id: str
    instance_resource_id: str  # db-... DbiResourceId
    instance_name: str  # DBInstanceIdentifier
    engine: str
    engine_version: str
    cluster_resource_id: str  # cluster-... DbClusterResourceId
    cluster_name: str  # DBClusterIdentifier
    cluster_arn: str  # DBClusterArn (Data API resourceArn)
    secret_arn: str
    logical_databases: tuple[str, ...]


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize to UTC."""
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


# ======================================================================================
# Self-contained AWS client wrappers (resolution + Data API execution).
# ======================================================================================


class AwsClients:
    """Holds boto3 clients for the target region and the operations on them.

    Read-only for resolution (describe_*). WRITE-CAPABLE only via ``execute_write_sql`` which is
    called EXCLUSIVELY from apply mode after the approval gate has passed.
    """

    def __init__(self, session: boto3.Session, region: str) -> None:
        self._region = region
        self._rds = session.client("rds", region_name=region, config=_RETRY_CONFIG)
        self._rds_data = session.client("rds-data", region_name=region, config=_RETRY_CONFIG)
        self._session = session

    @property
    def region(self) -> str:
        return self._region

    # --- Flexible resolution by friendly name OR resource id --------------------------

    @staticmethod
    def _account_id_from_arn(arn: str | None) -> str | None:
        if not arn:
            return None
        parts = arn.split(":")
        return parts[4] if len(parts) > 4 else None

    def _try_describe_instance_by_identifier(self, instance_identifier: str) -> dict[str, Any] | None:
        try:
            resp = self._rds.describe_db_instances(DBInstanceIdentifier=instance_identifier)
        except self._rds.exceptions.DBInstanceNotFoundFault:
            return None
        instances = resp.get("DBInstances", [])
        return instances[0] if instances else None

    def _try_describe_instance_by_resource_id(self, resource_id: str) -> dict[str, Any] | None:
        resp = self._rds.describe_db_instances(
            Filters=[{"Name": "dbi-resource-id", "Values": [resource_id]}]
        )
        instances = resp.get("DBInstances", [])
        return instances[0] if instances else None

    def _try_describe_cluster_by_identifier(self, cluster_identifier: str) -> dict[str, Any] | None:
        try:
            resp = self._rds.describe_db_clusters(DBClusterIdentifier=cluster_identifier)
        except self._rds.exceptions.DBClusterNotFoundFault:
            return None
        clusters = resp.get("DBClusters", [])
        return clusters[0] if clusters else None

    def _try_describe_cluster_by_resource_id(self, resource_id: str) -> dict[str, Any] | None:
        resp = self._rds.describe_db_clusters(
            Filters=[{"Name": "db-cluster-resource-id", "Values": [resource_id]}]
        )
        clusters = resp.get("DBClusters", [])
        return clusters[0] if clusters else None

    def _writer_instance_for_cluster(self, cluster: dict[str, Any]) -> dict[str, Any] | None:
        members = cluster.get("DBClusterMembers", []) or []
        writer_id = next(
            (m.get("DBInstanceIdentifier") for m in members if m.get("IsClusterWriter")),
            None,
        )
        if writer_id is None and members:
            writer_id = members[0].get("DBInstanceIdentifier")
        if not writer_id:
            return None
        return self._try_describe_instance_by_identifier(writer_id)

    def resolve_target_flexible(
        self,
        database_identifier: str,
        secret_arn: str,
        logical_databases: tuple[str, ...],
        *,
        account_id: str | None = None,
    ) -> ResolvedTarget:
        """Resolve a caller-named database into a ResolvedTarget, trying multiple identifier forms.

        ``database_identifier`` may be a DbiResourceId (``db-...``), a DbClusterResourceId
        (``cluster-...``), a DBInstanceIdentifier (friendly instance name), or a
        DBClusterIdentifier (friendly cluster name). Raises a clear ValueError naming the
        identifier and region when nothing matches.
        """
        ident = database_identifier.strip()
        instance: dict[str, Any] | None = None
        cluster: dict[str, Any] | None = None

        if ident.startswith("db-"):
            instance = self._try_describe_instance_by_resource_id(ident)
            if instance is None:
                instance = self._try_describe_instance_by_identifier(ident)
        elif ident.startswith("cluster-"):
            cluster = self._try_describe_cluster_by_resource_id(ident)
            if cluster is None:
                cluster = self._try_describe_cluster_by_identifier(ident)
        else:
            instance = self._try_describe_instance_by_identifier(ident)
            if instance is None:
                cluster = self._try_describe_cluster_by_identifier(ident)
            if instance is None and cluster is None:
                instance = self._try_describe_instance_by_resource_id(ident)
                if instance is None:
                    cluster = self._try_describe_cluster_by_resource_id(ident)

        if instance is not None and cluster is None:
            cluster_identifier = instance.get("DBClusterIdentifier")
            if not cluster_identifier:
                raise ValueError(
                    f"Database {ident!r} resolves to instance "
                    f"{instance.get('DBInstanceIdentifier')!r}, which is not part of an Aurora "
                    f"cluster in region {self._region}. This agent targets Aurora PostgreSQL "
                    "clusters."
                )
            cluster = self._try_describe_cluster_by_identifier(cluster_identifier)
        elif cluster is not None and instance is None:
            instance = self._writer_instance_for_cluster(cluster)

        if instance is None or cluster is None:
            raise ValueError(
                f"No Aurora PostgreSQL database named {database_identifier!r} found in region "
                f"{self._region}. Checked Db instance id (db-...), cluster id (cluster-...), "
                "DBInstanceIdentifier, and DBClusterIdentifier. Verify the name and region "
                "(the database may be in a different region or account)."
            )

        engine = instance.get("Engine", "") or cluster.get("Engine", "")
        if engine and "postgres" not in engine.lower():
            raise ValueError(
                f"Database {database_identifier!r} in region {self._region} uses engine "
                f"{engine!r}, but this agent only supports Aurora PostgreSQL."
            )

        resolved_account = account_id or self._account_id_from_arn(cluster.get("DBClusterArn"))
        return ResolvedTarget(
            region=self._region,
            account_id=resolved_account or "",
            instance_resource_id=instance["DbiResourceId"],
            instance_name=instance["DBInstanceIdentifier"],
            engine=engine,
            engine_version=instance.get("EngineVersion", "") or cluster.get("EngineVersion", ""),
            cluster_resource_id=cluster.get("DbClusterResourceId", ""),
            cluster_name=cluster["DBClusterIdentifier"],
            cluster_arn=cluster["DBClusterArn"],
            secret_arn=secret_arn,
            logical_databases=logical_databases,
        )

    # --- RDS Data API (write-capable; APPLY MODE ONLY) --------------------------------

    def execute_write_sql(
        self,
        cluster_arn: str,
        secret_arn: str,
        database: str,
        sql: str,
    ) -> dict[str, Any]:
        """Execute a single SQL statement against the target database (a real, committed change).

        This is the ONLY write path in the agent and is called EXCLUSIVELY from apply mode after
        the approval gate passes. It runs the statement in a transaction and commits it; on any
        failure it rolls back and re-raises.

        Returns a small execution summary: number of records/rows affected and generated fields.
        """
        if not sql or not sql.strip():
            raise ValueError("SQL statement cannot be empty.")

        # Some remediation DDL cannot run inside a transaction block (notably
        # ``CREATE INDEX CONCURRENTLY`` / ``DROP INDEX CONCURRENTLY``). For those, execute the
        # statement WITHOUT wrapping it in an explicit transaction.
        if _is_non_transactional_ddl(sql):
            resp = self._rds_data.execute_statement(
                resourceArn=cluster_arn,
                secretArn=secret_arn,
                database=database,
                sql=sql,
            )
            return {
                "records_updated": resp.get("numberOfRecordsUpdated", 0),
                "generated_fields": resp.get("generatedFields", []),
                "transactional": False,
            }

        transaction_id = self._rds_data.begin_transaction(
            resourceArn=cluster_arn, secretArn=secret_arn, database=database
        )["transactionId"]
        try:
            resp = self._rds_data.execute_statement(
                resourceArn=cluster_arn,
                secretArn=secret_arn,
                database=database,
                transactionId=transaction_id,
                sql=sql,
            )
            self._rds_data.commit_transaction(
                resourceArn=cluster_arn, secretArn=secret_arn, transactionId=transaction_id
            )
            return {
                "records_updated": resp.get("numberOfRecordsUpdated", 0),
                "generated_fields": resp.get("generatedFields", []),
                "transactional": True,
            }
        except Exception:
            try:
                self._rds_data.rollback_transaction(
                    resourceArn=cluster_arn, secretArn=secret_arn, transactionId=transaction_id
                )
            except Exception:
                logger.warning("rollback_transaction failed", exc_info=True)
            raise


# PostgreSQL statements that cannot run inside a transaction block.
_NON_TRANSACTIONAL_DDL = re.compile(
    r"^\s*(?:create|drop)\s+index\s+concurrently\b",
    re.IGNORECASE,
)


def _is_non_transactional_ddl(sql: str) -> bool:
    """True for statements that must run outside an explicit transaction (CONCURRENTLY index)."""
    return bool(_NON_TRANSACTIONAL_DDL.match(sql or ""))


# ======================================================================================
# Per-request target resolution -- the database is chosen PER QUESTION.
# ======================================================================================


class TargetResolver:
    """Resolves the database the caller named (per request) into a ResolvedTarget.

    Mirrors the investigation agent's resolver: one shared Secrets Manager secret across
    instances, per-region client + target caching, and a default database/region fallback when
    the request names none.
    """

    def __init__(
        self,
        session: boto3.Session,
        *,
        default_region: str,
        secret_arn: str,
        default_database_id: str | None,
        logical_databases: tuple[str, ...],
        account_id: str | None,
    ) -> None:
        self._session = session
        self._default_region = default_region
        self._secret_arn = secret_arn
        self._default_database_id = default_database_id
        self._logical_databases = logical_databases
        self._account_id = account_id
        self._clients_by_region: dict[str, AwsClients] = {}
        self._target_cache: dict[tuple[str, str], ResolvedTarget] = {}

    def clients_for(self, region: str | None = None) -> AwsClients:
        r = (region or self._default_region).strip() or self._default_region
        clients = self._clients_by_region.get(r)
        if clients is None:
            clients = AwsClients(self._session, r)
            self._clients_by_region[r] = clients
        return clients

    def resolve(
        self, database_identifier: str | None = None, region: str | None = None
    ) -> ResolvedTarget:
        r = (region or self._default_region).strip() or self._default_region
        ident = (database_identifier or "").strip() or (self._default_database_id or "")
        if not ident:
            raise ValueError(
                "No database was named and no default database is configured (set "
                "--db-instance-id / APG_DB_INSTANCE_ID, or name a target instance in the "
                "CHANGE RECORD / ROLLBACK / APPROVAL REQUEST)."
            )
        key = (ident, r)
        cached = self._target_cache.get(key)
        if cached is not None:
            return cached
        target = self.clients_for(r).resolve_target_flexible(
            ident,
            self._secret_arn,
            self._logical_databases,
            account_id=self._account_id,
        )
        self._target_cache[key] = target
        return target


# ======================================================================================
# Governance-block parsing -- CHANGE RECORD / ROLLBACK / APPROVAL REQUEST.
# ======================================================================================
#
# The block FORMATS come from the loaded skill (aurora_remediation_approval_policy). We parse the
# blocks defensively (line-oriented "- key: value" pairs, tolerant of markdown fences and heading
# levels) rather than depending on an exact template, so a reasonably-formatted block still
# yields action/target/approval fields.

# One heading per governance block. Matches an optional markdown heading prefix and code-fence.
_BLOCK_HEADINGS = ("CHANGE RECORD", "ROLLBACK", "APPROVAL REQUEST", "AUDIT RECORD")
_BLOCK_HEADING_RE = re.compile(
    r"(?im)^\s*`{0,3}\s*#{0,6}\s*(CHANGE\s+RECORD|ROLLBACK|APPROVAL\s+REQUEST|AUDIT\s+RECORD)\b.*$"
)
# A change ticket like MCM-12345 (>=4 digits).
_TICKET_RE = re.compile(r"\bMCM-\d{4,}\b", re.IGNORECASE)
# "approved by: alias@ at 2026-09-16 03:00:02 UTC" -- accept an alias and a timestamp-ish tail.
_APPROVED_BY_RE = re.compile(
    r"(?i)approved\s*by\s*:?\s*(?P<who>[^\s,]+@?\w*)\s+at\s+(?P<when>.+?)\s*$"
)


@dataclass
class GovernanceBlock:
    """A parsed governance block (CHANGE RECORD / ROLLBACK / APPROVAL REQUEST / AUDIT RECORD)."""

    kind: str  # normalized heading, e.g. "CHANGE RECORD"
    raw: str  # the block text verbatim (heading + body)
    fields: dict[str, str] = field(default_factory=dict)  # parsed "- key: value" pairs

    # Convenience accessors -----------------------------------------------------------
    @property
    def action(self) -> str | None:
        return self.fields.get("action")

    @property
    def target_raw(self) -> str | None:
        return self.fields.get("target")

    @property
    def approval(self) -> str | None:
        return self.fields.get("approval")


def _normalize_heading(h: str) -> str:
    return re.sub(r"\s+", " ", h.strip().upper())


def _parse_block_fields(body: str) -> dict[str, str]:
    """Parse the ``- key: value`` (or ``key: value``) lines of a governance block body."""
    fields: dict[str, str] = {}
    for raw in body.splitlines():
        line = raw.strip().lstrip("-*").strip()
        if not line or line.startswith("#") or line in ("```", "~~~"):
            continue
        if ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip()
        if key and value and key not in fields:
            fields[key] = value
    return fields


def extract_governance_blocks(text: str) -> list[GovernanceBlock]:
    """Extract every governance block from ``text`` (the model's answer / the user's prompt).

    A block starts at its heading line and runs until the next governance heading or end of text.
    Returns them in order. Duplicate headings (e.g. a CHANGE RECORD echoed inside an AUDIT RECORD)
    are all returned; callers pick the relevant one.
    """
    if not text:
        return []
    matches = list(_BLOCK_HEADING_RE.finditer(text))
    if not matches:
        return []
    blocks: list[GovernanceBlock] = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        raw = text[start:end].strip()
        heading = _normalize_heading(m.group(1))
        # Body is everything after the heading line.
        body = raw.split("\n", 1)[1] if "\n" in raw else ""
        blocks.append(GovernanceBlock(kind=heading, raw=raw, fields=_parse_block_fields(body)))
    return blocks


def find_block(blocks: list[GovernanceBlock], kind: str) -> GovernanceBlock | None:
    """Return the FIRST standalone block of ``kind`` that is NOT nested inside an AUDIT RECORD.

    The skill's AUDIT RECORD re-embeds CHANGE RECORD/ROLLBACK; we want the standalone one. Since
    blocks are ordered and AUDIT RECORD is emitted last, the first match is the standalone block.
    """
    want = _normalize_heading(kind)
    for b in blocks:
        if b.kind == want:
            return b
    return None


@dataclass
class TargetSpec:
    """The target parsed out of a governance block's ``target:`` line."""

    environment: str | None = None
    region: str | None = None
    instance: str | None = None
    database: str | None = None
    raw: str = ""


def parse_target_spec(target_raw: str | None) -> TargetSpec:
    """Parse a ``target`` line like ``Type: PRODUCTION Region: us-west-2 Instance: apg17a Database: c1``.

    Tolerant of ordering and of the ``Type:``/``Environment:`` synonyms. Missing keys stay None.
    """
    spec = TargetSpec(raw=(target_raw or "").strip())
    if not target_raw:
        return spec
    # Capture each "Key: value" token; a value runs until the next known key or end.
    keys = r"(?:Type|Environment|Env|Region|Instance|Cluster|Database|Db)"
    for m in re.finditer(
        rf"(?i)\b(?P<k>{keys})\s*:\s*(?P<v>.+?)(?=\s+\b{keys}\s*:|$)", target_raw
    ):
        k = m.group("k").lower()
        v = m.group("v").strip()
        if k in ("type", "environment", "env"):
            spec.environment = v
        elif k == "region":
            spec.region = v
        elif k in ("instance", "cluster"):
            spec.instance = v
        elif k in ("database", "db"):
            spec.database = v
    return spec


# ======================================================================================
# Skills guard -- the loaded skills MUST define the governance block formats.
# ======================================================================================
#
# Per the requirement: if NONE of the loaded skills describe CHANGE RECORD / ROLLBACK /
# APPROVAL REQUEST formats and instructions, the agent must emit an error, ask to add such a
# skill, and STOP. We detect this by scanning the assembled skills text for those headings.

_REQUIRED_GOVERNANCE_TERMS = ("CHANGE RECORD", "ROLLBACK", "APPROVAL REQUEST")


class MissingGovernanceSkillError(RuntimeError):
    """Raised when no loaded skill defines the CHANGE RECORD/ROLLBACK/APPROVAL REQUEST formats."""


def _governance_terms_present(skills_text: str) -> set[str]:
    """Return the set of required governance terms found in the assembled skills text."""
    if not skills_text:
        return set()
    upper = skills_text.upper()
    return {term for term in _REQUIRED_GOVERNANCE_TERMS if term in upper}


def assert_governance_skill_present(skills_text: str) -> None:
    """Guard: raise MissingGovernanceSkillError unless the skills define the governance formats.

    Requires ALL THREE of CHANGE RECORD, ROLLBACK, and APPROVAL REQUEST to be described by the
    loaded skills -- the apply agent cannot mitigate, roll back, OR apply without all three
    formats. The error message tells the operator exactly what to add.
    """
    found = _governance_terms_present(skills_text)
    missing = [t for t in _REQUIRED_GOVERNANCE_TERMS if t not in found]
    if missing:
        raise MissingGovernanceSkillError(
            "ERROR: the loaded agentic skills do not define the required governance formats: "
            f"missing {', '.join(missing)}.\n"
            "The apply agent cannot extract or apply a change without a skill that defines the "
            "CHANGE RECORD, ROLLBACK, and APPROVAL REQUEST formats and instructions.\n"
            "ACTION REQUIRED: add a governance skill (for example "
            "'example_skills/aurora_remediation_approval_policy') to --skills / APG_SKILLS and "
            "re-run. Stopping."
        )


# ======================================================================================
# Query printing -- echo each proposed/executed statement and its parameters to stdout.
# ======================================================================================

_PRINT_QUERIES = True


def set_print_queries(enabled: bool) -> None:
    global _PRINT_QUERIES
    _PRINT_QUERIES = enabled


_current_tool_number: ContextVar[int] = ContextVar("current_tool_number", default=0)


class ToolSequencePlugin(Plugin):
    """Numbers tool executions in order so each banner matches Strands' ``Tool #N:`` line."""

    name = "tool-sequence"

    def __init__(self) -> None:
        self._count = 0
        super().__init__()

    @hook  # type: ignore[call-overload]
    def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        self._count += 1
        _current_tool_number.set(self._count)


def _tool_tag(tool_name: str) -> str:
    number = _current_tool_number.get()
    return f"{tool_name} [tool #{number}]" if number else tool_name


def _print_call(tool_name: str, *, query: str | None = None, **params: Any) -> None:
    """Print a tool invocation: the query (if any) and its resolved parameters."""
    if not _PRINT_QUERIES:
        return
    print(f"\n\u2192 {_tool_tag(tool_name)}")
    if query is not None:
        indented = "\n".join(f"    {line}" for line in query.strip().splitlines())
        print(f"  query:\n{indented}")
    for name, value in params.items():
        if value is None:
            continue
        if isinstance(value, datetime):
            value = value.isoformat()
        print(f"  {name}: {value}")


# ======================================================================================
# The single gated-execution tool.
# ======================================================================================


def _evaluate_statement(sql: str) -> dict[str, Any]:
    """Sanity-check + classify a SQL statement, returning an evaluation dict (no execution).

    This is the "evaluation" the agent prints in every mode. It is a lightweight, defensive
    classifier -- NOT a SQL parser -- covering: emptiness, statement kind, whether it is a
    read-only diagnostic (which does not need the apply gate), whether it is a non-transactional
    CONCURRENTLY DDL, and obviously-dangerous verbs (DROP/TRUNCATE/DELETE-without-WHERE) that
    warrant extra scrutiny.
    """
    stripped = (sql or "").strip().rstrip(";").strip()
    evaluation: dict[str, Any] = {"statement": stripped}
    if not stripped:
        evaluation.update(ok=False, reason="empty statement", kind="none")
        return evaluation

    lowered = stripped.lower()
    first_word = lowered.split(None, 1)[0] if lowered.split() else ""
    evaluation["kind"] = first_word.upper()
    evaluation["read_only"] = first_word in ("select", "with", "explain", "show")
    evaluation["non_transactional"] = _is_non_transactional_ddl(stripped)

    warnings: list[str] = []
    if re.match(r"(?is)^\s*drop\b", stripped):
        warnings.append("DROP is destructive and typically has no clean rollback.")
    if re.match(r"(?is)^\s*truncate\b", stripped):
        warnings.append("TRUNCATE is destructive and not transaction-safe to undo.")
    if re.match(r"(?is)^\s*delete\b", stripped) and " where " not in lowered:
        warnings.append("DELETE without a WHERE clause affects every row.")
    if re.match(r"(?is)^\s*update\b", stripped) and " where " not in lowered:
        warnings.append("UPDATE without a WHERE clause affects every row.")
    if "vacuum full" in lowered:
        warnings.append("VACUUM FULL takes an ACCESS EXCLUSIVE lock and rewrites the table.")
    evaluation["warnings"] = warnings
    evaluation["ok"] = True
    return evaluation


def build_tools(resolver: TargetResolver, mode: ApplyMode, require_approval_ticket: bool) -> list[Any]:
    """Build the SINGLE ``execute_gated_query`` tool, closed over the resolver + mode.

    Behavior by mode is enforced HERE (not just in the prompt), so the tool is the real gate:

      * DEFAULT     -- never executes; returns the evaluation + "would run" description.
      * MITIGATION  -- never executes; returns the command + target the model lifted from the
                       CHANGE RECORD (the model passes ``change_record`` text).
      * ROLLBACK    -- never executes; same for the ROLLBACK block.
      * APPLY       -- verifies the APPROVAL REQUEST (present, correctly formatted, matching
                       target, ticket + approver when required), then EXECUTES and returns an
                       AUDIT summary. Any gate failure returns an error dict and executes nothing.
    """

    _TARGET_ARGS_DOC = (
        "        database_identifier: Which Aurora PostgreSQL database to apply against -- the "
        "instance\n"
        "            name, cluster name, DbiResourceId (db-...), or cluster id (cluster-...). "
        "Prefer the\n"
        "            Instance named in the CHANGE RECORD / APPROVAL REQUEST target. Omit to use "
        "the default.\n"
        "        region: AWS region the database is in (e.g. \"us-west-2\"). Omit to use the "
        "default region.\n"
    )

    def _resolve(
        database_identifier: str | None, region: str | None
    ) -> tuple[ResolvedTarget, AwsClients]:
        target = resolver.resolve(database_identifier, region)
        clients = resolver.clients_for(region or target.region)
        return target, clients

    @tool
    def execute_gated_query(
        sql: str,
        database: str,
        change_record: str | None = None,
        rollback_record: str | None = None,
        approval_request: str | None = None,
        database_identifier: str | None = None,
        region: str | None = None,
    ) -> dict[str, Any]:
        """Evaluate and (only in apply mode, only when approved) EXECUTE one SQL change.

        This is the agent's SINGLE tool. What it does depends on the agent's mode:

        - DEFAULT (print/evaluate only): returns an evaluation of ``sql`` and the target it WOULD
          run against. Executes nothing. Use this to show the operator the proposed command.
        - MITIGATION: pass the CHANGE RECORD block text as ``change_record``. Returns the exact
          command + target extracted from it (or an error if it is missing/malformed). Executes
          nothing.
        - ROLLBACK: pass the ROLLBACK block text as ``rollback_record``. Returns the exact inverse
          command + target extracted from it (or an error). Executes nothing.
        - APPLY: pass the APPROVAL REQUEST block text as ``approval_request`` (and the matching
          CHANGE RECORD as ``change_record``). The tool verifies the approval is present, correctly
          formatted, targets the same instance, and (when required) carries a change ticket and an
          approver. Only then does it CONNECT and EXECUTE the change, returning an AUDIT summary.
          Any gate failure returns an error and executes nothing.

        Args:
            sql: The exact SQL statement to evaluate / apply (the CHANGE RECORD or ROLLBACK
                ``action``).
            database: The logical PostgreSQL database on the cluster to run against.
            change_record: The full CHANGE RECORD block text (required in MITIGATION; recommended
                in APPLY so the applied command can be cross-checked).
            rollback_record: The full ROLLBACK block text (required in ROLLBACK mode).
            approval_request: The full APPROVAL REQUEST block text (required in APPLY mode).
""" + _TARGET_ARGS_DOC + """
        Returns:
            A dict describing the outcome: the mode, the evaluation, the extracted command/target,
            and -- in apply mode on success -- an ``applied: true`` flag plus an ``audit`` block;
            or ``error`` with a human-readable message when a gate fails.
        """
        evaluation = _evaluate_statement(sql)

        # Resolve the target (best-effort; failure becomes an error result, not an exception, so
        # the model can relay it).
        target: ResolvedTarget | None = None
        target_error: str | None = None
        try:
            target, clients = _resolve(database_identifier, region)
        except Exception as exc:  # noqa: BLE001 - surfaced to the model as an error result
            target_error = str(exc)
            clients = None  # type: ignore[assignment]

        target_summary = (
            {
                "instance": target.instance_name,
                "cluster": target.cluster_name,
                "region": target.region,
                "database": database,
            }
            if target is not None
            else None
        )

        # ---- DEFAULT: print + evaluate only -----------------------------------------
        if mode is ApplyMode.DEFAULT:
            _print_call(
                "execute_gated_query",
                query=sql,
                mode="default (print/evaluate only -- NOT executed)",
                target=target_summary or target_error,
                evaluation=evaluation,
            )
            return {
                "mode": "default",
                "executed": False,
                "would_run": {"sql": sql, "target": target_summary},
                "evaluation": evaluation,
                "target_error": target_error,
                "note": "Default mode: nothing is executed. Re-run with --do-apply and a valid "
                "APPROVAL REQUEST to apply.",
            }

        # ---- MITIGATION: extract + print the CHANGE RECORD command + target ----------
        if mode is ApplyMode.MITIGATION:
            return _extract_and_print(
                "mitigation", "CHANGE RECORD", change_record, sql, target_summary, target_error,
            )

        # ---- ROLLBACK: extract + print the ROLLBACK command + target -----------------
        if mode is ApplyMode.ROLLBACK:
            return _extract_and_print(
                "rollback", "ROLLBACK", rollback_record, sql, target_summary, target_error,
            )

        # ---- APPLY: verify APPROVAL REQUEST, then execute ----------------------------
        # (mode is ApplyMode.APPLY)
        gate = _verify_approval(
            approval_request=approval_request,
            change_record=change_record,
            sql=sql,
            target=target,
            target_error=target_error,
            require_ticket=require_approval_ticket,
        )
        if not gate["approved"]:
            _print_call(
                "execute_gated_query",
                query=sql,
                mode="apply -- BLOCKED",
                target=target_summary or target_error,
                error=gate["error"],
            )
            return {
                "mode": "apply",
                "executed": False,
                "error": gate["error"],
                "evaluation": evaluation,
                "target": target_summary,
            }

        # Approved: execute.
        _print_call(
            "execute_gated_query",
            query=sql,
            mode="apply -- APPROVED, EXECUTING",
            target=target_summary,
            approval=gate["summary"],
        )
        try:
            result = clients.execute_write_sql(  # type: ignore[union-attr]
                target.cluster_arn, target.secret_arn, database, sql  # type: ignore[union-attr]
            )
        except Exception as exc:  # noqa: BLE001 - execution failure -> error result + audit
            audit = _build_audit(
                sql=sql, target=target, database=database, approval=gate["summary"],
                outcome="FAILURE", detail=str(exc),
            )
            emit_audit_record(audit)
            return {
                "mode": "apply",
                "executed": False,
                "error": f"execution failed: {exc}",
                "evaluation": evaluation,
                "target": target_summary,
                "audit": audit,
            }

        audit = _build_audit(
            sql=sql, target=target, database=database, approval=gate["summary"],
            outcome="SUCCESS", detail=f"records_updated={result.get('records_updated', 0)}",
        )
        emit_audit_record(audit)
        return {
            "mode": "apply",
            "executed": True,
            "applied": True,
            "result": result,
            "evaluation": evaluation,
            "target": target_summary,
            "audit": audit,
        }

    return [execute_gated_query]


def _extract_and_print(
    mode_name: str,
    block_kind: str,
    block_text: str | None,
    sql: str,
    target_summary: dict[str, Any] | None,
    target_error: str | None,
) -> dict[str, Any]:
    """Shared MITIGATION/ROLLBACK path: parse the block, print command+target or an error."""
    if not block_text or not block_text.strip():
        error = (
            f"{block_kind} is missing. In {mode_name} mode you must provide the {block_kind} "
            f"block (as produced by the governance skill) so the command and target can be "
            f"extracted."
        )
        _print_call("execute_gated_query", mode=mode_name, error=error)
        return {"mode": mode_name, "executed": False, "error": error}

    blocks = extract_governance_blocks(block_text)
    block = find_block(blocks, block_kind)
    if block is None:
        error = (
            f"No well-formed {block_kind} block found. Expected a block beginning with "
            f"'{block_kind}' and containing at least '- action:' and '- target:' lines "
            f"(see the aurora_remediation_approval_policy skill)."
        )
        _print_call("execute_gated_query", mode=mode_name, error=error)
        return {"mode": mode_name, "executed": False, "error": error}

    action = block.action or sql
    spec = parse_target_spec(block.target_raw)
    missing = []
    if not block.action:
        missing.append("action")
    if not block.target_raw:
        missing.append("target")
    if missing:
        error = (
            f"{block_kind} is malformed: missing {', '.join(missing)}. A {block_kind} needs a "
            f"'- action:' (the exact statement) and a '- target:' (Type/Region/Instance/Database)."
        )
        _print_call("execute_gated_query", mode=mode_name, error=error, block=block.raw)
        return {"mode": mode_name, "executed": False, "error": error, "block": block.raw}

    command_target = {
        "environment": spec.environment,
        "region": spec.region,
        "instance": spec.instance,
        "database": spec.database,
        "raw": spec.raw,
    }
    _print_call(
        "execute_gated_query",
        query=action,
        mode=f"{mode_name} (extracted from {block_kind}; NOT executed)",
        to_be_executed=action,
        target=command_target,
    )
    return {
        "mode": mode_name,
        "executed": False,
        "to_be_executed": action,
        "target": command_target,
        "evaluation": _evaluate_statement(action),
        "note": f"{mode_name} mode prints the {block_kind} command + target only. Use --do-apply "
        f"with a valid APPROVAL REQUEST to actually apply.",
    }


def _verify_approval(
    *,
    approval_request: str | None,
    change_record: str | None,
    sql: str,
    target: ResolvedTarget | None,
    target_error: str | None,
    require_ticket: bool,
) -> dict[str, Any]:
    """Verify the APPROVAL REQUEST gate for apply mode. Returns {approved, error, summary}.

    Checks, in order:
      1. The target resolved (we cannot apply to a database we cannot find).
      2. An APPROVAL REQUEST block is present and parseable.
      3. It carries a target; that target's Instance matches the resolved instance.
      4. When ``require_ticket``: a change ticket (MCM-####) is present.
      5. An approver + timestamp is recorded ("approved by: … at …").
    """
    if target is None:
        return {"approved": False, "error": f"cannot resolve target database: {target_error}",
                "summary": None}

    if not approval_request or not approval_request.strip():
        return {
            "approved": False,
            "error": "APPROVAL REQUEST is missing. Apply mode requires a recorded APPROVAL "
            "REQUEST block (see the aurora_remediation_approval_policy skill) with the target, "
            "change ticket, and approver.",
            "summary": None,
        }

    blocks = extract_governance_blocks(approval_request)
    block = find_block(blocks, "APPROVAL REQUEST")
    if block is None:
        return {
            "approved": False,
            "error": "No well-formed APPROVAL REQUEST block found. Expected a block beginning "
            "with 'APPROVAL REQUEST' and listing the target, approval ticket, and 'approved by'.",
            "summary": None,
        }

    # Target match: the approval must be for the instance we are about to change.
    spec = parse_target_spec(block.target_raw)
    if not spec.instance:
        return {
            "approved": False,
            "error": "APPROVAL REQUEST has no target Instance. It must name the instance being "
            "changed (e.g. 'target: Type: PRODUCTION Region: us-west-2 Instance: apg17a "
            "Database: c1').",
            "summary": None,
        }
    if not _instance_matches(spec.instance, target):
        return {
            "approved": False,
            "error": f"APPROVAL REQUEST target instance {spec.instance!r} does not match the "
            f"resolved target instance {target.instance_name!r} (cluster {target.cluster_name!r}). "
            "Refusing to apply an approval to a different database.",
            "summary": None,
        }

    # Change ticket.
    full_text = block.raw
    ticket_match = _TICKET_RE.search(full_text)
    if require_ticket and not ticket_match:
        return {
            "approved": False,
            "error": "APPROVAL REQUEST has no change ticket (expected an MCM-#### id). A change "
            "ticket is required to apply. Set --require-approval-ticket=0 / "
            "APG_REQUIRE_APPROVAL_TICKET=0 to relax this only in non-production.",
            "summary": None,
        }

    # Approver + timestamp.
    approved_by = _APPROVED_BY_RE.search(full_text)
    if not approved_by:
        return {
            "approved": False,
            "error": "APPROVAL REQUEST is not recorded as approved. Expected an 'approved by: "
            "<alias> at <timestamp>' line proving a human recorded the approval.",
            "summary": None,
        }

    summary = {
        "id": block.fields.get("id"),
        "type": block.fields.get("type"),
        "target_instance": spec.instance,
        "ticket": ticket_match.group(0) if ticket_match else None,
        "approved_by": approved_by.group("who"),
        "approved_at": approved_by.group("when").strip(),
    }
    return {"approved": True, "error": None, "summary": summary}


def _instance_matches(spec_instance: str, target: ResolvedTarget) -> bool:
    """True if the approval's target instance names the resolved instance or cluster."""
    s = spec_instance.strip().lower()
    return s in (
        target.instance_name.lower(),
        target.instance_resource_id.lower(),
        target.cluster_name.lower(),
        target.cluster_resource_id.lower(),
    )


# ======================================================================================
# Audit record -- the durable trail emitted after an apply attempt.
# ======================================================================================

_AUDIT_LOG_MARKER = "AUDIT_RECORD"
audit_logger = logging.getLogger("apg_apply_agent.audit")


def _build_audit(
    *,
    sql: str,
    target: ResolvedTarget | None,
    database: str,
    approval: dict[str, Any] | None,
    outcome: str,
    detail: str,
) -> dict[str, Any]:
    """Assemble the structured AUDIT record for an apply attempt (success or failure)."""
    return {
        "kind": "AUDIT RECORD",
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "outcome": outcome,  # SUCCESS | FAILURE
        "action": sql,
        "target": {
            "instance": target.instance_name if target else None,
            "cluster": target.cluster_name if target else None,
            "region": target.region if target else None,
            "database": database,
        },
        "approval": approval,
        "detail": detail,
    }


def _audit_log_location() -> str:
    """Best-effort human-readable name of WHERE the audit records are written."""
    override = os.environ.get("APG_AUDIT_LOG_GROUP")
    if override:
        return f"CloudWatch Logs group {override}"
    for var in (
        "BEDROCK_AGENTCORE_RUNTIME_ID",
        "AGENT_RUNTIME_ID",
        "BEDROCK_AGENTCORE_AGENT_RUNTIME_ARN",
        "AGENT_RUNTIME_ARN",
        "AWS_BEDROCK_AGENTCORE_RUNTIME_ARN",
    ):
        val = os.environ.get(var)
        if val:
            runtime_id = val.rsplit("/", 1)[-1] if "/" in val else val
            if runtime_id:
                return (
                    "CloudWatch Logs group "
                    f"/aws/bedrock-agentcore/runtimes/{runtime_id}-DEFAULT"
                )
    if _env("APG_SERVE") in ("1", "true", "True"):
        return "CloudWatch Logs group /aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT"
    return "local stdout / process logs"


def emit_audit_record(audit: dict[str, Any]) -> None:
    """Emit the AUDIT record as one INFO log line under the greppable AUDIT_RECORD marker.

    Pinned to INFO (see main()), so it is never suppressed by APG_LOG_LEVEL. On AgentCore it
    lands in the runtime's CloudWatch log group; locally it prints via the logging handler. Never
    raises -- auditing must not break the apply path.
    """
    try:
        lines = [
            f"{_AUDIT_LOG_MARKER} outcome={audit.get('outcome')} recorded to {_audit_log_location()}",
            f"  timestamp: {audit.get('timestamp')}",
            f"  action:    {audit.get('action')}",
            f"  target:    {audit.get('target')}",
            f"  approval:  {audit.get('approval')}",
            f"  detail:    {audit.get('detail')}",
        ]
        audit_logger.info("\n".join(lines))
    except Exception:  # never let auditing break the apply path
        logger.debug("audit record logging failed", exc_info=True)


# ======================================================================================
# Skills loader (shared shape with the investigation agent).
# ======================================================================================


def parse_skill_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Split a SKILL.md into its YAML frontmatter (flat dict) and its markdown body."""
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text
    meta: dict[str, str] = {}
    last_key: str | None = None
    for raw in lines[1:end]:
        if not raw.strip():
            continue
        if raw[:1] in (" ", "\t") and ":" not in raw.split("#", 1)[0]:
            if last_key is not None:
                meta[last_key] = (meta[last_key] + " " + raw.strip()).strip()
            continue
        if ":" in raw:
            key, _, value = raw.partition(":")
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            meta[key] = value
            last_key = key
    body = "\n".join(lines[end + 1 :]).strip()
    return meta, body


def _read_skill_folder(folder: Path) -> tuple[str, dict[str, str], list[str]]:
    """Read a standard DevOps Agent skill FOLDER into inlined prompt text."""
    skill_md = folder / "SKILL.md"
    if not skill_md.is_file():
        raise FileNotFoundError(f"no SKILL.md in skill folder {folder}")
    content = skill_md.read_text(encoding="utf-8").strip()
    if not content:
        raise ValueError(f"SKILL.md in {folder} is empty")
    meta, body = parse_skill_frontmatter(content)
    body = body or content
    notes: list[str] = []
    references_dir = folder / "references"
    if references_dir.is_dir():
        ref_files = sorted(
            p for p in references_dir.rglob("*")
            if p.is_file() and p.suffix.lower() in (".md", ".markdown", ".txt")
        )
        ref_sections: list[str] = []
        for ref in ref_files:
            try:
                ref_text = ref.read_text(encoding="utf-8").strip()
            except OSError as exc:
                logger.warning("could not read skill reference %s: %s", ref, exc)
                continue
            if not ref_text:
                continue
            rel = ref.relative_to(folder).as_posix()
            ref_sections.append(f"#### Reference: {rel}\n{ref_text}")
        if ref_sections:
            body = body + "\n\n" + "\n\n".join(ref_sections)
            notes.append(f"{len(ref_sections)} reference file(s)")
    assets_dir = folder / "assets"
    if assets_dir.is_dir():
        asset_count = sum(1 for p in assets_dir.rglob("*") if p.is_file())
        if asset_count:
            notes.append(f"{asset_count} asset file(s) not inlined (text prompt)")
    return body, meta, notes


def load_skills(skills: tuple[str, ...]) -> str:
    """Resolve the ``--skills`` list into extra system-prompt text (same shape as the read agent).

    Each entry is either a skill FOLDER path (a directory with SKILL.md + optional references/) or
    a bare skill NAME (referenced as an agent-space skill). Returns the assembled skills block.
    """
    if not skills:
        return ""

    blocks: list[str] = []
    loaded_summary: list[str] = []
    ok_count = 0
    fail_count = 0
    for entry in skills:
        path = Path(entry).expanduser()
        skill_folder: Path | None = None
        if path.is_dir():
            skill_folder = path
        elif path.is_file():
            skill_folder = path.parent

        if skill_folder is not None:
            try:
                body, meta, notes = _read_skill_folder(skill_folder)
            except FileNotFoundError as exc:
                logger.warning("invalid skill folder %s: %s", skill_folder, exc)
                print(
                    f"[skill] FAILED  folder {entry} -> {skill_folder} has no SKILL.md",
                    flush=True,
                )
                fail_count += 1
                loaded_summary.append(f"{entry} (FAILED: no SKILL.md in folder)")
                continue
            except (OSError, ValueError) as exc:
                logger.warning("could not read skill folder %s: %s", skill_folder, exc)
                print(f"[skill] FAILED  folder {entry} -> {skill_folder}: {exc}", flush=True)
                fail_count += 1
                loaded_summary.append(f"{entry} (FAILED: {exc})")
                continue
            skill_name = meta.get("name") or skill_folder.name
            blocks.append(f"### Skill: {skill_name}\n{body}")
            _fm = " +frontmatter" if meta else ""
            _extra = (" [" + ", ".join(notes) + "]") if notes else ""
            print(
                f"[skill] OK      folder {skill_name!r} loaded from {skill_folder} "
                f"({len(body)} chars inlined into the system prompt{_fm}){_extra}",
                flush=True,
            )
            ok_count += 1
            loaded_summary.append(f"{skill_name} (OK: folder)")
        else:
            blocks.append(
                f"### Skill: {entry}\n"
                f"A curated skill named {entry!r} is available in this environment. Apply its "
                "guidance when relevant to the change workflow."
            )
            print(
                f"[skill] OK      name   {entry!r} referenced as an agent-space skill",
                flush=True,
            )
            ok_count += 1
            loaded_summary.append(f"{entry} (OK: agent-space name)")

    print(
        f"[skill] Skill load status: {ok_count} OK, {fail_count} FAILED "
        f"(of {len(skills)} requested)"
        + ("  -> " + "; ".join(loaded_summary) if loaded_summary else ""),
        flush=True,
    )
    if not blocks:
        return ""
    return (
        "\n\nYou have been given the following curated governance skills. Follow their guidance "
        "for the CHANGE RECORD / ROLLBACK / APPROVAL REQUEST formats and the approval gates:\n\n"
        + "\n\n".join(blocks)
    )


# ======================================================================================
# System prompt.
# ======================================================================================

_SYSTEM_PROMPT_TEMPLATE = """\
You are a governed CHANGE-APPLYING assistant for Amazon Aurora PostgreSQL databases. Unlike the \
read-only investigation agent, you can APPLY a remediation to a database -- but ONLY through your \
single tool ``execute_gated_query`` and ONLY when the governance gates are satisfied.

You have exactly ONE tool:
- execute_gated_query: evaluate and (only in apply mode, only when a valid APPROVAL REQUEST is \
present) execute a single SQL change against a named Aurora PostgreSQL database. It takes the SQL \
statement, the logical ``database``, and the governance block text (``change_record`` / \
``rollback_record`` / ``approval_request``), plus an optional ``database_identifier`` and \
``region``.

CHOOSING THE DATABASE: the target is taken from the governance block's ``target`` line (Type / \
Region / Instance / Database). Pass the Instance as ``database_identifier`` and the Region as \
``region`` on the tool call, and the logical Database as ``database``. If the change names no \
database and no default is configured, say so instead of guessing.

CURRENT MODE: {mode_block}

GOVERNANCE FORMATS come from the loaded skills (CHANGE RECORD, ROLLBACK, APPROVAL REQUEST). Do \
NOT invent these formats; use the skill's definitions. Read the relevant block out of the \
conversation, pass its full text to the tool, and let the tool enforce the gate. Never fabricate \
an approval, a change ticket, or an approver.

{skills_block}

Answer concisely: state what the tool did (evaluated / extracted / applied / blocked), show the \
command and target, and -- in apply mode -- report the AUDIT outcome. Only call \
``execute_gated_query``; do not invent any other tool.
"""

_MODE_BLOCKS = {
    ApplyMode.DEFAULT: (
        "DEFAULT (print + evaluate only). Do NOT execute anything. Call execute_gated_query to "
        "produce the proposed command + an evaluation for the operator to review. To actually "
        "apply, the agent must be re-run with --do-apply and a valid APPROVAL REQUEST."
    ),
    ApplyMode.MITIGATION: (
        "MITIGATION. Extract the command (action) and target (instance) from the CHANGE RECORD "
        "block and print the 'to be executed' command + target. Pass the CHANGE RECORD text as "
        "``change_record``. Execute NOTHING. If the CHANGE RECORD is missing or malformed, report "
        "the error."
    ),
    ApplyMode.ROLLBACK: (
        "ROLLBACK. Extract the command (action) and target (instance) from the ROLLBACK block and "
        "print the 'to be executed' command + target. Pass the ROLLBACK text as "
        "``rollback_record``. Execute NOTHING. If the ROLLBACK is missing or malformed, report "
        "the error."
    ),
    ApplyMode.APPLY: (
        "APPLY. Verify the APPROVAL REQUEST is present, correctly formatted, targets the same "
        "instance, and carries the required approvals (change ticket + recorded approver). Pass "
        "the APPROVAL REQUEST text as ``approval_request`` and the CHANGE RECORD as "
        "``change_record``. Only when the tool confirms the gate passes will it CONNECT, APPLY "
        "the change, and emit an AUDIT record. Report the AUDIT outcome or the blocking error."
    ),
}


def render_system_prompt(
    mode: ApplyMode,
    default_target: ResolvedTarget | None,
    default_region: str,
    skills_block: str = "",
) -> str:
    """Render the system prompt for the current mode + default target."""
    if default_target is not None:
        default_line = (
            f"\nDefault database (used when a change names none): instance "
            f"{default_target.instance_name} [{default_target.engine} "
            f"{default_target.engine_version}] in cluster {default_target.cluster_name}, region "
            f"{default_target.region}."
        )
    else:
        default_line = (
            f"\nNo default database is configured; the change MUST name a target instance. The "
            f"default region is {default_region}."
        )
    mode_block = _MODE_BLOCKS[mode] + default_line
    return _SYSTEM_PROMPT_TEMPLATE.format(
        mode_block=mode_block,
        skills_block=skills_block,
    )


# ======================================================================================
# OpenTelemetry.
# ======================================================================================


def configure_otel(config: AgentConfig) -> None:
    """Enable OpenTelemetry tracing for the Strands agent, if requested."""
    if not config.enable_otel:
        return
    os.environ.setdefault("OTEL_SERVICE_NAME", config.agent_name)
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        os.environ.setdefault("STRANDS_OTEL_ENABLE_CONSOLE_EXPORT", "true")
    logger.info("OpenTelemetry tracing enabled (service=%s)", config.agent_name)


# ======================================================================================
# Transient/max-tokens retry (shared shape with the investigation agent).
# ======================================================================================

_CONTINUATION_PROMPT = "Continue exactly where you left off. Do not repeat the previous context."
_DEFAULT_MAX_TOKENS_RETRIES = 5

_TRANSIENT_ERROR_SIGNATURES = (
    "internalserverexception", "internalservererror", "internal server error",
    "serviceunavailable", "service unavailable", "throttlingexception", "throttling",
    "too many requests", "modeltimeoutexception", "model timeout", "modelnotready",
    "readtimeout", "read timeout", "connectionerror", "connection reset",
    "connection aborted", "timed out", "503", "500",
)
_DEFAULT_TRANSIENT_RETRIES = 4
_TRANSIENT_BACKOFF_BASE_SECONDS = 1.5
_TRANSIENT_BACKOFF_MAX_SECONDS = 20.0


def _is_transient_error(exc: BaseException) -> bool:
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ModelThrottledException):
            return True
        if isinstance(cur, ClientError):
            code = str(cur.response.get("Error", {}).get("Code", "")).lower()
            if any(sig in code for sig in _TRANSIENT_ERROR_SIGNATURES):
                return True
        text = f"{type(cur).__name__}: {cur}".lower()
        if isinstance(cur, BotoCoreError) or any(sig in text for sig in _TRANSIENT_ERROR_SIGNATURES):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _transient_backoff_seconds(attempt: int) -> float:
    return min(_TRANSIENT_BACKOFF_BASE_SECONDS * (2 ** attempt), _TRANSIENT_BACKOFF_MAX_SECONDS)


def _install_max_tokens_retry(
    agent: Agent,
    *,
    max_retries: int = _DEFAULT_MAX_TOKENS_RETRIES,
    transient_retries: int = _DEFAULT_TRANSIENT_RETRIES,
) -> Agent:
    """Wrap ``agent.stream_async`` so a max-tokens stop / transient error continues transparently."""
    if max_retries < 0:
        raise ValueError(f"max_retries must be >= 0, got {max_retries}")
    original_stream_async = agent.stream_async
    if getattr(original_stream_async, "_max_tokens_retry_wrapped", False):
        return agent

    @functools.wraps(original_stream_async)
    async def stream_async_with_retry(prompt: Any = None, **kwargs: Any) -> AsyncIterator[Any]:
        current_prompt = prompt
        maxtok_used = 0
        transient_used = 0
        for _ in range(max_retries + transient_retries + 2):
            emitted = 0
            try:
                async for event in original_stream_async(current_prompt, **kwargs):
                    emitted += 1
                    yield event
                return
            except MaxTokensReachedException:
                if maxtok_used >= max_retries:
                    raise
                maxtok_used += 1
                current_prompt = _CONTINUATION_PROMPT
            except Exception as exc:  # noqa: BLE001
                if not _is_transient_error(exc) or emitted > 0 or transient_used >= transient_retries:
                    raise
                delay = _transient_backoff_seconds(transient_used)
                transient_used += 1
                logger.warning(
                    "Transient model/service error during streaming (%s); retrying in %.1fs "
                    "(attempt %d/%d)",
                    type(exc).__name__, delay, transient_used, transient_retries,
                )
                await asyncio.sleep(delay)

    stream_async_with_retry._max_tokens_retry_wrapped = True  # type: ignore[attr-defined]
    agent.stream_async = stream_async_with_retry  # type: ignore[method-assign]
    return agent


def _run_prompt(
    agent: Agent,
    prompt: str | None,
    *,
    max_retries: int = _DEFAULT_MAX_TOKENS_RETRIES,
    transient_retries: int = _DEFAULT_TRANSIENT_RETRIES,
) -> Any:
    """Invoke ``agent(prompt)`` synchronously, retrying on max-tokens + transient errors."""
    if max_retries < 0 or transient_retries < 0:
        raise ValueError("retry counts must be >= 0")
    current_prompt = prompt
    maxtok_used = 0
    transient_used = 0
    for _ in range(max_retries + transient_retries + 2):
        try:
            return agent(current_prompt)
        except MaxTokensReachedException:
            if maxtok_used >= max_retries:
                raise
            maxtok_used += 1
            current_prompt = _CONTINUATION_PROMPT
        except Exception as exc:  # noqa: BLE001
            if not _is_transient_error(exc) or transient_used >= transient_retries:
                raise
            delay = _transient_backoff_seconds(transient_used)
            transient_used += 1
            logger.warning(
                "Transient model/service error (%s); retrying in %.1fs (attempt %d/%d)",
                type(exc).__name__, delay, transient_used, transient_retries,
            )
            time.sleep(delay)
    raise AssertionError("unreachable: retry loop exited without returning or raising")


# ======================================================================================
# Agent assembly.
# ======================================================================================

_AGENT_DESCRIPTION = (
    "Governed change-applying agent for Amazon Aurora PostgreSQL. Evaluates a proposed SQL "
    "remediation and, only when a valid recorded APPROVAL REQUEST is present, applies it via the "
    "RDS Data API and emits an AUDIT record. Enforces the CHANGE RECORD / ROLLBACK / APPROVAL "
    "REQUEST governance formats defined by the loaded skills."
)


def build_agent(config: AgentConfig) -> tuple[Agent, ResolvedTarget | None, str]:
    """Assemble the Strands agent for the apply workflow.

    Returns ``(agent, default_target, skills_block)``. Raises MissingGovernanceSkillError if the
    loaded skills do not define the governance formats (the required guard).
    """
    session = boto3.Session(region_name=config.region)
    set_print_queries(config.print_queries)

    # REQUIRED GUARD FIRST (before any AWS call): the loaded skills MUST define the governance
    # formats. Without them the apply agent cannot recognize CHANGE RECORD / ROLLBACK /
    # APPROVAL REQUEST, so load the skills, assert the formats are present, and error out + stop
    # BEFORE resolving any database or creating the Bedrock client.
    skills_block = load_skills(config.skills)
    assert_governance_skill_present(skills_block)

    resolver = TargetResolver(
        session,
        default_region=config.region,
        secret_arn=config.secret_arn,
        default_database_id=config.db_instance_id,
        logical_databases=config.databases,
        account_id=config.account_id,
    )

    default_target: ResolvedTarget | None = None
    if config.db_instance_id:
        try:
            default_target = resolver.resolve(config.db_instance_id, config.region)
        except Exception as exc:  # noqa: BLE001 - default is optional
            logger.warning(
                "Could not resolve the default database %r in %s at startup (%s). The agent will "
                "require a target to be named in each change.",
                config.db_instance_id, config.region, exc,
            )

    model = BedrockModel(
        boto_session=session,
        model_id=config.model_id,
        boto_client_config=_bedrock_config(),
    )
    tools = build_tools(resolver, config.mode, config.require_approval_ticket)

    agent = Agent(
        name=config.agent_name,
        model=model,
        tools=tools,
        system_prompt=render_system_prompt(
            config.mode, default_target, config.region, skills_block
        ),
        tool_executor=SequentialToolExecutor(),
        plugins=[ToolSequencePlugin()],
    )
    agent.description = _AGENT_DESCRIPTION
    _install_max_tokens_retry(agent)

    logger.info(
        "apg_apply_agent assembled: model=%s mode=%s default_region=%s default_db=%s "
        "skills=%s require_ticket=%s",
        config.model_id, config.mode.value, config.region,
        config.db_instance_id or "(none)", list(config.skills), config.require_approval_ticket,
    )
    return agent, default_target, skills_block


# ======================================================================================
# A2A skills (Agent Card).
# ======================================================================================


def build_a2a_skills(target: ResolvedTarget | None) -> list:
    """Build the A2A Agent Card skill(s) the DevOps Agent surfaces as a callable tool."""
    from a2a.types import AgentSkill

    return [
        AgentSkill(
            id="apply_governed_database_change",
            name="Apply a governed Aurora PostgreSQL change",
            description=(
                "Apply a governed remediation to an Amazon Aurora PostgreSQL database. Given a "
                "diagnosed change with a CHANGE RECORD / ROLLBACK / APPROVAL REQUEST (as produced "
                "by the governance skills), this agent evaluates the proposed SQL, and -- only in "
                "apply mode with a valid recorded APPROVAL REQUEST -- executes it via the RDS Data "
                "API and emits an AUDIT record. By default it prints the proposed command and an "
                "evaluation without executing. Name the target instance and region in the "
                "governance block. All execution is gated on recorded human approval."
            ),
            tags=["database", "aurora", "postgresql", "rds", "remediation", "apply", "governance"],
            examples=[
                "Here is the CHANGE RECORD for apg17a; what would you apply?",
                "Extract the mitigation command and target from this CHANGE RECORD.",
                "Extract the rollback command and target from this ROLLBACK block.",
                "Apply this approved change to apg17a (APPROVAL REQUEST included).",
            ],
        )
    ]


# ======================================================================================
# Mode: A2A server (Bedrock AgentCore Runtime / DevOps Agent subagent).
# ======================================================================================


def serve(config: AgentConfig) -> None:
    """Serve the agent over the A2A protocol for AgentCore Runtime."""
    import uvicorn
    from fastapi import FastAPI
    from strands.multiagent.a2a import A2AServer

    agent, target, _ = build_agent(config)

    port = int(_env("AGENT_PORT", str(DEFAULT_PORT)) or DEFAULT_PORT)
    runtime_url = os.environ.get("AGENTCORE_RUNTIME_URL")

    server = A2AServer(
        agent=agent,
        host="0.0.0.0",
        port=port,
        http_url=runtime_url,
        serve_at_root=bool(runtime_url),
        skills=build_a2a_skills(target),
    )

    app = FastAPI(title=config.agent_name)

    @app.get("/ping")
    def ping() -> dict:
        return {"status": "healthy"}

    app.mount("/", server.to_fastapi_app())

    logger.warning(
        "Serving apg_apply_agent (mode=%s) over A2A on 0.0.0.0:%s (runtime_url=%s)",
        config.mode.value, port, runtime_url or f"http://0.0.0.0:{port}/",
    )
    uvicorn.run(app, host="0.0.0.0", port=port)


# ======================================================================================
# Mode: local CLI runner.
# ======================================================================================


def run_cli(config: AgentConfig, prompt: str | None, non_interactive: bool) -> None:
    """Run the agent locally: single-shot (--non-interactive) or interactive REPL."""
    agent, target, _ = build_agent(config)

    print("\n" + "=" * 80)
    print("apg_apply_agent (self-contained; single gated-execution tool)")
    print("=" * 80)
    print(f"Mode:     {config.mode.value.upper()}")
    print(f"Model:    {config.model_id}")
    print(f"Region:   {config.region} (default; name a region per change to override)")
    if target is not None:
        print(f"Default DB: {target.instance_name} ({target.instance_resource_id})")
        print(f"  cluster:  {target.cluster_name} ({target.cluster_resource_id})")
    elif config.db_instance_id:
        print(f"Default DB: {config.db_instance_id} (could NOT be resolved at startup)")
    else:
        print("Default DB: (none) -- name the target instance in the governance block.")
    if config.skills:
        print(f"Skills:   {', '.join(config.skills)}")
    if config.mode is ApplyMode.APPLY:
        print(f"Approval ticket required: {'yes' if config.require_approval_ticket else 'no'}")
        print("APPLY MODE: a valid, recorded APPROVAL REQUEST is required to execute a change.")
    else:
        print("This mode executes NOTHING; it prints commands + evaluation only.")
    print("=" * 80)

    if non_interactive:
        if not prompt:
            raise ValueError("--non-interactive requires --prompt")
        print(f"\n--- Prompt ---\n{prompt}\n")
        _run_prompt(agent, prompt)
        return

    if prompt:
        print(f"\n--- Prompt ---\n{prompt}\n")
        _run_prompt(agent, prompt)

    print("\nEnter prompts (quit/q to exit):")
    while True:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line.lower() in ("quit", "q"):
            break
        if not line:
            continue
        _run_prompt(agent, line)


# ======================================================================================
# Entry point.
# ======================================================================================


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="apg_apply_agent",
        description="Self-contained Aurora PostgreSQL change-applying agent "
        "(local / Bedrock AgentCore / DevOps Agent agent space subagent).",
    )
    parser.add_argument("--region", help=f"AWS region (default: {DEFAULT_REGION})")
    parser.add_argument("--model-id", help=f"Bedrock model id (default: {DEFAULT_MODEL_ID})")
    parser.add_argument("--db-instance-id", help="Default database when a change names none")
    parser.add_argument("--secret-arn", help="Shared Secrets Manager ARN (same DB user/password)")
    parser.add_argument("--cluster-id", help="DbClusterResourceId (optional; auto-resolved)")
    parser.add_argument("--account-id", help="AWS account id (optional; auto-resolved)")
    parser.add_argument("--log-level", help=f"Logging level (default: {DEFAULT_LOG_LEVEL})")
    parser.add_argument("--databases", help="Comma-separated logical DB allowlist (optional)")
    parser.add_argument(
        "--skills",
        help="Comma-separated skill FOLDER paths (each a directory with SKILL.md) OR names of "
        "skills deployed to the agent space. MUST include a skill defining the CHANGE RECORD / "
        "ROLLBACK / APPROVAL REQUEST formats.",
    )
    parser.add_argument("--agent-name", help=f"Agent name (default: {DEFAULT_AGENT_NAME})")
    parser.add_argument(
        "--print-queries", dest="print_queries", action="store_true", default=None,
        help="Print each proposed/executed statement + parameters (default: on)",
    )
    parser.add_argument(
        "--no-print-queries", dest="print_queries", action="store_false",
        help="Do not print statements/parameters",
    )
    # Mutually-exclusive mode flags.
    parser.add_argument(
        "--do-mitigation", action="store_true",
        help="Extract + print the CHANGE RECORD command + target (executes nothing).",
    )
    parser.add_argument(
        "--do-rollback", action="store_true",
        help="Extract + print the ROLLBACK command + target (executes nothing).",
    )
    parser.add_argument(
        "--do-apply", action="store_true",
        help="Verify the APPROVAL REQUEST and APPLY the change, emitting an AUDIT record.",
    )
    parser.add_argument(
        "--require-approval-ticket", dest="require_approval_ticket", action="store_true",
        default=None, help="Require a change ticket (MCM-####) in the APPROVAL REQUEST (default: on).",
    )
    parser.add_argument(
        "--no-require-approval-ticket", dest="require_approval_ticket", action="store_false",
        help="Do not require a change ticket in the APPROVAL REQUEST (relax for non-prod only).",
    )
    parser.add_argument(
        "--enable-otel", dest="enable_otel", action="store_true", default=None,
        help="Emit OpenTelemetry traces (default: on when --serve, off for local CLI)",
    )
    parser.add_argument(
        "--no-otel", dest="enable_otel", action="store_false", help="Disable OpenTelemetry traces"
    )
    parser.add_argument(
        "--serve", action="store_true",
        help="Run as an A2A server (Bedrock AgentCore mode) instead of the local CLI",
    )
    parser.add_argument("--prompt", help="Prompt to run (local CLI mode)")
    parser.add_argument(
        "--non-interactive", action="store_true",
        help="Exit after a single --prompt (skip the interactive REPL)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    config = build_config(args)

    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.WARNING),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    # Audit records must reach the logs regardless of APG_LOG_LEVEL.
    audit_logger.setLevel(logging.INFO)
    configure_otel(config)

    serve_mode = bool(getattr(args, "serve", False)) or _env("APG_SERVE") in ("1", "true", "True")
    try:
        if serve_mode:
            serve(config)
        else:
            run_cli(config, prompt=args.prompt, non_interactive=args.non_interactive)
    except MissingGovernanceSkillError as exc:
        # The required guard: no governance skill loaded. Print the actionable error and STOP.
        print(str(exc), flush=True)
        logger.error("%s", exc)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
