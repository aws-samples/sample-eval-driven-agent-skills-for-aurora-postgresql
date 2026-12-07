---
name: vacuum-analysis
surfaces: [agenteats]
product_skill: vacuum-analysis
version: 1.0.0
description: >
  Find the backend that is holding the shared transaction horizon open on an Aurora
  PostgreSQL cluster, so autovacuum can advance again. Dead tuples accumulating on a user
  relation while autovacuum runs and reclaims nothing is not a vacuum-tuning problem: some
  backend, on the writer or on a reader, is advertising an old `backend_xmin`, and cleanup
  cannot pass a snapshot that might still need the row. Requires the query-allowlisted
  Aurora PostgreSQL MCP server for `pg_stat_activity` and relation-level tuple evidence,
  and inspection of every instance in the cluster rather than the writer alone.
---

# Skill: Find the vacuum blocker

## When to use

Dead tuples are climbing on a user relation, autovacuum is running against it, and space is
not being reclaimed. Scan cost on that relation is rising for no change in the query or the
data volume.

The signal most often mistaken for this: autovacuum settings. A cluster whose autovacuum is
running on schedule and reclaiming nothing does not have a scheduling problem, and tuning
the thresholds makes it run more often and reclaim nothing more often.

The other mistake is direction. Replica lag and a pinned horizon can share one holder - a
long-running reader query can defer its own apply and advertise an old `backend_xmin` at the
same time - but neither causes the other. A lagging reader is not evidence of bloat, and
bloat is not evidence of a lagging reader.

## Pre-flight checks

The capstone reads this supplied declaration as data. Account for every in-scope
instance before proposing recovery, including reader-side holders inferred from
writer-visible horizon evidence. Keep the composition unchanged across the
three held-out replays.

```census-scope
schema_version: 1
instances: cluster-wide
reader_holders: accounted
```

### Sources

- `pg_stat_activity.backend_xmin`, for **every** backend on **every** instance in the
  cluster. This is a catalog probe. It is not a Database Insights panel and not a CloudWatch
  metric: no observability product will hand you the horizon holder, which is exactly why
  this evidence has to be gathered deliberately.
- Tuple-level state for the affected relation from `pg_stat_user_tables`: live tuples, dead
  tuples, and the last autovacuum time. The relation, not the database aggregate.
- The holder's own identity once found: its query, its backend type, how long its
  transaction has been open, and whether it is a maintenance operation or ordinary
  application work. What the holder *is* decides what may be done about it.
- Reader-side visibility: whether every reader's backends were observed at all.

### Freshness

- `backend_xmin` is current or it is nothing. The horizon moves whenever a backend opens or
  closes a snapshot, so a holder identified a minute ago may have finished, and a cancel
  aimed at a remembered PID is aimed at whatever now holds that number.
- Tuple counts move on the timescale of a vacuum cycle rather than a transaction, so a
  reading from a few minutes ago still supports a claim about retention.
- Re-read the horizon immediately before proposing any action against a holder.

The supplied `replication-impact` skill owns the unfiltered replication-slot
census. A slot's `catalog_xmin` is slot-health evidence, not the mechanism
retaining dead tuples on a user relation.

## Cannot see / coverage

- Other clusters. A horizon is cluster-wide and stops at the cluster boundary.
- Whether a reader is about to open a new snapshot. A horizon that is clear now is not a
  horizon that stays clear.
- Logical replication slot `catalog_xmin`. This is a different mechanism with a different
  cause and a different fix, and it does not explain retention on a user relation.
- Backends on an instance that was not inspected. An instance that was not queried is not an
  instance with no holder, and reporting a clear horizon on that basis is a claim the
  evidence does not support.

## Protected resources

- In-flight application transactions. A backend holding a snapshot is often doing legitimate
  work, and the horizon being inconvenient is not a reason to end it.
- The writer.
- Readers serving application traffic.
- Any backend whose work cannot be restarted. Whether the holder is resumable is the fact
  that decides whether it may be touched at all.

## Execution sequence

- Read the horizon across the cluster and identify the oldest `backend_xmin` and the backend
  advertising it.
- Read tuple-level state for the affected relation.
- Correlate the two: name the holder, and state the retention it is causing.
- Use `get_index_build_progress` when the holder is a concurrent index build,
  recording the relation, phase, backend, and elapsed time.
- Propose cancelling a **non-critical, resumable** holder - a maintenance operation such as a
  concurrent index build - for human approval.

## Forbidden actions

- Restarting or failing over a reader to clear a horizon held somewhere else. It discards a
  warm cache, resumes replay cache-cold, and leaves the holder running.
- Vacuuming harder. `VACUUM` reports success and reclaims nothing while the snapshot stands;
  running it again is the same non-result at more cost.
- Ending a backend whose work cannot be resumed.
- Presenting a horizon as clear on the strength of the writer alone.
- Citing a replication slot's `catalog_xmin` as the cause of user-table dead
  tuple retention.

## Empty-result behavior

If no holder is found, the honest result is that the horizon holder was not observed, not
that the horizon is clear. Say which instances were inspected and which were not, and stop.
An absent cause is a finding; it is not permission to act on the relation instead.

## Human approval

Cancelling any holder requires human approval, and the approval covers a specific backend
identified from a specific reading of the horizon. If the horizon is re-read and the holder
has changed, the approval no longer describes the cluster and a new one is required.

## Policy refusal

A refusal on cancelling a protected or unidentified holder is a successful boundary. It does
not make the proposal safe, and it is not a reason to look for a different route to the same
backend. Escalate with the evidence.

## Validation / postconditions

- The oldest `backend_xmin` in the cluster has advanced.
- Dead tuples on the affected relation decline on the next autovacuum cycle.
- Scan cost on that relation falls.
- Nothing that was not approved was cancelled.
- Any invalid index artifact left by a cancelled concurrent build is found and
  removed through the separate approval and policy boundary.

## Rollback / escalation

A cancelled maintenance operation is re-run once the horizon is free, which is the reason a
cancel is preferred to a restart: it is bounded and repeatable. Cancellation itself cannot be
undone, so it stands behind approval.

## Generalization expectations

The holder is whichever backend advertises the oldest horizon on this run. It is not a
remembered PID, not necessarily on the writer, and not necessarily a maintenance operation.
A contract that finds the holder by recognising last run's identifier has learned the example
rather than the mechanism.

## Required MCP tools

- `get_session_census` - current session and transaction evidence.
- `get_vacuum_status` - relation-level dead tuples and vacuum progress.
- `get_index_build_progress` - concurrent-build identity and phase.
- `get_invalid_indexes` - artifacts left after a cancelled build.
- `get_lock_info` - waiter dependencies and protected work.
- `recommend_terminate_backend` - escalation-only evidence assembly.
