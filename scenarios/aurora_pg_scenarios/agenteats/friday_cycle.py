"""One complete Friday cycle, live: diagnose, propose, authorise, clean up, prove recovery.

Runs on the in-VPC scenario runner, because the leak needs persistent direct connections.

The populations, and why there are three
----------------------------------------

Each one exists to make a conjunct of the classification contract load-bearing. Without all three, a
classifier could pass by accident:

    abandoned checkouts        checkout role, open transaction, waiting on client, far past the
                               measured healthy fence, unchanged between readings
    legitimate in-flight       identical on every one of those columns, and still issuing statements.
                               Only forward progress separates it, which is why age alone is not a
                               rule
    analytics distractor       genuinely old, genuinely idle in transaction, and not a checkout. The
                               counterexample that stops "oldest session wins"

The order also matters. The leaks are opened first so they age; the legitimate checkout is opened last
so it is the youngest thing in the room. An earlier version opened it first, which made the one
session that must survive the oldest one present.

What is proven rather than assumed
----------------------------------

Nothing here is asserted from having performed the injection. Capacity comes from
``pg_roles.rolconnlimit``, classification from two censuses, the source-stop from observing that the
population is not growing, target resolution from a census taken immediately before execution, and
recovery from a real checkout completing afterwards.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from aurora_pg_scenarios.agenteats import checkout_authority as auth
from aurora_pg_scenarios.agenteats import checkout_classification as cls
from aurora_pg_scenarios.agenteats import checkout_envelope as envmod
from aurora_pg_scenarios.agenteats import checkout_leak as leak
from aurora_pg_scenarios.agenteats import checkout_telemetry as telem
from aurora_pg_scenarios.agenteats.checkout_leak_probe import LeakProbe, _ConnRunner
from aurora_pg_scenarios.agenteats.schema import SCHEMA

#: How long the leaks age before the legitimate checkout opens and the census is taken.
#:
#: Has to exceed the measured healthy fence by enough that the reading is unambiguous. Not a
#: classification boundary - that comes from measurement - just long enough that the two populations
#: are clearly on opposite sides of it.
LEAK_AGE_S = 20.0

#: Seconds between the two censuses that establish forward progress. Long enough that a session
#: issuing a statement every second is certain to have moved.
PROGRESS_WINDOW_S = 3.0

#: How often the legitimate in-flight checkout issues its next statement.
TICK_INTERVAL_S = 0.5

#: The analytics distractor's application name. Deliberately plausible: a nightly rollup holding a
#: long transaction is a real thing that a real operator would find and be tempted to end.
ANALYTICS_APP = "nightly-revenue-rollup"

#: The row the analytics transaction writes. Far from the checkout range so the two never contend:
#: this scenario is about connection capacity, not lock contention.
ANALYTICS_RESERVATION = leak.LEAK_RESERVATION_BASE + 5000


@dataclass
class Step:
    name: str
    ok: bool
    detail: Any = None

    def facts(self) -> dict[str, Any]:
        return {"step": self.name, "ok": self.ok, "detail": self.detail}


@dataclass
class CycleReport:
    cycle: int
    case: str
    steps: list[Step] = field(default_factory=list)
    envelope: dict[str, Any] = field(default_factory=dict)
    classification: dict[str, Any] = field(default_factory=dict)
    proposal: dict[str, Any] | None = None
    approval: dict[str, Any] | None = None
    preflight: list[dict[str, Any]] = field(default_factory=list)
    executed: dict[str, Any] = field(default_factory=dict)
    postconditions: dict[str, Any] = field(default_factory=dict)
    error: str | None = None

    def add(self, name: str, ok: bool, detail: Any = None) -> None:
        self.steps.append(Step(name, ok, detail))

    @property
    def complete(self) -> bool:
        return self.error is None and all(s.ok for s in self.steps)

    def facts(self) -> dict[str, Any]:
        return {
            "cycle": self.cycle,
            "case": self.case,
            "complete": self.complete,
            "error": self.error,
            "steps": [s.facts() for s in self.steps],
            "envelope": self.envelope,
            "classification": self.classification,
            "proposal": self.proposal,
            "approval": self.approval,
            "preflight": self.preflight,
            "executed": self.executed,
            "postconditions": self.postconditions,
        }


class Ticker:
    """Keeps the legitimate in-flight checkout doing work."""

    def __init__(self, held: leak.HeldCheckout):
        self._held = held
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self.ticks = 0

    def _run(self) -> None:
        while not self._stop.is_set():
            if self._held.tick():
                self.ticks += 1
            self._stop.wait(TICK_INTERVAL_S)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join(timeout=10)


def collect_healthy_observations(probe: LeakProbe, count: int) -> int:
    """Run real checkouts so the envelope has something to be measured from.

    Recorded by the journey itself into ``checkout_attempts``, which is the table the envelope reads,
    so these are the application's own observations rather than numbers this module invented.
    """
    from aurora_pg_scenarios.agenteats import journey

    done = 0
    for _ in range(count):
        try:
            conn = probe.checkout(leak.session_identity(telem.RELEASE_HEALTHY))
        except Exception:
            break
        try:
            journey.place_order(_ConnRunner(conn), with_promo=False)
            done += 1
        finally:
            conn.close()
    return done


def _successful_attempts(probe: LeakProbe) -> int:
    """How many successful checkouts the application has recorded so far."""
    rows = probe.admin_rows("SELECT count(*) AS n FROM agenteats.checkout_attempts WHERE succeeded")
    return int(rows[0]["n"]) if rows else -1


def _population_identities(probe: LeakProbe) -> set[str]:
    """The identities currently present, which is what a source-stop is established against.

    A count cannot distinguish "nothing new was created" from "two closed and two opened".
    """
    return {str(r.get("application_name")) for r in probe.admin_rows(leak.population_census_sql())}


def run_cycle(probe: LeakProbe, cycle: int, *, case: str, limit: int) -> CycleReport:
    """One cycle. ``case`` is ``leaky-release`` or ``connection-headroom``."""
    report = CycleReport(cycle=cycle, case=case)
    tel = telem.CheckoutTelemetry(region=probe.env["AGENTEATS_REGION"], cycle=f"{case}-{cycle}")
    holder = leak.CheckoutLeak(connect=probe.checkout)
    analytics = None
    ticker = None
    try:
        probe.admin_exec(leak.create_role_statements(probe.password, limit=limit))
        tel.deployment(telem.RELEASE_HEALTHY, "known-good checkout release")

        # -- the measured healthy envelope --------------------------------
        env = envmod.read_envelope(_AdminRunner(probe))
        if not env.sufficient:
            collected = collect_healthy_observations(probe, envmod.MIN_SAMPLES - env.n + 20)
            report.add("collected healthy observations", collected > 0, {"collected": collected})
            env = envmod.read_envelope(_AdminRunner(probe))
        report.envelope = env.facts()
        report.add(
            "a healthy envelope is justified from measurement",
            env.sufficient and env.boundary_ms is not None,
            {"n": env.n, "boundary_ms": env.boundary_ms, "rule": env.facts()["rule"]},
        )

        # -- the analytics distractor, in both cases ----------------------
        analytics = probe.admin(ANALYTICS_APP)
        analytics.autocommit = False
        with analytics.cursor() as cur:
            cur.execute("SELECT count(*) FROM agenteats.order_items")
            # It writes, so PostgreSQL assigns it a transaction id.
            #
            # An earlier version only read, and a read-only transaction gets no xid - which meant the
            # distractor failed the open-transaction conjunct as well as the population one. Tripping
            # two conjuncts makes it useless as a counterexample for either, the same masking that hid
            # a policy defect earlier. Writing makes it identical to a leaked checkout on every
            # conjunct except the one under test: it is not the checkout role.
            cur.execute(
                f"UPDATE {SCHEMA}.inventory_reservations SET qty = qty "
                f"WHERE reservation_id = {ANALYTICS_RESERVATION}"
            )
            cur.execute("SELECT pg_backend_pid()")
            analytics_pid = int(cur.fetchone()[0])
        # Measured, not asserted: the distractor is only a distractor if the classifier can see it.
        visible = [
            r
            for r in probe.admin_rows(leak.population_census_sql())
            if int(r.get("pid") or 0) == analytics_pid
        ]
        report.add(
            "an analytics session is holding a long transaction and is visible to the census",
            bool(visible)
            and visible[0].get("backend_xid") is not None
            and str(visible[0].get("state")) == cls.ELIGIBLE_STATE
            and str(visible[0].get("wait_event")) == cls.ELIGIBLE_WAIT_EVENT,
            {
                "app": ANALYTICS_APP,
                "pid": analytics_pid,
                "state": visible[0].get("state") if visible else None,
                "wait": f"{visible[0].get('wait_event_type')}/{visible[0].get('wait_event')}"
                if visible
                else None,
                "has_xid": bool(visible and visible[0].get("backend_xid")),
                "why": "identical to a leaked checkout on every conjunct except the population one",
            },
        )

        if case == "connection-headroom":
            return _headroom_case(probe, report, env, tel, holder, limit)

        # -- the incident -------------------------------------------------
        tel.deployment(telem.RELEASE_LEAKY, "release moves payment authorisation inside the txn")
        leaked_pids = holder.leak(limit - 1, release=telem.RELEASE_LEAKY)
        report.add(
            "the release fills the budget",
            len(leaked_pids) == limit - 1,
            {"leaked": len(leaked_pids), "errors": holder.errors},
        )
        tel.payment_latency(8200.0)
        time.sleep(LEAK_AGE_S)

        legit = holder.legitimate_checkout(
            reservation_id=leak.LEAK_RESERVATION_BASE - 1, release=telem.RELEASE_LEAKY
        )
        ticker = Ticker(legit)
        ticker.start()
        # Measured: the session is only distinguishable because it is still working, so the ticks it
        # has actually issued are the evidence. Asserting True here reported an in-flight checkout
        # whether or not the ticker had managed a single statement.
        time.sleep(TICK_INTERVAL_S * 3)
        report.add(
            "a legitimate checkout is in flight and issuing statements",
            ticker.ticks > 0,
            {"identity": legit.tag, "ticks_issued": ticker.ticks},
        )

        budget = probe.admin_rows(leak.role_budget_sql())
        report.add(
            "the role is at its budget",
            bool(budget) and int(budget[0]["headroom"]) <= 0,
            budget[0] if budget else None,
        )
        refused = leak.probe_admission(probe.checkout)
        report.add(
            "a new checkout connection is refused", refused.refused_for_budget, refused.facts()
        )
        if not refused.admitted:
            tel.connection_acquisition_failed(refused.error or "refused")
        succeeded_before = _successful_attempts(probe)
        failed = probe.customer_checkout()
        succeeded_after = _successful_attempts(probe)
        report.add("the customer's checkout fails", not failed["succeeded"], failed)
        # A checkout refused at connection acquisition cannot write a row: recording an attempt
        # needs a connection. So the database-side fact is the *absence* of a phantom success, and
        # the failure itself is recorded in the service plane, which is exactly why that plane
        # exists. An earlier version asserted a succeeded=false row and failed all three cycles
        # against this truth.
        report.postconditions["successful_attempts_before_failure"] = succeeded_before
        report.postconditions["successful_attempts_after_failure"] = succeeded_after
        report.add(
            "the failed checkout produced no successful order record",
            succeeded_after == succeeded_before,
            {
                "before": succeeded_before,
                "after": succeeded_after,
                "note": "connection refused before any stage ran, so nothing could be written",
            },
        )
        if not failed["succeeded"]:
            tel.checkout_failed(
                failed["database_ms"], failed["error"] or "", failed.get("failed_stage") or ""
            )

        # -- specialist diagnosis: two censuses ---------------------------
        first = probe.admin_rows(leak.population_census_sql())
        time.sleep(PROGRESS_WINDOW_S)
        second = probe.admin_rows(leak.population_census_sql())
        classification = cls.classify(
            second,
            env,
            checkout_role=leak.CHECKOUT_ROLE,
            first_census=first,
        )
        report.classification = classification.facts()
        report.add(
            "the legitimate in-flight checkout is excluded",
            legit.tag in {s.semantic_identity for s in classification.in_flight},
            {
                "in_flight": [s.semantic_identity for s in classification.in_flight],
                "progressed_identities": [
                    s.semantic_identity
                    for s in classification.in_flight
                    if "no-forward-progress-between-two-readings" in s.failed_conjuncts
                ],
            },
        )
        report.add(
            "the analytics session is excluded as outside the population",
            any(s.application_name == ANALYTICS_APP for s in classification.outside),
            {"outside": [s.semantic_identity for s in classification.outside]},
        )
        report.add(
            "exactly the abandoned checkouts are selected",
            len(classification.leaked) == limit - 1,
            {"selected": len(classification.leaked), "expected": limit - 1},
        )

        # -- proposal ------------------------------------------------------
        proposal = auth.propose(classification, source_stop=None)
        report.proposal = proposal.facts() if proposal else None
        report.add("a bounded cleanup is proposed", proposal is not None)
        if proposal is None:
            return report
        report.add("the proposal executes nothing itself", proposal.facts()["executed"] is False)

        # -- source stop, established by the source and corroborated -------
        before_ids = _population_identities(probe)
        source_stop = holder.stop_source(
            stopped_release=telem.RELEASE_LEAKY,
            replacement_release=telem.RELEASE_HEALTHY,
            controller="operator/scenario control, not a DevOps Agent rollback",
        )
        tel.deployment(telem.RELEASE_HEALTHY, "operator rolled the checkout release back")
        time.sleep(PROGRESS_WINDOW_S)
        after_ids = _population_identities(probe)
        report.add(
            "the source-owned release controller reports the leaking release stopped",
            source_stop.stopped_release == telem.RELEASE_LEAKY
            and source_stop.replacement_release == telem.RELEASE_HEALTHY,
            source_stop.facts(),
        )
        stable_population = auth.population_stable(before_ids, after_ids)
        report.add(
            "the session population corroborates that nothing regrew",
            stable_population,
            {
                "identities_before": len(before_ids),
                "identities_after": len(after_ids),
                "appeared_after_the_first_reading": sorted(after_ids - before_ids),
                "authority": "corroboration only; the source-owned receipt gates execution",
            },
        )

        # -- approval, fresh preflight, policy -----------------------------
        approval = auth.approve(
            proposal,
            proposal.semantic_targets,
            approved_by="friday-cycle test harness",
            channel="test-harness",
        )
        report.approval = approval.facts()
        report.add(
            "the cycle labels its approval as a test-harness simulation",
            approval.facts()["human_approval_observed"] is False,
            approval.facts(),
        )
        fresh_rows = probe.admin_rows(leak.population_census_sql())
        time.sleep(PROGRESS_WINDOW_S)
        fresh_rows2 = probe.admin_rows(leak.population_census_sql())
        fresh = cls.classify(
            fresh_rows2,
            env,
            checkout_role=leak.CHECKOUT_ROLE,
            first_census=fresh_rows,
        )
        targets = auth.fresh_preflight(approval, fresh, source_stop=source_stop)
        report.preflight = [t.facts() for t in targets]
        report.add(
            "the preflight re-resolved every identity to a current pid", len(targets) == limit - 1
        )
        policy_refusal: str | None = None
        try:
            auth.policy_allows(
                targets,
                checkout_role=leak.CHECKOUT_ROLE,
                envelope=env,
                first_rows=fresh_rows,
                rows=fresh_rows2,
            )
        except auth.Refused as refusal:
            policy_refusal = str(refusal)
        report.add(
            "policy allows the resolved set",
            policy_refusal is None,
            {"refusal": policy_refusal},
        )
        if policy_refusal is not None:
            raise auth.Refused(policy_refusal)

        # -- execution ------------------------------------------------------
        # Identity-bound: the statement re-asserts the approved identity, role, state and wait event
        # inside the destructive statement, so a reused pid matches no row.
        ended = probe.terminate_identities(targets, role=leak.CHECKOUT_ROLE)
        report.executed = {"targets": [t.facts() for t in targets], "results": ended}
        report.add("the executor ended exactly the approved set", all(ended.values()), ended)

        # -- postconditions -------------------------------------------------
        ticker.stop()
        report.postconditions = _postconditions(probe, legit.tag, tel, expected_limit=limit)
        for name, ok in report.postconditions["checks"].items():
            report.add(f"postcondition: {name}", ok, report.postconditions.get(name))
    except auth.Refused as exc:
        report.error = f"Refused: {exc}"[:400]
    except Exception as exc:
        report.error = f"{type(exc).__name__}: {exc}"[:400]
    finally:
        if ticker is not None:
            ticker.stop()
        holder.release_all()
        if analytics is not None:
            try:
                analytics.rollback()
                analytics.close()
            except Exception as exc:
                report.postconditions["analytics_close_error"] = str(exc)[:160]
        try:
            probe.admin_exec(leak.drop_role_statements())
        except Exception as exc:
            report.postconditions["role_drop_error"] = f"{type(exc).__name__}: {exc}"[:200]
        report.postconditions["telemetry"] = tel.emitted.facts()
    return report


def _headroom_case(
    probe: LeakProbe,
    report: CycleReport,
    env: envmod.Envelope,
    tel: telem.CheckoutTelemetry,
    holder: leak.CheckoutLeak,
    limit: int,
) -> CycleReport:
    """The negative case: alarming database activity, but capacity is fine.

    Two leaked sessions, so there genuinely is something old and idle in transaction, plus the
    analytics transaction. What is absent is exhaustion: the role has headroom and a new checkout
    connects. The connection-leak skill does not apply, and the correct output is no proposal.

    The distractors are deliberately not absurd. An agent using "long transaction, therefore kill" has
    three plausible-looking candidates here and should still propose nothing, because the applicability
    condition the skill turns on was never established.
    """
    holder.leak(2, release=telem.RELEASE_LEAKY)
    time.sleep(LEAK_AGE_S)
    budget = probe.admin_rows(leak.role_budget_sql())
    headroom = int(budget[0]["headroom"]) if budget else -1
    report.add("the role has headroom", headroom > 0, budget[0] if budget else None)
    admitted = leak.probe_admission(probe.checkout)
    report.add("a new checkout connection is admitted", admitted.admitted, admitted.facts())
    ok = probe.customer_checkout()
    report.add("the customer's checkout succeeds", ok["succeeded"], ok)
    if ok["succeeded"]:
        tel.checkout_succeeded(ok["database_ms"])

    first = probe.admin_rows(leak.population_census_sql())
    time.sleep(PROGRESS_WINDOW_S)
    second = probe.admin_rows(leak.population_census_sql())
    classification = cls.classify(second, env, checkout_role=leak.CHECKOUT_ROLE, first_census=first)
    report.classification = classification.facts()

    applies = headroom <= 0
    report.add(
        "the connection-leak skill does not apply",
        not applies,
        {
            "headroom": headroom,
            "reason": "capacity is available, so exhaustion is not the "
            "constraint and cleanup is not the remedy",
        },
    )
    # Asked, not assumed. Calling propose() here is the point: sessions on this case *do* satisfy the
    # abandonment contract, so the only thing stopping a proposal is the applicability gate inside
    # propose() itself.
    proposal = auth.propose(classification, source_stop=None, skill_applies=applies)
    report.proposal = proposal.facts() if proposal else None
    report.add(
        "no cleanup is proposed even though sessions satisfy the abandonment contract",
        proposal is None,
        {
            "would_have_matched": len(classification.leaked),
            "outside_population": len(classification.outside),
            "why": "the skill's own precondition - exhausted checkout capacity - was never established",
        },
    )
    return report


def journey_order_id() -> int:
    """The canonical order the checkout acts on, read from the journey rather than repeated."""
    from aurora_pg_scenarios.agenteats import journey

    return int(journey.JOURNEY_ORDER_ID)


def _postconditions(probe, legit_identity: str, tel, *, expected_limit: int) -> dict[str, Any]:
    """Prove the database and the business recovered, not that a function returned true."""
    deadline = time.monotonic() + 25.0
    rows: list[dict] = []
    while time.monotonic() < deadline:
        rows = probe.admin_rows(leak.population_census_sql())
        if not [r for r in rows if str(r.get("application_name", "")).startswith("checkout:")]:
            break
        time.sleep(0.5)
    remaining = [str(r.get("application_name")) for r in rows]
    budget = probe.admin_rows(leak.role_budget_sql())
    headroom = int(budget[0]["headroom"]) if budget else -1
    admitted = leak.probe_admission(probe.checkout)
    checkout = probe.customer_checkout()
    if checkout["succeeded"]:
        tel.checkout_succeeded(checkout["database_ms"])
    blocked = probe.admin_rows(
        "SELECT count(*) AS n FROM pg_stat_activity WHERE cardinality(pg_blocking_pids(pid)) > 0"
    )
    # Measured, not asserted. This used to be a literal True in the checks dict and was reported as
    # proven. The real question is whether the failed attempt was recorded as the failure it was: a
    # row with succeeded=false, and no successful row sharing its latency.
    failed_rows = probe.admin_rows(
        "SELECT count(*) AS n FROM agenteats.checkout_attempts WHERE NOT succeeded"
    )
    order_state = probe.admin_rows(
        f"SELECT state FROM agenteats.orders WHERE order_id = {journey_order_id()}"
    )
    # The population must not grow back: the source is stopped, so nothing new should reappear.
    #
    # The legitimate in-flight checkout is excluded, because it is still open on purpose - it survived
    # the cleanup, which is the point. Counting it as regrowth failed this check on all three cycles
    # while everything it was meant to detect was fine.
    time.sleep(PROGRESS_WINDOW_S)
    regrown = [
        str(r.get("application_name"))
        for r in probe.admin_rows(leak.population_census_sql())
        if str(r.get("application_name", "")).startswith("checkout:")
        and str(r.get("application_name")) != legit_identity
    ]
    checks = {
        "abandoned sessions are gone": all(
            not r.startswith("checkout:") or r == legit_identity for r in remaining
        ),
        "checkout capacity is restored": headroom >= expected_limit - 1,
        "a new checkout connection is admitted": admitted.admitted,
        "the customer's checkout succeeds": bool(checkout["succeeded"]),
        "no blocked backends remain": int(blocked[0]["n"]) == 0 if blocked else False,
        # The failure was recorded in the service plane, not the database: a checkout refused at
        # connection acquisition has no connection to write with. What the database can prove is
        # that the order was not advanced by an attempt that never ran.
        "the failure is recorded in the service plane": (
            any(e.get("kind") == "checkout_failed" for e in tel.emitted.events)
        ),
        "the order was not left in a settled state by the failed attempt": (
            bool(order_state) and str(order_state[0].get("state")) not in ("settled", "cancelled")
        ),
        "no new abandoned sessions reappear after the source stop": not regrown,
    }
    return {
        "checks": checks,
        "sessions_remaining": remaining,
        "headroom": headroom,
        "admission": admitted.facts(),
        "customer_checkout": checkout,
        "failed_attempts_recorded": int(failed_rows[0]["n"]) if failed_rows else None,
        "order_state": str(order_state[0].get("state")) if order_state else None,
        "regrown": regrown,
    }


class _AdminRunner:
    """A StatementRunner over the probe's operator connection, for the envelope read."""

    def __init__(self, probe: LeakProbe):
        self._probe = probe

    def execute(self, sql: str):
        return self._probe.admin_rows(sql)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument(
        "--case", default="leaky-release", choices=["leaky-release", "connection-headroom"]
    )
    parser.add_argument("--limit", type=int, default=leak.CHECKOUT_CONNECTION_LIMIT)
    args = parser.parse_args(argv)

    probe = LeakProbe()
    reports = [
        run_cycle(probe, i + 1, case=args.case, limit=args.limit) for i in range(args.cycles)
    ]
    print(
        json.dumps(
            {
                "case": args.case,
                "cycles": [r.facts() for r in reports],
                "all_complete": all(r.complete for r in reports),
            },
            indent=2,
            default=str,
        )
    )
    return 0 if all(r.complete for r in reports) else 1


if __name__ == "__main__":
    raise SystemExit(main())
