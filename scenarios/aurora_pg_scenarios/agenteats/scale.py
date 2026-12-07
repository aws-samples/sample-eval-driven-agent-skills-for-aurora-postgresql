"""Dataset scale as a calibrated profile, never a magic row count.

The AgentEats incidents are only interesting if the database behaves the way the
story says it does: a sequential scan that actually hurts, a vacuum horizon that
actually retains dead tuples, a counter row that actually serializes writers. All
three depend on data volume, and the volume that produces them is a property of
the *cluster*, not of the narrative.

So nothing in this package hard-codes a row count. A profile names the shape of a
population; ``calibrate.py`` measures what that shape costs and what mechanism it
produces on a given cluster, and the ``workshop`` profile is whatever the
measurements say is the smallest population that reproduces all three mechanisms
inside the lab's time budget.

The rule, stated once:

    The correct data volume is the minimum reproducible scale that causes the
    intended real database mechanism within a bounded workshop time window.

Ten million rows is not a design input. It is a possible measurement result.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

#: How much smaller the promoted-SKU cart tail is than the settled cart population.
#: This was the retired stale-statistics lane's whole mechanism expressed as one number,
#: and it is a measurement, not a preference. It is inherited: nothing ships that reads
#: it, and it stays because the tail it sizes is part of the seed and therefore of the
#: dataset fingerprint.
#:
#: Measured on the canonical runtime - Aurora PostgreSQL 17.10, db.serverless 0.5-4 ACU,
#: over the Data API - three cycles per rung, warm:
#:
#:      background  divisor  tail   estimate error  known-good plan  latency ratio
#:      250,000     100      2,500  129-133x        UNSTABLE         1.66/0.43/0.72   FAIL
#:      250,000     1000       250  1293-1313x      Nested Loop      1.33/11.19/10.40 FAIL
#:      250,000     5000        50  6472-6500x      Nested Loop      10.15/11.87/16.34 PASS*
#:       25,000      500        50  515-607x        Nested Loop      1.15/1.43/82.01  FAIL
#:       50,000     1000        50  1215-1231x      Nested Loop      13.69/48.73/44.01 PASS
#:
#: * PASS on a warm cluster only, which is why the population is now 50,000 rather than
#:   250,000. The 250,000-row rung held up in isolation and then failed one cycle in six
#:   when the Super Bowl vacuum lane ran first: that lane churns 40,000 rows of
#:   `order_status_history` and vacuums a 1.4M-row table, which at 0.5-4 ACU evicts most of
#:   the buffer cache. The known-good plan's cost is a *sequential scan of cart_items* to
#:   find the tail - 20MB at 250,000 rows - so a cold cache penalises the healthy plan far
#:   more than the sick one, whose cost is a scan of `order_items` either way. The ratio
#:   collapsed to 1.39-3.34x. Eight successive passes did not warm it, so it was not a
#:   warm-up problem.
#:
#:   Two fixes were measured and one rejected. An index on `cart_items(sku)` made the
#:   known-good plan very fast (0.4-13.7ms) but made the *regressed* plan
#:   non-deterministic - one cycle in three came back as a nested loop rather than a hash
#:   join - which breaks the plan-shape half of the gate and is worse than the problem.
#:   Shrinking the population to 50,000 keeps both plans deterministic and makes the
#:   known-good scan 2MB, which stays resident.
#:
#:   25,000 was too small in the other direction: the inflated estimate was no longer big
#:   enough to make the planner prefer a hash join, so two cycles in three had the
#:   regressed plan as a nested loop.
#:
#: Re-measured 2026-08-26 on a *clean* substrate, same 50,000/1000/50 rung, six consecutive
#: cycles rather than three:
#:
#:      estimate error  1213-1226x   floor 100x
#:      known-good      Nested Loop + order_items_order_idx, 2.7-3.0ms, 6 of 6
#:      regressed       Hash Join + Seq Scan, 6 of 6
#:      latency ratio   26.58 / 52.97 / 35.08 / 27.05 / 26.58 / 28.52   floor 2x
#:
#: The estimate error is unchanged (1215-1231x before, 1213-1226x now), which is the point:
#: the *cause* was never in doubt. What changed is the latency floor, which roughly doubled
#: from 13.69x to 26.58x, and the variance, which collapsed.
#:
#: The reason is that the earlier readings were taken against 243MB of bloat in `cart_items`.
#: Every Midweek cycle's rush inserted 50,000 rows and its drain deleted them, autovacuum is
#: disabled on that table by design, and nothing reclaimed them - so the relation had grown
#: to 47x its provisioned 5.1MB. The known-good plan is a sequential scan of exactly that
#: relation, so it had been getting slower with every cycle ever run while the regressed plan
#: had not. See `scenario_state.maintenance_statements`. Some of what the note below
#: attributes to buffer-cache eviction was more likely this: a cold cache and a 47x relation
#: punish the same plan for the same reason, and the second cause was invisible.
#:
#: What the table says, one sentence per failure: a 2,500-row tail makes the two plans cost
#: about the same, so the planner's healthy choice is a coin toss; a 250-row tail fixes the
#: shape but leaves the ratio inside the ACU noise band; and a 250,000-row population makes
#: the healthy plan's *own* scan the dominant cost, which is exactly what a cold cache
#: punishes. 50,000 with a 50-row tail is the shape where all four gates hold on every
#: cycle, warm or cold, with about 7x of margin over the 2x floor.
#:
#: The headroom is the engineering, exactly as it is for the row scale.
CART_TAIL_DIVISOR = 1000


@dataclass(frozen=True)
class ScaleProfile:
    """One deterministic population shape.

    Counts are *inputs to generation*, and every derived table sizes itself from
    them, so a profile change moves the whole dataset coherently instead of
    leaving one table at yesterday's volume.
    """

    name: str
    #: Orders currently on the line. The affected-order cohort and the revenue
    #: exposure are both subsets of this, so it sets the scale of every number
    #: the incident plaque shows.
    active_orders: int
    #: Settled orders. These are what make `order_items` large enough that reading
    #: all of it is expensive, which is what turns the missing index into a symptom.
    historical_orders: int
    #: Rows per order in the line-item table. Multiplies against both order
    #: counts, so it is the largest single lever on total size.
    order_items_per_order: int
    #: Status transitions per order. The churn target for the vacuum horizon:
    #: this table is what accumulates dead tuples the pinned snapshot retains.
    status_events_per_order: int
    customers: int
    restaurants: int
    couriers: int
    #: Reservation rows on the critical write path. Friday's protected resource
    #: is the owner of one of these, so there must be enough for the protected
    #: identity to be a needle rather than the haystack.
    inventory_rows: int
    #: Settled cart lines spread across the SKU catalogue. Sized for the retired
    #: stale-statistics lane, which needed this population large enough that the join it
    #: fed was worth planning two different ways; the promoted-SKU tail is derived from
    #: it rather than named separately, because that mechanism was a *ratio* and two
    #: independent knobs would have let the ratio drift. Inherited and still seeded.
    cart_rows: int
    #: Promotion counter rows. Hot-row contention needs exactly one contended
    #: row, so this is deliberately small: more rows would spread the writers
    #: and dissolve the mechanism.
    promo_rows: int
    #: Bounded live workload. Concurrency is not a function of order count: forty
    #: thousand orders do not mean forty thousand sessions.
    #: The *application's* connection pool size, which is what "is the pool saturated?" is measured
    #: against. An application property, not a server one: `max_connections` on Serverless v2 moves
    #: with ACU, so a gate written against it would drift with the instance rather than with the
    #: incident.
    #:
    #: Small on purpose. A per-instance pool of ten to twenty is ordinary - HikariCP defaults to ten
    #: - and the skill's first pre-flight compares connections-in-use against this number, so the
    #: ratio is what matters rather than the absolute. It also keeps a saturated case reachable with
    #: a handful of held sessions instead of dozens.
    app_pool_size: int
    worker_concurrency: int
    #: Target transactions per second across all workers.
    workload_rate: int
    #: Rows generated per statement. Server-side generation runs at roughly
    #: 10^5 rows/second, and the Data API refuses a statement that runs past its
    #: own ceiling, so large populations are built from several large statements
    #: rather than one enormous one or a million small ones.
    rows_per_statement: int = 1_000_000

    @property
    def total_orders(self) -> int:
        return self.active_orders + self.historical_orders

    @property
    def total_order_items(self) -> int:
        return self.total_orders * self.order_items_per_order

    @property
    def total_status_events(self) -> int:
        return self.total_orders * self.status_events_per_order

    @property
    def total_cart_rows(self) -> int:
        """Settled cart lines plus the promoted-SKU tail the regression measures.

        See :data:`CART_TAIL_DIVISOR` for why the tail is as small as it is. Short
        version: statistics learned while a rush put the promoted SKU at half the table
        are wrong by that ratio once the rush drains back to the tail, and the ratio has
        to be wide enough that the healthy plan sits below the ACU noise floor.
        """
        return self.cart_rows + self.cart_hot_rows

    @property
    def cart_hot_rows(self) -> int:
        return max(1, self.cart_rows // CART_TAIL_DIVISOR)

    @property
    def estimated_rows(self) -> int:
        """Every generated row, which is what seeding time tracks against."""
        return (
            self.total_orders
            + self.total_order_items
            + self.total_status_events
            + self.customers
            + self.restaurants
            + self.couriers
            + self.inventory_rows
            + self.promo_rows
            + self.total_cart_rows
        )

    def scaled(self, name: str, factor: float) -> ScaleProfile:
        """This shape at a different size.

        Used by the calibration harness to walk a ladder of candidate volumes
        without hand-writing a profile per rung. The small fixed populations
        (couriers, promo counters) do not scale: a hot row is one row at every
        volume, and multiplying it would remove the mechanism being measured.
        """

        def s(value: int) -> int:
            return max(1, int(value * factor))

        return replace(
            self,
            name=name,
            active_orders=s(self.active_orders),
            historical_orders=s(self.historical_orders),
            customers=s(self.customers),
            restaurants=s(self.restaurants),
            inventory_rows=s(self.inventory_rows),
            cart_rows=s(self.cart_rows),
        )


#: Fast enough to run on every commit against a local PostgreSQL.
DEV = ScaleProfile(
    name="dev",
    active_orders=2_000,
    historical_orders=20_000,
    order_items_per_order=3,
    status_events_per_order=4,
    customers=1_000,
    restaurants=200,
    couriers=120,
    inventory_rows=2_000,
    cart_rows=400,
    promo_rows=8,
    app_pool_size=8,
    worker_concurrency=4,
    workload_rate=20,
)

#: The measured minimum: the smallest population on which the retired Midweek
#: stale-statistics mechanism appeared at all. 1,913,708 generated rows produced a 254ms
#: analytic statement against a 250ms threshold, and 1,607,612 rows produced 219ms and
#: did not. Whether it is still the right minimum for the missing index is what the
#: calibration run measures; the rung is inherited until it does.
#:
#: This is the instructor dry-run profile, and it is deliberately the *minimum*
#: rather than something smaller: rehearsing against a population that does not
#: reproduce the incident is rehearsing a different lab. It exists as a separate
#: rung from `workshop` because it rebuilds in about two thirds of the time and
#: sits right on the threshold, which is where a regression in generation would
#: show up first.
REHEARSAL = ScaleProfile(
    name="rehearsal",
    active_orders=10_000,
    historical_orders=200_000,
    order_items_per_order=3,
    status_events_per_order=5,
    customers=12_500,
    restaurants=600,
    couriers=600,
    inventory_rows=10_000,
    cart_rows=20_000,
    promo_rows=8,
    app_pool_size=10,
    worker_concurrency=8,
    workload_rate=60,
)

#: The participant profile, chosen by measurement on 2026-08-26.
#:
#: Cluster shape it was measured against: Aurora PostgreSQL 17.9, `db.serverless`,
#: aurora storage, Performance Insights on, reached over the RDS Data API.
#:
#: What the ladder said, measured against the retired Midweek stale-statistics
#: mechanism: an analytic statement that had to be genuinely expensive, with the
#: threshold for "worth investigating" at 250ms. The sizes below are inherited from
#: that measurement. The missing index is a different mechanism - 840,000 line items
#: scanned to return about 2,100 - and whether 840,000 rows is the right population for
#: it is what the calibration run decides:
#:
#:      574,538 rows -> 126ms   too cheap
#:    1,148,468 rows -> 171ms   too cheap
#:    1,607,612 rows -> 219ms   too cheap
#:    1,913,708 rows -> 254ms   minimum viable
#:    2,296,328 rows -> 362ms
#:    3,826,808 rows -> 662ms
#:
#: So the minimum reproducible scale is about 1.9M generated rows, and the number
#: is neither 40,000 nor ten million. This profile sits above the crossing point
#: on purpose, and for a reason worth stating precisely because the obvious one is
#: wrong: it is *not* about two hundred participants sharing a cluster. Workshop
#: Studio gives each participant an isolated account and cluster, so there is no
#: shared concurrency to absorb.
#:
#: The headroom absorbs *cluster-to-cluster* variance - the Serverless v2 capacity
#: state when a lab starts, buffer cache warmth, planner estimates that shift with
#: ANALYZE's sampling, timing noise on a shared substrate. A mechanism that only
#: just clears its threshold on one idle cluster will fail to clear it on somebody
#: else's, and that participant is then graded against a condition their database
#: never reached. The headroom is the engineering, not the row count.
#:
#: `active_orders` is set for the business story rather than for the scan. It is
#: the cohort the incident plaque counts and the CITY projection aggregates, and
#: at 40,000 rows it costs almost nothing; the historical population is what makes
#: `order_items` large, and therefore what makes scanning all of it expensive.
WORKSHOP = ScaleProfile(
    name="workshop",
    active_orders=40_000,
    historical_orders=240_000,
    order_items_per_order=3,
    status_events_per_order=5,
    customers=15_000,
    restaurants=720,
    couriers=600,
    inventory_rows=12_000,
    cart_rows=50_000,
    promo_rows=8,
    app_pool_size=12,
    worker_concurrency=12,
    workload_rate=120,
)

#: Deliberately past the workshop profile, to find where a mechanism stops being
#: reproducible inside the time budget rather than guessing at the ceiling.
STRESS = ScaleProfile(
    name="stress",
    active_orders=120_000,
    historical_orders=12_000_000,
    order_items_per_order=4,
    status_events_per_order=6,
    customers=400_000,
    restaurants=8_000,
    couriers=4_000,
    inventory_rows=250_000,
    cart_rows=400_000,
    promo_rows=8,
    app_pool_size=20,
    worker_concurrency=24,
    workload_rate=300,
)

PROFILES: dict[str, ScaleProfile] = {
    profile.name: profile for profile in (DEV, REHEARSAL, WORKSHOP, STRESS)
}


def get_profile(name: str) -> ScaleProfile:
    """Look up a profile by name, or raise with the valid names."""
    try:
        return PROFILES[name]
    except KeyError:
        valid = ", ".join(PROFILES)
        raise KeyError(f"unknown scale profile {name!r}; choose one of: {valid}") from None


def profile_names() -> list[str]:
    return list(PROFILES)
