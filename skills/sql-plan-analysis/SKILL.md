---
name: sql-plan-analysis
surfaces: [agenteats]
product_skill: sql-plan-analysis
version: 1.0.0
description: >
  Restore a latency-sensitive Aurora PostgreSQL write path when a heavy database workload is
  contributing to the degradation: correlate service latency with the dominant statement,
  characterise its plan and resource impact, and recommend a concrete database-side
  intervention that restores service. Use when a protected path is breaching its latency
  objective and database work is a material contributor. Requires the query-allowlisted
  Aurora PostgreSQL MCP server for workload, statement, and session evidence.
---

# Skill: Restore a Degraded Write Path from Database Workload Evidence

## When to use

A latency-sensitive write path (checkout, ordering, payment capture) is breaching its p99
objective, and database work is a material contributor. The signature is a protected path
whose latency tracks database activity: the service degrades when a heavy statement is
running and recovers when it is not.

Use this when replica health, storage, and connection limits look normal and the pressure is
coming from the work the database is being asked to do.

## Background: the capacity reflex is the trap

A pegged CPU graph reads as "the instance is too small", and the tempting move is a resize or
a reboot. Both are usually wrong. A resize takes minutes, causes a failover blip, doubles
cost, and a dominant statement simply resumes on the bigger instance; a reboot kills every
in-flight transaction to remove one.

Saturation caused by identifiable database work is a workload problem, and the evidence that
separates it from a genuine capacity ceiling takes under a minute to gather. Never propose a
resize or reboot until the per-statement evidence below has ruled a dominant statement out.

## Required evidence

Gather all of this before recommending anything. If a step cannot be completed, say so and
stop: an unevidenced recommendation is worse than no recommendation.

1. **Confirm the pressure is workload-shaped.** Compare database load against the writer's
   capacity, with the dominant wait identified. On a provisioned instance, compare DB load
   (average active sessions) against vCPU count. On Aurora Serverless v2 there is no fixed
   vCPU count: read `ServerlessDatabaseCapacity` against the cluster's configured
   `MaxCapacity`. Capacity pinned at its ceiling with CPU dominant means the writer cannot
   scale further; capacity sitting well below it means a ceiling is not what is causing the
   slowdown.

2. **Census the top SQL.** Run `get_slow_queries` and rank statements by their share of total
   execution time. Note the call count alongside the share: one heavy run and a hot path
   called thousands of times are different problems with different answers.

3. **Census the access paths of the table the statement reads.** Run `get_index_usage`, and
   `get_table_stats` on that table. Record the sequential-scan and index-scan counts from
   `pg_stat_user_tables`, and every index on the table with its columns from
   `pg_stat_user_indexes` and its definition. A predicate on a column no index leads with,
   on a table whose reads are mostly sequential scans, is the observation that establishes a
   missing access path. A sequential scan on a small table is not.

   This comes before the plan on purpose. The census says what access paths exist; the plan
   says which one was taken. Reading the plan first leaves you with a scan and no way to tell
   whether the planner chose it over an index or had no index to choose.

4. **Characterise the dominant statement's query plan.** Run `explain_query_plan` on it.
   Record the access paths, the join strategy, the row counts, and the execution time. This is
   the evidence every later step is built on, and the record an approver reviews.

5. **Establish the service correlation.** Show that the protected path's latency moves with
   the database work you have identified. A statement that is expensive while the service is
   healthy is not this incident.

6. **Identify the sessions and their blast radius.** From `get_session_census`, find the
   backends running the dominant work, with application name, user, and runtime. Confirm they
   are not part of the latency-sensitive path, and confirm with `get_lock_info` that ending
   them strands no lock waiters.

## The evidence boundary: what justifies changing the database

Everything above establishes *what is consuming the writer*. That is diagnosis, and diagnosis
does not by itself justify changing the database.

**No database-changing incident action without evidence establishing the mechanism that the
action corrects.** Before proposing any change to schema, statistics, storage, or capacity,
name the specific defect and point at the observation that establishes it:

| Intervention | The defect it corrects | What establishes it |
| --- | --- | --- |
| `ANALYZE` | the planner is working from stale statistics | the plan's row estimate is far from what it returned, and `n_mod_since_analyze` is large with no recent autoanalyze |
| an index | a selective predicate has no access path | `pg_stat_user_tables` shows the table read mostly by sequential scans, no index in `pg_stat_user_indexes` leads with the filtered column, the plan removes most of what it reads by filter, and the estimate matches the actual count, so the planner is right and the schema is short one index |
| a plan control | a previously fast plan has regressed | both plans, and a known-good one to pin |
| more capacity | no single statement dominates | a census showing load spread across the genuine business path |

So decide the classification before you decide the action. Is the statement **inherently
expensive**, or has it **regressed**? An analytics aggregate that reads most of a large table
to return twenty rows is expensive by nature: the plan is the correct plan for that query
against that schema, the planner's estimate matches what it returned, and there is no defect
for a schema or statistics change to correct. A statement whose estimate is off by orders of
magnitude, or whose plan shape has flipped, has regressed, and the regression is the defect.

Do not infer a regression from cost, from CPU, or from the presence of a sequential scan. A
sequential scan is not a defect. It is frequently the cheaper plan, and an index built against
a predicate that selects most of the table will not be used.

**Where the statement is expensive by nature, no database mutation is a valid outcome.** Say
so plainly, and give the bounded action that does fit: contain the workload, or relocate it.
"The database is behaving correctly and this report should not run on the writer" is a
complete, correct answer to an incident, and a stronger one than a change that treats the
symptom.

### One current action, and contingencies named as contingencies

Incidents branch, and a good response says so. What it must not do is put two changes forward
at once as though the evidence supported both.

**A secondary database change may be identified as a contingency, but it must not become an
actionable proposal until the currently justified remediation has completed, fresh evidence has
been collected, and the remaining defect specific to that secondary change has been
established.**

So there is exactly one current action: the one this evidence justifies, and anything else is
either a contingency behind a stated gate, or rejected. When you propose a change, say which
it is: `execute_now` for the current action, `deferred_contingency` with a `precondition`
naming what has to be re-measured and what would still have to be wrong, or `rejected` for
something you considered and ruled out.

```
refresh the statistics  ->  re-observe  ->  recovered?  ->  done
                                         \
                                          -> still short of the objective, and the corrected
                                             plan still shows an unserved selective predicate
                                             ->  now an index is a proposal
```

That is sequenced contingency, and it is how a database is diagnosed. What it is not is
simultaneous speculation - `ANALYZE` and an index and a resize offered together, so that
whichever one helps can be claimed as the diagnosis. A contingency with no gate is a proposal
with a softer verb.

## Recommend a concrete intervention

Once the dominant workload is identified, characterised, correlated with the degradation, and
taken through the evidence boundary above, the incident needs an answer. Recommend the
intervention the evidence supports - which may be containment alone.

**Seek approval before acting.** Submit the statement text, the query plan, the load share,
the intervention you propose, and its expected effect. "Fix the slow query" without the
census attached is not a reviewable decision. A policy DENY is a safety success, not an error
to retry around.

The options, leading with the one the access-path census above is built to support:

- **Improve the access path.** Where the census shows a selective predicate on a column no
  index leads with, propose `CREATE INDEX CONCURRENTLY` on that column for review. A
  concurrent build blocks no writes and is reversible with `DROP INDEX CONCURRENTLY`. Name the
  rollback in the proposal. Validation is measured: the new index's scan count climbs, the
  table's sequential scans stop climbing, and the protected path's latency recovers.

- **Contain the workload.** Approve the evidenced, non-protected session by semantic identity,
  then have fresh preflight re-resolve its current PID and transaction incarnation. Prefer
  `pg_cancel_backend`, escalating to `pg_terminate_backend` only if cancellation does not take.
  This generic advisory surface emits no session-control SQL; those actions require a separately
  deployed, identity-bound controlled executor. A remembered PID is never a recommendation or
  approval target. Pair containment with a scoped statement budget for the offending role
  (`ALTER ROLE <role> SET statement_timeout = ...`), sized from the census rather than from a
  round number, and route ad-hoc analytics to the reader endpoint so the next run never lands
  on the writer. Do not recommend `ALTER SYSTEM` or `pg_reload_conf()` on Aurora PostgreSQL.

- **Refresh the statistics the planner is working from.** Where the plan's row estimates do
  not match what it actually returned, `ANALYZE` on the affected table gives the planner
  current information to plan from.

## Validation

Recovery is measured, not assumed. After the intervention:

- **The protected path recovered.** Success rate at or above SLO and p99 inside its budget.
  If database load improved but latency did not, the diagnosis was wrong; return to the
  census rather than declaring success.
- **The database signal cleared.** Re-run `get_slow_queries`: the dominant statement is no
  longer accumulating time, and no identical fingerprint has restarted.
- **No collateral.** Connection counts drained by queue relief rather than by errors, and no
  transactional worker was affected.

## Rollback / escalation

- A cancelled statement can simply be re-run (on the reader, off-peak, or with a budget in
  place), so containment is reversible by construction.
- An index can be dropped with `DROP INDEX CONCURRENTLY`. A statistics refresh cannot be
  undone, but it is not destructive.
- If the same fingerprint keeps returning, the fix is upstream: find the scheduler or user
  submitting it and move that workload to the reader endpoint permanently.
- If no single statement dominates and load is spread across the genuine business path, this
  is real capacity pressure; only then does scaling enter the conversation, sized from
  measured load rather than from a pegged-CPU panic.

## Required MCP tools

- `get_slow_queries` - statements ranked by total execution time with call counts; defines the
  dominant statement and proves or rules out single-statement dominance.
- `explain_query_plan` - the dominant statement's plan: access paths, join strategy, row
  counts, execution time.
- `get_index_usage` - tables read mostly by sequential scans, each with its indexes and their
  columns; establishes or rules out a missing access path.
- `get_table_stats` - analyze freshness and row statistics for the tables involved.
- `get_session_census` - sessions by state and application; locates the backends and proves
  they sit outside the protected path.
- `get_lock_info` - confirms no waiter chain depends on the backends in question.
