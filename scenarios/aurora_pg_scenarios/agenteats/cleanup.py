"""Reset, cleanup and the verifier that refuses to run on dirty state.

Three operations, deliberately different:

    reset()        put the population back to its seeded shape and release every
                   session the scenario opened. Cheap, idempotent, the thing a
                   participant does between runs.
    cleanup()      remove the owned namespace entirely. The end of a session.
    verify_clean() prove no owned residue survives, and refuse the next run if
                   it does.

Reset is idempotent because a participant will press it twice, and because it has
to work after a successful run, a failed injection, an interrupted agent run, a
browser refresh, and a half-executed remediation. All of those leave different
residue, so reset is written as a set of unconditional statements rather than as a
sequence that assumes the previous state.

The verifier exists because the alternative is worse than a slow reset: a second
run on top of a first run's idle-in-transaction session produces evidence that
looks like the incident and is not, and it grades a participant against it.
"""

from __future__ import annotations

from dataclasses import dataclass

from aurora_pg_scenarios.agenteats import ownership
from aurora_pg_scenarios.agenteats.scale import get_profile
from aurora_pg_scenarios.agenteats.scenario_state import maintenance_statements, restore_block
from aurora_pg_scenarios.agenteats.schema import SCHEMA, TABLES, drop_statement
from aurora_pg_scenarios.base import Rows, StatementRunner


def reset_statements(
    scenario: str | None = None,
    *,
    profile_name: str = "workshop",
    seed: int = 8871,
) -> list[str]:
    """Release owned sessions, then restore only scenario-owned state.

    Order matters. Restoring while a scenario session holds a lock on one of
    these tables would block behind it, so the sessions go first. The terminate
    is scoped by ``application_name`` and excludes this backend, so it can only
    reach connections the harness opened. Participant storefront rows are
    deliberately absent from the restore.
    """
    pattern = ownership.scenario_pattern(scenario) if scenario else ownership.namespace_pattern()
    profile = get_profile(profile_name)
    return [
        # Owned sessions only. `pg_terminate_backend` here is trusted operator
        # tooling on scenario-owned connections, which is a different role from the
        # bounded remediation the participant's agent proposes.
        f"""SELECT pg_terminate_backend(pid)
              FROM pg_stat_activity
             WHERE application_name LIKE '{pattern}'
               AND pid <> pg_backend_pid()""",
        restore_block(profile, seed),
        *maintenance_statements(),
    ]


def cleanup_statements() -> list[str]:
    """Drop the owned namespace. Sessions first, for the same reason."""
    return [
        f"""SELECT pg_terminate_backend(pid)
              FROM pg_stat_activity
             WHERE application_name LIKE '{ownership.namespace_pattern()}'
               AND pid <> pg_backend_pid()""",
        drop_statement(),
    ]


@dataclass(frozen=True)
class CleanlinessFinding:
    """One reason the environment is not clean, and how to clear it."""

    kind: str
    detail: str
    remedy: str


@dataclass(frozen=True)
class CleanlinessReport:
    findings: list[CleanlinessFinding]

    @property
    def clean(self) -> bool:
        return not self.findings

    @property
    def summary(self) -> str:
        if self.clean:
            return "No scenario-owned residue: safe to prepare a run."
        kinds = ", ".join(sorted({finding.kind for finding in self.findings}))
        return (
            f"{len(self.findings)} pieces of scenario-owned residue remain ({kinds}). "
            "Reset before preparing a run."
        )


#: What the verifier looks for. Each probe returns rows that should be empty, and
#: any row is a finding. Written as queries rather than counts so the finding can
#: say *which* object survived.
_PROBES: tuple[tuple[str, str, str], ...] = (
    (
        "owned-session",
        ownership.owned_sessions_sql(),
        "Run reset to release scenario-owned sessions.",
    ),
    (
        "open-transaction",
        f"""SELECT pid, application_name, now() - xact_start AS age
              FROM pg_stat_activity
             WHERE application_name LIKE '{ownership.namespace_pattern()}'
               AND pid <> pg_backend_pid()
               AND xact_start IS NOT NULL""",
        "A scenario transaction is still open and may be pinning a snapshot. Reset.",
    ),
    (
        "held-lock",
        f"""SELECT a.pid, a.application_name, l.locktype, l.mode
              FROM pg_locks l
              JOIN pg_stat_activity a USING (pid)
             WHERE a.application_name LIKE '{ownership.namespace_pattern()}'
               AND a.pid <> pg_backend_pid()
               AND l.locktype = 'transactionid'""",
        "A scenario session still holds a transaction lock. Reset.",
    ),
)

#: Residue in the *data* rather than in the catalog, checked separately because these
#: probes read scenario tables and the catalog probes above do not.
#:
#: Split out for one concrete reason: at end of session the owned schema is dropped, so a
#: query against a scenario table raises, and the generic handler would record that as
#: "probe failed" - reporting the cleanest possible state as residue. Data residue only
#: means anything while the population is supposed to exist, so these are skipped exactly
#: when the tables are expected to be gone.
_DATA_PROBES: tuple[tuple[str, str, str], ...] = (
    (
        "churn-marker",
        # The generator writes this column as NULL on every seeded row, so any non-NULL
        # value is a marker some run stamped and no reset cleared. Grouped rather than
        # counted so the finding names which marker survived and how widely.
        f"""SELECT note AS marker, count(*) AS rows
              FROM {SCHEMA}.order_status_history
             WHERE note IS NOT NULL
             GROUP BY note""",
        "A previous run's churn marker survived. Reset to clear it back to seeded NULL.",
    ),
)


def verify_clean(
    runner: StatementRunner, *, expect_empty_tables: bool = False
) -> CleanlinessReport:
    """Prove no owned residue survives.

    ``expect_empty_tables`` is off by default because the seeded population is
    *supposed* to survive between runs: regenerating millions of rows per run is
    exactly what the preseed design avoids. Turn it on for the end-of-session
    check, where the tables should be gone.

    It also selects which probes run. With the population expected to exist, the data
    probes apply and a surviving churn marker is residue. With the tables expected gone,
    they do not: see :data:`_DATA_PROBES`.
    """
    findings: list[CleanlinessFinding] = []
    probes = _PROBES if expect_empty_tables else _PROBES + _DATA_PROBES
    for kind, sql, remedy in probes:
        try:
            rows: Rows = runner.execute(sql)
        except Exception as exc:
            findings.append(
                CleanlinessFinding(
                    kind=kind,
                    detail=f"probe failed: {type(exc).__name__}: {exc}",
                    remedy="Check the preflight: the verifier could not read the live catalog.",
                )
            )
            continue
        for row in rows:
            findings.append(CleanlinessFinding(kind=kind, detail=_describe(row), remedy=remedy))

    if expect_empty_tables:
        for table in TABLES:
            try:
                rows = runner.execute(f"SELECT count(*) AS n FROM {SCHEMA}.{table}")
            except Exception:  # noqa: S112 - a table that does not exist is the clean state
                # This branch runs at end of session, where the owned schema is
                # *supposed* to be gone. An unreadable table is therefore the
                # result being checked for, not an error worth logging.
                continue
            count = _first_int(rows)
            if count:
                findings.append(
                    CleanlinessFinding(
                        kind="populated-table",
                        detail=f"{SCHEMA}.{table} still holds {count} rows",
                        remedy="Run cleanup to drop the owned schema.",
                    )
                )
    return CleanlinessReport(findings)


def _describe(row: dict) -> str:
    return " ".join(f"{key}={value}" for key, value in row.items() if value is not None)


def _first_int(rows: Rows) -> int:
    if not rows:
        return 0
    value = next(iter(rows[0].values()), 0)
    return int(value) if value is not None else 0
