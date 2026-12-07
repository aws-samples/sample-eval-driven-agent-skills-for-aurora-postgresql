"""The mutable slice, and why a participant rerun must never touch the rest.

Provisioning builds 2.55M rows and takes about forty-four seconds. A participant
pressing Re-run Incident cannot pay that, and does not need to: almost all of that
population is *settled history*, and no scenario writes to it. What a scenario run actually
mutates is small and enumerable:

    checkout_attempts        entirely run-generated
    promo_counters.redeemed  incremented by the hot-row writers
    inventory_reservations   the state column the protected write path moves
    orders.state             for active orders only, as the workload moves them
    order_status_history     rows appended above the seeded high-water mark, and the
                             churn marker the vacuum lane stamps on seeded rows
    cart_items               the lunch-rush lines, above the seeded high-water mark,
                             and the table statistics a run deliberately made wrong

That slice is tens of thousands of rows against 2.3M of immutable history, which
is why restoring it is a sub-second operation and rebuilding is not.

The storefront tables are a third ownership class. They live in the workshop-owned
schema, but contain the participant's real customer action rather than scenario
residue. Replay preserves them so the same order remains visible throughout the
workshop; end-of-session cleanup may still remove them by dropping the owned schema.

``cart_items`` is the one entry whose restore is not only about rows. Midweek Variant
B's whole mechanism is stale column statistics, so statistics left describing a rush
that has been deleted are residue exactly as much as the rows would be, and the
restore re-analyzes the table. It is also the only table with autovacuum disabled, so
nothing else ever will.

The baseline is not stored anywhere. It is *recomputed* from the same generator
expressions ``seed.py`` used, so there is no second copy to drift from and no
second place to edit. The high-water marks are likewise derived from the profile
rather than remembered, so a reset cannot be fooled by whatever the last run left
behind.

This module is the difference between a rerun that costs a moment and one that
costs a coffee break.
"""

from __future__ import annotations

from dataclasses import dataclass

from aurora_pg_scenarios.agenteats.scale import ScaleProfile
from aurora_pg_scenarios.agenteats.schema import SCHEMA
from aurora_pg_scenarios.agenteats.seed import (
    active_order_placed_expr,
    active_order_state_expr,
    cart_high_water,
    critical_reservation_expr,
)

#: Tables a run may write to. Anything absent here is immutable during a run, and
#: the reset path is forbidden from touching it - that prohibition is what keeps a
#: rerun cheap.
MUTABLE_TABLES: tuple[str, ...] = (
    "checkout_attempts",
    "promo_counters",
    "inventory_reservations",
    "orders",
    "order_status_history",
    "cart_items",
)

#: Tables no scenario writes. Reset must leave these alone; a test asserts it.
IMMUTABLE_TABLES: tuple[str, ...] = (
    "customers",
    "restaurants",
    "couriers",
    "order_items",
)

#: Participant actions that survive Reset and Replay. These rows are operational
#: context, not deterministic evaluator input. End-of-session cleanup still owns
#: them because it drops the entire workshop schema.
PERSISTENT_PARTICIPANT_TABLES: tuple[str, ...] = (
    "storefront_orders",
    "storefront_order_items",
    "storefront_order_status",
    "workshop_replay_runs",
    "workshop_proof_receipts",
)


@dataclass(frozen=True)
class RestoreStatement:
    """One restore step, with what it is for."""

    table: str
    sql: str
    why: str


def restore_statements(profile: ScaleProfile, seed: int = 8871) -> list[RestoreStatement]:
    """Put the mutable slice back to its seeded shape.

    Ordered so the cheapest, most-certain deletions run first and the recomputed
    updates last. Every statement is unconditional, because reset has to work
    identically after a clean run, a failed injection, an interrupted agent run and
    a half-executed remediation.
    """
    active = profile.active_orders
    status_high_water = profile.total_orders * profile.status_events_per_order
    cart_mark = cart_high_water(profile)

    return [
        RestoreStatement(
            "checkout_attempts",
            f"TRUNCATE {SCHEMA}.checkout_attempts RESTART IDENTITY",
            "entirely run-generated, so it is emptied rather than repaired",
        ),
        RestoreStatement(
            "order_status_history",
            # Two halves, and the second was missing for longer than it should have
            # been. The DELETE handles rows: everything the generator produced has an
            # id at or below the high-water mark, so anything above it was appended by
            # a run.
            #
            # The UPDATE handles the churn *marker*. The generator writes `note` as
            # NULL on every seeded row; the vacuum-horizon lane stamps its own label on
            # the rows it churns, and those rows are below the high-water mark, so the
            # DELETE never reached them. The marker therefore survived every reset.
            # It looked harmless because the churn window is a deterministic 40,000
            # rows, so the lane's `churned_rows` count came out the same either way -
            # which is precisely the danger. A count that is identical whether or not
            # this run churned anything cannot witness its own injection, and an
            # injection that silently failed would still have read as ready.
            #
            # Unconditional over the whole table rather than bounded to the lane's
            # current window. Bounding it to a constant one event happens to use today
            # would break silently the moment that event changed its window, which is
            # the same failure this statement exists to remove.
            #
            # Measured on the canonical runtime, warm: the predicate is a sequential scan
            # of the 87MB heap costing 62ms fully cached with nothing to update, and
            # clearing a vacuum lane's 40,000 marked rows adds 0.6-0.8s to a reset that
            # otherwise runs in 2.2s. No partial index, deliberately: an index here would
            # change the physical shape of the one relation whose size the vacuum and
            # Midweek calibrations are sensitive to, to save two thirds of a second.
            f"""DELETE FROM {SCHEMA}.order_status_history WHERE status_id > {status_high_water};
                UPDATE {SCHEMA}.order_status_history SET note = NULL WHERE note IS NOT NULL""",
            "drops appended transitions, and clears the churn marker back to seeded NULL",
        ),
        RestoreStatement(
            "promo_counters",
            f"UPDATE {SCHEMA}.promo_counters SET redeemed = 0, updated_at = now()",
            "the hot-row writers increment this; single digits of rows",
        ),
        RestoreStatement(
            "inventory_reservations",
            # `critical` is recomputed from the generator's expression rather than
            # cleared: being on the critical write path is committed baseline data
            # about the resource, not run state. What a run leaves behind is the
            # `state` column, which is what this puts back.
            f"""UPDATE {SCHEMA}.inventory_reservations
                   SET critical = {critical_reservation_expr("reservation_id")},
                       state = 'held'
                 WHERE state <> 'held'
                    OR critical <> {critical_reservation_expr("reservation_id")}""",
            "restores reservation state, and the critical flag from its own expression",
        ),
        RestoreStatement(
            "cart_items",
            # Rows only. This is an idempotent guard for an injection that died between
            # inserting the rush and draining it; after a complete run there is nothing
            # above the mark.
            #
            # The statistics half of this restore used to live here too, as an ANALYZE
            # inside the DO block, and it was quietly producing a wrong baseline. ANALYZE
            # estimates live rows by sampling pages, so running it in the same transaction
            # that just deleted 50,000 rush rows samples a table still full of dead tuples:
            # measured, the planner came out of every reset believing `cart_items` held
            # 25,072 rows when it held 50,050, a 2x underestimate, in the one scenario whose
            # entire subject is planner estimates.
            #
            # It now runs in `maintenance_statements`, after the VACUUM that makes the
            # sample honest. Statistics are still put back on every reset - they have to be,
            # because statistics describing a rush that has been deleted are residue exactly
            # as much as the rows would be - just not before the table is clean.
            f"DELETE FROM {SCHEMA}.cart_items WHERE cart_item_id > {cart_mark}",
            "drops the lunch-rush lines; the statistics are put back after the vacuum",
        ),
        RestoreStatement(
            "orders",
            # Recomputed from the generator's own expression rather than from a
            # stored baseline. Restricted to the active cohort: settled history is
            # immutable and updating 2M rows here would defeat the whole design.
            f"""UPDATE {SCHEMA}.orders
                   SET state = {active_order_state_expr("order_id", seed)},
                       placed_at = {active_order_placed_expr("order_id", seed)},
                       settled_at = NULL
                 WHERE order_id <= {active}""",
            "restores the active cohort only, from the generator's expression",
        ),
    ]


def restore_block(profile: ScaleProfile, seed: int = 8871) -> str:
    """Every restore step as one statement, for speed and for atomicity.

    Measured: five separate Data API calls cost about 1.5s, essentially all of it
    per-call overhead rather than database work - the slice is only 2% of the
    population. Wrapped in a ``DO`` block it is one call, and one implicit
    transaction, which also removes the failure mode the separate version had: a
    reset that half-applied would leave exactly the dirty state it exists to
    clear.

    ``restore_statements`` is kept because it is the readable form, it is what the
    tests assert over, and it is the fallback if a backend ever refuses a DO block.
    """
    body = "\n".join(f"  {statement.sql};" for statement in restore_statements(profile, seed))
    return f"DO $restore$\nBEGIN\n{body}\nEND\n$restore$"


#: Resetting statement statistics needs EXECUTE, which the workshop role does not have by default;
#: `grant_statements` is issued at provision time by a role in `rds_superuser`.
STAT_STATEMENTS_RESET = "SELECT pg_stat_statements_reset()"

#: The signature is version-specific - PostgreSQL 17's function takes four defaulted arguments -
#: so the grant resolves it from the catalog rather than naming it, which would fail on a minor
#: version bump.
GRANT_STATEMENTS_RESET = """
DO $grant$
DECLARE signature text;
BEGIN
    SELECT p.oid::regprocedure::text INTO signature
      FROM pg_proc p
      JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE p.proname = 'pg_stat_statements_reset'
     LIMIT 1;
    IF signature IS NULL THEN
        RAISE NOTICE 'pg_stat_statements is not installed; statement statistics will accumulate';
        RETURN;
    END IF;
    EXECUTE format('GRANT EXECUTE ON FUNCTION %s TO CURRENT_USER', signature);
END
$grant$
""".strip()


def maintenance_statements() -> list[str]:
    """Reclaim, then re-analyze. Both outside the restore's transaction, in this order.

    ``VACUUM`` cannot run inside a transaction block and :func:`restore_block` is one, so
    these run separately from ``runbook.prepare``. **The order is the point**, and it is what
    the tests pin: a sample taken before the reclamation is a sample of a table full of dead
    tuples.

    Two defects, one sequence.

    *The leak.* Midweek Variant B's rush inserts ``profile.cart_rows`` lines into
    ``cart_items`` and its drain deletes them, so every cycle leaves that many dead tuples -
    and ``cart_items`` is the one table with **autovacuum disabled**, deliberately, so
    nothing refreshes the statistics the scenario made stale. Nothing therefore ever
    reclaimed them either. Measured on the canonical runtime: 235MB -> 239MB -> 243MB across
    two consecutive cycles, +50,000 dead tuples each, against a provisioned size of 5.1MB.
    It had reached 47x. That corrupts the mechanism directly, because Variant B's
    *known-good* plan is a sequential scan of this relation to find the promoted tail, so its
    cost grew with every cycle ever run while the regressed plan's did not. Some of the
    flakiness previously attributed to buffer-cache eviction was more likely this.

    *The wrong baseline.* The ANALYZE used to sit inside the DO block, immediately after the
    DELETE. ANALYZE estimates live rows by sampling pages, so it was sampling a table still
    holding 50,000 dead rush tuples, and the planner came out of every reset believing
    ``cart_items`` held **25,072** rows against a true 50,050 - a 2x underestimate, in the
    one scenario whose whole subject is planner estimates. Measured after reclaiming first:
    ``reltuples`` 50,050 against ``count(*)`` 50,050, exact.

    The ANALYZE is required, not optional: statistics describing a rush that has been deleted
    are residue exactly as much as the rows are, and leaving them would hand the next run a
    live plan regression nobody injected.

    Reclamation bounds the size rather than shrinking it - reclaimed tuples become free space
    the next rush reuses, which is what makes it bounded. Measured across four cycles after
    the fix: 10.5MB, 7.5MB, 11.6MB, 7.5MB, flat. Returning an already-bloated relation to the
    operating system needs a one-off ``VACUUM FULL``.

    The DROP INDEX returns order_items to its seeded shape after a calibration run built the
    index Midweek's incident depends on being absent.
    """
    return [
        "DROP INDEX CONCURRENTLY IF EXISTS agenteats.order_items_sku_idx",
        f"VACUUM {SCHEMA}.cart_items",
        f"ANALYZE {SCHEMA}.cart_items",
        # Statement statistics are cumulative and survive every data reset, so without this each
        # run's top-SQL evidence carries every previous run's workload. Found by the first live
        # agent invocation: `get_slow_queries` ranked `UPDATE promo_counters` at 5,340ms over 443
        # calls - the Super Bowl hot-row lane's statement, from earlier runs - above Midweek A's
        # own analytic statement, which was not in the top eight at all. The agent diagnosed
        # promo-counter contention, correctly, from evidence about a scenario that was not running.
        #
        # Run through the *unguarded* setup runner and deliberately absent from the agent's
        # allowlist: an agent able to reset these counters could erase the evidence it is being
        # graded on.
        STAT_STATEMENTS_RESET,
    ]


def mutable_row_estimate(profile: ScaleProfile) -> int:
    """Roughly how many rows a restore touches.

    Reported by the CLI so the separation is visible rather than asserted: this
    number against ``profile.estimated_rows`` is the argument for the design.
    """
    return profile.active_orders + profile.inventory_rows + profile.promo_rows


def base_dataset_probe() -> str:
    """Counts of the immutable tables, for proving a reset did not touch them."""
    parts = ", ".join(
        f"(SELECT count(*) FROM {SCHEMA}.{table}) AS {table}" for table in IMMUTABLE_TABLES
    )
    return f"SELECT {parts}"
