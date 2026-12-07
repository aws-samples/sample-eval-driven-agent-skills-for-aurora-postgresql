# Runbook: Investigate a blocked vacuum horizon

## Use when

Dead tuples accumulate on a user relation while autovacuum runs but does not
reclaim space.

## Establish the mechanism

1. Confirm relation-level dead-tuple growth and ineffective vacuum activity.
2. Find the oldest relevant `backend_xmin` across every in-scope Aurora
   instance.
3. Identify the backend, transaction, query, and workload holding that horizon.
4. Distinguish the blocker from the workload generating dead tuples.
5. Keep user-table vacuum retention separate from replication-slot
   `catalog_xmin`, replica lag, and unrelated lock contention.

The order matters: release a safely cancellable horizon holder before expecting
vacuum to make progress. Running vacuum harder while the horizon remains pinned
repeats the same non-result at greater cost.

## Decision points

- A resumable maintenance operation may be proposed for cancellation.
- Legitimate application work, protected sessions, and unidentified holders
  require escalation.
- If some instances were not inspected, report coverage as unknown rather than
  claiming that the horizon is clear.
- After the horizon advances, allow or run the appropriate vacuum work and
  verify relation-level progress.

## Stop conditions

Stop when:

- the holder was not uniquely identified;
- reader-side coverage is missing;
- the work cannot be safely resumed;
- approval no longer matches the current holder; or
- the evidence points to a different retention mechanism.

## Validation and rollback

Validate that the oldest horizon advances, dead tuples decline, and scan cost
falls. Confirm that no unapproved backend ended.

A cancelled resumable maintenance operation can be scheduled again after the
horizon is free. Cancellation itself cannot be undone and therefore remains
behind review, policy, and fresh preflight.
