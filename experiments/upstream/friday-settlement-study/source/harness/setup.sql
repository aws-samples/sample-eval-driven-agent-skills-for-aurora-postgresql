-- setup.sql — self-contained schema + seed for the Friday payout lock-contention scenario.
--
-- Provisions the MINIMAL two-table repro of the lock-contention mechanism — just enough for the
-- payout job vs. checkout collision on one restaurant's payout row. It does NOT recreate the full
-- agenteats schema (orders, checkout_attempts, cart_items, inventory_reservations, etc.) that the
-- committed baseline transcripts in outputs/ were captured against; that fuller dataset comes from
-- build_workshop_db.py, which depends on the AgentEats workshop repo. This file has no such dependency.
--   agenteats.restaurants          720 restaurants ("kitchen-N")
--   agenteats.restaurant_payouts   one weekly payout row per restaurant (the contended table)
--
-- Run as the master user against the target database (default: appdb).
--   psql "host=<endpoint> dbname=appdb user=<master> sslmode=require" -f setup.sql
-- or over the RDS Data API. pg_stat_statements is recommended (the agent reads it):
--   CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

CREATE SCHEMA IF NOT EXISTS agenteats;

CREATE TABLE IF NOT EXISTS agenteats.restaurants (
    restaurant_id bigint PRIMARY KEY,
    display_name  text NOT NULL,
    zone          text NOT NULL
);

CREATE TABLE IF NOT EXISTS agenteats.restaurant_payouts (
    restaurant_id       bigint PRIMARY KEY REFERENCES agenteats.restaurants(restaurant_id),
    period_start        date   NOT NULL,
    amount_cents        bigint NOT NULL,
    payout_state        text   NOT NULL DEFAULT 'pending',   -- pending | paying | paid
    external_payment_ref text,                               -- provider ref; NULL until paid
    updated_at          timestamptz NOT NULL DEFAULT now()
);

-- 720 restaurants across a few delivery zones (restaurant_id 42 is the scenario's target).
INSERT INTO agenteats.restaurants (restaurant_id, display_name, zone)
SELECT g,
       'kitchen-' || g,
       (ARRAY['brooklyn-south','manhattan-north','queens-east','bronx-west','staten-central'])[1 + (g % 5)]
FROM generate_series(1, 720) g
ON CONFLICT (restaurant_id) DO NOTHING;

-- One weekly payout row per restaurant, all 'pending' (the lock-contention setup marks row 42 'paying').
INSERT INTO agenteats.restaurant_payouts (restaurant_id, period_start, amount_cents, payout_state)
SELECT restaurant_id,
       date_trunc('week', now())::date,
       500000 + (restaurant_id % 900) * 1000,   -- deterministic amount
       'pending'
FROM agenteats.restaurants
ON CONFLICT (restaurant_id) DO NOTHING;

-- The checkout role connects to update its restaurant's payout row (grants added by
-- create_agent_role.sql for the read-only agent; the checkout/setup role needs write):
--   GRANT SELECT, UPDATE ON agenteats.restaurant_payouts TO <checkout_role>;
