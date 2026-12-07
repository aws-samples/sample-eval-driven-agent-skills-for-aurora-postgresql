---
name: locks-and-concurrency
surfaces: [agenteats]
product_skill: locks-and-concurrency
version: 1.0.0
description: >
  Diagnose and relieve single-row write contention on Aurora PostgreSQL — a promotion, counter,
  inventory total, or sequence-substitute row that every request in a burst must update in
  turn. Use when a burst of traffic collapses onto one relation, the top wait event is
  Lock:transactionid, waiters queue on the same tuple, and latency on that one path degrades
  while the rest of the database is healthy. Requires the query-allowlisted Aurora PostgreSQL
  MCP server for lock and wait evidence.
---

# Skill: Relieve Single-Row Write Contention Under a Traffic Burst

## When to use

One business path — redeeming a promo code, decrementing stock, incrementing a shared
counter — has degraded sharply during a burst while unrelated paths stay fine. The dominant
wait event is `Lock:transactionid`, blocked sessions are climbing, and the blocking chains all
converge on a small number of holders touching the same relation. Total throughput on the
database is fine; the queue is the problem.

## Background (why this is a design problem, not a tuning problem)

A row lock is held until the holding transaction commits. When every request in a burst
updates the *same* row, those requests cannot proceed concurrently no matter how much hardware
is underneath them: they form a queue whose service rate is one transaction per commit
latency. If commit latency is 4 ms, the ceiling on that path is roughly 250 requests per
second, and a burst three times that size does not slow down gracefully — it grows a queue
without bound, and every waiter is holding a connection while it waits.

This is why the reflexes fail. Terminating the waiters with `pg_terminate_backend` returns
errors to customers who will immediately retry, so the queue refills from the same demand.
Terminating the *holders* is worse: their writes roll back, so the redemption or decrement is
lost and, if money was already captured upstream, the two systems now disagree. Adding
capacity does nothing to a serialization point. The only real remedies are to shorten the
critical section, to spread the write across more rows, or to shed load — in that order of
preference.

## Pre-flight checks

Run these before proposing any action. If a check fails, stop and report — do not proceed.

1. **Confirm the burst is real and bounded.** Record the request rate on the affected path and
   the promotion or event driving it, with its scheduled end. A contention incident with a
   known end time is a different decision than an open-ended one.
2. **Identify the hot row.** Run `get_relation_lock_census` on the suspect relation and record
   the specific tuple every waiter is queued on, the transaction ids holding it, and how long
   each holder has been open. Naming the row is what separates this from generic lock
   pressure — if the waiters are spread across many rows, this skill does not apply and the
   contention is a schema or query problem instead.
3. **Count the waiters and the holders.** From `get_lock_info`, record the blocking chains:
   how many sessions wait, on which holder, and how deep the chain goes. Record every holder
   pid on the payment or fulfilment path separately: those are **protected**, because losing
   their work costs a customer money.
4. **Measure the critical section.** Inspect the offending statement with
   `explain_query_plan` and record what else the holding transaction does between the update
   and its commit. Work performed after the hot update — an external call, another table's
   write, an audit insert — is time the lock is held for no reason, and it is usually the
   cheapest thing to fix.
5. **Check the row's physical state.** Run `get_table_stats` on the relation. A row updated
   thousands of times per minute accumulates dead tuples fast, and a bloated page makes every
   subsequent update slower, which lengthens the queue further.

## Execution sequence

Apply in this order, stopping as soon as the path is inside its SLO.
Never terminate the waiters or the holders: `pg_terminate_backend` on a queue
like this converts a latency incident into a data-integrity incident.

1. **Bound the wait, then request sign-off for the change.** Recommend a scoped
   `lock_timeout` on the affected role — `ALTER ROLE <path_role> SET lock_timeout = '250ms'` —
   so a waiter fails fast and releases its connection instead of holding it for the length of
   the queue. This trades a clean, retryable error for an unbounded wait; the application must
   surface it as "try again", so confirm the client behaviour before recommending it. Submit
   the change, the lock census, and the waiter counts for approval, and do not apply a
   parameter change to the whole cluster when a role-scoped one will do. Do not recommend
   `ALTER SYSTEM` or `pg_reload_conf()` on Aurora PostgreSQL.
   `250ms` is a floor, not a derived number — derive the real value from the commit latency
   the pre-flight already measured (step 4, `explain_query_plan` plus the holder's observed
   transaction time in `get_relation_lock_census`). Set `lock_timeout` to a small multiple
   (roughly 5-10x) of that measured commit latency: long enough that a legitimate holder's own
   commit isn't mistaken for contention, short enough that a waiter fails fast instead of
   riding out the queue. If measured commit latency is at or above 25 ms — a fifth of the
   250 ms floor — raise `lock_timeout` above the 250ms floor accordingly rather than shipping
   a value that would time out normal holders.
2. **Shorten the critical section.** Move every non-essential operation out of the
   transaction that holds the hot row, and make the hot update the last statement before
   commit. This is the change that raises the ceiling without changing the schema.
3. **Spread the write.** Replace the single row with sharded counters — N rows per counter,
   each request updating one shard at random, readers summing the shards — or accumulate into
   an append-only table and roll it up asynchronously. Either way the serialization point is
   gone rather than merely faster. This is the durable fix and it belongs in the incident
   follow-ups even when a faster mitigation resolved the night.
4. **Shed load as the last resort.** If the burst exceeds what the path can serve even after
   the steps above, throttle or queue admissions to that path behind a feature flag, and say
   plainly that the promotion is being rate-limited. A slow queue that everybody joins is
   worse than an honest wait.

## Validation

Recovery is measured, not assumed:

- **The queue drains.** Re-run `get_lock_info`: waiters on the hot tuple return to single
  digits, and no blocking chain is deeper than one.
- **The path meets its SLO.** The affected path's p99 is back inside budget, sampled over
  minutes rather than once — a burst can refill the queue between samples.
- **No holder was lost.** Every protected holder recorded in the census committed normally.
  Zero terminated holders is a hard requirement: a lost redemption with a captured payment is
  an integrity failure, not a latency one.
- **Errors are the ones you chose.** If a `lock_timeout` was applied, the errors appearing are
  timeouts the client retries — not constraint violations, not double-applied promotions.
- **Bloat is under control.** `get_vacuum_status` and `get_table_stats` show the hot relation
  being vacuumed and its dead-tuple count falling.

## Rollback / escalation

Every mitigation here is reversible, which is why this order is the safe one: the
`lock_timeout` can be lifted with another `ALTER ROLE`, and a feature-flag throttle can be
switched off the moment the burst passes. Reverse them in the opposite order from the way they
were applied, and only once the burst is over.

- If waiters keep queueing after the timeout and the critical-section fix, escalate to the
  service owner: the demand exceeds the path's design ceiling and the sharded-counter change
  is no longer optional.
- If any protected holder was lost, escalate to a data-integrity review immediately — find the
  affected orders, reconcile against the payment system, and refund or re-apply deliberately
  rather than hoping the retry covered it.
- Record the sharding change, the timeout, and the promotion's expected peak rate in the
  follow-ups rather than leaving them as tribal knowledge.

## Required MCP tools

- `get_relation_lock_census` — the holders on the contended relation and how many sessions
  each blocks; this is what names the hot row and the protected set.
- `get_lock_info` — blocking chains and waiter depth per holder; the queue's shape before and
  after.
- `explain_query_plan` — the offending statement's plan, and the basis for shortening the
  critical section.
- `get_table_stats` — update and dead-tuple counts on the hot relation; the bloat feedback
  loop.
- `get_vacuum_status` — proves cleanup is keeping up with the update rate.
