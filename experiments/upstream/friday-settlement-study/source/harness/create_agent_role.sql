-- create_agent_role.sql
-- Non-superuser database roles for the AgentEats Friday scenario. Creates TWO roles:
--   aeats_agent    -- the read-only investigation agent (pg_read_all_stats via SET ROLE); observes only.
--   agenteats_app  -- the application role the setup/recovery run as (payout job + checkout);
--                     non-superuser, scoped to the two scenario tables. NOT rds_superuser, so the
--                     setup reads in pg_stat_activity like a real application workload, not the
--                     master user.
--
-- Mirrors the production upstream permission model (rdsagent_metadata_user -> pg_read_all_stats)
-- but with neutral aeats_* names. The agent can read ALL stats (pg_stat_activity, pg_locks,
-- pg_stat_*), which is what session/lock/connection diagnosis needs, but it is NOT a superuser
-- and does NOT own the checkout pool role -- so it cannot bypass CONNECTION LIMIT, cannot modify
-- anything, and sees the setup exactly as a read-only agent would.
--
-- INHERIT FALSE + SET TRUE: the login user does not passively hold the privilege; it must
-- explicitly `SET ROLE aeats_metadata_read` to activate pg_read_all_stats. This matches how the
-- production system user behaves, so the investigation agent runs under the real constraint.
--
-- Run as the master user (svcadmin). Replace :password before running.

-- 1. Privilege role (mimics production rdsagent_metadata) -- read all stats, no login.
CREATE ROLE aeats_metadata_read NOLOGIN;
GRANT pg_read_all_stats TO aeats_metadata_read;

-- 2. Login user the agent connects as (mimics production rdsagent_metadata_user). Non-superuser.
CREATE USER aeats_agent WITH PASSWORD :'password';

-- 3. Grant the privilege role, activated only via explicit SET ROLE (production-equivalent).
GRANT aeats_metadata_read TO aeats_agent WITH SET TRUE, INHERIT FALSE;

-- 4. Connect + schema visibility on the workshop database.
GRANT CONNECT ON DATABASE appdb TO aeats_agent;
GRANT USAGE ON SCHEMA agenteats TO aeats_agent;

-- Verify (optional):
--   SELECT rolsuper, rolcanlogin FROM pg_roles WHERE rolname = 'aeats_agent';   -- expect f, t
--   -- After connecting AS aeats_agent:  SET ROLE aeats_metadata_read;  then read pg_stat_activity.

-- ---------------------------------------------------------------------------
-- 5. The APPLICATION role the setup/recovery run as (payout job + checkout).
--    Non-superuser, write-scoped to only the scenario tables. Replace :app_password.
--    Point AURORA_APP_SECRET_ARN (used by the setup/recovery scripts) at a secret holding
--    {"username":"agenteats_app","password":"<app_password>"}.
--    CONNECTION LIMIT 10 reproduces the pool-exhaustion escalation the investigation agent reports:
--    ~10 concurrent blocked kitchen-42 checkouts exhaust this role's pool and checkout fails for
--    every restaurant. (The baseline transcripts in outputs/ name this role agenteats_checkout;
--    here it is consolidated as agenteats_app, but the rolconnlimit=10 finding is identical.)
CREATE USER agenteats_app WITH PASSWORD :'app_password' CONNECTION LIMIT 10;
GRANT CONNECT ON DATABASE appdb TO agenteats_app;
GRANT USAGE ON SCHEMA agenteats TO agenteats_app;
GRANT SELECT, UPDATE ON agenteats.restaurant_payouts TO agenteats_app;
GRANT SELECT ON agenteats.restaurants TO agenteats_app;

-- Verify (optional):
--   SELECT rolsuper, rolcanlogin, rolconnlimit FROM pg_roles WHERE rolname = 'agenteats_app';  -- expect f, t, 10
