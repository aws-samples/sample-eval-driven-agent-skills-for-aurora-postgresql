# Guardrails behind the agent's database tool

The AgentEats Agent could only read your database. This page says what stopped it from doing
more. `allowlist.py` in the starter MCP server is the code that decides, so you can read it and reuse
the ideas for your own agent.

These are reference copies of the workshop repository's files. Their source: {{source_revision}}. They show
how the workshop agent was bounded. They are not a security product, and you must test any copy
you adopt against your own database. The code is in `mcp-server/aurora_pg_guardrails/allowlist.py`
and runs as part of the starter MCP server (see `mcp-server/README.md` to install and test it);
the kit's harness does not use it.

## What the agent's database login may do

The agent connected as its own login, `agenteats_live_reader`. The workshop's provisioning
script creates it and checks every setting below each time it runs:

- It is not a superuser. It cannot create databases or roles, start replication or bypass
  row-level security.
- It belongs to `pg_read_all_stats`, so it can read statistics views such as `pg_stat_activity`
  in full.
- It does not belong to `pg_signal_backend` or `rds_superuser`.
- Its sessions start read-only (`default_transaction_read_only = on`), with a 10 second
  statement timeout, a 2 second lock timeout and a 30 second idle-in-transaction timeout.
- It may hold at most 24 connections.
- On the Friday and Sunday labs it also has `USAGE` on the week schema and `SELECT` on its
  `worker_registry` table, and nothing else in it. It has no `SELECT` on the AgentEats
  application tables.

A session setting is not a lock. The login can still change `default_transaction_read_only` for
its own session, which is why the SQL allow list below also checks every statement.

## How the SQL allow list decides

`block_reason(sql)` returns the reason a statement is refused, or `None`. The default is to
refuse: a statement passes only if its parsed form matches a known safe shape.

1. A first pass refuses the most dangerous text with a clear reason, for example `DROP DATABASE`,
   `TRUNCATE`, `GRANT`, `COPY ... PROGRAM` and anonymous `DO` blocks. This pass only improves
   the message. The next step is what protects.
2. The statement is parsed with PostgreSQL's own parser. Only one statement is allowed per call.
   A statement longer than 10,000 characters, or with a control character, is refused.
3. **Functions.** A read statement may call only functions on `_ALLOWED_READ_FUNCTIONS`:
   aggregates, string and date helpers, and size, snapshot and lock lookups such as
   `pg_blocking_pids`. Any other function is refused, including a schema-qualified one that is
   not in `pg_catalog`.
4. **Settings.** `current_setting`, `SHOW` and `pg_settings` may name only the settings in
   `_ALLOWED_SETTINGS` (connection limits, timeouts, WAL and replication levels and a few
   tuning numbers) and settings whose name starts with `autovacuum`. Settings that name a file,
   a command or a key, such as `data_directory`, `archive_command` or `ssl_key_file`, are
   refused. Listing `pg_settings` without a filter on literal names is refused too.
5. **Configuration files and credentials.** The views that show configuration files
   (`pg_file_settings`, `pg_hba_file_rules`, `pg_ident_file_mappings`) and the catalogs that
   hold password hashes (`pg_authid`, `pg_shadow`, `pg_user_mappings`, `pg_user_mapping`) are
   refused.
6. A read that locks or writes rows (`FOR UPDATE`, `SELECT ... INTO`, a writing clause inside a
   CTE) is refused.

`block_reason` also allows a few shapes that the MCP server's own tools use, such as
`CREATE INDEX`, `VACUUM` and a bounded `pg_terminate_backend`. The workshop agent was never
given those. `read_only_block_reason(sql, plan_only=True)` narrows the rule for it: it refuses
`pg_terminate_backend` and `pg_cancel_backend`, refuses any statement that is not a `SELECT`,
`EXPLAIN` or `SHOW`, and refuses `EXPLAIN ANALYZE`, because that runs the statement.

## Where the check runs

The agent's tool `execute_read_only_db_query` is checked twice with
`block_reason(sql) or read_only_block_reason(sql, plan_only=True)`:

1. In the AgentCore Runtime, before the call is sent to the Gateway. A refused call is answered
   to the agent with the reason, so it can correct the next statement. The same Runtime check
   also refuses a region other than the event's and a database outside the configured scope.
   Each lab's tables are a schema inside the configured database, not a database of their own.
2. In the diagnostics Lambda behind the Gateway, which checks again before any AWS call and
   pins the region, the database identifiers and the proxy to the event.

Checking in both places means a statement that skipped one still meets the other, and the
database login above is the last limit if both are wrong.

## What this does not cover

The allow list judges the shape of one statement. It does not judge whether a permitted read is
a good idea, and it says nothing about the agent's advice. That is what the comparison in
`evidence/comparison.json` and your skill's checks are for.
