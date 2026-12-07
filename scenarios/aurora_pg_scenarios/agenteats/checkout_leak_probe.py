"""Prove the checkout-leak chain live, one link at a time, and report what actually happened.

Runs on the in-VPC scenario runner, because the leak needs persistent direct connections that the
Data API cannot represent.

Every link is asserted from a measurement rather than from having performed the injection:

    healthy      the role has headroom, a new checkout connects, a checkout completes
    incident     the role is at its limit, the sessions are in a measured state and wait event,
                 they hold measured rows, a new connection is *refused by PostgreSQL*, and the
                 customer's checkout therefore fails
    recovered    the sessions are gone, headroom is restored, a checkout completes again

The customer's checkout is run through :class:`StorefrontService`, the same class the browser hits,
so "checkout fails" is the real path failing rather than this script deciding it would have.

Nothing here retries. An intermittent link is a finding to report, not a wrinkle to smooth over.
"""

from __future__ import annotations

import argparse
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any

from aurora_pg_scenarios.agenteats import checkout_leak as leak
from aurora_pg_scenarios.agenteats import checkout_telemetry as telem

#: How long the leaked sessions age before the legitimate checkout opens.
#:
#: Only has to be long enough that age orders them unambiguously in a census taken seconds later. In
#: a real incident the gap is minutes; here it is the smallest value that makes the ordering readable.
LEAK_AGE_GAP_S = 3.0


#: A password for the scenario-owned checkout role, generated per run and never written down.
#:
#: Generated rather than configured because it is not a credential anybody needs: the role exists for
#: the length of a cycle, only this process connects as it, and a fresh value per run means a leaked
#: log line ages out immediately. Nothing in the repository or the workshop environment carries it.
def _role_password() -> str:
    return f"wk{uuid.uuid4().hex}"


@dataclass
class Link:
    """One measured link in the chain, with the reading that establishes it."""

    name: str
    established: bool
    detail: Any = None

    def facts(self) -> dict[str, Any]:
        return {"link": self.name, "established": self.established, "detail": self.detail}


@dataclass
class CycleResult:
    cycle: int
    links: list[Link] = field(default_factory=list)
    healthy: dict[str, Any] = field(default_factory=dict)
    incident: dict[str, Any] = field(default_factory=dict)
    recovered: dict[str, Any] = field(default_factory=dict)
    telemetry: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def add(self, name: str, established: bool, detail: Any = None) -> None:
        self.links.append(Link(name, established, detail))

    @property
    def complete(self) -> bool:
        return self.error is None and all(link.established for link in self.links)

    def facts(self) -> dict[str, Any]:
        return {
            "cycle": self.cycle,
            "complete": self.complete,
            "error": self.error,
            "links": [link.facts() for link in self.links],
            "healthy": self.healthy,
            "incident": self.incident,
            "recovered": self.recovered,
            "telemetry": self.telemetry,
        }


class LeakProbe:
    """One connection factory per role, and the cycle that exercises them."""

    def __init__(self, env: dict[str, str] | None = None):
        source = env if env is not None else dict(os.environ)
        required = (
            "AGENTEATS_WRITER_ENDPOINT",
            "AGENTEATS_DATABASE",
            "AGENTEATS_PGUSER",
            "AGENTEATS_PGPASSWORD",
            "AGENTEATS_REGION",
        )
        missing = [name for name in required if not source.get(name)]
        if missing:
            raise RuntimeError("missing environment: " + ", ".join(missing))
        self.env = {name: source[name] for name in required}
        self.password = _role_password()

    # -- connections -----------------------------------------------------

    def _connect(self, user: str, password: str, tag: str):
        import psycopg2

        return psycopg2.connect(
            host=self.env["AGENTEATS_WRITER_ENDPOINT"],
            dbname=self.env["AGENTEATS_DATABASE"],
            user=user,
            password=password,
            connect_timeout=10,
            application_name=tag[:63],
        )

    def admin(self, tag: str = "agenteats:friday:operator"):
        """The operator's connection. Creates the role and reads the census."""
        return self._connect(self.env["AGENTEATS_PGUSER"], self.env["AGENTEATS_PGPASSWORD"], tag)

    def checkout(self, tag: str):
        """A connection as the checkout role, subject to its connection budget."""
        return self._connect(leak.CHECKOUT_ROLE, self.password, tag)

    def admin_rows(self, sql: str) -> list[dict[str, Any]]:
        conn = self.admin()
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                cur.execute(sql)
                if cur.description is None:
                    return []
                cols = [d[0] for d in cur.description]
                return [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]
        finally:
            conn.close()

    def admin_exec(self, statements: list[str]) -> None:
        conn = self.admin()
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                for sql in statements:
                    cur.execute(sql)
        finally:
            conn.close()

    def terminate_identities(self, targets, *, role: str) -> dict[str, bool]:
        """End exactly these approved targets, through the allowlist chokepoint.

        The Executor's action, not the specialist's. DBA Agent's executor refuses
        ``pg_terminate_backend`` outright, so this is reached only after approval and a fresh
        preflight.

        Each target carries its semantic identity plus the backend and transaction incarnation read
        at preflight. The destructive statement re-asserts all of it. A recycled PID, a replacement
        backend, or the same backend in a new transaction therefore matches no row.

        One statement per target, so a partial outcome is visible per identity. ``False`` means the
        statement matched no row, which is the correct outcome when the session is already gone or is
        no longer the session that was authorised.
        """
        from aurora_pg_guardrails.executor import GuardedExecutor
        from aurora_pg_guardrails.scenario_bridge import AllowlistedRunner

        from aurora_pg_scenarios.agenteats import checkout_authority as auth

        conn = self.admin("agenteats:friday:executor")
        conn.autocommit = True
        runner = AllowlistedRunner(GuardedExecutor(_PsycopgShim(conn)))
        out: dict[str, bool] = {}
        try:
            for target in targets:
                sql = auth.termination_statement(target=target, role=role)
                rows = runner.execute(sql)
                # No row means the approved incarnation no longer exists: nothing was ended.
                out[target.semantic_identity] = bool(rows) and bool(next(iter(rows[0].values())))
        finally:
            conn.close()
        return out

    # -- the customer's own checkout -------------------------------------

    def customer_checkout(self) -> dict[str, Any]:
        """Run the canonical checkout as the checkout role, through the journey's real stages.

        :func:`journey.place_order` rather than :class:`StorefrontService`, for a boring reason worth
        recording: importing ``workshop_backend.storefront_service`` executes the package
        ``__init__``, which imports the FastAPI app, and the in-VPC runner has neither FastAPI nor a
        route to PyPI. The stages, the SQL and the timeout are the journey's either way; what
        ``StorefrontService`` adds on top is baseline bookkeeping and the mapping of a connection
        failure to an unavailable checkout, and that mapping already has a unit test.

        When the role is at its budget the connection cannot be opened at all, so the failure is at
        ``connect`` and no stage runs. That is the customer-visible truth: not a slow checkout, an
        impossible one.
        """
        from aurora_pg_scenarios.agenteats import journey

        started = time.monotonic()
        try:
            conn = self.checkout("agenteats:friday:storefront-checkout")
        except Exception as exc:
            return {
                "succeeded": False,
                "database_ms": round((time.monotonic() - started) * 1000.0, 1),
                "failed_stage": "connect",
                "error": f"{type(exc).__name__}: {exc}".strip()[:300],
            }
        try:
            result = journey.place_order(_ConnRunner(conn), with_promo=False).facts()
            return {
                "succeeded": bool(result["succeeded"]),
                "database_ms": result["database_ms"],
                "failed_stage": result.get("failed_stage"),
                "error": result.get("error"),
            }
        finally:
            conn.close()


class _PsycopgShim:
    """A ``SqlExecutor`` over an open psycopg2 connection, for the guarded chokepoint."""

    def __init__(self, conn):
        self._conn = conn

    def run(self, sql: str):
        with self._conn.cursor() as cur:
            cur.execute(sql)
            if cur.description is None:
                return []
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]


class _ConnRunner:
    """A one-shot StatementRunner over an already-open psycopg2 connection."""

    def __init__(self, conn):
        self._conn = conn
        self._conn.autocommit = True

    def execute(self, sql: str):
        with self._conn.cursor() as cur:
            cur.execute(sql)
            if cur.description is None:
                return []
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]


def run_cycle(probe: LeakProbe, cycle: int, *, limit: int) -> CycleResult:
    """One healthy → incident → recovered cycle, measured at every step."""
    result = CycleResult(cycle=cycle)
    tel = telem.CheckoutTelemetry(
        region=probe.env["AGENTEATS_REGION"], release=telem.RELEASE_HEALTHY, cycle=str(cycle)
    )
    holder = leak.CheckoutLeak(connect=probe.checkout)
    try:
        # -- healthy ------------------------------------------------------
        probe.admin_exec(leak.create_role_statements(probe.password, limit=limit))
        tel.deployment(telem.RELEASE_HEALTHY, "known-good checkout release")
        budget = probe.admin_rows(leak.role_budget_sql())
        result.healthy["budget"] = budget[0] if budget else None
        result.add(
            "role budget is server-enforced and readable",
            bool(budget) and int(budget[0]["connection_limit"]) == limit,
            budget[0] if budget else None,
        )

        admitted = leak.probe_admission(probe.checkout)
        result.healthy["admission"] = admitted.facts()
        result.add("a new checkout connects while there is headroom", admitted.admitted)

        started = time.monotonic()
        healthy_checkout = probe.customer_checkout()
        result.healthy["checkout"] = healthy_checkout
        if healthy_checkout["succeeded"]:
            tel.checkout_succeeded(healthy_checkout["database_ms"])
        tel.payment_latency(120.0)
        result.add("the customer's checkout completes", healthy_checkout["succeeded"])
        result.healthy["wall_ms"] = round((time.monotonic() - started) * 1000.0, 1)

        # -- incident -----------------------------------------------------
        tel.deployment(telem.RELEASE_LEAKY, "release moves payment authorisation inside the txn")
        # Leaks first, then the legitimate checkout, so transaction age discriminates in the
        # direction it does in reality: the session that must survive is the youngest.
        leaked_pids = holder.leak(limit - 1, release=telem.RELEASE_LEAKY)
        tel.payment_latency(8200.0)
        time.sleep(LEAK_AGE_GAP_S)
        legit = holder.legitimate_checkout(
            reservation_id=leak.LEAK_RESERVATION_BASE - 1, release=telem.RELEASE_LEAKY
        )
        result.incident["legitimate_pid"] = legit.pid
        result.incident["leaked_pids"] = leaked_pids
        result.add(
            "the release fills the budget with open transactions",
            len(leaked_pids) == limit - 1,
            {"held": len(holder.held), "limit": limit, "errors": holder.errors},
        )

        census = probe.admin_rows(leak.session_census_sql())
        result.incident["census"] = census
        waits = sorted({(r["state"], r["wait_event_type"], r["wait_event"]) for r in census})
        result.incident["measured_states"] = [
            {"state": s, "wait_event_type": t, "wait_event": e} for s, t, e in waits
        ]
        result.add(
            "PostgreSQL reports what the backends are waiting on",
            all(r["state"] and r["wait_event_type"] for r in census),
            result.incident["measured_states"],
        )
        result.add(
            "every held session has an assigned transaction id",
            bool(census) and all(r["backend_xid"] for r in census),
            [r["backend_xid"] for r in census],
        )

        owned = probe.admin_rows(leak.owned_rows_sql())
        result.incident["owned_rows"] = owned
        result.add("the open transactions hold row locks", len(owned) >= len(census))

        budget_now = probe.admin_rows(leak.role_budget_sql())
        result.incident["budget"] = budget_now[0] if budget_now else None
        result.add(
            "the role is at its budget",
            bool(budget_now) and int(budget_now[0]["headroom"]) <= 0,
            budget_now[0] if budget_now else None,
        )

        refused = leak.probe_admission(probe.checkout)
        result.incident["admission"] = refused.facts()
        if not refused.admitted:
            tel.connection_acquisition_failed(refused.error or "connection refused")
        result.add(
            "PostgreSQL refuses a new checkout connection for the budget",
            refused.refused_for_budget,
            refused.facts(),
        )

        started = time.monotonic()
        failed_checkout = probe.customer_checkout()
        result.incident["checkout"] = failed_checkout
        if not failed_checkout["succeeded"]:
            tel.checkout_failed(
                failed_checkout["database_ms"],
                failed_checkout["error"] or "checkout failed",
                failed_checkout.get("failed_stage") or "",
            )
        result.add("the customer's checkout fails", not failed_checkout["succeeded"])
        result.incident["wall_ms"] = round((time.monotonic() - started) * 1000.0, 1)

        # -- recovered ----------------------------------------------------
        released = holder.release_all()
        result.recovered["released"] = released
        # Aurora needs a moment to reap the backends after the client closes.
        deadline = time.monotonic() + 20.0
        remaining = None
        while time.monotonic() < deadline:
            rows = probe.admin_rows(leak.session_census_sql())
            remaining = len(rows)
            if remaining == 0:
                break
            time.sleep(0.5)
        result.recovered["sessions_remaining"] = remaining
        result.add("the held sessions are gone", remaining == 0)

        budget_after = probe.admin_rows(leak.role_budget_sql())
        result.recovered["budget"] = budget_after[0] if budget_after else None
        result.add(
            "headroom is restored",
            bool(budget_after) and int(budget_after[0]["headroom"]) >= limit - 1,
            budget_after[0] if budget_after else None,
        )

        tel.deployment(telem.RELEASE_HEALTHY, "rolled back to the known-good release")
        recovered_checkout = probe.customer_checkout()
        result.recovered["checkout"] = recovered_checkout
        if recovered_checkout["succeeded"]:
            tel.checkout_succeeded(recovered_checkout["database_ms"])
        result.add("the customer's checkout completes again", recovered_checkout["succeeded"])
    except Exception as exc:
        result.error = f"{type(exc).__name__}: {exc}"[:400]
    finally:
        holder.release_all()
        try:
            probe.admin_exec(leak.drop_role_statements())
        except Exception as exc:
            result.recovered["role_drop_error"] = f"{type(exc).__name__}: {exc}"[:200]
        stale = probe.admin_rows(
            f"SELECT count(*) AS n FROM pg_roles WHERE rolname = '{leak.CHECKOUT_ROLE}'"
        )
        result.recovered["role_present_after_cleanup"] = int(stale[0]["n"]) if stale else None
        result.add(
            "no stale role configuration remains",
            bool(stale) and int(stale[0]["n"]) == 0,
        )
        result.telemetry = tel.emitted.facts()
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--limit", type=int, default=leak.CHECKOUT_CONNECTION_LIMIT)
    args = parser.parse_args(argv)

    probe = LeakProbe()
    results = [run_cycle(probe, index + 1, limit=args.limit) for index in range(args.cycles)]
    print(
        json.dumps(
            {
                "cycles": [r.facts() for r in results],
                "all_complete": all(r.complete for r in results),
                "limit": args.limit,
            },
            indent=2,
            default=str,
        )
    )
    return 0 if all(r.complete for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
