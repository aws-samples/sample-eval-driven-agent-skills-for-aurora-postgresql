"""One canonical customer journey, executed against the live database.

Why this exists
---------------

The storefront was a convincing marketplace with nothing behind it: ``place()`` built an order in
browser state and navigated to the tracker. So a participant could inject a real Aurora incident,
return to the storefront, buy the wings, and feel nothing at all - which left the whole exercise
resting on graphs.

This is the same checkout the ambient workload runs, for one named customer, so the incident a
participant injected in Ops is the incident they feel when they press the button. Not
``scenarioActive ? sleep(8000)``: the latency reported here is the time the database took, and if
the database is healthy the number is small no matter what the scenario rail says.

Exposed to all three mechanisms on purpose
------------------------------------------

One journey, and each event reaches it through a different step:

``read the order``
    An indexed lookup. Fast under every scenario, so it is the control.
``check the promotion cap across open carts``
    The statement Midweek's incident depends on: it filters ``order_items`` on the unindexed
    ``sku`` column, the promotion checkout runs it, and the plain checkout does not.
``increment the promotion counter``
    The contended row in **Friday Frenzy**. A stalled holder means this waits, and the wait is
    bounded by ``statement_timeout`` so the customer gets a failed order rather than a hung
    browser - which is what a real checkout does.
``hold the inventory reservation``
    An indexed write.
``record the attempt``
    Into ``checkout_attempts``, the same table readiness measures, so one customer's order and the
    ambient traffic are the same evidence.

The order status read is separate (:func:`tracker_sql`) because **Super Bowl** breaks it on the
*reader*: the writer says the courier collected the order and a reader-backed tracker still says
the restaurant is preparing it. That is only visible if the tracker actually reads the replica.

Honesty about the measurement
-----------------------------

Each stage is timed on its own, and the transport is reported. Over the RDS Data API every
statement is an HTTP round trip, so a four-stage journey carries a couple of hundred milliseconds
that belong to the transport rather than to Aurora. A number that does not say which transport
produced it is not interpretable, and quoting it as database latency would be the same theatre this
module exists to remove.

The table below was measured on both transports in 2026-08 against the retired Midweek
stale-statistics injection, which degraded a ``cart_items`` rollup rather than this ``order_items``
lookup. It is kept because the transport comparison it makes is still true, and it is labelled
because the promotion-cap row is *not* a reading of the missing index: the promotion-cap stage now
runs the stock check, and nobody has re-measured it. The missing-index calibration run supplies
the replacement. Warm and repeated, because a single cold reading is not the application's
latency; medians of three measured passes after two discarded ones:

    ==================  ===============  ===============  =======
    journey             healthy          degraded         ratio
    ==================  ===============  ===============  =======
    psycopg2, in-VPC
      plain checkout      2.6ms            2.9ms            1.1x
      GAMEDAY40           7.6ms           62.1ms            8.2x
      promotion-cap       3.3ms           57.4ms           17x
    Data API
      plain checkout    118.3ms          100.4ms            0.9x
      GAMEDAY40         270.1ms          330.4ms            1.22x
      promotion-cap      58.2ms          109.5ms            1.9x
    ==================  ===============  ===============  =======

Two conclusions the numbers force, both about the transport rather than about any one mechanism.

**In-VPC, an incident is felt.** 7.6ms to 62.1ms on a button press is perceptible, and under the
retired injection the promotion stage alone moved 17x. The plain checkout stayed flat, which is the
sharper point: the database is not down, it is sick on the path the promotion uses.

**Over the Data API it is visible and not felt.** The same injection reads as 1.22x on the whole
checkout, because roughly 55ms of HTTP sits on both sides of every stage and flattens a real
regression into noise. That is why ``stage_degradation`` compares a stage with itself, and why
nothing here reports a total without saying which transport produced it.

The cold-reading trap is worth naming because it bit once here. Measured with one pass per
condition on a fresh connection, the *healthy* promotion checkout read 313ms and the *degraded* one
64ms - the wrong way round - because ``prepare``'s VACUUM and ANALYZE had just evicted the buffers
the first reading then paid for. ``agenteats journey`` warms twice and measures three times for that
reason.
"""

from __future__ import annotations

import time
from contextlib import nullcontext
from dataclasses import dataclass, field
from typing import Any

from aurora_pg_scenarios.agenteats.events import midweek
from aurora_pg_scenarios.agenteats.schema import SCHEMA
from aurora_pg_scenarios.agenteats.seed import CANONICAL_ORDER, CRITICAL_RESERVATION

#: The one customer the workshop follows, so CITY, Customer Pulse and the storefront are all
#: talking about rows a participant has already touched.
CUSTOMER_NAME = "Marcus T."
ORDER_REFERENCE = "48-2117"
ORDER_DESCRIPTION = "40 Wings"

#: Which seeded rows the journey acts on. Fixed, because the point is repeating the *same* action
#: before and after an incident: a different order each time would confound the comparison.
JOURNEY_ORDER_ID = CANONICAL_ORDER

#: The stock hold takes the *critical* reservation, which is what puts this checkout on the write
#: path Friday protects. It used to be an unrelated row, so a live connection storm with a real lock
#: chain left the customer journey entirely untouched: the participant injected Friday, walked to the
#: storefront, and bought the wings in 40ms.
#:
#: Being on that row is the whole escalation between the first two incidents. Midweek makes the
#: *promotion* path slow and a plain order stays fast, because only the promotion reads
#: ``order_items`` on the unindexed ``sku`` column. Friday holds the row every order needs, so the
#: plain checkout fails too. Same button, and the blast radius visibly widens.
JOURNEY_RESERVATION_ID = CRITICAL_RESERVATION

#: The promotion, on both sides of the counter.
#:
#: ``GAMEDAY40`` is what the customer types on the storefront; ``GAMEDAY1`` is the row it decrements
#: in ``promo_counters``. A promotion having a customer-facing code and an internal identifier is how
#: promotions actually work, and the two are asserted to stay in step rather than left to drift.
#:
#: ``GAMEDAY1`` is not an arbitrary pick: it is Super Bowl's ``HOT_PROMO``, the contended row. So the
#: promotion the storefront advertises is the row the gameday lane fights over, and applying the code
#: is what walks a customer into the contention.
STOREFRONT_PROMO_CODE = "GAMEDAY40"
JOURNEY_PROMO_ID = "GAMEDAY1"
#: The dish the featured promotion applies to, and the SKU its cart lines carry.
JOURNEY_DISH_ID = "wings-40"

#: How long the customer waits before the order is declared failed. A real checkout gives up; a
#: browser that spins forever is a bug, and an unbounded wait would also hold a contended row.
CHECKOUT_TIMEOUT_MS = 8000


class CheckoutTimeoutUnavailable(RuntimeError):
    """The selected transport cannot prove a server-side checkout bound."""


READ_ORDER_SQL = f"""
    SELECT o.order_id, o.order_total, o.state
      FROM {SCHEMA}.orders o
     WHERE o.order_id = {JOURNEY_ORDER_ID}
""".strip()

#: The promotion's stock check: how many units of the promoted SKU are already committed in
#: open orders. Midweek's statement, reached through the checkout rather than alongside it.
PROMO_CAP_SQL = midweek.LOOKUP_SQL

REDEEM_PROMO_SQL = f"""
    UPDATE {SCHEMA}.promo_counters
       SET redeemed = redeemed + 1
     WHERE promo_id = '{JOURNEY_PROMO_ID}'
       AND redeemed < cap
""".strip()

HOLD_RESERVATION_SQL = f"""
    UPDATE {SCHEMA}.inventory_reservations
       SET state = 'held', qty = qty
     WHERE reservation_id = {JOURNEY_RESERVATION_ID}
""".strip()

RECORD_ATTEMPT_SQL_TEMPLATE = f"""
    INSERT INTO {SCHEMA}.checkout_attempts (order_id, succeeded, latency_ms)
    VALUES ({JOURNEY_ORDER_ID}, {{succeeded}}, {{latency_ms}})
""".strip()

#: The stages every checkout runs, promotion or not. Named so a failure can say which step of a
#: checkout the customer's order died on.
BASE_STAGES: tuple[tuple[str, str, str], ...] = (
    ("read-order", READ_ORDER_SQL, "indexed lookup; the control"),
    (
        "hold-reservation",
        HOLD_RESERVATION_SQL,
        "Friday: the critical reservation every order takes",
    ),
)

#: The extra work a promotion costs, and the reason applying the code is what walks a customer into
#: the incident. Both of these touch objects the lanes break: the cap reads ``order_items`` on the
#: unindexed ``sku`` column, and the redemption takes the ``promo_counters`` row Super Bowl's
#: hot-row mechanism fights over.
#:
#: ``exposes`` names only lanes that actually reach the statement, verified against the lane's own
#: target rather than asserted here. This label used to claim Friday as well, which was false: every
#: lock Friday takes is on ``inventory_reservations`` and the row it protects is
#: ``friday.CRITICAL_RESERVATION``, so a Friday injection leaves this checkout untouched. A test
#: asserted the word "Friday" appeared in the string and passed on it for as long as it was wrong.
#:
#: Ordered before the reservation so a promotion that fails leaves no held stock.
PROMO_STAGES: tuple[tuple[str, str, str], ...] = (
    ("promotion-cap", PROMO_CAP_SQL, "Midweek: the stock check with no index"),
    ("redeem-promotion", REDEEM_PROMO_SQL, "Super Bowl: the contended promotion counter"),
)


def stages_for(*, with_promo: bool) -> tuple[tuple[str, str, str], ...]:
    """The checkout a customer actually gets.

    A plain order and a promotion order are different work, which is the point: only the promotion
    checkout runs the stock check that filters ``order_items`` on the unindexed ``sku``, so it stays
    slow while the plain checkout stays fast. It is also why a baseline has to be kept per variant -
    comparing a plain first order against a later promotion order would report the promotion's own
    cost as the incident.
    """
    read, hold = BASE_STAGES
    return (read, *(PROMO_STAGES if with_promo else ()), hold)


def tracker_sql(order_id: int = JOURNEY_ORDER_ID) -> str:
    """The order's current status, as a tracker would read it.

    Run against a *reader* to make Super Bowl's staleness visible: the writer has the courier
    collecting the order while the replica still has the restaurant preparing it.
    """
    return f"""
        SELECT h.status_id, h.state, h.noted_at
          FROM {SCHEMA}.order_status_history h
         WHERE h.order_id = {order_id}
         ORDER BY h.status_id DESC
         LIMIT 1
    """.strip()


#: The participant order's own timeline: stage number, state, and how long after ``placed_at``
#: the kitchen reaches it. Written in full at checkout as scheduled rows, so the storefront's
#: tracker is a read of which rows have come due and never a client-side clock. The states are
#: the operational order states, so the two timelines speak the same language.
PARTICIPANT_ORDER_STAGES: tuple[tuple[int, str, str], ...] = (
    (1, "checkout", "0 seconds"),
    (2, "confirmed", "45 seconds"),
    (3, "cooking", "3 minutes"),
    (4, "courier", "9 minutes"),
    (5, "delivered", "16 minutes"),
)


def participant_timeline_sql(storefront_order_id: int | None = None) -> str:
    """Every stage of a participant order, scheduled from the row's own ``placed_at``.

    Derived inside the database from the stored column rather than from a timestamp a runner
    handed back, because the two transports render timestamps differently and a timeline anchored
    on a re-parsed string would drift by whatever precision the string lost.

    With an id, the statement is checkout's: the order's five rows. Without one it is the upgrade
    path's backfill: every order that has no timeline yet gets one, timed from when it was really
    placed, so an order from before the table existed reads as delivered rather than as placed
    forever. Idempotent either way; an order with rows is left alone.
    """
    stages = ", ".join(
        f"({stage}, '{state}', interval '{delay}')"
        for stage, state, delay in PARTICIPANT_ORDER_STAGES
    )
    scope = (
        f"o.storefront_order_id = {int(storefront_order_id)}"
        if storefront_order_id is not None
        else f"""NOT EXISTS (
                           SELECT 1 FROM {SCHEMA}.storefront_order_status s
                            WHERE s.storefront_order_id = o.storefront_order_id)"""
    )
    return f"""INSERT INTO {SCHEMA}.storefront_order_status
                    (storefront_order_id, stage, state, noted_at)
                SELECT o.storefront_order_id, s.stage, s.state, o.placed_at + s.delay
                 FROM {SCHEMA}.storefront_orders AS o
                 CROSS JOIN (VALUES {stages}) AS s(stage, state, delay)
                 WHERE {scope}
                ON CONFLICT (storefront_order_id, stage) DO NOTHING"""


@dataclass
class StageTiming:
    name: str
    exposes: str
    ms: float
    failed: bool = False
    error: str | None = None

    def facts(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "exposes": self.exposes,
            "ms": round(self.ms, 1),
            "failed": self.failed,
            "error": self.error,
        }


@dataclass
class JourneyResult:
    """What one real checkout did, and how long the database took over it."""

    succeeded: bool
    database_ms: float
    transport: str
    with_promo: bool = False
    promo_code: str | None = None
    stages: list[StageTiming] = field(default_factory=list)
    failed_stage: str | None = None
    error: str | None = None
    customer: str = CUSTOMER_NAME
    order_reference: str = ORDER_REFERENCE
    description: str = ORDER_DESCRIPTION

    @property
    def slowest(self) -> StageTiming | None:
        return max(self.stages, key=lambda stage: stage.ms, default=None)

    def facts(self) -> dict[str, Any]:
        slowest = self.slowest
        return {
            "succeeded": self.succeeded,
            "database_ms": round(self.database_ms, 1),
            "with_promo": self.with_promo,
            "promo_code": self.promo_code,
            # Reported because over the Data API each stage is an HTTP round trip, and a latency
            # figure that does not say which transport produced it is not interpretable.
            "transport": self.transport,
            "customer": self.customer,
            "order_reference": self.order_reference,
            "description": self.description,
            "stages": [stage.facts() for stage in self.stages],
            "slowest_stage": slowest.name if slowest else None,
            "failed_stage": self.failed_stage,
            "error": self.error,
        }


def _timeout_in_force(runner: Any, timeout_ms: int) -> bool:
    """Set the statement bound and read it back.

    Returns whether it actually applies, because a transport that discards the setting without
    complaining would otherwise let this module claim a bound it does not have. The customer's
    protection against a hung checkout is real or it is not; it is not a matter of intent.
    """
    try:
        runner.execute(f"SET LOCAL statement_timeout = {int(timeout_ms)}")
        rows = runner.execute("SHOW statement_timeout")
    except Exception:
        return False
    if not rows:
        return False
    value = str(next(iter(rows[0].values()), "")).strip().lower()
    return value not in {"", "0", "0ms"}


def _transaction(runner: Any):
    factory = getattr(runner, "transaction", None)
    return factory() if callable(factory) else nullcontext(runner)


def place_order(
    runner: Any, *, with_promo: bool = False, timeout_ms: int = CHECKOUT_TIMEOUT_MS
) -> JourneyResult:
    """Run the canonical checkout once, timing each stage.

    Args:
        runner: An **application-role** statement runner. Not the agent's guarded executor: this is
            the storefront placing an order, which is the business doing its job, and the allowlist
            exists to bound what the *agent* may do.
        with_promo: Whether the customer applied the promotion. A plain order skips the cap check and
            the redemption, so it skips both objects the lanes break - which is what makes the
            promotion the exposure rather than the database being simply "down".
        timeout_ms: How long any single statement may wait before the order fails.

    Returns:
        The result, including a failure. A checkout that timed out on a contended row is a real
        outcome with a real elapsed time, not an exception to hide.
    """
    transport = type(runner).__name__
    stages: list[StageTiming] = []
    failed_stage: str | None = None
    error: str | None = None
    started = time.monotonic()
    with _transaction(runner) as checkout:
        if not _timeout_in_force(checkout, timeout_ms):
            raise CheckoutTimeoutUnavailable(
                f"{transport} did not retain statement_timeout={int(timeout_ms)}ms; "
                "checkout was refused before business SQL"
            )
        for name, sql, exposes in stages_for(with_promo=with_promo):
            at = time.monotonic()
            try:
                checkout.execute(sql)
            except Exception as exc:
                stages.append(
                    StageTiming(
                        name=name,
                        exposes=exposes,
                        ms=(time.monotonic() - at) * 1000.0,
                        failed=True,
                        error=f"{type(exc).__name__}: {exc}"[:300],
                    )
                )
                failed_stage = name
                error = f"{type(exc).__name__}: {exc}"[:300]
                mark_rollback = getattr(checkout, "mark_rollback_only", None)
                if callable(mark_rollback):
                    mark_rollback()
                break
            stages.append(
                StageTiming(name=name, exposes=exposes, ms=(time.monotonic() - at) * 1000.0)
            )

    database_ms = (time.monotonic() - started) * 1000.0
    succeeded = failed_stage is None

    # Recorded either way, and into the same table readiness measures, so one customer's order and
    # the ambient traffic are the same evidence rather than two stories.
    try:
        with _transaction(runner) as recorder:
            if not _timeout_in_force(recorder, timeout_ms):
                raise CheckoutTimeoutUnavailable(
                    f"{transport} did not retain statement_timeout while recording the attempt"
                )
            recorder.execute(
                RECORD_ATTEMPT_SQL_TEMPLATE.format(
                    succeeded="true" if succeeded else "false", latency_ms=int(database_ms)
                )
            )
    except Exception as exc:  # pragma: no cover - the attempt row is evidence, not the outcome
        error = error or f"attempt not recorded: {type(exc).__name__}: {exc}"[:300]

    return JourneyResult(
        succeeded=succeeded,
        database_ms=database_ms,
        transport=transport,
        with_promo=with_promo,
        promo_code=STOREFRONT_PROMO_CODE if with_promo else None,
        stages=stages,
        failed_stage=failed_stage,
        error=error,
    )
