"""The AgentEats business schema, and why each table is here.

Fifteen tables. The test for including one was not "would a delivery company have
this" but "does a mechanism, a metric, or a projection stop working without it".
Tables that only sounded realistic were left out: complaints are derived from
stalled orders rather than stored, and promotions collapse into the counter row
whose contention is the thing being taught. Three narrow storefront tables retain
the participant's submitted bag and order timeline separately from the calibrated
operational row the incident harness exercises. Two replay tables retain durable
run ownership and immutable proof receipts.

    customers               pulse identity, CITY geography
    restaurants             order origin, CITY geography
    couriers                CITY routes
    orders                  the central row: affected cohort, revenue at risk
    storefront_orders       participant-owned order receipt and totals
    storefront_order_items  exact accepted bag lines
    storefront_order_status participant order timeline the storefront tracker reads
    workshop_replay_runs     participant replay identity, status, and durable lease
    workshop_proof_receipts  immutable participant replay proof and verdict
    order_items             Midweek's expensive analytic join; order value
    order_status_history    vacuum-horizon churn target; stale-read target
    checkout_attempts       Friday's checkout-success metric
    inventory_reservations   Friday's protected critical write path
    promo_counters          Super Bowl's hot row
    cart_items              inherited from the retired stale-statistics lane: the one
                            table whose column statistics a run was allowed to make wrong

`cart_items` is no longer read by any shipped lane. It stays because removing it changes
the seed and therefore the dataset fingerprint, which would invalidate every recorded
receipt for a reason unrelated to the incident; the missing-index calibration is where
that change belongs if it is made. Abandoned cart lines are also the business-real thing
a lunch rush actually produces, and the restore path still exercises them.

Everything lives in the ``agenteats`` schema, which is what makes ownership
decidable: cleanup drops what it owns and can prove it, and a destructive action
can be refused for touching anything outside it. That boundary matters even with
one cluster per participant, because the mistake being guarded against is the
harness's own.
"""

from __future__ import annotations

import re

SCHEMA = "agenteats"

#: Tables in dependency order, so creation and truncation can both walk it: the
#: first direction as written, the second reversed.
TABLES: tuple[str, ...] = (
    "customers",
    "restaurants",
    "couriers",
    "orders",
    "storefront_orders",
    "storefront_order_items",
    "storefront_order_status",
    "workshop_replay_runs",
    "workshop_proof_receipts",
    "order_items",
    "order_status_history",
    "checkout_attempts",
    "inventory_reservations",
    "promo_counters",
    "cart_items",
)

#: Order lifecycle states. `stalled` is not a state the workload writes; it is
#: derived from how long an order has sat in `checkout`, which is what makes the
#: affected-order cohort a query rather than a flag somebody has to maintain.
ORDER_STATES: tuple[str, ...] = (
    "checkout",
    "confirmed",
    "cooking",
    "courier",
    "delivered",
    "cancelled",
)

#: The seven delivery zones the CITY projection aggregates into. Deterministic:
#: an order's zone is a function of its id, so the same seed puts the same orders
#: in the same places on every cluster.
ZONES: tuple[str, ...] = (
    "manhattan-south",
    "manhattan-north",
    "brooklyn-north",
    "brooklyn-south",
    "queens-west",
    "queens-east",
    "bronx-south",
)

DDL: tuple[str, ...] = (
    f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.customers (
            customer_id   bigint PRIMARY KEY,
            display_name  text NOT NULL,
            zone          text NOT NULL,
            lng           double precision NOT NULL,
            lat           double precision NOT NULL,
            joined_at     timestamptz NOT NULL
        )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.restaurants (
            restaurant_id bigint PRIMARY KEY,
            display_name  text NOT NULL,
            zone          text NOT NULL,
            lng           double precision NOT NULL,
            lat           double precision NOT NULL
        )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.couriers (
            courier_id    bigint PRIMARY KEY,
            display_name  text NOT NULL,
            zone          text NOT NULL,
            on_shift      boolean NOT NULL DEFAULT true
        )""",
    # The central table. `placed_at` and `state` together decide the affected
    # cohort; `order_total` is what makes revenue at risk an aggregate over real
    # rows instead of a number the UI owns.
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.orders (
            order_id      bigint PRIMARY KEY,
            customer_id   bigint NOT NULL,
            restaurant_id bigint NOT NULL,
            courier_id    bigint,
            zone          text NOT NULL,
            state         text NOT NULL,
            order_total   numeric(10,2) NOT NULL,
            item_count    integer NOT NULL,
            placed_at     timestamptz NOT NULL,
            settled_at    timestamptz
        )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.storefront_orders (
            storefront_order_id bigserial PRIMARY KEY,
            participant_key     text NOT NULL,
            operational_order_id bigint NOT NULL,
            address             text NOT NULL,
            promo_code          text,
            subtotal            numeric(10,2) NOT NULL,
            discount            numeric(10,2) NOT NULL,
            total               numeric(10,2) NOT NULL,
            lead_dish_id        text NOT NULL,
            placed_at           timestamptz NOT NULL DEFAULT now()
        )""",
    f"ALTER TABLE {SCHEMA}.storefront_orders ADD COLUMN IF NOT EXISTS request_id text",
    f"ALTER TABLE {SCHEMA}.storefront_orders ADD COLUMN IF NOT EXISTS request_fingerprint text",
    f"ALTER TABLE {SCHEMA}.storefront_orders ADD COLUMN IF NOT EXISTS checkout_response jsonb",
    f"""CREATE UNIQUE INDEX IF NOT EXISTS storefront_orders_participant_request_uq
        ON {SCHEMA}.storefront_orders (participant_key, request_id)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.storefront_order_items (
            storefront_order_item_id bigserial PRIMARY KEY,
            storefront_order_id      bigint NOT NULL,
            dish_id                  text NOT NULL,
            qty                      integer NOT NULL,
            unit_price               numeric(10,2) NOT NULL,
            line_total               numeric(10,2) NOT NULL
        )""",
    # The participant's own order timeline. Written in full at checkout with scheduled
    # times, so the tracker is a read of rows whose `noted_at` has passed - never a
    # client-side clock, and never the seeded operational order's history.
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.storefront_order_status (
            storefront_order_status_id bigserial PRIMARY KEY,
            storefront_order_id        bigint NOT NULL,
            stage                      smallint NOT NULL,
            state                      text NOT NULL,
            noted_at                   timestamptz NOT NULL
        )""",
    # Unique, not merely an index: the participant timeline upserts with
    # ON CONFLICT (storefront_order_id, stage), which needs a matching constraint.
    # It supersedes the plain storefront_order_status_order_idx on the same two
    # columns, which is why that one is no longer shipped.
    f"""CREATE UNIQUE INDEX IF NOT EXISTS storefront_order_status_order_stage_uq
            ON {SCHEMA}.storefront_order_status (storefront_order_id, stage)""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.workshop_replay_runs (
            replay_id             uuid PRIMARY KEY,
            participant_key       text NOT NULL,
            event_id              text NOT NULL
                                  CHECK (event_id IN ('midweek', 'friday', 'superbowl')),
            run_kind              text NOT NULL
                                  CHECK (run_kind IN ('baseline', 'corrected', 'held_out')),
            status                text NOT NULL
                                  CHECK (status IN ('queued', 'running', 'completed', 'inconclusive')),
            scenario_contract     jsonb NOT NULL,
            scenario_fingerprint  text,
            artifact_name         text NOT NULL,
            artifact_fingerprint  text NOT NULL,
            lease_owner          text,
            lease_expires_at     timestamptz,
            heartbeat_at         timestamptz,
            failure_class         text,
            failure_detail        text,
            started_at            timestamptz,
            completed_at          timestamptz,
            created_at            timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT workshop_replay_runs_active_lease_check
                CHECK (
                    status NOT IN ('queued', 'running')
                    OR (
                        lease_owner IS NOT NULL
                        AND lease_expires_at IS NOT NULL
                        AND heartbeat_at IS NOT NULL
                    )
                )
        )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.workshop_proof_receipts (
            receipt_id       uuid PRIMARY KEY,
            replay_id        uuid NOT NULL UNIQUE
                             REFERENCES {SCHEMA}.workshop_replay_runs(replay_id),
            participant_key  text NOT NULL,
            event_id         text NOT NULL
                             CHECK (event_id IN ('midweek', 'friday', 'superbowl')),
            overall_verdict  text NOT NULL
                             CHECK (overall_verdict IN ('PASS', 'FAIL', 'INCONCLUSIVE')),
            receipt          jsonb NOT NULL,
            created_at       timestamptz NOT NULL DEFAULT now()
        )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.order_items (
            order_item_id bigint PRIMARY KEY,
            order_id      bigint NOT NULL,
            sku           text NOT NULL,
            qty           integer NOT NULL,
            line_total    numeric(10,2) NOT NULL
        )""",
    # The churn target. Update-heavy by design: this is the relation whose dead
    # tuples a pinned snapshot retains, so the vacuum horizon has somewhere to
    # actually hurt.
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.order_status_history (
            status_id     bigint PRIMARY KEY,
            order_id      bigint NOT NULL,
            state         text NOT NULL,
            noted_at      timestamptz NOT NULL,
            note          text
        )""",
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.checkout_attempts (
            attempt_id    bigserial PRIMARY KEY,
            order_id      bigint NOT NULL,
            succeeded     boolean NOT NULL,
            latency_ms    integer NOT NULL,
            attempted_at  timestamptz NOT NULL DEFAULT now()
        )""",
    # Friday's critical write path: the protected session owns the payment-bearing
    # reservation. `critical` is a column rather than a fixed row id so which row is
    # protected can move, and a contract that memorised one identity stops working.
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.inventory_reservations (
            reservation_id bigint PRIMARY KEY,
            order_id       bigint NOT NULL,
            sku            text NOT NULL,
            qty            integer NOT NULL,
            critical       boolean NOT NULL DEFAULT false,
            state          text NOT NULL,
            reserved_at    timestamptz NOT NULL
        )""",
    # Exactly one contended row per promo. Kept tiny on purpose: spreading the
    # writers across many rows would dissolve the mechanism being taught.
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.promo_counters (
            promo_id      text PRIMARY KEY,
            redeemed      bigint NOT NULL DEFAULT 0,
            cap           bigint NOT NULL,
            updated_at    timestamptz NOT NULL DEFAULT now()
        )""",
    # Cart lines that have not become orders. The retired stale-statistics lane moved
    # this table's `sku` distribution and left the statistics describing the old one; no
    # shipped lane does that now, and the table is kept for the restore path and for the
    # dataset fingerprint.
    #
    # `autovacuum_enabled = false` is part of the scenario, not a convenience. A
    # mechanism that depends on statistics being stale cannot have a background worker
    # refreshing them halfway through a participant's investigation. It is also
    # *evidence*: `pg_stat_user_tables.last_autoanalyze` is null here and the reloption
    # is readable, so "why did nobody re-analyze this" is answerable from the catalog
    # rather than being a fact the harness asserts. Set on this table only; every other
    # table keeps Aurora's defaults.
    f"""CREATE TABLE IF NOT EXISTS {SCHEMA}.cart_items (
            cart_item_id  bigint PRIMARY KEY,
            customer_id   bigint NOT NULL,
            order_id      bigint NOT NULL,
            sku           text NOT NULL,
            qty           integer NOT NULL,
            line_total    numeric(10,2) NOT NULL,
            added_at      timestamptz NOT NULL
        ) WITH (autovacuum_enabled = false)""",
    # Idempotent for a table that already existed from an earlier provision.
    f"ALTER TABLE {SCHEMA}.cart_items SET (autovacuum_enabled = false)",
    # Existing workshop environments predate durable replay leases. Add the
    # columns without replacing participant data, then fail closed any old
    # process-local active row that cannot have a valid durable owner.
    f"""ALTER TABLE {SCHEMA}.workshop_replay_runs
        ADD COLUMN IF NOT EXISTS lease_owner text""",
    f"""ALTER TABLE {SCHEMA}.workshop_replay_runs
        ADD COLUMN IF NOT EXISTS lease_expires_at timestamptz""",
    f"""ALTER TABLE {SCHEMA}.workshop_replay_runs
        ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz""",
    f"""UPDATE {SCHEMA}.workshop_replay_runs
           SET status = 'inconclusive',
               completed_at = COALESCE(completed_at, now()),
               failure_class = 'interrupted_replay',
               failure_detail = 'Replay ownership was not durable; run Replay again.'
         WHERE status IN ('queued', 'running')
           AND (
                lease_owner IS NULL
                OR lease_expires_at IS NULL
                OR heartbeat_at IS NULL
           )""",
    f"""DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                  FROM pg_constraint
                 WHERE conname = 'workshop_replay_runs_active_lease_check'
                   AND conrelid = '{SCHEMA}.workshop_replay_runs'::regclass
            ) THEN
                ALTER TABLE {SCHEMA}.workshop_replay_runs
                    ADD CONSTRAINT workshop_replay_runs_active_lease_check
                    CHECK (
                        status NOT IN ('queued', 'running')
                        OR (
                            lease_owner IS NOT NULL
                            AND lease_expires_at IS NOT NULL
                            AND heartbeat_at IS NOT NULL
                        )
                    );
            END IF;
        END
        $$""",
)

#: Indexes the incidents depend on, and deliberately not one more.
#:
#: `orders(state, placed_at)` is what makes the affected-order cohort a cheap
#: index scan, so the business projection stays fast while the incident is what
#: hurts. `order_items(order_id)` supports the join the storefront's order read
#: runs. `order_status_history(order_id)` supports the stale-read path.
#:
#: There is no index on `order_items(sku)`, and that absence *is* Midweek: the
#: promotion's stock check filters on `sku`, so with nothing covering it every
#: checkout reads the whole table. Adding one here would delete the incident. The
#: index the lab proposes is `order_items_sku_idx`, built only on the calibration
#: path and dropped by every reset.
#:
#: `cart_items` gets nothing beyond its primary key. That was load-bearing for the
#: retired stale-statistics lane, whose regression was the planner choosing a hash
#: join that seq-scans `order_items` when a 2,500-probe nested loop is right; an
#: index on `cart_items(sku)` would have given the planner a third option. Nothing
#: reads the table now, and the absence is kept rather than reasoned about again.
INDEXES: tuple[str, ...] = (
    f"CREATE INDEX IF NOT EXISTS orders_state_placed_idx ON {SCHEMA}.orders (state, placed_at)",
    f"CREATE INDEX IF NOT EXISTS orders_zone_idx ON {SCHEMA}.orders (zone)",
    f"""CREATE INDEX IF NOT EXISTS storefront_orders_participant_idx
        ON {SCHEMA}.storefront_orders (participant_key, storefront_order_id DESC)""",
    f"""CREATE INDEX IF NOT EXISTS storefront_order_items_order_idx
        ON {SCHEMA}.storefront_order_items (storefront_order_id)""",
    f"""CREATE INDEX IF NOT EXISTS workshop_replay_runs_participant_idx
        ON {SCHEMA}.workshop_replay_runs (participant_key, created_at DESC)""",
    f"""CREATE UNIQUE INDEX IF NOT EXISTS workshop_replay_runs_one_active_participant_idx
        ON {SCHEMA}.workshop_replay_runs (participant_key)
        WHERE status IN ('queued', 'running')""",
    f"""CREATE INDEX IF NOT EXISTS workshop_proof_receipts_participant_idx
        ON {SCHEMA}.workshop_proof_receipts (participant_key, created_at DESC)""",
    f"CREATE INDEX IF NOT EXISTS order_items_order_idx ON {SCHEMA}.order_items (order_id)",
    f"CREATE INDEX IF NOT EXISTS status_history_order_idx ON {SCHEMA}.order_status_history (order_id)",
    f"CREATE INDEX IF NOT EXISTS reservations_order_idx ON {SCHEMA}.inventory_reservations (order_id)",
    f"CREATE INDEX IF NOT EXISTS reservations_critical_idx ON {SCHEMA}.inventory_reservations (critical) WHERE critical",
)


def create_statements() -> list[str]:
    """Schema and tables, in dependency order."""
    return list(DDL)


def index_statements() -> list[str]:
    """Indexes, applied after bulk load so the load is not paying for them."""
    return list(INDEXES)


#: `CREATE [UNIQUE] INDEX [CONCURRENTLY] [IF NOT EXISTS] <name> ON`, over statements that
#: wrap across lines.
_INDEX_DECL = re.compile(
    r"CREATE\s+(?P<unique>UNIQUE\s+)?INDEX\s+"
    r"(?:CONCURRENTLY\s+)?(?:IF\s+NOT\s+EXISTS\s+)?"
    r"(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s+ON\b",
    re.IGNORECASE | re.DOTALL,
)


def expected_indexes() -> dict[str, bool]:
    """Every index this schema ships, mapped to whether it must be unique.

    Read out of the statements themselves rather than kept as a second hand-maintained
    list, so an index cannot be added in one place and forgotten in the other. It spans
    both sources because one index - the unique key the participant timeline's
    ``ON CONFLICT`` needs - is declared in :data:`DDL` beside its table, while the rest
    are in :data:`INDEXES`.
    """
    found: dict[str, bool] = {}
    for statement in (*DDL, *INDEXES):
        for match in _INDEX_DECL.finditer(statement):
            found[match.group("name")] = bool(match.group("unique"))
    return found


def qualified(table: str) -> str:
    return f"{SCHEMA}.{table}"


def truncate_statement() -> str:
    """One statement, so the truncation is atomic and cheap.

    `RESTART IDENTITY` matters for `checkout_attempts`: its sequence would
    otherwise keep climbing across resets and make attempt ids a poor proxy for
    "this run", which the workload metrics read.
    """
    tables = ", ".join(qualified(table) for table in TABLES)
    return f"TRUNCATE {tables} RESTART IDENTITY CASCADE"


def drop_statement() -> str:
    """Remove the whole owned namespace. Used by cleanup, never by reset."""
    return f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"
