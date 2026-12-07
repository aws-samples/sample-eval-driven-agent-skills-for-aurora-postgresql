"""Environment preflight: one green line for a participant, detail for an instructor.

Two hundred participants means two hundred provisioned environments, and the
expensive failure is the one discovered forty minutes in. So everything the
scenarios depend on is probed up front, and each probe says what to do when it
fails rather than only that it did.

The distinction that keeps this honest is ``required``. A missing reader instance
is not a broken environment: it is an environment where the replica-lag lane
cannot run, and saying so is more useful than either failing the whole preflight
or quietly pretending the lane will work. Anything not configured reports
``NOT CONFIGURED`` and never ``OK``.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aurora_pg_scenarios.agenteats.schema import SCHEMA, TABLES, expected_indexes
from aurora_pg_scenarios.base import Rows, StatementRunner

#: The five contracts the app expects to exist as artifacts on disk.
STARTER_SKILLS: tuple[str, ...] = (
    "sql-plan-analysis",
    "connection-and-session",
    "vacuum-analysis",
    "replication-impact",
    "locks-and-concurrency",
)


@dataclass(frozen=True)
class CheckOutcome:
    ok: bool
    detail: str
    #: True when the thing is simply absent rather than broken. Reported apart
    #: from a failure so "no reader on this cluster" never reads as "the cluster
    #: is misconfigured".
    not_configured: bool = False


@dataclass(frozen=True)
class PreflightCheck:
    name: str
    description: str
    required: bool
    probe: Callable[[], CheckOutcome]
    remedy: str


@dataclass(frozen=True)
class PreflightResult:
    name: str
    description: str
    required: bool
    ok: bool
    not_configured: bool
    detail: str
    remedy: str

    @property
    def status(self) -> str:
        if self.not_configured:
            return "NOT CONFIGURED"
        return "OK" if self.ok else "FAILED"


@dataclass(frozen=True)
class PreflightReport:
    results: list[PreflightResult]

    @property
    def ready(self) -> bool:
        """Every required check passed. Optional gaps do not block the lab."""
        return all(result.ok for result in self.results if result.required)

    @property
    def blocking(self) -> list[PreflightResult]:
        return [r for r in self.results if r.required and not r.ok]

    @property
    def unavailable(self) -> list[PreflightResult]:
        """Optional capabilities that are absent, so a lane can say why it cannot run."""
        return [r for r in self.results if not r.required and not r.ok]

    @property
    def summary(self) -> str:
        if self.ready and not self.unavailable:
            return "ENVIRONMENT READY"
        if self.ready:
            missing = ", ".join(result.name for result in self.unavailable)
            return f"ENVIRONMENT READY, with capabilities unavailable: {missing}"
        first = self.blocking[0]
        return f"ENVIRONMENT NOT READY: {first.name} - {first.remedy}"


def _one(rows: Rows) -> Any:
    if not rows:
        return None
    return next(iter(rows[0].values()), None)


def _truthy(value: Any) -> bool:
    """A boolean column, however the transport spelled it.

    The Data API returns real booleans; psycopg can hand back the server's ``t``/``f``.
    """
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"t", "true", "yes", "1"}


def _skills_root() -> Path:
    """The repo's ``skills/`` directory, from this file's location."""
    return Path(__file__).resolve().parents[3] / "skills"


def build_checks(
    runner: StatementRunner,
    *,
    skills_root: Path | None = None,
    env: dict[str, str] | None = None,
) -> list[PreflightCheck]:
    """Every probe, with the environment and filesystem injected for testing."""
    env = dict(os.environ if env is None else env)
    skills_root = skills_root or _skills_root()

    def sql_reachable() -> CheckOutcome:
        value = _one(runner.execute("SELECT 1 AS ok"))
        return CheckOutcome(ok=int(value or 0) == 1, detail=f"select 1 returned {value!r}")

    def writer() -> CheckOutcome:
        rows = runner.execute("SELECT pg_is_in_recovery() AS replica, version() AS v")
        replica = rows[0].get("replica") if rows else None
        version = str(rows[0].get("v", "")) if rows else ""
        is_replica = replica in (True, "true", "t", 1)
        return CheckOutcome(
            ok=not is_replica,
            detail=f"{'reader' if is_replica else 'writer'} - {version.split(' on ')[0]}",
        )

    def extensions() -> CheckOutcome:
        rows = runner.execute(
            "SELECT extname FROM pg_extension WHERE extname = 'pg_stat_statements'"
        )
        return CheckOutcome(
            ok=bool(rows),
            detail="pg_stat_statements installed" if rows else "pg_stat_statements missing",
        )

    def schema_present() -> CheckOutcome:
        rows = runner.execute(
            f"SELECT table_name FROM information_schema.tables WHERE table_schema = '{SCHEMA}'"
        )
        found = {str(row["table_name"]) for row in rows}
        missing = sorted(set(TABLES) - found)
        return CheckOutcome(
            ok=not missing,
            detail=("missing: " + ", ".join(missing)) if missing else "all required tables present",
        )

    def dataset_present() -> CheckOutcome:
        # EXISTS stays cheap on workshop-size populations and catches a partially
        # dropped/re-created table that an orders-only row count cannot detect.
        seeded = (
            "customers",
            "restaurants",
            "couriers",
            "orders",
            "order_items",
            "order_status_history",
            "inventory_reservations",
            "promo_counters",
            "cart_items",
        )
        try:
            query = " UNION ALL ".join(
                f"SELECT '{table}' AS table_name, EXISTS(SELECT 1 FROM {SCHEMA}.{table}) AS populated"
                for table in seeded
            )
            rows = runner.execute(query)
        except Exception as exc:
            return CheckOutcome(ok=False, detail=f"cannot read seeded tables: {type(exc).__name__}")
        populated = {str(row["table_name"]) for row in rows if _truthy(row["populated"])}
        missing = sorted(set(seeded) - populated)
        return CheckOutcome(
            ok=not missing,
            detail=("empty or missing: " + ", ".join(missing))
            if missing
            else "all required seed populations present",
        )

    def indexes_present() -> CheckOutcome:
        """Name every expected index and check its uniqueness.

        Counting was not enough. A cluster provisioned before the participant timeline
        gained its unique key carried a plain btree of the same two columns, so the count
        matched while `ON CONFLICT` had nothing to conflict on and every participant
        checkout failed with 42P10. A census that reads names and `indisunique` catches a
        renamed, weakened or missing index; a count catches none of them.
        """
        rows = runner.execute(
            "SELECT i.relname AS name, ix.indisunique AS is_unique "
            "FROM pg_index ix "
            "JOIN pg_class i ON i.oid = ix.indexrelid "
            "JOIN pg_class t ON t.oid = ix.indrelid "
            "JOIN pg_namespace n ON n.oid = t.relnamespace "
            f"WHERE n.nspname = '{SCHEMA}'"
        )
        found = {str(row["name"]): _truthy(row["is_unique"]) for row in rows}
        expected = expected_indexes()
        missing = sorted(name for name in expected if name not in found)
        not_unique = sorted(
            name
            for name, unique in expected.items()
            if unique and name in found and not found[name]
        )
        if missing or not_unique:
            parts = []
            if missing:
                parts.append("missing: " + ", ".join(missing))
            if not_unique:
                parts.append("present but not unique: " + ", ".join(not_unique))
            return CheckOutcome(ok=False, detail="; ".join(parts))
        return CheckOutcome(
            ok=True, detail=f"all {len(expected)} expected indexes present in {SCHEMA}"
        )

    def can_create() -> CheckOutcome:
        rows = runner.execute(
            "SELECT has_database_privilege(current_user, current_database(), 'CREATE') AS ok, "
            "current_user AS who"
        )
        ok = rows and rows[0].get("ok") in (True, "true", "t", 1)
        who = rows[0].get("who") if rows else "?"
        return CheckOutcome(ok=bool(ok), detail=f"{who} may create objects: {bool(ok)}")

    def reader_configured() -> CheckOutcome:
        """Discover the reader from the cluster, not from an environment variable.

        Asking the cluster is the point. An env var says what somebody configured; it says
        nothing about whether the instance exists, is attached, or is reporting. Aurora's own
        ``aurora_replica_status()`` names every instance and its lag, so the reader is
        discovered the same way the reader-staleness lane will measure it.

        Not ``pg_stat_replication``, which is empty on Aurora whether or not a reader exists
        because replicas read shared storage rather than a WAL stream.
        """
        from aurora_pg_scenarios.agenteats.replica import readers

        try:
            found = readers(runner)
        except Exception as exc:
            return CheckOutcome(
                ok=False,
                not_configured=True,
                detail=f"aurora_replica_status() unavailable: {type(exc).__name__}",
            )
        if not found:
            return CheckOutcome(
                ok=False,
                not_configured=True,
                detail="the cluster reports no reader instance",
            )
        described = ", ".join(
            f"{replica.server_id} lag "
            + ("unreported" if replica.lag_ms is None else f"{replica.lag_ms:.0f}ms")
            for replica in found
        )
        return CheckOutcome(ok=True, detail=described)

    def insights_configured() -> CheckOutcome:
        value = env.get("AURORA_WRITER_DBI_RESOURCE_ID", "").strip()
        if not value:
            return CheckOutcome(
                ok=False, not_configured=True, detail="no DbiResourceId in the environment"
            )
        return CheckOutcome(ok=True, detail=value)

    def agent_runtime() -> CheckOutcome:
        value = env.get("AGENTEATS_AGENT_ENDPOINT", "").strip()
        if not value:
            return CheckOutcome(
                ok=False,
                not_configured=True,
                detail="no agent runtime endpoint in the environment",
            )
        return CheckOutcome(ok=True, detail=value)

    def agentcore_configured() -> CheckOutcome:
        value = env.get("AGENTCORE_OBSERVABILITY_ENDPOINT", "").strip()
        if not value:
            return CheckOutcome(
                ok=False,
                not_configured=True,
                detail="no AgentCore observability endpoint in the environment",
            )
        return CheckOutcome(ok=True, detail=value)

    def skill_artifacts() -> CheckOutcome:
        missing = [
            name for name in STARTER_SKILLS if not (skills_root / name / "SKILL.md").is_file()
        ]
        if missing:
            return CheckOutcome(ok=False, detail=f"missing SKILL.md for: {', '.join(missing)}")
        return CheckOutcome(ok=True, detail=f"{len(STARTER_SKILLS)} contracts present")

    return [
        PreflightCheck(
            "sql-backend",
            "the scenario runner can reach the database",
            True,
            sql_reachable,
            "Check AURORA_CLUSTER_ARN / AURORA_SECRET_ARN, or the libpq environment for psycopg.",
        ),
        PreflightCheck(
            "aurora-writer",
            "the connection is the writer, not a reader",
            True,
            writer,
            "Point the runner at the cluster writer endpoint: injection needs to write.",
        ),
        PreflightCheck(
            "extensions",
            "pg_stat_statements is available for Top SQL evidence",
            True,
            extensions,
            "CREATE EXTENSION pg_stat_statements, and confirm it is in shared_preload_libraries.",
        ),
        PreflightCheck(
            "scenario-runner",
            "the connected role may create scenario objects",
            True,
            can_create,
            "Grant CREATE on the workshop database to the scenario role.",
        ),
        PreflightCheck(
            "agenteats-schema",
            "the business schema exists",
            True,
            schema_present,
            "Run `python -m aurora_pg_scenarios.agenteats upgrade-schema`; "
            "use `provision --profile <name>` only for a new cluster.",
        ),
        PreflightCheck(
            "seeded-dataset",
            "the business population is present",
            True,
            dataset_present,
            "Run the seed step during provisioning: agenteats provision --profile <name>.",
        ),
        PreflightCheck(
            "indexes",
            "the indexes the incidents depend on exist",
            True,
            indexes_present,
            "Run `python -m aurora_pg_scenarios.agenteats upgrade-schema`, which adds a "
            "missing or superseded index without reseeding; use `provision --profile <name>` "
            "only for a new cluster.",
        ),
        PreflightCheck(
            "skill-artifacts",
            "the five starter contracts exist on disk",
            True,
            skill_artifacts,
            "Restore the skills/ directory; the agent loads these at run time.",
        ),
        PreflightCheck(
            "database-insights",
            "Performance Insights identity for the writer",
            False,
            insights_configured,
            "Set AURORA_WRITER_DBI_RESOURCE_ID to use live Database Insights evidence.",
        ),
        PreflightCheck(
            "aurora-reader",
            "a reader instance for the replica-lag lane",
            False,
            reader_configured,
            "Deploy the stack with CreateReaderInstance=true to enable the replica-lag lane.",
        ),
        PreflightCheck(
            "agent-runtime",
            "the live agent endpoint",
            False,
            agent_runtime,
            "Set AGENTEATS_AGENT_ENDPOINT to run the live agent rather than the offline path.",
        ),
        PreflightCheck(
            "agentcore-observability",
            "AgentCore trace ingestion",
            False,
            agentcore_configured,
            "Set AGENTCORE_OBSERVABILITY_ENDPOINT to source traces from the live agent run.",
        ),
    ]


def run_preflight(
    runner: StatementRunner,
    *,
    skills_root: Path | None = None,
    env: dict[str, str] | None = None,
) -> PreflightReport:
    """Execute every probe. A raising probe is a failed check, never a crash."""
    results: list[PreflightResult] = []
    for check in build_checks(runner, skills_root=skills_root, env=env):
        try:
            outcome = check.probe()
        except Exception as exc:
            outcome = CheckOutcome(ok=False, detail=f"{type(exc).__name__}: {exc}")
        results.append(
            PreflightResult(
                name=check.name,
                description=check.description,
                required=check.required,
                ok=outcome.ok,
                not_configured=outcome.not_configured,
                detail=outcome.detail,
                remedy=check.remedy,
            )
        )
    return PreflightReport(results)
