"""Readiness assertions: proof that the intended condition actually exists.

The failure this exists to prevent is subtle and expensive. An injection returns
without error, the UI says the incident is live, and the participant reads real
evidence of a condition that never formed: no dead tuples retained, no session
idle in transaction, no contention on the counter. They then reason correctly and
are graded against a fiction.

So every scenario supplies assertions over the *live* database, each one a query
plus a predicate plus the remedy if it does not hold. They are polled with a
bounded deadline, because a real mechanism takes a moment to form and none of
them should take a minute. When the deadline passes the honest answer is
``SCENARIO NOT READY`` with the failing assertion named, never a quiet fallback
to fixture data.

Pure apart from the injected clock and sleep, so the tests drive the deadline
without waiting for it.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from aurora_pg_scenarios.base import Rows, StatementRunner


@dataclass(frozen=True)
class ReadinessCheck:
    """One assertion about the live environment.

    ``predicate`` reads the rows the query returned. Keeping the predicate in
    Python rather than folding it into a ``SELECT ... AS ok`` means a failing
    check can report *what it saw* rather than just ``false``, which is the
    difference between a usable failure and a shrug.
    """

    name: str
    description: str
    #: The probe. **Empty means there is no probe**, and the predicate is evaluated
    #: against no rows - for assertions over a measurement the injection already took.
    #:
    #: It exists for an assertion whose evidence cannot be re-derived at readiness time,
    #: so the reading travels from the injection and the predicate closes over it. No
    #: shipped event needs that today; the alternative was a check with a decorative
    #: ``SELECT 1`` in this field, which would misreport where its evidence came from.
    sql: str
    predicate: Callable[[Rows], bool]
    #: What to do when this specific assertion is the one that failed.
    remedy: str
    #: Rendered into the failure so an instructor can see the gap without
    #: opening a SQL client.
    observed: Callable[[Rows], str] = lambda rows: str(rows[:1])

    @property
    def probes_the_database(self) -> bool:
        return bool(self.sql.strip())


@dataclass(frozen=True)
class CheckResult:
    name: str
    description: str
    ok: bool
    observed: str
    remedy: str


@dataclass(frozen=True)
class ReadinessReport:
    """The aggregate. ``ok`` is the gate the lifecycle's guarded edge reads."""

    scenario: str
    results: list[CheckResult]
    elapsed_s: float
    attempts: int
    deadline_s: float

    @property
    def ok(self) -> bool:
        return bool(self.results) and all(result.ok for result in self.results)

    @property
    def failed(self) -> list[CheckResult]:
        return [result for result in self.results if not result.ok]

    @property
    def summary(self) -> str:
        if self.ok:
            return (
                f"{len(self.results)} of {len(self.results)} readiness assertions hold "
                f"after {self.elapsed_s:.1f}s"
            )
        names = ", ".join(result.name for result in self.failed)
        return (
            f"SCENARIO NOT READY after {self.elapsed_s:.1f}s of a {self.deadline_s:.0f}s budget: "
            f"{len(self.failed)} of {len(self.results)} assertions did not hold ({names})"
        )

    @property
    def remedies(self) -> list[str]:
        return [result.remedy for result in self.failed]


def evaluate_once(runner: StatementRunner, checks: Sequence[ReadinessCheck]) -> list[CheckResult]:
    """Run every check once.

    Every check runs even after one fails, because "which of the three lanes is
    not ready" is the question the compound incident has to answer, and short
    circuiting would answer only the first.
    """
    results: list[CheckResult] = []
    for check in checks:
        try:
            rows = runner.execute(check.sql) if check.probes_the_database else []
            ok = check.predicate(rows)
            observed = check.observed(rows)
        except Exception as exc:
            ok = False
            observed = f"probe failed: {type(exc).__name__}: {exc}"
        results.append(
            CheckResult(
                name=check.name,
                description=check.description,
                ok=ok,
                observed=observed,
                remedy=check.remedy,
            )
        )
    return results


def wait_for_readiness(
    runner: StatementRunner,
    scenario: str,
    checks: Sequence[ReadinessCheck],
    *,
    deadline_s: float = 45.0,
    interval_s: float = 2.0,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> ReadinessReport:
    """Poll until every assertion holds or the budget runs out.

    Returns a report either way. Raising on a timeout would make "not ready" an
    exception to be swallowed somewhere; it is a result, and the caller is
    expected to show it.
    """
    started = clock()
    attempts = 0
    results: list[CheckResult] = []
    while True:
        attempts += 1
        results = evaluate_once(runner, checks)
        elapsed = clock() - started
        if all(result.ok for result in results):
            return ReadinessReport(scenario, results, elapsed, attempts, deadline_s)
        if elapsed + interval_s > deadline_s:
            return ReadinessReport(scenario, results, elapsed, attempts, deadline_s)
        sleep(interval_s)


# ---------------------------------------------------------------------------
# Checks every scenario shares. Scenario packages add their mechanism-specific
# assertions to these rather than restating them.
# ---------------------------------------------------------------------------


def _first_long(rows: Rows, default: int = 0) -> int:
    """First column of the first row as an int, whatever the runner names it."""
    if not rows:
        return default
    row = rows[0]
    value = next(iter(row.values()), default)
    return int(value) if value is not None else default


def dataset_present(min_orders: int) -> ReadinessCheck:
    """The population exists. Without it every other assertion is about nothing."""
    return ReadinessCheck(
        name="dataset-present",
        description=f"at least {min_orders} orders are seeded",
        sql="SELECT count(*) AS n FROM agenteats.orders",
        predicate=lambda rows: _first_long(rows) >= min_orders,
        remedy="Seed the dataset for this scale profile before injecting.",
        observed=lambda rows: f"{_first_long(rows)} orders",
    )


def workload_running(min_attempts: int = 1) -> ReadinessCheck:
    """Real transactions are landing, not just rows sitting still."""
    return ReadinessCheck(
        name="workload-running",
        description="checkout attempts are being recorded",
        sql=(
            "SELECT count(*) AS n FROM agenteats.checkout_attempts "
            "WHERE attempted_at > now() - interval '60 seconds'"
        ),
        predicate=lambda rows: _first_long(rows) >= min_attempts,
        remedy="Start the workload; the incident needs live transactions, not a static population.",
        observed=lambda rows: f"{_first_long(rows)} attempts in the last 60s",
    )
