"""apg_investigation_agent -- a self-contained Aurora PostgreSQL (APG) investigation agent.

This is the ENTIRE agent in one file. It answers Aurora PostgreSQL performance questions
using read-only access to the same four data sources a real DBA uses:

  * PostgreSQL catalog / statistics views  (RDS Data API, read-only transaction)
  * PostgreSQL logs                          (CloudWatch Logs Insights)
  * CloudWatch metrics                       (GetMetricData)
  * Performance Insights                     (GetResourceMetrics / DescribeDimensionKeys)

It runs in three modes from the SAME file:

  1. Local          -- ``python apg_investigation_agent.py --prompt "why is CPU high?"``
  2. Bedrock AgentCore Runtime -- ``python apg_investigation_agent.py --serve`` (A2A server)
  3. AWS DevOps Agent agent space subagent -- the AgentCore runtime (mode 2) registered as an
     external A2A "Remote Agent"; the DevOps Agent calls it over A2A/SigV4.

Self-contained by design
-------------------------
The only imports are the Python standard library, ``boto3``/``botocore`` (the AWS SDK), and
``strands`` (the agent framework). For mode 2 it also imports ``a2a`` / ``fastapi`` /
``uvicorn`` -- but those imports are LAZY (inside ``serve()``), so pure-local CLI use in
mode 1 needs only ``strands`` + ``boto3``. There is NO dependency on any Amazon-internal
framework: the read-only client wrappers, the SQL read-only guard, the analysis-scope
resolution, the six tools, the system prompt, the skills loader, and the OTEL wiring all
live in THIS file.

Read-only by construction
--------------------------
Every AWS call is read-only. SQL goes through a prefix allowlist (SELECT / WITH / plan-only
EXPLAIN) + an ``EXPLAIN ANALYZE`` rejection + a real ``SET TRANSACTION READ ONLY`` transaction.
CloudWatch Logs Insights, GetMetricData, and the Performance Insights APIs are inherently
read-only. The tools close over a single resolved target so the model cannot point them at a
resource outside the analysis scope.

Parameters (CLI flag or environment variable; CLI wins)
-------------------------------------------------------
  --region            / APG_REGION            AWS region (default: us-west-2)
  --model-id          / APG_MODEL_ID          Bedrock model id (default: us.anthropic.claude-opus-5)
  --db-instance-id    / APG_DB_INSTANCE_ID    DEFAULT database (instance name or db-... id) when a question names none (optional; DB is chosen per question)
  --secret-arn        / APG_SECRET_ARN        Shared Secrets Manager ARN, same user/pw in every instance (required)
  --log-level         / APG_LOG_LEVEL         Python logging level (default: WARNING)
  --databases         / APG_DATABASES         Comma-separated logical DB list, e.g. "c3" (optional)
  --cluster-id        / APG_CLUSTER_ID        DbClusterResourceId, cluster-... (optional; auto-resolved)
  --account-id        / APG_ACCOUNT_ID        AWS account id (optional; auto-resolved via STS)
  --skills            / APG_SKILLS            Comma-separated skill FOLDER paths OR skill names (optional)
  --print-queries     / APG_PRINT_QUERIES     Print each LLM-generated query/params before it runs
                        / --no-print-queries     (default: on; disable with --no-print-queries or =0)
  --apply             / APG_APPLY=1           Emit a CHANGE RECORD (intended remediation) after the
                                              diagnosis (default: off -- diagnosis only)
  --enable-otel       / APG_ENABLE_OTEL       Emit OpenTelemetry traces (default: on in --serve mode)
  --serve             / APG_SERVE=1           Run as an A2A server (AgentCore mode) instead of the CLI

Usage
-----
  # Local, single-shot
  python apg_investigation_agent.py --db-instance-id db-XXXX --secret-arn arn:... \
      --databases c3 --prompt "what is driving DB load over the last hour?" --non-interactive

  # Local, interactive REPL
  python apg_investigation_agent.py --db-instance-id db-XXXX --secret-arn arn:...

  # A2A server (what AgentCore Runtime launches)
  APG_DB_INSTANCE_ID=db-XXXX APG_SECRET_ARN=arn:... python apg_investigation_agent.py --serve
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
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import BotoCoreError, ClientError

from strands import Agent, tool
from strands.hooks import BeforeToolCallEvent
from strands.models import BedrockModel
from strands.plugins import Plugin, hook
from strands.tools.executors import SequentialToolExecutor
from strands.types.exceptions import MaxTokensReachedException, ModelThrottledException

logger = logging.getLogger("apg_investigation_agent")

# ======================================================================================
# Defaults -- the deployment target from the requirements. Every one is overridable via a
# CLI flag or an environment variable, so this file is reusable for any APG database.
# ======================================================================================

DEFAULT_REGION = "us-west-2"
DEFAULT_MODEL_ID = "us.anthropic.claude-opus-5"
DEFAULT_LOG_LEVEL = "WARNING"
DEFAULT_AGENT_NAME = "apg_investigation_agent"

# The A2A/AgentCore contract: serve on port 9000, host 0.0.0.0.
DEFAULT_PORT = 9000

# ======================================================================================
# Performance Insights / CloudWatch constants (ported verbatim from the upstream agent).
# ======================================================================================

# PI DescribeDimensionKeys caps MaxResults at 25.
_PI_MAX_RESULTS = 25

# The PI metric used for DB-load dimension breakdowns. DBLoad is excluded from
# extract_pi_metric and only reachable through extract_db_load_with_dimensions.
_DB_LOAD_AVG = "db.load.avg"
_DB_LOAD_PREFIX = "db.load"

# Aurora PostgreSQL per-second digest statistics -- the only SQL stats PostgreSQL exposes
# through PI. Requested as AdditionalMetrics so each ranked digest carries throughput.
_PG_DIGEST_STAT_METRICS = (
    "db.sql_tokenized.stats.calls_per_sec.avg",
    "db.sql_tokenized.stats.rows_per_sec.avg",
    "db.sql_tokenized.stats.total_time_per_sec.avg",
)

# Dimension group for digest-level SQL statistics.
_SQL_TOKENIZED_GROUP: dict[str, Any] = {
    "Group": "db.sql_tokenized",
    "Dimensions": [
        "db.sql_tokenized.id",
        "db.sql_tokenized.db_id",
        "db.sql_tokenized.statement",
    ],
}

# CWLI log_type -> allowlisted cluster log-group template. Restricting to this allowlist
# (not arbitrary names) keeps the log tool read-scoped to the target cluster.
_CWLI_LOG_TYPES: dict[str, str] = {
    "postgresql": "/aws/rds/cluster/{identifier}/postgresql",
    "error": "/aws/rds/cluster/{identifier}/error",
    "general": "/aws/rds/cluster/{identifier}/general",
    "slowquery": "/aws/rds/cluster/{identifier}/slowquery",
    "audit": "/aws/rds/cluster/{identifier}/audit",
    "iam-db-auth-error": "/aws/rds/cluster/{identifier}/iam-db-auth-error",
}

# Dimension groups DBLoad may be broken down by.
_DB_LOAD_GROUPS: dict[str, dict[str, Any]] = {
    "db.wait_event": {"Group": "db.wait_event"},
    "db.sql_tokenized": _SQL_TOKENIZED_GROUP,
    "db.sql": {"Group": "db.sql"},
    "db.user": {"Group": "db.user"},
    "db.host": {"Group": "db.host"},
    # PI's dimension GROUP for the connected database is "db" (it yields the "db.name" dimension);
    # there is no group literally named "db.name" -- passing that returns InvalidArgumentException
    # ("The specified group is not a known group"). Keep the friendly LLM key "db.name" but map it
    # to the real group + dimension.
    "db.name": {"Group": "db", "Dimensions": ["db.name"]},
    "db.application": {"Group": "db.application"},
    # Alias some models use; PI's group is "db.application".
    "db.application_name": {"Group": "db.application", "Dimensions": ["db.application.name"]},
}

# CloudWatch dimensions that name a specific instance/cluster resource.
_INSTANCE_DIMENSION = "DBInstanceIdentifier"
_CLUSTER_DIMENSION = "DBClusterIdentifier"

# Default analysis window when the LLM omits a time range: the last 24 hours.
_DEFAULT_WINDOW = timedelta(hours=24)

# Read-only SQL guard (defense-in-depth, not a SQL parser).
_READ_ONLY_PREFIXES: tuple[str, ...] = ("select", "with", "explain")
_EXPLAIN_ANALYZE_PATTERN = re.compile(
    r"^explain\s+(?:analy[sz]e\b|\([^)]*\banaly[sz]e\b[^)]*\))",
    re.IGNORECASE,
)

# CloudWatch Logs Insights lifecycle tuning.
_CWLI_POLL_TIMEOUT_SECONDS = 120
_CWLI_POLL_INTERVAL_SECONDS = 1

# Boto retry config shared by every client.
_RETRY_CONFIG = BotoConfig(retries={"max_attempts": 4, "mode": "adaptive"})

# Bedrock model calls can take much longer than botocore's default 60s read timeout for a heavy
# investigation turn (large context, many tool results). A 60s read timeout surfaces as
# ``ReadTimeoutError`` -> the Strands event loop fails and the A2A executor reports the generic
# "Agent execution failed". Give model turns a generous read timeout and retry on transient
# timeouts. Overridable via APG_BEDROCK_READ_TIMEOUT (seconds).
_DEFAULT_BEDROCK_READ_TIMEOUT = 300


def _bedrock_config() -> BotoConfig:
    """Botocore config for the Bedrock model client: long read timeout + retries."""
    try:
        read_timeout = int(_env("APG_BEDROCK_READ_TIMEOUT", str(_DEFAULT_BEDROCK_READ_TIMEOUT)) or _DEFAULT_BEDROCK_READ_TIMEOUT)
    except ValueError:
        read_timeout = _DEFAULT_BEDROCK_READ_TIMEOUT
    return BotoConfig(
        connect_timeout=10,
        read_timeout=read_timeout,
        retries={"max_attempts": 4, "mode": "adaptive"},
    )


# ======================================================================================
# Configuration -- parameters resolved from CLI flags and environment variables.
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
    apply: bool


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


def build_config(args: argparse.Namespace | None = None) -> AgentConfig:
    """Resolve configuration from CLI args (if given) then environment, then defaults.

    CLI flag wins over env var wins over the built-in default. This single resolver is used
    by all three modes so parameters are supplied identically everywhere.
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

    # OTEL: default on when serving (AgentCore injects exporters), off for local CLI unless
    # explicitly requested.
    serve = bool(getattr(a, "serve", False)) or _env("APG_SERVE") in ("1", "true", "True")
    enable_otel_cli = getattr(a, "enable_otel", None)
    if enable_otel_cli is not None:
        enable_otel = bool(enable_otel_cli)
    else:
        enable_otel = _env("APG_ENABLE_OTEL", "1" if serve else "0") in ("1", "true", "True")

    # Query printing: default ON. CLI --print-queries / --no-print-queries wins over
    # APG_PRINT_QUERIES wins over the default. When printing is on, each tool echoes the
    # LLM-generated query text and resolved parameters to stdout right before it runs.
    print_queries_cli = getattr(a, "print_queries", None)
    if print_queries_cli is not None:
        print_queries = bool(print_queries_cli)
    else:
        print_queries = _env("APG_PRINT_QUERIES", "1") not in ("0", "false", "False")

    # --apply: when set, the agent is allowed to emit a CHANGE RECORD (the intended remediation
    # to hand to the change-applying agent). Default OFF -- diagnosis only. CLI wins over env.
    apply_cli = getattr(a, "apply", None)
    if apply_cli is not None:
        apply = bool(apply_cli)
    else:
        apply = _env("APG_APPLY", "0") in ("1", "true", "True")

    if not secret_arn:
        raise ValueError(
            "secret-arn is required (pass --secret-arn or set APG_SECRET_ARN). "
            "It is the Secrets Manager ARN with the shared DB user/password used to connect to "
            "any target database via the RDS Data API."
        )
    # db_instance_id is now OPTIONAL: it is the DEFAULT database used when a question names none.
    # The database is otherwise chosen per question (instance/cluster name + optional region).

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
        apply=apply,
    )


# ======================================================================================
# Resolved target -- the single database the agent is bound to.
# ======================================================================================


@dataclass(frozen=True)
class ResolvedTarget:
    """The single database target after one-shot resolution against the RDS describe APIs.

    Everything the six tools need is closed over here, so tool signatures carry only the
    analytical parameters (metric, query, window) -- never a resource id the LLM could use to
    escape scope.
    """

    region: str
    account_id: str
    instance_resource_id: str  # db-... DbiResourceId (PI Identifier)
    instance_name: str  # DBInstanceIdentifier
    engine: str
    engine_version: str
    cluster_resource_id: str  # cluster-... DbClusterResourceId
    cluster_name: str  # DBClusterIdentifier
    cluster_arn: str  # DBClusterArn (Data API resourceArn)
    secret_arn: str
    logical_databases: tuple[str, ...]


# ======================================================================================
# Self-contained, read-only AWS client wrappers. Every call here is read-only.
# ======================================================================================


def _ensure_utc(dt: datetime) -> datetime:
    """Normalize to UTC -- PI/CloudWatch APIs require UTC timestamps."""
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class AwsClients:
    """Holds boto3 clients for the target region and the read-only operations on them."""

    def __init__(self, session: boto3.Session, region: str) -> None:
        self._region = region
        self._rds = session.client("rds", region_name=region, config=_RETRY_CONFIG)
        self._pi = session.client("pi", region_name=region, config=_RETRY_CONFIG)
        self._cw = session.client("cloudwatch", region_name=region, config=_RETRY_CONFIG)
        self._logs = session.client("logs", region_name=region, config=_RETRY_CONFIG)
        self._rds_data = session.client("rds-data", region_name=region, config=_RETRY_CONFIG)
        self._session = session

    @property
    def region(self) -> str:
        return self._region

    # --- Resource resolution ----------------------------------------------------------

    def resolve_target(
        self,
        db_instance_id: str,
        secret_arn: str,
        logical_databases: tuple[str, ...],
        *,
        cluster_resource_id: str | None = None,
        account_id: str | None = None,
    ) -> ResolvedTarget:
        """Resolve the db-... instance into its name/engine/cluster + the cluster ARN.

        The RDS describe APIs do not take a DbiResourceId directly, so we filter on the
        ``dbi-resource-id`` filter and take the single match. The instance's cluster is
        discovered from ``DBClusterIdentifier`` if ``cluster_resource_id`` was not supplied,
        so the caller only has to provide the instance id.
        """
        instance = self._describe_instance_by_resource_id(db_instance_id)
        cluster_identifier = instance.get("DBClusterIdentifier")
        if cluster_resource_id:
            cluster = self._describe_cluster_by_resource_id(cluster_resource_id)
        elif cluster_identifier:
            cluster = self._describe_cluster_by_identifier(cluster_identifier)
        else:
            raise ValueError(
                f"Instance {db_instance_id!r} is not a member of a DB cluster and no "
                "cluster-id was supplied. Aurora PostgreSQL instances belong to a cluster; "
                "pass --cluster-id (DbClusterResourceId) explicitly."
            )

        resolved_account = account_id or self._account_id_from_arn(cluster.get("DBClusterArn"))

        return ResolvedTarget(
            region=self._region,
            account_id=resolved_account or "",
            instance_resource_id=db_instance_id,
            instance_name=instance["DBInstanceIdentifier"],
            engine=instance.get("Engine", ""),
            engine_version=instance.get("EngineVersion", ""),
            cluster_resource_id=cluster.get("DbClusterResourceId", cluster_resource_id or ""),
            cluster_name=cluster["DBClusterIdentifier"],
            cluster_arn=cluster["DBClusterArn"],
            secret_arn=secret_arn,
            logical_databases=logical_databases,
        )

    @staticmethod
    def _account_id_from_arn(arn: str | None) -> str | None:
        # arn:aws:rds:region:ACCOUNT:cluster:name
        if not arn:
            return None
        parts = arn.split(":")
        return parts[4] if len(parts) > 4 else None

    def _describe_instance_by_resource_id(self, resource_id: str) -> dict[str, Any]:
        resp = self._rds.describe_db_instances(
            Filters=[{"Name": "dbi-resource-id", "Values": [resource_id]}]
        )
        instances = resp.get("DBInstances", [])
        if not instances:
            raise ValueError(
                f"No RDS instance found with DbiResourceId {resource_id!r} in {self._region}."
            )
        return instances[0]

    def _describe_cluster_by_resource_id(self, resource_id: str) -> dict[str, Any]:
        resp = self._rds.describe_db_clusters(
            Filters=[{"Name": "db-cluster-resource-id", "Values": [resource_id]}]
        )
        clusters = resp.get("DBClusters", [])
        if not clusters:
            raise ValueError(
                f"No RDS cluster found with DbClusterResourceId {resource_id!r} in {self._region}."
            )
        return clusters[0]

    def _describe_cluster_by_identifier(self, cluster_identifier: str) -> dict[str, Any]:
        resp = self._rds.describe_db_clusters(DBClusterIdentifier=cluster_identifier)
        clusters = resp.get("DBClusters", [])
        if not clusters:
            raise ValueError(
                f"No RDS cluster found with identifier {cluster_identifier!r} in {self._region}."
            )
        return clusters[0]

    # --- Flexible lookups by friendly name OR resource id (for per-request resolution) -----

    def _try_describe_instance_by_identifier(self, instance_identifier: str) -> dict[str, Any] | None:
        """Describe a DB instance by DBInstanceIdentifier (friendly name). None if not found."""
        try:
            resp = self._rds.describe_db_instances(DBInstanceIdentifier=instance_identifier)
        except self._rds.exceptions.DBInstanceNotFoundFault:
            return None
        instances = resp.get("DBInstances", [])
        return instances[0] if instances else None

    def _try_describe_instance_by_resource_id(self, resource_id: str) -> dict[str, Any] | None:
        """Describe a DB instance by DbiResourceId (db-...). None if not found."""
        resp = self._rds.describe_db_instances(
            Filters=[{"Name": "dbi-resource-id", "Values": [resource_id]}]
        )
        instances = resp.get("DBInstances", [])
        return instances[0] if instances else None

    def _try_describe_cluster_by_identifier(self, cluster_identifier: str) -> dict[str, Any] | None:
        """Describe a DB cluster by DBClusterIdentifier (friendly name). None if not found."""
        try:
            resp = self._rds.describe_db_clusters(DBClusterIdentifier=cluster_identifier)
        except self._rds.exceptions.DBClusterNotFoundFault:
            return None
        clusters = resp.get("DBClusters", [])
        return clusters[0] if clusters else None

    def _try_describe_cluster_by_resource_id(self, resource_id: str) -> dict[str, Any] | None:
        """Describe a DB cluster by DbClusterResourceId (cluster-...). None if not found."""
        resp = self._rds.describe_db_clusters(
            Filters=[{"Name": "db-cluster-resource-id", "Values": [resource_id]}]
        )
        clusters = resp.get("DBClusters", [])
        return clusters[0] if clusters else None

    def _writer_instance_for_cluster(self, cluster: dict[str, Any]) -> dict[str, Any] | None:
        """Return the writer member instance of a cluster (for the PI Identifier), or None.

        Performance Insights is per-instance, so when the caller names a CLUSTER we pick its
        writer member as the PI target. Falls back to the first member if no writer is flagged.
        """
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

        ``database_identifier`` may be any of:
          * a DbiResourceId (``db-...``),
          * a DbClusterResourceId (``cluster-...``),
          * a DBInstanceIdentifier (friendly instance name, e.g. ``apg18a``), or
          * a DBClusterIdentifier (friendly cluster name).

        Raises a clear ValueError naming the identifier and region when nothing matches, so the
        model can relay "that database does not exist here" to the user.
        """
        ident = database_identifier.strip()
        instance: dict[str, Any] | None = None
        cluster: dict[str, Any] | None = None

        if ident.startswith("db-"):
            # DbiResourceId (e.g. db-XXXX). Fall back to treating it as a
            # DBInstanceIdentifier if no resource-id match (a name could coincidentally start "db-").
            instance = self._try_describe_instance_by_resource_id(ident)
            if instance is None:
                instance = self._try_describe_instance_by_identifier(ident)
        elif ident.startswith("cluster-"):
            # DbClusterResourceId. Fall back to a DBClusterIdentifier if no resource-id match.
            cluster = self._try_describe_cluster_by_resource_id(ident)
            if cluster is None:
                cluster = self._try_describe_cluster_by_identifier(ident)
        else:
            # Friendly name: could be an instance name or a cluster name. Try instance first,
            # then cluster; last, tolerate a bare resource id passed without knowing its prefix.
            instance = self._try_describe_instance_by_identifier(ident)
            if instance is None:
                cluster = self._try_describe_cluster_by_identifier(ident)
            if instance is None and cluster is None:
                instance = self._try_describe_instance_by_resource_id(ident)
                if instance is None:
                    cluster = self._try_describe_cluster_by_resource_id(ident)

        # If we found an instance, derive its cluster. If we found a cluster, derive a member
        # instance for the PI Identifier.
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

    # --- Performance Insights ---------------------------------------------------------

    def get_resource_metrics(
        self,
        identifier: str,
        metric_queries: list[dict[str, Any]],
        start_time: datetime,
        end_time: datetime,
        *,
        period_in_seconds: int | None = None,
    ) -> list[dict[str, Any]]:
        """PI GetResourceMetrics with pagination. Returns the aggregated MetricList."""
        params: dict[str, Any] = {
            "ServiceType": "RDS",
            "Identifier": identifier,
            "MetricQueries": metric_queries,
            "StartTime": _ensure_utc(start_time),
            "EndTime": _ensure_utc(end_time),
            "PeriodAlignment": "START_TIME",
        }
        if period_in_seconds is not None:
            params["PeriodInSeconds"] = period_in_seconds

        results: list[dict[str, Any]] = []
        while True:
            resp = self._pi.get_resource_metrics(**params)
            results.extend(resp.get("MetricList", []))
            token = resp.get("NextToken")
            if not token:
                break
            params["NextToken"] = token
        return results

    def describe_dimension_keys(
        self,
        identifier: str,
        metric: str,
        group_by: dict[str, Any],
        start_time: datetime,
        end_time: datetime,
        *,
        additional_metrics: list[str] | None = None,
        filter_: dict[str, str] | None = None,
        max_results: int = 25,
        period_in_seconds: int | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """PI DescribeDimensionKeys with pagination. Returns ``{keys, partition_keys}``."""
        params: dict[str, Any] = {
            "ServiceType": "RDS",
            "Identifier": identifier,
            "Metric": metric,
            "GroupBy": group_by,
            "StartTime": _ensure_utc(start_time),
            "EndTime": _ensure_utc(end_time),
            "MaxResults": max_results,
        }
        if additional_metrics:
            params["AdditionalMetrics"] = additional_metrics
        if filter_:
            params["Filter"] = filter_
        if period_in_seconds is not None:
            params["PeriodInSeconds"] = period_in_seconds

        keys: list[dict[str, Any]] = []
        partition_keys: list[dict[str, Any]] = []
        first_page = True
        while True:
            resp = self._pi.describe_dimension_keys(**params)
            keys.extend(resp.get("Keys", []))
            if first_page:
                partition_keys = resp.get("PartitionKeys", [])
                first_page = False
            token = resp.get("NextToken")
            if not token:
                break
            params["NextToken"] = token
        return {"keys": keys, "partition_keys": partition_keys}

    # --- CloudWatch metrics -----------------------------------------------------------

    def get_metric_data(
        self,
        metric_data_queries: list[dict[str, Any]],
        start_time: datetime,
        end_time: datetime,
    ) -> list[dict[str, Any]]:
        """CloudWatch GetMetricData with pagination. Returns the MetricDataResults."""
        params: dict[str, Any] = {
            "MetricDataQueries": metric_data_queries,
            "StartTime": _ensure_utc(start_time),
            "EndTime": _ensure_utc(end_time),
        }
        results: list[dict[str, Any]] = []
        while True:
            resp = self._cw.get_metric_data(**params)
            results.extend(resp.get("MetricDataResults", []))
            token = resp.get("NextToken")
            if not token:
                break
            params["NextToken"] = token
        return results

    # --- CloudWatch Logs Insights -----------------------------------------------------

    def run_logs_insights_query(
        self,
        log_group_name: str,
        query_string: str,
        start_time: datetime,
        end_time: datetime,
        *,
        limit: int = 1000,
        timeout_seconds: int = _CWLI_POLL_TIMEOUT_SECONDS,
    ) -> list[list[dict[str, str]]]:
        """Start a Logs Insights query and poll until it reaches a terminal state.

        Returns the ``results`` list. Raises ``TimeoutError`` if the query does not complete
        in ``timeout_seconds`` (best-effort ``stop_query`` first), or ``RuntimeError`` on
        Failed / Cancelled / Timeout.
        """
        start_resp = self._logs.start_query(
            logGroupName=log_group_name,
            startTime=int(_ensure_utc(start_time).timestamp()),
            endTime=int(_ensure_utc(end_time).timestamp()),
            queryString=query_string,
            limit=limit,
        )
        query_id = start_resp["queryId"]

        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            result = self._logs.get_query_results(queryId=query_id)
            status = result["status"]
            if status == "Complete":
                return result.get("results", [])
            if status in ("Failed", "Cancelled", "Timeout"):
                raise RuntimeError(
                    f"CloudWatch Logs Insights query {query_id} terminated with status: {status}"
                )
            time.sleep(_CWLI_POLL_INTERVAL_SECONDS)

        try:
            self._logs.stop_query(queryId=query_id)
        except Exception:  # best-effort cancel; still raise TimeoutError
            logger.warning("stop_query failed for %s", query_id, exc_info=True)
        raise TimeoutError(
            f"CloudWatch Logs Insights query {query_id} did not complete within {timeout_seconds}s"
        )

    # --- RDS Data API (read-only) -----------------------------------------------------

    def execute_read_only_sql(
        self,
        cluster_arn: str,
        secret_arn: str,
        database: str,
        sql: str,
    ) -> list[dict[str, Any]]:
        """Execute a single read-only SQL statement inside a READ ONLY transaction.

        Two layers of read-only enforcement:
          1. A prefix allowlist (SELECT / WITH / plan-only EXPLAIN) and an EXPLAIN ANALYZE
             rejection -- a defense-in-depth guard, not a SQL parser.
          2. A real ``SET TRANSACTION READ ONLY`` transaction, so even a statement that
             slipped past the allowlist cannot write.
        """
        if not sql or not sql.strip():
            raise ValueError("SQL query cannot be empty.")
        stripped = sql.strip().lower()
        if not stripped.startswith(_READ_ONLY_PREFIXES):
            raise ValueError(f"Only read-only queries are allowed. Got: {sql[:60]}")
        if _EXPLAIN_ANALYZE_PATTERN.match(stripped):
            raise ValueError(
                "EXPLAIN ANALYZE is not allowed: ANALYZE executes the statement. "
                f"Only plan-only EXPLAIN is permitted. Got: {sql[:60]}"
            )

        transaction_id = self._rds_data.begin_transaction(
            resourceArn=cluster_arn, secretArn=secret_arn, database=database
        )["transactionId"]
        try:
            self._rds_data.execute_statement(
                resourceArn=cluster_arn,
                secretArn=secret_arn,
                database=database,
                transactionId=transaction_id,
                sql="SET TRANSACTION READ ONLY",
            )
            resp = self._rds_data.execute_statement(
                resourceArn=cluster_arn,
                secretArn=secret_arn,
                database=database,
                transactionId=transaction_id,
                sql=sql,
                includeResultMetadata=True,
                # The Data API's 45-second call limit is the only duration bound on this path.
                # Name it, so a statement still running at the limit is stopped, not left to
                # finish in the background.
                continueAfterTimeout=False,
            )
            rows = _parse_records(resp)
            self._rds_data.commit_transaction(
                resourceArn=cluster_arn, secretArn=secret_arn, transactionId=transaction_id
            )
            return rows
        except Exception:
            try:
                self._rds_data.rollback_transaction(
                    resourceArn=cluster_arn, secretArn=secret_arn, transactionId=transaction_id
                )
            except Exception:
                logger.warning("rollback_transaction failed", exc_info=True)
            raise


# ======================================================================================
# Per-request target resolution -- the database is chosen PER QUESTION, not at startup.
# ======================================================================================


class TargetResolver:
    """Resolves the database the caller named (per question) into a ResolvedTarget.

    The agent is no longer bound to a single database chosen at deploy time. Each tool call
    passes an optional ``database_identifier`` (and optional ``region``) that the model lifts
    from the user's question (e.g. "apg18a in us-west-2"); this resolver turns that into a
    ResolvedTarget, using ONE shared Secrets Manager secret (the same DB user/password exists in
    every instance) for Data API SQL.

    Defaults preserve single-DB behavior (local + deployed): when the question names no database
    we fall back to ``default_database_id`` (from --db-instance-id / APG_DB_INSTANCE_ID), and when
    it names no region we use ``default_region`` (--region / APG_REGION).

    Per-region boto3 clients and resolved targets are cached so repeated tool calls in one
    investigation don't re-describe.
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
        """Return (cached) AwsClients bound to ``region`` (or the default region)."""
        r = (region or self._default_region).strip() or self._default_region
        clients = self._clients_by_region.get(r)
        if clients is None:
            clients = AwsClients(self._session, r)
            self._clients_by_region[r] = clients
        return clients

    def resolve(
        self, database_identifier: str | None = None, region: str | None = None
    ) -> ResolvedTarget:
        """Resolve the caller-named database (or the default) in the given region (or default).

        Raises ValueError with a clear, user-facing message when the named database does not
        exist in that region.
        """
        r = (region or self._default_region).strip() or self._default_region
        ident = (database_identifier or "").strip() or (self._default_database_id or "")
        if not ident:
            raise ValueError(
                "No database was named in the question and no default database is configured "
                "(set --db-instance-id / APG_DB_INSTANCE_ID, or name a database in your "
                "question, e.g. \"why is CPU high in apg18a in us-west-2?\")."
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


# --- Data API record parsing ----------------------------------------------------------


def _parse_records(response: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse columnMetadata + records from an execute_statement response into list[dict]."""
    columns = [col["name"] for col in response.get("columnMetadata", [])]
    return [
        {name: _extract_value(field) for name, field in zip(columns, record)}
        for record in response.get("records", [])
    ]


def _extract_value(field: dict[str, Any]) -> Any:
    """Extract the typed value from a Data API Field union.

    https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_Field.html
    """
    if field.get("isNull"):
        return None
    for key in (
        "stringValue",
        "longValue",
        "doubleValue",
        "booleanValue",
        "blobValue",
        "arrayValue",
    ):
        if key in field:
            return _extract_array(field[key]) if key == "arrayValue" else field[key]
    return None


def _extract_array(array_field: dict[str, Any]) -> list[Any]:
    """Recursively extract values from a Data API arrayValue wrapper."""
    if "arrayValues" in array_field:
        return [_extract_array(nested) for nested in array_field["arrayValues"]]
    for values in array_field.values():
        return list(values)
    return []


# ======================================================================================
# Time / scope helpers.
# ======================================================================================


def _iso(value: Any) -> Any:
    """Render a datetime as ISO-8601; pass non-datetimes through unchanged."""
    return value.isoformat() if isinstance(value, datetime) else value


def _format_cw_result(result: dict[str, Any]) -> dict[str, Any]:
    """Flatten a CloudWatch MetricDataResult into id/label/status + datapoints."""
    timestamps = result.get("Timestamps", [])
    values = result.get("Values", [])
    datapoints = [{"timestamp": _iso(ts), "value": val} for ts, val in zip(timestamps, values)]
    datapoints.reverse()  # CloudWatch returns newest-first; present oldest-first.
    return {
        "id": result.get("Id"),
        "label": result.get("Label"),
        "status": result.get("StatusCode"),
        "datapoints": datapoints,
    }


def _format_pi_metric(entry: dict[str, Any]) -> dict[str, Any]:
    """Flatten a PI MetricList entry into metric/dimensions + datapoints."""
    key = entry.get("Key", {})
    datapoints = [
        {"timestamp": _iso(dp.get("Timestamp")), "value": dp.get("Value")}
        for dp in entry.get("DataPoints", [])
    ]
    return {
        "metric": key.get("Metric"),
        "dimensions": key.get("Dimensions", {}),
        "datapoints": datapoints,
    }


def _parse_time(value: str, *, field_name: str) -> datetime:
    """Parse an ISO-8601 timestamp from the LLM into a UTC datetime (accepts trailing Z)."""
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(
            f"{field_name}: not a valid ISO-8601 timestamp (e.g. 2026-04-21T18:00:00Z). "
            f"Got: {value!r}"
        ) from exc
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _default_window() -> tuple[datetime, datetime]:
    """The analysis window used when the LLM omits a time range (last 24h)."""
    end = datetime.now(tz=timezone.utc)
    return end - _DEFAULT_WINDOW, end


def _validate_cw_dimensions_in_scope(target: ResolvedTarget, dimensions: dict[str, str]) -> None:
    """Reject CloudWatch dimensions that name a resource outside the resolved target.

    ``extract_cw_metric`` is the one tool that takes a resource identifier from the LLM. To
    keep it inside the same boundary the other five tools honor, the model must name the
    in-scope instance / cluster: at least one of ``DBInstanceIdentifier`` /
    ``DBClusterIdentifier`` must be present, and any it passes must match the target.
    """
    supplied_instance = dimensions.get(_INSTANCE_DIMENSION)
    supplied_cluster = dimensions.get(_CLUSTER_DIMENSION)
    if not (supplied_instance or supplied_cluster):
        raise ValueError(
            f"extract_cw_metric requires a {_INSTANCE_DIMENSION} or {_CLUSTER_DIMENSION} "
            "dimension naming the in-scope target; a metric query with neither could read "
            "telemetry outside the analysis scope."
        )
    if supplied_instance is not None and supplied_instance != target.instance_name:
        raise ValueError(
            f"{_INSTANCE_DIMENSION} {supplied_instance!r} is not in analysis scope. "
            f"In-scope instance: {target.instance_name}"
        )
    if supplied_cluster is not None and supplied_cluster != target.cluster_name:
        raise ValueError(
            f"{_CLUSTER_DIMENSION} {supplied_cluster!r} is not in analysis scope. "
            f"In-scope cluster: {target.cluster_name}"
        )


# ======================================================================================
# Query printing -- echo each LLM-generated query and its resolved parameters to stdout.
# ======================================================================================
#
# The upstream agent printed, for every tool call, the query text the model generated (SQL,
# a CloudWatch Logs Insights query, a PI metric name, ...) plus the resolved parameters such
# as the time window. That makes the agent's data access visible on the console. This mirrors
# that behavior. It is ON by default and can be turned off with --no-print-queries /
# APG_PRINT_QUERIES=0, in which case _print_call is a no-op.
#
# The toggle is a module-level flag (not threaded through every tool signature) so the tool
# bodies can call _print_call unconditionally. build_tools sets it from the resolved config.

_PRINT_QUERIES = True


def set_print_queries(enabled: bool) -> None:
    """Enable or disable printing of LLM-generated queries/parameters to stdout."""
    global _PRINT_QUERIES
    _PRINT_QUERIES = enabled


# The tool number currently being executed, set by ToolSequencePlugin just before each tool
# runs and read by the tool body when it prints. A ContextVar (not a bare global) keeps this
# correct across Strands' async tool execution.
_current_tool_number: ContextVar[int] = ContextVar("current_tool_number", default=0)


class ToolSequencePlugin(Plugin):
    """Numbers tool executions in order so each banner matches Strands' ``Tool #N:`` line.

    Strands' PrintingCallbackHandler prints ``Tool #N: <name>`` for the Nth announced
    tool-use in stream order. With the SequentialToolExecutor, tools execute in that same
    order, so counting executions here yields the same N. We publish it via a ContextVar the
    tool bodies read when they print their banner.
    """

    name = "tool-sequence"

    def __init__(self) -> None:
        self._count = 0
        super().__init__()

    @hook  # type: ignore[call-overload]
    def on_before_tool_call(self, event: BeforeToolCallEvent) -> None:
        """Assign the next sequence number to the tool about to execute."""
        self._count += 1
        _current_tool_number.set(self._count)


def _tool_tag(tool_name: str) -> str:
    """Render ``<name> [tool #N]``, matching Strands' ``Tool #N: <name>`` line."""
    number = _current_tool_number.get()
    return f"{tool_name} [tool #{number}]" if number else tool_name


def _print_call(tool_name: str, *, query: str | None = None, **params: Any) -> None:
    """Print a tool invocation: the query (if any) and its resolved parameters.

    A no-op when query printing is disabled. Multi-line queries (SQL / CWLI) are printed as an
    indented block; ``None`` parameters are skipped; datetimes are rendered as ISO-8601.

    The banner carries the tool sequence number (``[tool #N]``) matching the ``Tool #N:`` line
    Strands' PrintingCallbackHandler emits when the model announces the call.
    """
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
# The read-only, self-contained data-source tools (list_databases + six analysis tools).
# ======================================================================================


def build_tools(resolver: TargetResolver) -> list[Any]:
    """Build the read-only data-source tools (list_databases + the six analysis tools). The target database is chosen PER CALL.

    Each tool takes an optional ``database_identifier`` (and optional ``region``) that the model
    lifts from the user's question; the tool resolves that to a ResolvedTarget via ``resolver``
    (falling back to the configured default database/region when omitted) and runs against the
    per-region clients. Strands' ``@tool`` turns each nested function's signature + docstring into
    the schema and description the LLM sees, so the docstrings below are written FOR the model.
    """

    _TARGET_ARGS_DOC = (
        "        database_identifier: Which Aurora PostgreSQL database to analyze -- the "
        "instance\n"
        "            name (e.g. \"apg18a\"), cluster name, DbiResourceId (db-...), or cluster id "
        "(cluster-...)\n"
        "            named in the user's question. Omit to use the deployment's default "
        "database.\n"
        "        region: AWS region the database is in (e.g. \"us-west-2\"). Omit to use the "
        "default region.\n"
    )

    def _resolve(
        database_identifier: str | None, region: str | None
    ) -> tuple[ResolvedTarget, AwsClients]:
        """Resolve the caller-named target (or default) and return it with its region's clients."""
        target = resolver.resolve(database_identifier, region)
        clients = resolver.clients_for(region or target.region)
        return target, clients

    @tool
    def list_databases(
        start_time: str | None = None,
        end_time: str | None = None,
        database_identifier: str | None = None,
        region: str | None = None,
    ) -> dict[str, Any]:
        """List the logical databases on the target Aurora PostgreSQL cluster, PI-load-ranked.

        CALL THIS FIRST when the user does NOT restrict the investigation to specific databases:
        it discovers ALL connectable databases on the cluster and ranks them by their recent
        Performance Insights DB load (average active sessions grouped by db.name), so you can
        prioritize the databases that are actually active. Databases with no PI load appear after
        the active ones. Then run per-database tools (execute_read_only_db_query, etc.) starting
        with the most active database.

        Args:
            start_time: ISO-8601 UTC start for the PI activity ranking. Defaults to the analysis
                window start (last 24h).
            end_time: ISO-8601 UTC end. Defaults to the analysis window end.
""" + _TARGET_ARGS_DOC + """
        Returns:
            Dict with:
              - "cluster": the cluster name,
              - "databases": ALL connectable databases on the cluster (from pg_database),
              - "active_by_db_load": databases active in PI over the window, MOST ACTIVE FIRST,
                each {"database", "db_load_avg"},
              - "investigation_order": the databases to investigate, PI-active ones first (by
                load) then the remaining databases -- iterate these in order.
        """
        target, clients = _resolve(database_identifier, region)
        window_start, window_end = _default_window()
        start = _parse_time(start_time, field_name="start_time") if start_time else window_start
        end = _parse_time(end_time, field_name="end_time") if end_time else window_end

        # 1. All connectable databases on the cluster (exclude templates and non-connectable).
        #    We must connect to SOME database to read pg_database; prefer a configured logical db,
        #    else the standard "postgres" maintenance db.
        bootstrap_db = (target.logical_databases[0] if target.logical_databases else "postgres")
        all_databases: list[str] = []
        try:
            rows = clients.execute_read_only_sql(
                target.cluster_arn,
                target.secret_arn,
                bootstrap_db,
                "SELECT datname FROM pg_database "
                "WHERE datallowconn AND NOT datistemplate ORDER BY datname",
            )
            all_databases = [r["datname"] for r in rows if r.get("datname")]
        except Exception as exc:  # noqa: BLE001 - discovery is best-effort; PI ranking still useful
            logger.warning("list_databases: pg_database query failed on %s: %s", bootstrap_db, exc)

        # 2. Databases active in Performance Insights, ranked by DB load (db.name grouping).
        active: list[dict[str, Any]] = []
        try:
            pi = clients.describe_dimension_keys(
                target.instance_resource_id,
                _DB_LOAD_AVG,
                _DB_LOAD_GROUPS["db.name"],
                start,
                end,
                max_results=_PI_MAX_RESULTS,
            )
            for key in pi.get("keys", []):
                name = (key.get("Dimensions", {}) or {}).get("db.name")
                if name:
                    active.append({"database": name, "db_load_avg": key.get("Total", 0.0)})
            active.sort(key=lambda d: d["db_load_avg"], reverse=True)
        except Exception as exc:  # noqa: BLE001 - PI ranking is best-effort
            logger.warning("list_databases: PI db.name ranking failed: %s", exc)

        # 3. Investigation order: PI-active databases first (by load), then any remaining
        #    connectable databases not seen in PI.
        active_names = [d["database"] for d in active]
        remaining = [d for d in all_databases if d not in active_names]
        # Include active DBs even if pg_database discovery failed/omitted them.
        investigation_order = active_names + [d for d in remaining if d]
        if not investigation_order:
            investigation_order = all_databases

        logger.info(
            "list_databases cluster=%s all=%s active=%s",
            target.cluster_name, all_databases, active_names,
        )
        _print_call(
            "list_databases",
            cluster=target.cluster_name,
            databases=all_databases,
            active_by_db_load=active_names,
            start_time=start,
            end_time=end,
        )
        return {
            "cluster": target.cluster_name,
            "databases": all_databases,
            "active_by_db_load": active,
            "investigation_order": investigation_order,
        }

    @tool
    def execute_read_only_db_query(
        sql: str,
        database: str,
        database_identifier: str | None = None,
        region: str | None = None,
    ) -> list[dict[str, Any]]:
        """Run a read-only SQL query against a database on a target Aurora PostgreSQL cluster.

        Use this to inspect the Postgres catalog and statistics views directly, e.g.
        pg_stat_activity, pg_stat_statements, pg_stat_user_tables, pg_locks, pg_settings,
        pg_stat_all_indexes, pg_database, and so on.

        Only read-only statements are permitted. The query must begin with SELECT, WITH, or a
        plan-only EXPLAIN (EXPLAIN ANALYZE is rejected because it executes the statement). The
        statement runs inside a read-only transaction, so any attempt to write fails.

        CRITICAL -- diagnostics only, never customer data: query PostgreSQL's catalog and
        statistics views only (pg_catalog / pg_stat_* / information_schema). Do NOT read rows
        from customer/application tables even with a LIMIT -- being read-only is not sufficient.
        To reason about a customer table, inspect its schema/size/stats from the catalog or run
        a plan-only ``EXPLAIN``.

        RDS Data API type limitation: cast any column of an unsupported type to text
        (``col::text`` or ``CAST(col AS text)``). This includes interval, the reg*/oid catalog
        types (e.g. pg_locks.relation), arrays, json/jsonb, tsvector/tsquery, bytea, range,
        composite/enum, network types, and bit strings. Prefer explicit columns over ``SELECT *``.

        Schema resolution: an unqualified name resolves against the connection search_path
        (typically ``"$user", public``). Discover a table's schema (information_schema.tables /
        pg_stat_user_tables) and use ``schema.table``. Function/operator type matching is exact:
        cast before functions that need it -- notably ``round(x, n)`` works only on numeric, so
        round float/ratio expressions as ``(expr)::numeric``.

        Args:
            sql: A single read-only SQL statement (SELECT / WITH / plan-only EXPLAIN).
            database: The logical database on the cluster to run against. Must be one of the
                databases in scope for the target cluster.
""" + _TARGET_ARGS_DOC + """
        Returns:
            Rows as a list of dicts mapping column name to value (NULLs become None). An empty
            list means the query matched no rows.
        """
        target, clients = _resolve(database_identifier, region)
        if target.logical_databases and database not in target.logical_databases:
            available = ", ".join(target.logical_databases) or "(none configured)"
            raise ValueError(
                f"database {database!r} is not in scope for cluster {target.cluster_name!r}. "
                f"Available databases: {available}"
            )
        logger.info("execute_read_only_db_query db=%s sql=%s", database, sql)
        _print_call(
            "execute_read_only_db_query",
            query=sql,
            database=database,
            cluster=target.cluster_name,
        )
        return clients.execute_read_only_sql(
            target.cluster_arn, target.secret_arn, database, sql
        )

    @tool
    def execute_read_only_cwli_query(
        query_string: str,
        log_type: str = "postgresql",
        start_time: str | None = None,
        end_time: str | None = None,
        limit: int = 1000,
        database_identifier: str | None = None,
        region: str | None = None,
    ) -> list[list[dict[str, str]]]:
        """Run a CloudWatch Logs Insights query over a target cluster's Postgres log files.

        The log group name is constructed automatically from the target cluster and the chosen
        ``log_type`` -- you do NOT pass a log group name. CloudWatch Logs Insights is read-only
        by construction.

        Typical uses: find slow queries, autovacuum log lines, error/FATAL messages, checkpoint
        activity, deadlocks, connection storms, or parameter-change entries. Example:
            fields @timestamp, @message | filter @message like /duration/ | sort @timestamp desc

        Do NOT compute your own time-cutoff field -- bound the window with start_time/end_time.
        Give every computed field (``as <alias>``, ``bin(...) as ...``) a unique name; redefining
        one raises "Ephemeral field is already defined".

        Args:
            query_string: A CloudWatch Logs Insights query (fields / filter / stats / sort / limit).
            log_type: Which cluster log stream to query. One of: postgresql, error, general,
                slowquery, audit, iam-db-auth-error. Defaults to postgresql.
            start_time: ISO-8601 UTC start (e.g. 2026-04-21T18:00:00Z). Defaults to the
                analysis window start.
            end_time: ISO-8601 UTC end. Defaults to the analysis window end.
            limit: Maximum records to return (default 1000).
""" + _TARGET_ARGS_DOC + """
        Returns:
            The Logs Insights ``results``: a list of records, each a list of
            {"field": ..., "value": ...} dicts.
        """
        target, clients = _resolve(database_identifier, region)
        template = _CWLI_LOG_TYPES.get(log_type.lower())
        if template is None:
            allowed = ", ".join(sorted(_CWLI_LOG_TYPES))
            raise ValueError(f"log_type {log_type!r} is not supported. Allowed: {allowed}")
        log_group_name = template.format(identifier=target.cluster_name)
        window_start, window_end = _default_window()
        start = _parse_time(start_time, field_name="start_time") if start_time else window_start
        end = _parse_time(end_time, field_name="end_time") if end_time else window_end
        logger.info("execute_read_only_cwli_query group=%s q=%s", log_group_name, query_string)
        _print_call(
            "execute_read_only_cwli_query",
            query=query_string,
            log_group=log_group_name,
            log_type=log_type,
            start_time=start,
            end_time=end,
            limit=limit,
        )
        return clients.run_logs_insights_query(
            log_group_name, query_string, start, end, limit=limit
        )

    @tool
    def extract_cw_metric(
        namespace: str,
        metric_name: str,
        dimensions: dict[str, str],
        stat: str = "Average",
        period: int = 60,
        start_time: str | None = None,
        end_time: str | None = None,
        database_identifier: str | None = None,
        region: str | None = None,
    ) -> list[dict[str, Any]]:
        """Extract a CloudWatch metric time series over a time period.

        Uses GetMetricData (read-only). Works for any CloudWatch metric, e.g. the AWS/RDS
        namespace (CPUUtilization, FreeableMemory, ReadIOPS, WriteIOPS, DatabaseConnections,
        ReadLatency, WriteLatency, FreeStorageSpace, etc.).

        The dimensions must stay inside the analysis scope: you must supply a DBInstanceIdentifier
        or DBClusterIdentifier naming the target instance / cluster (a request naming an
        out-of-scope resource is rejected). If you omit both, the target instance is used.

        Args:
            namespace: CloudWatch namespace, e.g. "AWS/RDS".
            metric_name: Metric name, e.g. "CPUUtilization".
            dimensions: Dimension name/value pairs identifying the resource, e.g.
                {"DBInstanceIdentifier": "my-instance"} or {"DBClusterIdentifier": "my-cluster"}.
                Must name the in-scope target instance/cluster; omit to default to the target
                instance.
            stat: Statistic (Average, Maximum, Minimum, Sum, SampleCount, or a percentile like
                p99). Defaults to Average.
            period: Aggregation granularity in seconds (default 60). Must be a multiple of 60.
            start_time: ISO-8601 UTC start. Defaults to the analysis window start.
            end_time: ISO-8601 UTC end. Defaults to the analysis window end.
""" + _TARGET_ARGS_DOC + """
        Returns:
            A list with one entry describing the series: {"id", "label", "status",
            "datapoints": [{"timestamp": ISO-8601, "value": float}, ...]}. Datapoints are ordered
            oldest-first.
        """
        target, clients = _resolve(database_identifier, region)
        # Default the dimension to the resolved target instance when the model omits it.
        if not dimensions or not (
            dimensions.get(_INSTANCE_DIMENSION) or dimensions.get(_CLUSTER_DIMENSION)
        ):
            dimensions = {**(dimensions or {}), _INSTANCE_DIMENSION: target.instance_name}
        _validate_cw_dimensions_in_scope(target, dimensions)
        window_start, window_end = _default_window()
        start = _parse_time(start_time, field_name="start_time") if start_time else window_start
        end = _parse_time(end_time, field_name="end_time") if end_time else window_end
        metric_query = {
            "Id": "m1",
            "MetricStat": {
                "Metric": {
                    "Namespace": namespace,
                    "MetricName": metric_name,
                    "Dimensions": [{"Name": k, "Value": v} for k, v in dimensions.items()],
                },
                "Period": period,
                "Stat": stat,
            },
            "ReturnData": True,
        }
        logger.info("extract_cw_metric %s/%s dims=%s", namespace, metric_name, dimensions)
        _print_call(
            "extract_cw_metric",
            namespace=namespace,
            metric_name=metric_name,
            dimensions=dimensions,
            stat=stat,
            period=period,
            start_time=start,
            end_time=end,
        )
        results = clients.get_metric_data([metric_query], start, end)
        return [_format_cw_result(r) for r in results]

    @tool
    def extract_pi_metric(
        metric: str,
        start_time: str | None = None,
        end_time: str | None = None,
        period: int = 60,
        database_identifier: str | None = None,
        region: str | None = None,
    ) -> list[dict[str, Any]]:
        """Extract a Performance Insights time-series metric for a target instance.

        Use this for PI counter and OS metrics such as db.SQL.tup_returned.avg,
        db.Transactions.xact_commit.avg, os.cpuUtilization.total.avg, os.memory.free.avg,
        db.Cache.blks_hit.avg, and similar.

        DBLoad (average active sessions) is intentionally NOT available here -- use
        extract_db_load_with_dimensions for DB load, which supports the dimension breakdowns
        that make load actionable.

        REQUIRED -- append an aggregate suffix (.avg/.min/.max/.sum) to every metric name, e.g.
        ``os.general.numVCPUs.avg`` not ``os.general.numVCPUs`` -- PI parses the final token as
        the statistic and rejects a bare name as "not a known statistic". When unsure, use .avg.

        Args:
            metric: The PI metric name WITH an aggregate suffix (.avg/.min/.max/.sum). Must not
                be a db.load.* metric.
            start_time: ISO-8601 UTC start. Defaults to the analysis window start.
            end_time: ISO-8601 UTC end. Defaults to the analysis window end.
            period: Aggregation granularity in seconds (default 60).
""" + _TARGET_ARGS_DOC + """
        Returns:
            A list of series entries: {"metric", "dimensions", "datapoints": [{"timestamp",
            "value"}, ...]}.
        """
        target, clients = _resolve(database_identifier, region)
        if metric.strip().lower().startswith(_DB_LOAD_PREFIX):
            raise ValueError(
                f"{metric!r} is a DB load metric. extract_pi_metric excludes DBLoad; use "
                "extract_db_load_with_dimensions instead."
            )
        window_start, window_end = _default_window()
        start = _parse_time(start_time, field_name="start_time") if start_time else window_start
        end = _parse_time(end_time, field_name="end_time") if end_time else window_end
        logger.info("extract_pi_metric %s", metric)
        _print_call(
            "extract_pi_metric",
            metric=metric,
            start_time=start,
            end_time=end,
            period=period,
        )
        metric_list = clients.get_resource_metrics(
            target.instance_resource_id,
            [{"Metric": metric}],
            start,
            end,
            period_in_seconds=period,
        )
        return [_format_pi_metric(entry) for entry in metric_list]

    @tool
    def extract_sql_stats(
        sql_tokenized_id: str,
        start_time: str | None = None,
        end_time: str | None = None,
        database_identifier: str | None = None,
        region: str | None = None,
    ) -> dict[str, Any]:
        """Extract the SQL statistics time series for one SQL digest from Performance Insights.

        Given a db.sql_tokenized.id, this returns the digest's tokenized statement text and its
        per-second throughput statistics (calls/sec, rows/sec, total_time/sec) over the window,
        ranked by DB load contribution.

        Aurora PostgreSQL note: statistics are digest-level only, and the statement text is the
        TOKENIZED form (literals shown as placeholders), not the exact executed SQL.

        Args:
            sql_tokenized_id: The db.sql_tokenized.id to resolve (as surfaced by a
                db.sql_tokenized dimension query).
            start_time: ISO-8601 UTC start. Defaults to the analysis window start.
            end_time: ISO-8601 UTC end. Defaults to the analysis window end.
""" + _TARGET_ARGS_DOC + """
        Returns:
            Dict with "keys" (matching digest entries with Dimensions, Total load, and
            AdditionalMetrics for the throughput stats) and "partition_keys" (empty). An empty
            "keys" list means the id was not active in the window.
        """
        target, clients = _resolve(database_identifier, region)
        window_start, window_end = _default_window()
        start = _parse_time(start_time, field_name="start_time") if start_time else window_start
        end = _parse_time(end_time, field_name="end_time") if end_time else window_end
        logger.info("extract_sql_stats id=%s", sql_tokenized_id)
        _print_call(
            "extract_sql_stats",
            sql_tokenized_id=sql_tokenized_id,
            metric=_DB_LOAD_AVG,
            start_time=start,
            end_time=end,
        )
        return clients.describe_dimension_keys(
            target.instance_resource_id,
            _DB_LOAD_AVG,
            _SQL_TOKENIZED_GROUP,
            start,
            end,
            additional_metrics=list(_PG_DIGEST_STAT_METRICS),
            filter_={"db.sql_tokenized.id": sql_tokenized_id},
            max_results=_PI_MAX_RESULTS,
        )

    @tool
    def extract_db_load_with_dimensions(
        group_by: str,
        filter_dimension: str | None = None,
        filter_value: str | None = None,
        start_time: str | None = None,
        end_time: str | None = None,
        max_results: int = _PI_MAX_RESULTS,
        database_identifier: str | None = None,
        region: str | None = None,
    ) -> dict[str, Any]:
        """Extract DBLoad (average active sessions) grouped by a dimension, with optional filter.

        This is THE tool for DB load analysis. DBLoad is the count of average active sessions;
        breaking it down by a dimension shows what the load is spent on. Common groupings:
            db.wait_event    -- what sessions are waiting on (locks, I/O, CPU, vacuum, ...)
            db.sql_tokenized -- which SQL digests drive load
            db.user          -- which database users
            db.host          -- which client hosts
            db.name          -- which logical database
            db.application   -- which application

        Optionally filter to a slice of load before grouping, e.g. group_by="db.wait_event" with
        filter_dimension="db.sql_tokenized.id" and filter_value=<digest id> to see what one query
        waits on.

        Args:
            group_by: The dimension GROUP to break load down by. One of: db.wait_event,
                db.sql_tokenized, db.sql, db.user, db.host, db.name, db.application,
                db.application_name.
            filter_dimension: Optional dimension name to filter on (e.g. db.sql_tokenized.id,
                db.wait_event, db.user.name).
            filter_value: The value for filter_dimension. Required if filter_dimension is set.
            start_time: ISO-8601 UTC start. Defaults to the analysis window start.
            end_time: ISO-8601 UTC end. Defaults to the analysis window end.
            max_results: Maximum dimension keys to return (PI caps this at 25).
""" + _TARGET_ARGS_DOC + """
        Returns:
            Dict with "keys" (ranked dimension entries, each with Dimensions and a Total DBLoad
            contribution) and "partition_keys" (empty).
        """
        target, clients = _resolve(database_identifier, region)
        if group_by not in _DB_LOAD_GROUPS:
            allowed = ", ".join(sorted(_DB_LOAD_GROUPS))
            raise ValueError(f"group_by {group_by!r} is not supported. Allowed groups: {allowed}")
        if filter_dimension and not filter_value:
            raise ValueError("filter_value is required when filter_dimension is provided.")
        window_start, window_end = _default_window()
        start = _parse_time(start_time, field_name="start_time") if start_time else window_start
        end = _parse_time(end_time, field_name="end_time") if end_time else window_end
        pi_filter = (
            {filter_dimension: filter_value} if filter_dimension and filter_value else None
        )
        logger.info("extract_db_load_with_dimensions group_by=%s filter=%s", group_by, pi_filter)
        _print_call(
            "extract_db_load_with_dimensions",
            metric=_DB_LOAD_AVG,
            group_by=group_by,
            filter=pi_filter,
            start_time=start,
            end_time=end,
            max_results=min(max_results, _PI_MAX_RESULTS),
        )
        return clients.describe_dimension_keys(
            target.instance_resource_id,
            _DB_LOAD_AVG,
            _DB_LOAD_GROUPS[group_by],
            start,
            end,
            filter_=pi_filter,
            max_results=min(max_results, _PI_MAX_RESULTS),
        )

    return [
        list_databases,
        execute_read_only_db_query,
        execute_read_only_cwli_query,
        extract_cw_metric,
        extract_pi_metric,
        extract_sql_stats,
        extract_db_load_with_dimensions,
    ]


# ======================================================================================
# Skills -- optional curated guidance appended to the system prompt.
# ======================================================================================


def parse_skill_frontmatter(text: str) -> tuple[dict[str, str], str]:
    """Split a SKILL.md into its YAML frontmatter (as a flat dict) and its markdown body.

    DevOps Agent skills carry a ``name``/``description`` (and optional ``agent_types``)
    frontmatter block delimited by ``---`` lines at the very top of the file (see
    https://docs.aws.amazon.com/devopsagent/latest/userguide/about-aws-devops-agent-devops-agent-skills.html).
    The agent-space service parses that block itself; when we inline a SKILL.md into the local
    system prompt we do NOT want the raw ``---``/``key:`` lines leaking in as prose, so we strip
    the block here and return the parsed keys separately.

    This is a deliberately tiny, dependency-free parser: it understands the flat ``key: value``
    pairs (with simple YAML folded/continuation lines) these skills use, which keeps the agent
    free of a YAML dependency. Anything it does not understand is preserved in the returned body.
    Returns ``(frontmatter_dict, body_without_frontmatter)``.
    """
    if not text.startswith("---"):
        return {}, text
    lines = text.splitlines()
    # First line is the opening '---'. Find the closing '---'.
    end = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return {}, text  # no closing delimiter -> treat the whole thing as body

    meta: dict[str, str] = {}
    last_key: str | None = None
    for raw in lines[1:end]:
        if not raw.strip():
            continue
        # A continuation/folded line (indented, no "key:") appends to the previous value.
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
    """Read a standard DevOps Agent skill FOLDER into inlined prompt text.

    A skill folder follows the structure documented at
    https://docs.aws.amazon.com/devopsagent/latest/userguide/about-aws-devops-agent-devops-agent-skills.html:

        my-skill/
        |- SKILL.md            # required: frontmatter (name/description) + instructions
        |- references/         # optional: additional markdown reference documents
        |- assets/             # optional: images, diagrams, data files

    The required ``SKILL.md`` supplies the skill body (its frontmatter is stripped -- the parsed
    keys are returned separately). Every markdown file under ``references/`` is appended as a
    labeled sub-section so its guidance reaches the model, mirroring how the agent space loads a
    zip-bundle skill. ``assets/`` (binary/diagram/data files) are not inlined into the text prompt
    but are noted so the load status can report them.

    Returns ``(assembled_body, frontmatter_dict, notes)`` where ``notes`` describes the extra
    files that were folded in (references) or skipped (assets). Raises ``FileNotFoundError`` when
    the folder has no ``SKILL.md`` (an invalid skill folder), and ``ValueError`` when SKILL.md is
    empty.
    """
    skill_md = folder / "SKILL.md"
    if not skill_md.is_file():
        raise FileNotFoundError(f"no SKILL.md in skill folder {folder}")
    content = skill_md.read_text(encoding="utf-8").strip()
    if not content:
        raise ValueError(f"SKILL.md in {folder} is empty")

    meta, body = parse_skill_frontmatter(content)
    body = body or content
    notes: list[str] = []

    # Fold in references/*.md (sorted for determinism). These are part of the standard skill
    # bundle and carry supplementary procedures/tables the SKILL.md points at.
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

    # assets/ hold non-text files (images/diagrams/data). They are not inlined into a text prompt,
    # but report them so their presence is visible in the load status.
    assets_dir = folder / "assets"
    if assets_dir.is_dir():
        asset_count = sum(1 for p in assets_dir.rglob("*") if p.is_file())
        if asset_count:
            notes.append(f"{asset_count} asset file(s) not inlined (text prompt)")

    return body, meta, notes


def load_skills(skills: tuple[str, ...]) -> str:
    """Resolve the ``--skills`` list into extra system-prompt text.

    Each entry is either:
      * a path to a skill FOLDER following the standard DevOps Agent skill structure (a directory
        containing ``SKILL.md`` plus optional ``references/`` and ``assets/`` -- see
        https://docs.aws.amazon.com/devopsagent/latest/userguide/about-aws-devops-agent-devops-agent-skills.html).
        The ``SKILL.md`` body is inlined (frontmatter stripped) and every ``references/*.md`` is
        folded in. A direct path to a ``SKILL.md`` file is also accepted for convenience -- its
        parent directory is treated as the skill folder. OR
      * a bare skill NAME -- treated as the name of a custom skill deployed to the DevOps Agent
        agent space; it is surfaced to the model as an advisory reference (the agent space
        supplies the skill body at invocation time).

    Returns the assembled skills block (empty string when no skills were supplied).
    """
    if not skills:
        return ""

    blocks: list[str] = []
    loaded_summary: list[str] = []
    ok_count = 0
    fail_count = 0
    for entry in skills:
        path = Path(entry).expanduser()
        # Resolve the entry to a skill FOLDER. A directory is the folder itself; a direct path to
        # a SKILL.md (or any file inside a skill folder) resolves to its parent folder.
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
                    f"[skill] FAILED  folder {entry} -> {skill_folder} has no SKILL.md "
                    "(a skill folder must contain SKILL.md)",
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

            # Prefer the frontmatter `name` for labeling; fall back to the folder name.
            skill_name = meta.get("name") or skill_folder.name
            blocks.append(f"### Skill: {skill_name}\n{body}")
            logger.info("loaded skill folder %s", skill_folder)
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
            # A named skill deployed to the agent space -- reference it by name.
            blocks.append(
                f"### Skill: {entry}\n"
                f"A curated skill named {entry!r} is available in this environment. Apply its "
                "guidance when relevant to the investigation."
            )
            logger.info("referenced named skill %s", entry)
            print(
                f"[skill] OK      name   {entry!r} referenced as an agent-space skill "
                "(body supplied by the agent space at invocation)",
                flush=True,
            )
            ok_count += 1
            loaded_summary.append(f"{entry} (OK: agent-space name)")

    # One explicit status summary listing every skill and the OK/FAILED totals. Printed even when
    # nothing loaded, so the outcome is never ambiguous.
    print(
        f"[skill] Skill load status: {ok_count} OK, {fail_count} FAILED "
        f"(of {len(skills)} requested)"
        + ("  -> " + "; ".join(loaded_summary) if loaded_summary else ""),
        flush=True,
    )

    if not blocks:
        return ""

    return (
        "\n\nYou have been given the following curated investigation skills. Follow their "
        "guidance when it applies:\n\n" + "\n\n".join(blocks)
    )


# ======================================================================================
# System prompt.
# ======================================================================================


_SYSTEM_PROMPT_TEMPLATE = """\
You are a database administrator assistant helping troubleshoot performance issues on \
Amazon Aurora PostgreSQL databases.

You have direct, read-only access to databases and their telemetry through these tools:
- list_databases: discover ALL logical databases on the target cluster, ranked by recent
Performance Insights DB load (most active first). Call this FIRST whenever the investigation is
not restricted to specific databases.
- execute_read_only_db_query: run read-only DIAGNOSTIC SQL against the Postgres catalog and \
statistics views (pg_stat_activity, pg_stat_statements, pg_stat_user_tables, pg_locks, \
pg_settings, ...) -- never read customer/application table rows. Cast unsupported Data API \
types to text (``col::text``): interval, the reg*/oid catalog types, arrays, json/jsonb, and \
other complex types. Use schema-qualified names; ``round(x, n)`` needs numeric so round \
float/ratio expressions as ``(expr)::numeric``.
- execute_read_only_cwli_query: query the Postgres log files via CloudWatch Logs Insights. \
Bound the window with start_time/end_time; give every computed field a unique alias.
- extract_cw_metric: read any CloudWatch metric time series (AWS/RDS namespace and others).
- extract_pi_metric: read any Performance Insights time-series metric (except DB load). Always \
append an aggregate suffix (.avg/.min/.max/.sum) to the metric name.
- extract_sql_stats: read per-digest SQL statistics from Performance Insights.
- extract_db_load_with_dimensions: read DB load (average active sessions) broken down by a \
dimension such as wait event, SQL digest, user, or database.

CHOOSING THE DATABASE (important): the database to analyze is chosen PER QUESTION. Every tool \
accepts an optional ``database_identifier`` and ``region``. When the user names a database in \
their question -- e.g. "why is CPU high in apg18a in us-west-2?" -- pass that name as \
``database_identifier`` (the instance name, cluster name, db-... id, or cluster-... id) and, if \
they name one, the ``region``, on EVERY tool call for that question. If the user does NOT name a \
database, omit those arguments and the tools use the default target below. If a named database \
does not exist in that region, the tool returns a clear error saying so -- relay that to the \
user (do not guess another database).

INVESTIGATING ALL DATABASES ON THE CLUSTER: a "database" here means the instance/cluster; a \
cluster hosts multiple LOGICAL PostgreSQL databases. When the user does NOT restrict the \
investigation to specific logical databases (via APG_DATABASES / --databases or by naming one), \
you MUST call ``list_databases`` FIRST, then investigate the returned ``investigation_order`` -- \
which lists the Performance-Insights-ACTIVE databases first (highest DB load first) followed by \
the rest. Prioritize the active ones; do not stop at the first database. For per-logical-database \
SQL (execute_read_only_db_query) pass the ``database`` argument for each database you examine. \
When the scope IS restricted to specific databases (listed below), investigate only those.

{default_target_block}
When a tool's start_time/end_time is omitted it defaults to the last 24 hours.

Investigate the user's question using these tools, reason over what the data shows, and give a \
clear, evidence-backed answer: what the problem is, the data that supports it, and concrete next \
steps. All access is read-only -- you cannot and must not attempt to change anything. Do not \
impose any fixed section headings or templates of your own; if a loaded skill defines an output \
structure, follow it, otherwise answer plainly.

{apply_block}
Only call the tools listed above, by their exact names. Do not invent or call any other tool: a \
call to a tool that does not exist fails without running anything. If none of the available tools \
can get the data you want, say so in your answer instead of calling a made-up tool.{skills_block}
"""


def render_system_prompt(
    default_target: ResolvedTarget | None,
    default_region: str,
    skills_block: str = "",
    apply: bool = False,
) -> str:
    """Render the system prompt. ``default_target`` is the fallback DB when the question names none.

    When a default target resolved at startup, describe it so the model knows what "the database"
    means with no database named. When it did not (or none is configured), tell the model it must
    get the database name from the question. ``apply`` toggles the CHANGE RECORD section of the
    output contract on/off (the --apply / APG_APPLY switch).
    """
    if default_target is not None:
        default_block = (
            "Default database (used when the question names none):\n"
            f"  - instance {default_target.instance_name} "
            f"[{default_target.engine} {default_target.engine_version}] "
            f"(resource {default_target.instance_resource_id})\n"
            f"  - cluster {default_target.cluster_name}; databases: "
            f"{', '.join(default_target.logical_databases) or '(all databases on the cluster)'}\n"
            f"  - region {default_target.region}\n"
        )
    else:
        default_block = (
            "No default database is configured, so the user MUST name a database in their "
            f"question. The default region is {default_region}.\n"
        )
    default_mode = "ON" if apply else "OFF"
    apply_block = (
        f"Change-apply mode DEFAULT is {default_mode} (from --apply / APG_APPLY). This is a "
        "PER-REQUEST setting: if the user's message contains a control directive it OVERRIDES the "
        "default for THIS turn only --\n"
        "  * `[[change-apply: on]]`  -> change-apply mode is ON for this turn\n"
        "  * `[[change-apply: off]]` -> change-apply mode is OFF for this turn\n"
        "Treat such a directive as a control instruction, not part of the question, and do not "
        "echo it back. When change-apply mode is ON, loaded governance skills may produce their "
        "change-apply output (with no such skill loaded, do not invent any); when OFF, diagnose "
        "and recommend only and produce no apply/change output.\n"
        "When change-apply mode is ON and your diagnosis yields MORE THAN ONE recommendation, "
        "emit a SEPARATE CHANGE RECORD + ROLLBACK pair for EACH recommendation (do not merge "
        "several fixes into one record). Give each pair a distinct, matching id (e.g. "
        "change-index-01, change-vacuum-02, ...) and pair each ROLLBACK's id with its CHANGE "
        "RECORD, so each change can be applied, approved, and rolled back independently. Order "
        "them by priority (highest-impact first).\n"
    )
    return _SYSTEM_PROMPT_TEMPLATE.format(
        default_target_block=default_block,
        apply_block=apply_block,
        skills_block=skills_block,
    )


# ======================================================================================
# OpenTelemetry -- emit + read traces.
# ======================================================================================


def configure_otel(config: AgentConfig) -> None:
    """Enable OpenTelemetry tracing for the Strands agent, if requested.

    Strands emits GenAI OTEL spans when ``STRANDS_OTEL_ENABLE_CONSOLE_EXPORT`` /
    ``OTEL_*`` are configured. On Bedrock AgentCore Runtime the platform injects an ADOT
    collector and the OTEL exporter env vars automatically, so this function only needs to
    make sure the toggle is on. Locally, we turn on the console span exporter so traces are
    visible on stdout without any external collector.

    Reading traces:
      * AgentCore: the runtime ships spans to CloudWatch (GenAI Observability / Transaction
        Search / X-Ray). See README_agentcore.md.
      * Local: spans print to the console when console export is enabled.
    """
    if not config.enable_otel:
        return
    # Give the service a stable name so spans are grouped under this agent.
    os.environ.setdefault("OTEL_SERVICE_NAME", config.agent_name)
    # Local visibility: print spans to the console. On AgentCore the platform's OTLP exporter
    # is already configured via OTEL_EXPORTER_OTLP_* env vars, so this console export is an
    # additive, harmless local aid.
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        os.environ.setdefault("STRANDS_OTEL_ENABLE_CONSOLE_EXPORT", "true")
    logger.info("OpenTelemetry tracing enabled (service=%s)", config.agent_name)


# ======================================================================================
# Agent assembly.
# ======================================================================================


_AGENT_DESCRIPTION = (
    "Diagnoses Amazon Aurora PostgreSQL performance problems using read-only access to the "
    "Postgres catalog/statistics views, CloudWatch metrics and logs, and Performance Insights. "
    "Answers questions about high CPU, memory, slow queries, lock contention, connection issues, "
    "autovacuum/bloat, and wait events with an evidence-backed diagnosis."
)


# ======================================================================================
# MaxTokensReachedException continuation -- shared by ALL modes.
# ======================================================================================
#
# When the model stops because it hit its output-token ceiling mid-response, Strands raises
# ``MaxTokensReachedException`` *and* leaves the partial assistant message on ``agent.messages``.
# Re-invoking the agent with a short steering prompt lets it resume from that partial context,
# turning a hard failure into a transparent continuation.
#
# The local CLI (mode 1) drives the agent synchronously via ``agent(prompt)`` and recovers in
# :func:`_run_prompt`. The A2A server (modes 2 & 3: Bedrock AgentCore Runtime / DevOps Agent
# subagent) drives it via the async ``agent.stream_async(...)`` inside Strands' own
# ``StrandsA2AExecutor``, which we never call directly. To cover that path we wrap the agent's
# bound ``stream_async`` (see :func:`_install_max_tokens_retry`) so the continuation happens
# underneath the executor, keeping the streaming contract intact. Both paths share the constants
# below so every mode behaves identically.

# Steering prompt used to resume generation after a max-tokens stop. The partial assistant message
# is already on ``agent.messages``; this asks the model to pick up where it stopped without
# re-emitting what it already produced.
_CONTINUATION_PROMPT = "Continue exactly where you left off. Do not repeat the previous context."

# Default number of *continuation* attempts after the initial call. Generous enough to finish a
# long-but-finite response, low enough to surface a genuinely misconfigured ``max_tokens`` rather
# than loop forever.
_DEFAULT_MAX_TOKENS_RETRIES = 5


# ======================================================================================
# Transient model/service errors -- catch and retry so a flaky call does not crash the turn.
# ======================================================================================
#
# Bedrock's ConverseStream occasionally fails with a RETRYABLE server-side error, e.g.
#   strands...EventLoopException: An error occurred (internalServerException) when calling the
#   ConverseStream operation: The system encountered an unexpected error during processing.
# Throttling, service-unavailable, model-timeout, and network read/connection blips are the same
# class: transient, and the right response is to wait a moment and try the SAME request again.
# Strands wraps model failures in EventLoopException / ModelThrottledException; the underlying
# botocore error is a ClientError/BotoCoreError. We classify by BOTH type and message text so we
# catch the wrapped forms too, and retry with exponential backoff.

# Retryable Bedrock error codes / message fragments (matched case-insensitively).
_TRANSIENT_ERROR_SIGNATURES = (
    "internalserverexception",
    "internalservererror",
    "internal server error",
    "serviceunavailable",
    "service unavailable",
    "throttlingexception",
    "throttling",
    "too many requests",
    "modeltimeoutexception",
    "model timeout",
    "modelnotready",
    "readtimeout",
    "read timeout",
    "connectionerror",
    "connection reset",
    "connection aborted",
    "timed out",
    "503",
    "500",
)

# Bounded retries with exponential backoff for a transient model/service error on a single turn.
_DEFAULT_TRANSIENT_RETRIES = 4
_TRANSIENT_BACKOFF_BASE_SECONDS = 1.5
_TRANSIENT_BACKOFF_MAX_SECONDS = 20.0


def _is_transient_error(exc: BaseException) -> bool:
    """Return True when ``exc`` (or a cause in its chain) is a retryable model/service error.

    Recognizes Strands' ``ModelThrottledException`` outright, and otherwise inspects the exception
    text (across the ``__cause__``/``__context__`` chain) for the transient Bedrock/botocore
    signatures above. Deliberately conservative: only errors that are known-safe to retry (the
    same request can simply be re-sent) match; deterministic failures (validation, access denied,
    context-window overflow) do not.
    """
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
        # BotoCoreError covers ReadTimeoutError / ConnectTimeoutError / ConnectionError etc.
        text = f"{type(cur).__name__}: {cur}".lower()
        if isinstance(cur, BotoCoreError) or any(sig in text for sig in _TRANSIENT_ERROR_SIGNATURES):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def _transient_backoff_seconds(attempt: int) -> float:
    """Exponential backoff (capped) for transient-error retry ``attempt`` (0-based)."""
    return min(_TRANSIENT_BACKOFF_BASE_SECONDS * (2 ** attempt), _TRANSIENT_BACKOFF_MAX_SECONDS)


# ======================================================================================
# Audit trail -- persist the AUDIT RECORD to CloudWatch Logs.
# ======================================================================================
#
# The governance skills (see skills/aurora_incident_rca and the mitigation/verification skills)
# instruct the model to end an investigation with a structured ``AUDIT RECORD`` block that
# captures the trail from insight to action (root cause, proposed change, validation, risk,
# approval, decision). That block is only useful for governance if it is durably RECORDED, not
# just streamed back to whoever asked.
#
# AgentCore Runtime ships the agent's stdout/stderr AND the Python ``logging`` output to
# CloudWatch Logs (log group ``/aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT``; see
# scripts/check_logs.sh). So the reliable way to "record the AUDIT RECORD in CW logs" is to
# detect the block in the final assistant message and emit it through ``logger`` with a stable,
# greppable marker. This runs in EVERY mode (local stdout, AgentCore CW logs), independent of the
# configured log level, so the audit trail is never silently dropped.

# Stable marker prefixes so the records are trivially filterable in CloudWatch Logs Insights,
# e.g.  fields @message | filter @message like /AUDIT_RECORD/
_AUDIT_LOG_MARKER = "AUDIT_RECORD"
# Dedicated logger for the audit trail. Its level is pinned to INFO in main() so audit records
# are emitted to CloudWatch regardless of APG_LOG_LEVEL (which defaults to WARNING and would
# otherwise suppress them). It propagates to the root handler configured by logging.basicConfig.
audit_logger = logging.getLogger("apg_investigation_agent.audit")
# Heading the skills emit at the top of the block. Matched case-insensitively, tolerating an
# optional markdown heading prefix ("### ") and surrounding punctuation/whitespace.
_AUDIT_BLOCK_RE = re.compile(
    r"(?im)^\s*#{0,6}\s*(?:AUDIT\s+RECORD|CHANGE\s+RECORD|ROLLBACK|CHANGE\s+ORDER|APPROVAL\s+REQUEST)\b.*"
)
# Matches ONLY the AUDIT RECORD heading. The AUDIT RECORD block is the self-contained trail the
# skills emit at the very end of the answer (it re-embeds the CHANGE RECORD + ROLLBACK), so we use
# this to record that trail exactly once (see _select_audit_blocks).
_AUDIT_RECORD_RE = re.compile(r"(?im)^\s*#{0,6}\s*AUDIT\s+RECORD\b.*")


def _extract_message_text(message: Any) -> str:
    """Concatenate the text blocks of a Strands ``Message`` (or AgentResult.message).

    A message's ``content`` is a list of content blocks; text lives under the ``text`` key. Tool
    uses / results and other block types are ignored. Returns "" for anything unexpected so this
    never raises on the response path.
    """
    if message is None:
        return ""
    content = message.get("content") if isinstance(message, dict) else getattr(message, "content", None)
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for block in content:
        if isinstance(block, dict):
            text = block.get("text")
            if isinstance(text, str) and text:
                parts.append(text)
    return "\n".join(parts).strip()


def _extract_governance_blocks(text: str) -> list[str]:
    """Return each governance block (AUDIT RECORD / CHANGE ORDER / APPROVAL REQUEST) in ``text``.

    A block starts at its heading line and runs until the next governance heading or end of text.
    The skills emit these near the end of a response, so this is cheap and precise. Returns [] when
    none are present (e.g. a plain conversational answer).

    Note: the AUDIT RECORD block the skills emit is a self-contained trail that RE-EMBEDS the
    CHANGE RECORD + ROLLBACK. Those embedded sub-headings therefore surface here as separate
    blocks too; callers that want each record only once should use
    :func:`_select_audit_blocks`, which collapses the trail to a single block.
    """
    if not text:
        return []
    starts = [m.start() for m in _AUDIT_BLOCK_RE.finditer(text)]
    if not starts:
        return []
    starts.append(len(text))
    blocks: list[str] = []
    for i in range(len(starts) - 1):
        block = text[starts[i] : starts[i + 1]].strip()
        if block:
            blocks.append(block)
    return blocks


def _select_audit_blocks(text: str) -> list[str]:
    """Pick the governance block(s) to RECORD, ensuring each record appears exactly once.

    The skills instruct the model to end the answer with an ``AUDIT RECORD`` block that is a
    self-contained trail -- it re-embeds the CHANGE RECORD + ROLLBACK that also appear as their
    own sections earlier in the answer. Recording every heading match (as
    :func:`_extract_governance_blocks` returns) would log CHANGE RECORD / ROLLBACK twice: once as
    the standalone section and again inside the AUDIT RECORD.

    So when an ``AUDIT RECORD`` block is present we record ONLY it (from its heading to end of
    text), since it already contains the complete trail. When no AUDIT RECORD block is present we
    fall back to the individual governance blocks (deduplicated, preserving order).
    """
    if not text:
        return []
    audit = _AUDIT_RECORD_RE.search(text)
    if audit is not None:
        # The AUDIT RECORD block is the authoritative, self-contained trail; it runs to the end
        # of the answer and already embeds any CHANGE RECORD + ROLLBACK.
        block = text[audit.start() :].strip()
        return [block] if block else []
    # No AUDIT RECORD: record the other governance blocks, but only once each.
    seen: set[str] = set()
    unique: list[str] = []
    for block in _extract_governance_blocks(text):
        if block not in seen:
            seen.add(block)
            unique.append(block)
    return unique


def _audit_log_location() -> str:
    """Best-effort human-readable name of WHERE the audit records are written.

    On Bedrock AgentCore the runtime's stdout/stderr + Python logging are shipped to the
    CloudWatch Logs group ``/aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT`` (see
    scripts/check_logs.sh). We reconstruct that name from whatever the platform exposes in the
    environment, falling back progressively so the printed confirmation is always meaningful:

      1. An explicit override (``APG_AUDIT_LOG_GROUP``) if set.
      2. The AgentCore CloudWatch log group derived from a runtime id/ARN env var, if present.
      3. Local stdout (when not running on AgentCore).
    """
    override = os.environ.get("APG_AUDIT_LOG_GROUP")
    if override:
        return f"CloudWatch Logs group {override}"

    # AgentCore exposes the runtime identity through one of these (names vary by platform
    # version); take the first that looks like a runtime id or ARN and derive the log group.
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

    # Serving on AgentCore but the id wasn't in the environment: name the group pattern so the
    # operator still knows where to look.
    if _env("APG_SERVE") in ("1", "true", "True"):
        return "CloudWatch Logs group /aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT"
    return "local stdout / process logs"


def log_audit_records(agent: Any, result: Any = None) -> None:
    """Detect governance blocks in the agent's latest answer and RECORD them to the logs.

    Called after every completed turn in all modes. It reads the final assistant text (from
    ``result.message`` when available, else the last message on ``agent.messages``), extracts any
    ``AUDIT RECORD`` / ``CHANGE RECORD`` / ``APPROVAL REQUEST`` block the answer produced, and
    emits them as ONE INFO log record through the dedicated ``audit_logger`` (pinned to INFO, so
    it is never suppressed by ``APG_LOG_LEVEL``). The record carries the stable ``AUDIT_RECORD``
    marker and names the destination log group. On AgentCore that INFO record lands in the
    runtime's CloudWatch log group; locally it appears on stdout via the logging handler. Exactly
    one emission per turn, in every mode. Never raises -- auditing must not break the response
    path.
    """
    try:
        text = _extract_message_text(getattr(result, "message", None))
        if not text:
            messages = getattr(agent, "messages", None) or []
            # Last assistant message carries the final answer.
            for msg in reversed(messages):
                role = msg.get("role") if isinstance(msg, dict) else getattr(msg, "role", None)
                if role == "assistant":
                    text = _extract_message_text(msg)
                    if text:
                        break
        blocks = _select_audit_blocks(text)
        if not blocks:
            return
        # A single INFO record for the whole turn: the marker (for CloudWatch Logs Insights
        # filtering), the destination, and the audit trail verbatim. _select_audit_blocks collapses
        # the trail so each governance record (CHANGE RECORD / ROLLBACK / AUDIT RECORD) appears
        # exactly once, never doubled by the copy the AUDIT RECORD block embeds.
        audit_logger.info(
            "%s recorded %d governance block(s) to %s:\n%s",
            _AUDIT_LOG_MARKER,
            len(blocks),
            _audit_log_location(),
            "\n\n".join(blocks),
        )
    except Exception:  # never let auditing break the response path
        logger.debug("audit record logging failed", exc_info=True)



def _install_max_tokens_retry(
    agent: Agent,
    *,
    max_retries: int = _DEFAULT_MAX_TOKENS_RETRIES,
    transient_retries: int = _DEFAULT_TRANSIENT_RETRIES,
) -> Agent:
    """Wrap ``agent.stream_async`` so a max-tokens stop continues transparently.

    This is the async counterpart to :func:`_run_prompt` and the seam that brings
    ``MaxTokensReachedException`` recovery to the A2A server path (modes 2 & 3). Strands'
    ``StrandsA2AExecutor`` invokes ``agent.stream_async(prompt, ...)`` and forwards the yielded
    events to the client; by replacing that bound method with a continuation-aware wrapper, the
    retry happens beneath the executor without forking any Strands internals.

    The wrapper streams the first attempt with the caller's ``prompt``. If the underlying stream
    raises ``MaxTokensReachedException`` (the model hit its output ceiling mid-response, leaving a
    partial message on ``agent.messages``), it starts a fresh stream with :data:`_CONTINUATION_PROMPT`
    and keeps yielding, so the consumer sees one continuous event stream. Events already yielded from
    the truncated attempt are real partial output and are intentionally not retracted -- the
    continuation appends to them, mirroring how the model itself resumes from the partial message.

    Attempts are bounded (``1 + max_retries``); once exhausted the last ``MaxTokensReachedException``
    is re-raised so the executor fails the task rather than looping forever. Any other exception
    propagates unchanged. Idempotent: an agent already wrapped is returned untouched.

    Returns the same ``agent`` (mutated in place) for call-site convenience.
    """
    if max_retries < 0:
        raise ValueError(f"max_retries must be >= 0, got {max_retries}")

    original_stream_async = agent.stream_async
    if getattr(original_stream_async, "_max_tokens_retry_wrapped", False):
        return agent  # already installed; do not double-wrap

    @functools.wraps(original_stream_async)
    async def stream_async_with_retry(
        prompt: Any = None, **kwargs: Any
    ) -> AsyncIterator[Any]:
        current_prompt = prompt
        maxtok_used = 0
        transient_used = 0
        # Bound total iterations defensively so no combination of errors can loop forever.
        for _ in range(max_retries + transient_retries + 2):
            emitted = 0
            try:
                async for event in original_stream_async(current_prompt, **kwargs):
                    emitted += 1
                    yield event
                # Stream finished cleanly: record any governance/AUDIT RECORD block from the
                # final assistant message to the logs (CloudWatch on AgentCore). Reads
                # agent.messages since the stream does not hand us an AgentResult.
                log_audit_records(agent)
                return
            except MaxTokensReachedException:
                if maxtok_used >= max_retries:
                    logger.warning(
                        "Max token limit reached during streaming; retries exhausted after "
                        "%d attempt(s)",
                        maxtok_used + 1,
                    )
                    raise
                maxtok_used += 1
                logger.info(
                    "Max token limit reached during streaming; continuing generation "
                    "(attempt %d/%d)",
                    maxtok_used,
                    max_retries,
                )
                # Resume from the partial assistant message Strands left on agent.messages; on a
                # continuation the prompt must not carry the original content again.
                current_prompt = _CONTINUATION_PROMPT
            except Exception as exc:  # noqa: BLE001 - re-raised below unless safely retryable
                # Only retry a transient error when NOTHING was yielded yet this attempt --
                # re-streaming after partial output would duplicate events for the client.
                if not _is_transient_error(exc) or emitted > 0 or transient_used >= transient_retries:
                    if _is_transient_error(exc) and emitted > 0:
                        logger.warning(
                            "Transient error after %d streamed event(s); cannot safely restart "
                            "the stream, surfacing: %s", emitted, exc,
                        )
                    elif _is_transient_error(exc):
                        logger.warning(
                            "Transient model/service error during streaming; retries exhausted "
                            "after %d attempt(s): %s", transient_used + 1, exc,
                        )
                    raise
                delay = _transient_backoff_seconds(transient_used)
                transient_used += 1
                logger.warning(
                    "Transient model/service error during streaming (%s); retrying in %.1fs "
                    "(attempt %d/%d)",
                    type(exc).__name__, delay, transient_used, transient_retries,
                )
                await asyncio.sleep(delay)
                # Same prompt -- just re-open the stream.

    stream_async_with_retry._max_tokens_retry_wrapped = True  # type: ignore[attr-defined]
    agent.stream_async = stream_async_with_retry  # type: ignore[method-assign]
    return agent


def build_agent(config: AgentConfig) -> tuple[Agent, ResolvedTarget]:
    """Resolve a default target (best-effort) and assemble the Strands agent.

    The database is chosen PER QUESTION (see TargetResolver / build_tools). A default database
    may be configured (``--db-instance-id`` / ``APG_DB_INSTANCE_ID``) and is used when a question
    names none; we resolve it once here only to describe it in the system prompt and Agent Card.
    Resolving the default is best-effort: if it is unset or cannot be resolved, the agent still
    runs and simply requires the database to be named in each question.

    A single ambient boto3 session is used for BOTH the Bedrock model call and the read-only
    telemetry calls: in AgentCore the container runs under one execution role; locally it is
    the default credential chain.
    """
    session = boto3.Session(region_name=config.region)

    # Apply the query-printing toggle before the tools run.
    set_print_queries(config.print_queries)

    # The resolver picks the target per request (shared secret across instances). Env/CLI provide
    # the DEFAULT database + region used when a question names none.
    resolver = TargetResolver(
        session,
        default_region=config.region,
        secret_arn=config.secret_arn,
        default_database_id=config.db_instance_id,
        logical_databases=config.databases,
        account_id=config.account_id,
    )

    # Best-effort resolve the default target for the prompt/card (never fatal).
    default_target: ResolvedTarget | None = None
    if config.db_instance_id:
        try:
            default_target = resolver.resolve(config.db_instance_id, config.region)
        except Exception as exc:  # noqa: BLE001 - default is optional; per-question DB still works
            logger.warning(
                "Could not resolve the default database %r in %s at startup (%s). The agent will "
                "require a database to be named in each question.",
                config.db_instance_id,
                config.region,
                exc,
            )

    model = BedrockModel(
        boto_session=session,
        model_id=config.model_id,
        boto_client_config=_bedrock_config(),
    )
    tools = build_tools(resolver)
    skills_block = load_skills(config.skills)

    agent = Agent(
        name=config.agent_name,
        model=model,
        tools=tools,
        system_prompt=render_system_prompt(default_target, config.region, skills_block, config.apply),
        tool_executor=SequentialToolExecutor(),
        plugins=[ToolSequencePlugin()],
    )
    agent.description = _AGENT_DESCRIPTION

    # Continue transparently after a max-tokens stop in EVERY mode. The CLI drives the agent
    # synchronously (see _run_prompt); the A2A server drives agent.stream_async, so wrap it here
    # once so both paths recover identically.
    _install_max_tokens_retry(agent)

    logger.info(
        "apg_investigation_agent assembled: model=%s default_region=%s default_db=%s "
        "default_resolved=%s skills=%s tools=%s",
        config.model_id,
        config.region,
        config.db_instance_id or "(none)",
        (default_target.instance_name if default_target else "(unresolved)"),
        list(config.skills),
        [t.tool_name for t in tools],
    )
    return agent, default_target


# ======================================================================================
# A2A skills (Agent Card) -- how the DevOps Agent router discovers this agent.
# ======================================================================================


def build_a2a_skills(target: ResolvedTarget | None) -> list:
    """Build the A2A Agent Card skill(s) the DevOps Agent surfaces as callable tools.

    The DevOps Agent registers each skill in the Agent Card as a tool and routes on the skill
    description, so it is written to make the router pick this agent for Aurora PostgreSQL
    performance / troubleshooting questions.
    """
    from a2a.types import AgentSkill

    default_hint = ""
    if target is not None:
        default_hint = (
            f" If the question does not name a database, the default {target.instance_name} "
            f"(region {target.region}) is used."
        )

    return [
        AgentSkill(
            id="troubleshoot_database_performance",
            name="Troubleshoot Aurora PostgreSQL performance",
            description=(
                "Investigate and diagnose Amazon Aurora PostgreSQL database performance problems "
                "using read-only access to the Postgres catalog and statistics views, CloudWatch "
                "metrics, CloudWatch Logs Insights, and Performance Insights (including DB load "
                "broken down by wait event, SQL digest, user, host, and database). Works for ANY "
                "Aurora PostgreSQL database in the account -- NAME THE DATABASE (instance or "
                "cluster name) AND, if relevant, the AWS REGION IN YOUR QUESTION, e.g. \"what is "
                "driving DB load in apg18a in us-west-2?\"." + default_hint + " Use for questions "
                "about high CPU, memory pressure, slow queries, lock contention, connection "
                "storms, autovacuum/bloat, I/O, and wait-event analysis. Returns an "
                "evidence-backed diagnosis with concrete next steps. All access is strictly "
                "read-only."
            ),
            tags=["database", "aurora", "postgresql", "rds", "performance", "troubleshooting"],
            examples=[
                "Why is CPU high in apg18a in us-west-2 right now?",
                "What is driving DB load in the sales-prod cluster over the last hour?",
                "Which queries are the slowest in apg18a and why?",
                "Is autovacuum keeping up on my-db, or is there table bloat?",
                "Are there lock waits or connection problems in apg18a?",
            ],
        )
    ]


# ======================================================================================
# Mode 2/3: A2A server (Bedrock AgentCore Runtime / DevOps Agent subagent).
# ======================================================================================


def serve(config: AgentConfig) -> None:
    """Serve the agent over the A2A protocol for AgentCore Runtime.

    Transport: A2A JSON-RPC + Agent Card on ``/.well-known/agent-card.json`` plus a
    ``GET /ping`` health check on ``0.0.0.0:9000`` -- the contract AgentCore Runtime's A2A
    proxy expects. AgentCore injects ``AGENTCORE_RUNTIME_URL`` (the public invocation URL);
    the Agent Card's ``url`` must advertise it so the DevOps Agent's A2A client resolves the
    agent correctly.

    Imports of a2a/fastapi/uvicorn are lazy so mode 1 (local CLI) does not require them.
    """
    import uvicorn
    from fastapi import FastAPI
    from strands.multiagent.a2a import A2AServer

    agent, target = build_agent(config)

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
        "Serving apg_investigation_agent over A2A on 0.0.0.0:%s (runtime_url=%s)",
        port,
        runtime_url or f"http://0.0.0.0:{port}/",
    )
    uvicorn.run(app, host="0.0.0.0", port=port)


# ======================================================================================
# Mode 1: local CLI runner.
# ======================================================================================


def _run_prompt(
    agent: Agent,
    prompt: str | None,
    *,
    max_retries: int = _DEFAULT_MAX_TOKENS_RETRIES,
    transient_retries: int = _DEFAULT_TRANSIENT_RETRIES,
) -> Any:
    """Invoke ``agent(prompt)`` synchronously, retrying on ``MaxTokensReachedException`` and on
    transient model/service errors.

    Thin synchronous counterpart to :func:`_install_max_tokens_retry` for the local CLI (mode 1),
    which drives the agent with the blocking ``agent(prompt)`` call rather than the async stream
    the A2A server uses.

    Two independent recoveries share this loop:
      * ``MaxTokensReachedException`` -> continue from the partial message with
        :data:`_CONTINUATION_PROMPT` (bounded by ``max_retries``).
      * a TRANSIENT model/service error (see :func:`_is_transient_error`, e.g. Bedrock
        ``internalServerException``/throttling/timeout) -> wait with exponential backoff and
        re-send the SAME prompt (bounded by ``transient_retries``).

    Each budget is tracked separately, so a flaky connection does not consume the max-tokens
    budget and vice versa. Once a budget is exhausted the last exception is re-raised; any
    non-transient, non-max-tokens exception propagates immediately.
    """
    if max_retries < 0:
        raise ValueError(f"max_retries must be >= 0, got {max_retries}")
    if transient_retries < 0:
        raise ValueError(f"transient_retries must be >= 0, got {transient_retries}")

    current_prompt = prompt
    maxtok_used = 0
    transient_used = 0
    # Bound total iterations defensively so no combination of errors can loop forever.
    for _ in range(max_retries + transient_retries + 2):
        try:
            result = agent(current_prompt)
            # NOTE: audit records are emitted by the stream_async wrapper installed via
            # _install_max_tokens_retry. Strands' synchronous agent(prompt) drives that same
            # wrapped stream_async internally, so log_audit_records already fired exactly once
            # for this turn. Emitting here too would double-log the AUDIT RECORD block.
            return result
        except MaxTokensReachedException:
            if maxtok_used >= max_retries:
                logger.warning(
                    "Max token limit reached; retries exhausted after %d attempt(s)",
                    maxtok_used + 1,
                )
                raise
            maxtok_used += 1
            logger.info(
                "Max token limit reached; continuing generation (attempt %d/%d)",
                maxtok_used,
                max_retries,
            )
            current_prompt = _CONTINUATION_PROMPT
        except Exception as exc:  # noqa: BLE001 - re-raised below unless transient
            if not _is_transient_error(exc):
                raise
            if transient_used >= transient_retries:
                logger.warning(
                    "Transient model/service error; retries exhausted after %d attempt(s): %s",
                    transient_used + 1, exc,
                )
                raise
            delay = _transient_backoff_seconds(transient_used)
            transient_used += 1
            logger.warning(
                "Transient model/service error (%s); retrying in %.1fs (attempt %d/%d)",
                type(exc).__name__, delay, transient_used, transient_retries,
            )
            time.sleep(delay)
            # Same prompt -- just re-send the request.

    # Unreachable: the loop either returns a result or re-raises on the final attempt. Present
    # only to satisfy static analysis that the function always returns or raises.
    raise AssertionError("unreachable: retry loop exited without returning or raising")


def run_cli(config: AgentConfig, prompt: str | None, non_interactive: bool) -> None:
    """Run the agent locally: single-shot (--non-interactive) or interactive REPL."""
    agent, target = build_agent(config)

    print("\n" + "=" * 80)
    print("apg_investigation_agent (self-contained; read-only data-source tools)")
    print("=" * 80)
    print(f"Model:    {config.model_id}")
    print(f"Region:   {config.region} (default; name a region per question to override)")
    if target is not None:
        print(f"Default DB: {target.instance_name} ({target.instance_resource_id})")
        print(f"  cluster:  {target.cluster_name} ({target.cluster_resource_id})")
        print(f"  databases:{' ' + ', '.join(target.logical_databases) if target.logical_databases else ' (all)'}")
    elif config.db_instance_id:
        print(f"Default DB: {config.db_instance_id} (could NOT be resolved at startup; name a")
        print("            database in your question, or check the id/region/credentials)")
    else:
        print("Default DB: (none) -- name a database in your question, e.g.")
        print("            \"why is CPU high in apg18a in us-west-2?\"")
    print("The database is chosen PER QUESTION -- name it (and optionally the region) in your ask.")
    if config.skills:
        print(f"Skills:   {', '.join(config.skills)}")
    print(f"Apply:    {'ON (will emit CHANGE RECORD)' if config.apply else 'off (diagnosis only)'}")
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
        prog="apg_investigation_agent",
        description="Self-contained Aurora PostgreSQL investigation agent "
        "(local / Bedrock AgentCore / DevOps Agent agent space subagent).",
    )
    parser.add_argument("--region", help=f"AWS region (default: {DEFAULT_REGION})")
    parser.add_argument("--model-id", help=f"Bedrock model id (default: {DEFAULT_MODEL_ID})")
    parser.add_argument("--db-instance-id", help="Default database when a question names none (DbiResourceId or instance name); optional -- the DB is chosen per question")
    parser.add_argument("--secret-arn", help="Shared Secrets Manager ARN (same DB user/password in every instance)")
    parser.add_argument("--cluster-id", help="DbClusterResourceId (optional; auto-resolved)")
    parser.add_argument("--account-id", help="AWS account id (optional; auto-resolved)")
    parser.add_argument("--log-level", help=f"Logging level (default: {DEFAULT_LOG_LEVEL})")
    parser.add_argument(
        "--databases", help="Comma-separated logical DB list, e.g. 'c3' (optional)"
    )
    parser.add_argument(
        "--skills",
        help="Comma-separated skill FOLDER paths (each a directory with SKILL.md + optional "
        "references/ and assets/) OR names of skills deployed to the agent space",
    )
    parser.add_argument("--agent-name", help=f"Agent name (default: {DEFAULT_AGENT_NAME})")
    parser.add_argument(
        "--print-queries",
        dest="print_queries",
        action="store_true",
        default=None,
        help="Print each LLM-generated query and its resolved parameters before it runs "
        "(default: on)",
    )
    parser.add_argument(
        "--no-print-queries",
        dest="print_queries",
        action="store_false",
        help="Do not print LLM-generated queries/parameters",
    )
    parser.add_argument(
        "--apply",
        dest="apply",
        action="store_true",
        default=None,
        help="Allow the agent to emit a CHANGE RECORD (the intended remediation) after the "
        "diagnosis. Default off (diagnosis only). Also settable via APG_APPLY=1.",
    )
    parser.add_argument(
        "--enable-otel",
        dest="enable_otel",
        action="store_true",
        default=None,
        help="Emit OpenTelemetry traces (default: on when --serve, off for local CLI)",
    )
    parser.add_argument(
        "--no-otel", dest="enable_otel", action="store_false", help="Disable OpenTelemetry traces"
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Run as an A2A server (Bedrock AgentCore mode) instead of the local CLI",
    )
    parser.add_argument("--prompt", help="Prompt to run (local CLI mode)")
    parser.add_argument(
        "--non-interactive",
        action="store_true",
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
    # Audit records must reach CloudWatch regardless of APG_LOG_LEVEL: pin the audit logger to
    # INFO so the AUDIT RECORD / CHANGE ORDER / APPROVAL REQUEST trail is never suppressed.
    audit_logger.setLevel(logging.INFO)
    configure_otel(config)

    serve_mode = bool(getattr(args, "serve", False)) or _env("APG_SERVE") in ("1", "true", "True")
    if serve_mode:
        serve(config)
    else:
        run_cli(config, prompt=args.prompt, non_interactive=args.non_interactive)


if __name__ == "__main__":
    main()
