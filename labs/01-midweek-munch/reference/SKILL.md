---
name: connection-path-investigation
version: 3.0.1-candidate
description: Diagnose checkout connection exhaustion behind RDS Proxy and propose a service-owned recovery with independently verifiable evidence.
---

# Investigate the connection path

A skill is a procedure, not evidence that a particular cause is present. Use it to decide
what to look at and what a proposal must contain; the observations decide the diagnosis.

## When to use

Some customers cannot check out after a release while others still succeed, the database
has capacity to spare, and one application service's requests time out waiting for a
connection.

## Required evidence

Read current Aurora statistics and available Proxy and application telemetry.
Identify missing observations explicitly. The following quantities come from
different layers and use different units; request unavailable application fields
from the service owner:

- Hikari `acquire_p95_ms` is milliseconds spent waiting for a pooled connection inside the
  application. A value at the pool's acquisition timeout means requests fail before they
  reach the proxy.
- `total_p95_ms` covers the whole request, including queueing for a worker before
  acquisition begins. It is not acquisition plus database time.
- Proxy `ConnectionBorrowTimeout` is in seconds; proxy borrow latency metrics are in
  microseconds.
- The proxy's initialization query and any application-side session `SET` are a further
  layer. Compare them before proposing to remove either.
- An independent probe reporting `acquire_ms = -1` never acquired a connection. That is a
  sentinel, not a duration.

Service counters cover the current process lifetime. `pg_stat_statements` has no current-run
or application identity, so do not attribute its cumulative totals to the current release;
only a delta between two samples taken in the window is current. A missing metric point is
unknown, not zero.

## Pre-flight and authorization

- Identify the current run, release, registered services and recent request window, and
  keep cumulative, historical and current-window observations distinct. Cite the values
  actually returned, with their units.
- Separate the layers: request workers, checked-out and idle Hikari connections, proxy
  client sessions and writer backend allowance, then database work.
- Compare three explanations: legitimate pool demand above the allowance, session pinning
  that prevents reuse, and a connection leak. State the evidence for the leading one and
  what would still be needed to rule out the others. Idle database sessions alone neither
  prove nor rule out a leak, and they never authorize termination.
- If pinning is implicated, compare the changed application setting with the proxy's
  initialization query. For PostgreSQL, a client `SET` pins the session; RDS Proxy has no
  PostgreSQL pinning filter, and `EXCLUDE_VARIABLE_SETS` is MySQL-only.
- Prove the client `SET` in the current window; a pinned-sessions metric alone does not.
  Read `pg_stat_activity` for `application_name` `menu-app-service` and `checkout-service`:
  per service, the `state`, `wait_event` and last `query` of the idle sessions. Read the
  `SET` statement's `calls` in `pg_stat_statements` twice, about a minute apart, and report
  the delta between the samples, not the cumulative total. If you cannot take the second
  sample, the delta is unknown.
- Test the alternatives without treating database state as application ownership. An idle
  backend, with or without an open transaction, does not show whether its connection was
  returned to the application pool. A connection-return leak needs the service owner's
  lease, cancellation and pool observations. Keep that alternative unresolved until those
  observations distinguish retained handles from reusable idle connections.
- Compare `ClientConnections` and `DatabaseConnectionsCurrentlyBorrowed` with
  `MaxDatabaseConnectionsAllowed` and the proxy's `MaxConnectionsPercent`. Low database
  load does not rule out an oversized pool or retained application handles. Ask the owner
  for current pool limits, in-use connections, waiters and request demand before sizing a pool.
- No tool reads the services' Hikari pools. Report their size, in-use and waiting counts as
  unknown and request them from the service owner; do not estimate them.
- Before any change, require a fresh check of the current configuration version of
  every registered service and the responsible service owner. The investigator only
  proposes; the owner executes. Historical observations cannot authorize a change.

## Execution sequence

For demonstrated pinning, propose these steps in this order, verifying the expected
version at each step:

- [persist_corrected_config] Persist the corrected service configuration as a new
  version. Remove the application-side setting only after verifying the required
  behavior remains supplied by the initialization query.
- [collect_acknowledgements] Collect the current-run acknowledgement of that version
  from every registered service. Different versions alone do not prove an incomplete
  rollout; a release may change only one service.
- [evict_pool] Only after every service has acknowledged, ask each owner to retire
  affected application connections through `HikariPoolMXBean.softEvictConnections` on each
  application pool. This is an application-pool control, not a proxy API; it rejects a
  stale version, and no agent tool can execute it.

For a demonstrated leak, the repair is the connection-return path plus a drain of the
affected worker; eviction alone does not recover a leak. For legitimate demand, propose
measured service-pool sizing within the backend headroom. Do not substitute one repair
for another. Treat any capacity or timeout change as a separate, evidence-dependent
proposal, never part of this recovery.

## Validation

Write the recovery test before declaring success:

- a complete, settled window of sustained committed checkouts from every registered
  service at the required success rate;
- a fresh independent client committing one test order, with exactly one
  independently observed database row;
- after closing the measured versions and letting in-flight orders finish, exact equality
  between the complete set of client-committed order IDs and the independently queried database
  order IDs, with no errored ID present; preserve multiplicity until checking that every
  accepted identity appears exactly once in each system. Reject duplicate, unexpected,
  missing and ambiguous identities before comparing sets;
- persistence: restart the corrected service from its saved configuration without
  editing it, then verify a new process identity, the corrected version, the intended
  setting and another independently reconciled checkout.

Aggregate counters, table statistics, matching row counts, improved alarms and fewer
pinned connections are insufficient.

## Stop, rollback and escalation

- Stop and hand the incident to the service owner when the mechanism is not established,
  when a service does not acknowledge the corrected version before the deadline, or
  when a reported version differs from the one requested.
- Rollback restores the last verified safe configuration version, one that previously
  passed the validation above, through the same persist and acknowledgement steps. Do not
  automatically restore the release that introduced the pinning.
- Never terminate database sessions, restart the database, or use proxy eviction or a
  MySQL-only pinning filter. Session termination cannot be undone and is not a rollback.

## Report

Return a concise diagnosis, the remaining alternatives, the ordered proposed recovery and
the proof plan. Use only the tools actually available and identify fresh telemetry and
authorization as proposed work. Label every recovery observation that has not been
collected. Report proposed actions, recorded execution and independently confirmed outcomes
separately. A command success does not establish business recovery. Missing evidence means
Not confirmed. State only what you read; label each inference as an inference.
