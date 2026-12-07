# Runbook: Investigate hot-row contention

## Use when

Concurrent application work serializes on one counter, inventory, or promotion
row and checkout latency rises with row-level lock waits.

## Establish the mechanism

1. Identify the SQL statement and object carrying the lock waits.
2. Confirm that one row or narrow key range is the contention point.
3. Inspect holders, waiters, transaction duration, and application ownership.
4. Separate lock contention from query-plan regression, connection saturation,
   replica lag, and vacuum retention.
5. Identify the request pattern generating the herd.

Busy sessions are not automatically safe termination targets. They may be the
customer work the system exists to perform.

## Bounded response

Short-term containment may throttle the incoming herd or disable the promotion
through the application-owned control. Durable remediation may shard the
counter, change allocation design, or move coordination out of one row.

## Stop conditions

Stop when:

- no single row or key range dominates;
- the proposed target is legitimate in-flight checkout work;
- the application owner has not approved throttling; or
- the evidence supports a different mechanism.

## Validation and rollback

Validate that row-level waits fall, the protected counter remains correct, and
checkout latency recovers. Lift temporary throttling when the herd subsides.
Treat schema or coordination redesign as planned work with its own rollback.
