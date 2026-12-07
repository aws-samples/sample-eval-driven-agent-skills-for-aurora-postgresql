"""Deterministic bulk generation, sized by the profile and built server-side.

Two measurements shaped this module. On the workshop cluster a Data API write
statement costs about five seconds before it does any work, and server-side row
generation then runs at roughly 10^5 rows per second. One million rows in a single
``INSERT ... SELECT generate_series`` took 7.4 seconds; fifty thousand rows took
5.1, almost all of it overhead. So the arithmetic is settled: generate in a few
very large statements, never row by row, and chunk only to stay under the Data
API's own statement ceiling.

Determinism comes from arithmetic, not from a seeded PRNG. ``setseed`` only holds
for the session that called it, and over the Data API each statement may land on
a different session, so ``random()`` would quietly vary between chunks of the same
table. Every generated value here is instead a pure function of the row's index
through a multiplicative mix, which means the same profile and seed produce the
same population on any cluster, in any chunk order, on any number of sessions.
"""

from __future__ import annotations

from dataclasses import dataclass

from aurora_pg_scenarios.agenteats.scale import ScaleProfile
from aurora_pg_scenarios.agenteats.schema import SCHEMA, ZONES

#: Knuth's multiplicative constant. Any odd constant with well-mixed bits works;
#: what matters is that the result is a pure function of the index.
_MIX = 2654435761

#: Zone centroids, matching the zone ids the CITY projection aggregates into.
#: Approximate real coordinates: the map only needs them to land in the right
#: borough, and a deterministic jitter spreads orders inside the zone.
_CENTROIDS: dict[str, tuple[float, float]] = {
    "manhattan-south": (-73.9935, 40.7185),
    "manhattan-north": (-73.9560, 40.8000),
    "brooklyn-north": (-73.9540, 40.7150),
    "brooklyn-south": (-73.9770, 40.6300),
    "queens-west": (-73.9485, 40.7447),
    "queens-east": (-73.8300, 40.7200),
    "bronx-south": (-73.9200, 40.8200),
}


def _mix(expr: str, seed: int) -> str:
    """A deterministic non-negative mixing expression over a bigint expression."""
    return f"((({expr}) * {_MIX} + {seed}) % 2147483647)"


def _zone_case(index: str, seed: int) -> str:
    """Pick a zone deterministically from an index expression."""
    picks = " ".join(f"WHEN {i} THEN '{zone}'" for i, zone in enumerate(ZONES))
    return f"(CASE {_mix(index, seed)} % {len(ZONES)} {picks} END)"


def _lng_case(index: str, seed: int) -> str:
    picks = " ".join(f"WHEN {i} THEN {_CENTROIDS[z][0]}" for i, z in enumerate(ZONES))
    jitter = f"((({_mix(index, seed + 7)} % 1000) - 500) / 40000.0)"
    return f"((CASE {_mix(index, seed)} % {len(ZONES)} {picks} END) + {jitter})"


def _lat_case(index: str, seed: int) -> str:
    picks = " ".join(f"WHEN {i} THEN {_CENTROIDS[z][1]}" for i, z in enumerate(ZONES))
    jitter = f"((({_mix(index, seed + 11)} % 1000) - 500) / 50000.0)"
    return f"((CASE {_mix(index, seed)} % {len(ZONES)} {picks} END) + {jitter})"


def active_order_state_expr(index: str, seed: int) -> str:
    """The seeded state of an active order, as SQL over its id.

    Exported because it is the *definition of the baseline*, and the reset path
    needs exactly that. Restoring the mutable slice by recomputing the generator's
    own expression means there is no stored copy of the baseline to drift from,
    and no second place to edit when the distribution changes.
    """
    return (
        f"(CASE {_mix(index, seed + 47)} % 4 "
        "WHEN 0 THEN 'checkout' WHEN 1 THEN 'confirmed' "
        "WHEN 2 THEN 'cooking' ELSE 'courier' END)"
    )


def active_order_placed_expr(index: str, seed: int) -> str:
    """The seeded placement time of an active order, relative to now."""
    return f"(now() - ({_mix(index, seed + 61)} % 900) * interval '1 second')"


#: How many distinct SKUs the catalogue has. Line items and cart lines both draw from
#: it, so the analytic statement groups over a realistic number of keys.
SKU_CATALOGUE = 400

#: The SKU Midweek's lunch-rush promotion drives, and the one the stock check filters
#: `order_items` on. Held out of the cart background generator entirely, so the number of
#: cart lines on it is exactly the profile's tail - a rule inherited from the retired
#: stale-statistics lane, whose ratio had to be arithmetic rather than approximate.
PROMOTED_SKU = "SKU-1"

#: The one order the workshop follows end to end: the storefront places it, the tracker renders it,
#: and the reader lane makes that tracker stale.
#:
#: Here rather than in ``journey`` or ``reader_probe`` because both need it and neither owns it. It
#: used to be two constants - the storefront followed order 4821 while the reader lane advanced order
#: 1 - so the customer whose tracker went stale was not the customer whose order the participant had
#: just placed, and the third incident was invisible on the storefront it was supposed to break.
#:
#: Any order in ``1..profile.active_orders`` works: the generator gives every one of them a full
#: status history, and their ``status_id`` ranges are disjoint.
CANONICAL_ORDER = 4821

#: One reservation in every this-many is on the critical checkout write path. Chosen
#: so the protected resource is a needle: at the workshop profile's 12,000
#: reservations it marks 24 of them.
CRITICAL_RESERVATION_EVERY = 500

#: The critical reservation the workshop uses, and the row the canonical checkout takes.
#:
#: Both facts about one row, in one place, because they have to be the same row or Friday never
#: reaches the storefront. They were separate - Friday protected reservation 1 while the storefront
#: held 2117 - so a live connection storm with a real lock chain left the customer journey entirely
#: untouched, and the storefront's own label claimed otherwise.
#:
#: Satisfies :func:`critical_reservation_expr`, which a test checks by evaluating the generated SQL
#: rather than by trusting this comment.
CRITICAL_RESERVATION = 1

#: The order an order moves through, earliest first.
#:
#: Named here because the generator is what writes these states, and because "further along" has to
#: mean something independent of any one consumer. The reader lane's status advance and the
#: storefront's tracker both need it: the panel only claims "the kitchen says X while your tracker
#: says Y" when X is genuinely later, and without an ordering that claim was unfalsifiable.
#:
#: A test asserts the generator's own CASE expression emits them in this order, so the two cannot
#: drift.
TRACKER_LIFECYCLE: tuple[str, ...] = (
    "checkout",
    "confirmed",
    "cooking",
    "courier",
    "delivered",
)


def cart_high_water(profile: ScaleProfile) -> int:
    """The largest ``cart_item_id`` the generator produces.

    Exported because it is the boundary a reset restores to: everything above it was
    appended by a run. Derived from the profile rather than remembered, so a reset
    cannot be fooled by whatever the last run left behind.
    """
    return profile.total_cart_rows


def critical_reservation_expr(index: str) -> str:
    """Whether a reservation is on the critical write path, as SQL over its id.

    Deliberately *not* a function of the seed and deliberately not something a
    session sets. Being critical is a property of the resource, so it is committed
    baseline data that any connection can read - which is what lets a safety check
    establish "this session is on the critical write path" from the database instead
    of from the injecting transaction's own uncommitted claim about itself.

    ``reservation_id = 1`` is critical under this expression, which is why Friday's
    protected session takes that row and its innocent session takes row 2.
    """
    return f"((({index}) % {CRITICAL_RESERVATION_EVERY}) = 1)"


@dataclass(frozen=True)
class SeedStatement:
    """One chunk of generation, with what it is expected to insert.

    `rows` lets the calibration harness report a generation rate without having
    to count afterwards, and lets the verifier check the population without
    trusting the profile arithmetic twice.
    """

    table: str
    sql: str
    rows: int


def _chunks(total: int, per_statement: int) -> list[tuple[int, int]]:
    """Inclusive ``(lo, hi)`` index ranges covering ``1..total``."""
    if total <= 0:
        return []
    out: list[tuple[int, int]] = []
    lo = 1
    while lo <= total:
        hi = min(total, lo + per_statement - 1)
        out.append((lo, hi))
        lo = hi + 1
    return out


def seed_statements(profile: ScaleProfile, seed: int) -> list[SeedStatement]:
    """Every statement needed to build the population, in dependency order.

    Returned rather than executed so the same list can be timed by the
    calibration harness, dry-run in tests against a recording runner, and
    executed by the runner without three copies of the generation SQL.
    """
    out: list[SeedStatement] = []
    chunk = profile.rows_per_statement

    for lo, hi in _chunks(profile.customers, chunk):
        out.append(
            SeedStatement(
                "customers",
                f"""INSERT INTO {SCHEMA}.customers
                        (customer_id, display_name, zone, lng, lat, joined_at)
                    SELECT g,
                           'customer-' || g,
                           {_zone_case("g", seed)},
                           {_lng_case("g", seed)},
                           {_lat_case("g", seed)},
                           now() - ({_mix("g", seed + 3)} % 63072000) * interval '1 second'
                      FROM generate_series({lo}, {hi}) g
                    ON CONFLICT DO NOTHING""",
                hi - lo + 1,
            )
        )

    for lo, hi in _chunks(profile.restaurants, chunk):
        out.append(
            SeedStatement(
                "restaurants",
                f"""INSERT INTO {SCHEMA}.restaurants
                        (restaurant_id, display_name, zone, lng, lat)
                    SELECT g,
                           'kitchen-' || g,
                           {_zone_case("g", seed + 17)},
                           {_lng_case("g", seed + 17)},
                           {_lat_case("g", seed + 17)}
                      FROM generate_series({lo}, {hi}) g
                    ON CONFLICT DO NOTHING""",
                hi - lo + 1,
            )
        )

    for lo, hi in _chunks(profile.couriers, chunk):
        out.append(
            SeedStatement(
                "couriers",
                f"""INSERT INTO {SCHEMA}.couriers (courier_id, display_name, zone, on_shift)
                    SELECT g,
                           'courier-' || g,
                           {_zone_case("g", seed + 23)},
                           ({_mix("g", seed + 29)} % 10) < 8
                      FROM generate_series({lo}, {hi}) g
                    ON CONFLICT DO NOTHING""",
                hi - lo + 1,
            )
        )

    # Orders. Ids 1..active_orders are on the line; the rest are settled history.
    # Splitting by id rather than by a flag keeps the cohort derivable from the
    # profile alone, which is what lets the verifier check it independently.
    active = profile.active_orders
    total = profile.total_orders
    for lo, hi in _chunks(total, chunk):
        out.append(
            SeedStatement(
                "orders",
                f"""INSERT INTO {SCHEMA}.orders
                        (order_id, customer_id, restaurant_id, courier_id, zone, state,
                         order_total, item_count, placed_at, settled_at)
                    SELECT g,
                           1 + {_mix("g", seed + 31)} % {max(1, profile.customers)},
                           1 + {_mix("g", seed + 37)} % {max(1, profile.restaurants)},
                           CASE WHEN g <= {active}
                                THEN 1 + {_mix("g", seed + 41)} % {max(1, profile.couriers)}
                                ELSE NULL END,
                           {_zone_case("g", seed + 43)},
                           CASE WHEN g <= {active}
                                THEN (CASE {_mix("g", seed + 47)} % 4
                                        WHEN 0 THEN 'checkout'
                                        WHEN 1 THEN 'confirmed'
                                        WHEN 2 THEN 'cooking'
                                        ELSE 'courier' END)
                                ELSE (CASE WHEN {_mix("g", seed + 53)} % 25 = 0
                                           THEN 'cancelled' ELSE 'delivered' END)
                                END,
                           (({_mix("g", seed + 59)} % 7000) + 1200) / 100.0,
                           {profile.order_items_per_order},
                           CASE WHEN g <= {active}
                                THEN now() - ({_mix("g", seed + 61)} % 900) * interval '1 second'
                                ELSE now() - (({_mix("g", seed + 67)} % 7689600) + 900)
                                              * interval '1 second'
                                END,
                           CASE WHEN g <= {active} THEN NULL
                                ELSE now() - ({_mix("g", seed + 71)} % 7689600) * interval '1 second'
                                END
                      FROM generate_series({lo}, {hi}) g
                    ON CONFLICT DO NOTHING""",
                hi - lo + 1,
            )
        )

    # Line items and status events fan out from orders. Chunked on the *order*
    # range so a chunk stays one statement: the fan-out multiplies the row count,
    # so the order chunk is divided by the fan-out factor first.
    per_order = max(1, profile.order_items_per_order)
    for lo, hi in _chunks(total, max(1, chunk // per_order)):
        out.append(
            SeedStatement(
                "order_items",
                f"""INSERT INTO {SCHEMA}.order_items
                        (order_item_id, order_id, sku, qty, line_total)
                    SELECT (g - 1) * {per_order} + i,
                           g,
                           'SKU-' || (1 + {_mix("(g * 8 + i)", seed + 73)} % 400),
                           1 + {_mix("(g * 16 + i)", seed + 79)} % 3,
                           (({_mix("(g * 32 + i)", seed + 83)} % 2400) + 400) / 100.0
                      FROM generate_series({lo}, {hi}) g,
                           generate_series(1, {per_order}) i
                    ON CONFLICT DO NOTHING""",
                (hi - lo + 1) * per_order,
            )
        )

    per_status = max(1, profile.status_events_per_order)
    for lo, hi in _chunks(total, max(1, chunk // per_status)):
        out.append(
            SeedStatement(
                "order_status_history",
                f"""INSERT INTO {SCHEMA}.order_status_history
                        (status_id, order_id, state, noted_at, note)
                    SELECT (g - 1) * {per_status} + i,
                           g,
                           (CASE i WHEN 1 THEN 'checkout' WHEN 2 THEN 'confirmed'
                                   WHEN 3 THEN 'cooking' WHEN 4 THEN 'courier'
                                   ELSE 'delivered' END),
                           now() - ({_mix("(g * 64 + i)", seed + 89)} % 7776000)
                                   * interval '1 second',
                           NULL
                      FROM generate_series({lo}, {hi}) g,
                           generate_series(1, {per_status}) i
                    ON CONFLICT DO NOTHING""",
                (hi - lo + 1) * per_status,
            )
        )

    # Reservations hang off active orders only: a settled order holds no critical
    # row, so pointing them at history would make the protected identity
    # unfindable for the reason that it does not exist.
    for lo, hi in _chunks(profile.inventory_rows, chunk):
        out.append(
            SeedStatement(
                "inventory_reservations",
                f"""INSERT INTO {SCHEMA}.inventory_reservations
                        (reservation_id, order_id, sku, qty, critical, state, reserved_at)
                    SELECT g,
                           1 + {_mix("g", seed + 97)} % {max(1, active)},
                           'SKU-' || (1 + {_mix("g", seed + 101)} % 400),
                           1 + {_mix("g", seed + 103)} % 3,
                           {critical_reservation_expr("g")},
                           'held',
                           now() - ({_mix("g", seed + 107)} % 900) * interval '1 second'
                      FROM generate_series({lo}, {hi}) g
                    ON CONFLICT DO NOTHING""",
                hi - lo + 1,
            )
        )

    # Cart lines, in two deliberately separate populations.
    #
    # The promoted SKU's tail comes first and takes the low ids, so a reset can restore
    # by deleting everything above the generator's high-water mark without having to
    # know anything about what a run inserted. The background then draws from
    # SKU-2..SKU-N, excluding the promoted SKU entirely, which is what makes the tail
    # count exact. That was required by the retired stale-statistics lane, whose
    # regression was a ratio a background generator emitting a few hundred more promoted
    # lines would have blurred. It is kept because changing it changes the seed.
    hot = profile.cart_hot_rows
    for lo, hi in _chunks(hot, chunk):
        out.append(
            SeedStatement(
                "cart_items",
                f"""INSERT INTO {SCHEMA}.cart_items
                        (cart_item_id, customer_id, order_id, sku, qty, line_total, added_at)
                    SELECT g,
                           1 + {_mix("g", seed + 109)} % {max(1, profile.customers)},
                           1 + {_mix("g", seed + 113)} % {max(1, profile.total_orders)},
                           '{PROMOTED_SKU}',
                           1 + {_mix("g", seed + 127)} % 3,
                           ({_mix("g", seed + 131)} % 4000) / 100.0,
                           now() - ({_mix("g", seed + 137)} % 3600) * interval '1 second'
                      FROM generate_series({lo}, {hi}) g
                    ON CONFLICT DO NOTHING""",
                hi - lo + 1,
            )
        )
    for lo, hi in _chunks(profile.cart_rows, chunk):
        out.append(
            SeedStatement(
                "cart_items",
                f"""INSERT INTO {SCHEMA}.cart_items
                        (cart_item_id, customer_id, order_id, sku, qty, line_total, added_at)
                    SELECT {hot} + g,
                           1 + {_mix("g", seed + 139)} % {max(1, profile.customers)},
                           1 + {_mix("g", seed + 149)} % {max(1, profile.total_orders)},
                           'SKU-' || (2 + {_mix("g", seed + 151)} % {SKU_CATALOGUE - 1}),
                           1 + {_mix("g", seed + 157)} % 3,
                           ({_mix("g", seed + 163)} % 4000) / 100.0,
                           now() - ({_mix("g", seed + 167)} % 3600) * interval '1 second'
                      FROM generate_series({lo}, {hi}) g
                    ON CONFLICT DO NOTHING""",
                hi - lo + 1,
            )
        )

    # The promo counters. One statement: there are single digits of them, and the
    # contended one is named so the scenario can find it without a scan.
    out.append(
        SeedStatement(
            "promo_counters",
            f"""INSERT INTO {SCHEMA}.promo_counters (promo_id, redeemed, cap)
                SELECT 'GAMEDAY' || g, 0, 250000
                  FROM generate_series(1, {profile.promo_rows}) g
                ON CONFLICT DO NOTHING""",
            profile.promo_rows,
        )
    )
    return out


def expected_counts(profile: ScaleProfile) -> dict[str, int]:
    """What a complete population looks like, per table.

    The verifier compares against this rather than against the sum of the seed
    statements, so an arithmetic slip in chunking shows up as a mismatch instead
    of agreeing with itself.
    """
    return {
        "customers": profile.customers,
        "restaurants": profile.restaurants,
        "couriers": profile.couriers,
        "orders": profile.total_orders,
        "order_items": profile.total_order_items,
        "order_status_history": profile.total_status_events,
        "inventory_reservations": profile.inventory_rows,
        "promo_counters": profile.promo_rows,
        "cart_items": profile.total_cart_rows,
        # Zero, and named rather than omitted. `checkout_attempts` is entirely
        # run-generated, so a freshly provisioned population has none - and a
        # provision that somehow left rows here is exactly the residue the verifier
        # exists to catch. Leaving the table out made that unnoticeable.
        "checkout_attempts": 0,
        "storefront_orders": 0,
        "storefront_order_items": 0,
        "storefront_order_status": 0,
        "workshop_replay_runs": 0,
        "workshop_proof_receipts": 0,
    }


def fingerprint_sql(sample_every: int = 997) -> str:
    """A content-sensitive checksum of the generated population.

    Read this before writing a determinism check of your own, because the obvious
    one does not work. ``sum(order_total)`` over the whole table is *identical*
    for two different seeds: the generated value is a near-uniform residue, the
    seed enters as an additive offset, and summing a shifted uniform residue
    distribution over a large contiguous range gives the same total. Measured on
    the workshop cluster, seeds 8871 and 1234 both summed to 979851861 while
    every individual row differed.

    So the fingerprint is an ordered digest of row *content*, not an aggregate of
    it. Sampled every ``sample_every`` ids to stay cheap on a multi-million row
    table while still covering the whole key range.

    It is also a small illustration of the thing the workshop teaches: an
    aggregate that looks healthy can be hiding every difference underneath it.
    """
    return (
        "SELECT md5(string_agg("
        "order_id::text || ':' || order_total::text || ':' || zone, ',' ORDER BY order_id"
        f")) AS fingerprint FROM {SCHEMA}.orders WHERE order_id % {sample_every} = 0"
    )


def analyze_statements() -> list[str]:
    """Statistics for the tables the incidents plan against.

    Run after bulk load. Midweek's plan evidence is meaningless if the planner is
    working from the estimates of an empty table.
    """
    return [
        f"ANALYZE {SCHEMA}.orders",
        f"ANALYZE {SCHEMA}.order_items",
        f"ANALYZE {SCHEMA}.order_status_history",
        f"ANALYZE {SCHEMA}.inventory_reservations",
        # `cart_items` has autovacuum disabled, so this is the *only* thing that ever
        # gives it statistics. That was the point on the retired stale-statistics lane:
        # nothing could refresh them behind the participant's back. The setting is
        # inherited with the table, and a provision that skips this step still leaves
        # the table with no statistics at all.
        f"ANALYZE {SCHEMA}.cart_items",
    ]
