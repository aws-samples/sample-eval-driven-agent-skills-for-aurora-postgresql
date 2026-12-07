# MCP Server — Query-Allowlisted Aurora PostgreSQL Tools

A Model Context Protocol (MCP) server that exposes a small set of **read-mostly** Aurora
PostgreSQL diagnostic tools to an agent, so it can see into **Layers 3–4** (application and
system/runtime state) that native AWS/CloudWatch access cannot reach: `pg_stat_activity`,
`backend_xmin`, dead tuples, lock trees, and normalized query statistics.

## Safety model

- **Default-deny allowlist.** Every statement shape and every function called
  from a read statement are checked against
  [`aurora_pg_guardrails.allowlist`](aurora_pg_guardrails/allowlist.py) before it reaches the
  database. Only statements whose parsed *shape* is a known-safe diagnostic form are permitted;
  anything else is blocked with a human-readable reason.
- **One enforced chokepoint.** Tools never talk to a database directly — they call an injected
  `SqlExecutor`. In production that executor is a `GuardedExecutor`, which applies the allowlist
  to *every* statement, so a tool cannot bypass it even by mistake.
- **Validated inputs.** Mutating tools validate every identifier/column before composing SQL, so
  caller input is never interpolated into an arbitrary statement.
- **Operator-enabled mutations.** `create_index` and `run_vacuum` remain disabled unless
  `AURORA_MCP_ALLOW_MUTATIONS=1` is set before server startup. This is a process-level gate,
  not a per-call approval dialog.
- **Escalation-only for destructive actions.** There is no unattended session-termination tool.
  `recommend_terminate_backend` inspects the target (read-only) and returns the exact command for
  a human to run after approval.

## Tools

| Tool | Layer | Mutation | Reads / Notes |
|---|---|---|---|
| `get_vacuum_status` | 4 | read | dead tuples, bloat ratio, XID-wraparound risk (`pg_stat_user_tables`, `pg_database`) |
| `get_index_usage` | 4 | read | unused / missing / duplicate indexes (`pg_stat_user_indexes`, `pg_index`) |
| `get_fk_index_gaps` | 4 | read | real FK constraints whose child columns are not leading columns of a valid index (`pg_constraint`, `pg_index`) |
| `get_invalid_indexes` | 4 | read | invalid indexes plus partition coverage and attached vs. independent child indexes (`pg_index`, `pg_inherits`) |
| `get_table_stats` | 4 | read | analyze freshness and column distribution evidence (`pg_stat_user_tables`, `pg_stats`) |
| `explain_query_plan` | 4 | read | validated single-table filter plan with optional `EXPLAIN ANALYZE` |
| `get_lock_info` | 4 | read | blocking chains + snapshot-pinning idle transactions with `backend_xmin` |
| `get_slow_queries` | 4 | read | normalized query stats (`pg_stat_statements`) |
| `create_index` | 3 | write (operator-enabled) | `CREATE INDEX CONCURRENTLY`, pre-flight verified, reversible |
| `run_vacuum` | 3 | write (operator-enabled) | `VACUUM`, `VACUUM ANALYZE`, `VACUUM FREEZE`, or plain `ANALYZE`; `FULL` is rejected |
| `recommend_terminate_backend` | 4 | **escalation only** | inspects the PID and returns a command for human approval — never executes |

`explain_query_plan` writes its filter value into the SQL text, because the guard checks the whole
statement as text. The value goes in as an escape-string literal (`E'...'`, backslashes and quotes
doubled), which reads the same whatever the server's `standard_conforming_strings` is, and the same
way the guard's parser reads it. `tests_live/test_explain_literal_pg18.py` runs it on PostgreSQL 18
with the setting on and off.

## Layout

```
aurora_pg_guardrails/
  allowlist.py          # default-deny SQL-shape allowlist (the safety authority)
  validation.py         # identifier / column / vacuum-type validators
  executor.py           # SqlExecutor seam + GuardedExecutor chokepoint + fakes
  psycopg_executor.py   # real connection (libpq env vars; imported lazily)
  tools.py              # the tools and their diagnostic SQL
  server.py             # thin FastMCP registration layer
tests/                  # allowlist red-team corpus + validation + tool tests
```

The pure core (`allowlist`, `validation`, `executor`, `tools`) has **no** AWS or MCP dependency
and is fully unit-tested with an in-memory fake executor. `psycopg_executor` and `server` pull in
the optional `server` extra only when you actually serve.

## Install & test

```bash
cd mcp-server
pip install -e '.[dev]'      # core + pytest
pytest -q                    # allowlist, validation, and tool tests
```

## Run against Aurora through the RDS Data API

```bash
pip install -e '.[data-api]'
export AURORA_SQL_BACKEND=data-api
export AURORA_CLUSTER_ARN=arn:aws:rds:us-east-1:123456789012:cluster:example
export AURORA_SECRET_ARN=arn:aws:secretsmanager:us-east-1:123456789012:secret:example
export AURORA_DATABASE=workshop
export AWS_REGION=us-east-1

# Optional: enable the two reversible mutation tools for this server process.
export AURORA_MCP_ALLOW_MUTATIONS=1
python -m aurora_pg_guardrails.server
```

## Direct psycopg alternative

```bash
pip install -e '.[server]'   # adds mcp + psycopg
# Connection comes from standard libpq env vars — no secrets in this repo:
export PGHOST=your-cluster-endpoint.cluster-xxxx.us-east-1.rds.amazonaws.com
export PGDATABASE=appdb PGUSER=dba_agent PGSSLMODE=require
# (supply PGPASSWORD via your secrets manager / environment)

python -m aurora_pg_guardrails.server     # serves the tools over stdio
```

`get_slow_queries` requires the `pg_stat_statements` extension. Aurora PostgreSQL preloads the
library, but the extension must be created once per database
(`CREATE EXTENSION IF NOT EXISTS pg_stat_statements`); the workshop's
[`scripts/deploy-aurora.sh`](../scripts/deploy-aurora.sh) does this at provision time. See
[`../.env.example`](../.env.example) for the full variable list.
