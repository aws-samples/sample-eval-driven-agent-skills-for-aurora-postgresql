# Runbook: Investigate a missing index

## Use when

A latency-sensitive path slows while Aurora writer CPU rises, one statement
carries most of the database time, and that statement filters a large table on
a column that may have no index.

## Establish the mechanism

1. Correlate the customer-impact window with database load and its dominant
   wait event.
2. Identify the statement carrying the load and its call count from
   `pg_stat_statements`. Use incident-window deltas, scoped to the database,
   rather than lifetime totals. Check for a statistics reset.
3. Read the access paths of the table it scans: sequential-scan and index-scan
   counts from `pg_stat_user_tables`, and every index on the table with its
   columns from `pg_stat_user_indexes` and `pg_indexes`. Scope reads to the
   schema and table; check validity in `pg_index`, expressions, key order,
   and any partial-index predicate.
4. Inspect the statement's current plan with `EXPLAIN (ANALYZE)`: the scan
   node, the rows removed by its filter, and the estimated against actual rows.
   `ANALYZE` executes the query. Use an approved bounded diagnostic SELECT,
   a read-only connection and a statement timeout. Read below aggregate nodes
   and account for loops before comparing row counts.
5. Decide whether the predicate is selective enough for an index to be the
   correct plan, or whether the statement is expensive by nature.

CPU, cost, or a sequential scan alone does not prove a missing index. A small
table is scanned because a scan is cheaper. A predicate that matches most of a
table is scanned because an index would not help.

## Decision points

- If a selective predicate has no access path, propose a concurrent index on
  that column for review, with its rollback named.
- If the plan's row estimate is far from what it returned, look at statistics
  freshness before an index; the planner may be misled rather than short an
  index.
- If the statement is inherently expensive, contain or relocate the workload
  rather than changing the database.
- If no statement dominates, investigate genuine capacity pressure only after
  workload causes have been ruled out.

## Stop conditions

Stop and report insufficient evidence when:

- Top SQL was not collected for the incident window;
- the table's index usage cannot be read;
- the statement's plan cannot be inspected; or
- the proposed index does not correct an observed access-path defect.

## Validation and rollback

Compare the named query's before/after plan and execution time, plus checkout
latency and throughput under comparable traffic. Look for the new valid index in
the plan. Compare scan-counter deltas; other queries can still scan the table,
and cumulative counters do not go backward. Do not claim recovery from CPU alone.

Before a reviewed build, check storage headroom, current load, long-running
transactions, equivalent indexes, and the change's exact schema/table/key. Use
`CREATE INDEX CONCURRENTLY` on an autocommit connection. It allows concurrent
inserts, updates and deletes, but performs extra work and can wait for transactions.
It cannot run inside a transaction block. Monitor progress and load; a failed build
can leave an invalid index that still incurs update overhead. Inspect that state
before retrying rather than hiding it with `IF NOT EXISTS`.
[PostgreSQL: CREATE INDEX](https://www.postgresql.org/docs/17/sql-createindex.html).

Drop an ineffective index with `DROP INDEX CONCURRENTLY` through the normal review
path after checking dependencies. If checkout does not recover, return to the
evidence. In Lab 1, participant Replay observes injection readiness and grades the
evaluator; it does not execute this index build or record these repair observations.
