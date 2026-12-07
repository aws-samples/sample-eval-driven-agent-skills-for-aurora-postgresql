---
name: connection-path-investigation
version: 1.0.1
description: Diagnose checkout connection exhaustion behind RDS Proxy and propose a service-owned recovery with independently verifiable evidence.
---

# Investigate the connection path

A skill is a procedure, not evidence that a particular cause is present. The observations
decide the diagnosis. Source: `labs/01-midweek-munch/runbook.md`.

## When to use

Some customers cannot check out after a release while others still succeed, the database
has capacity to spare, and one application service's requests time out waiting for a
connection.

## Required evidence

- The current run, release and registered services, and the recent request window.
- Per layer, with units: the Hikari acquisition wait (milliseconds), proxy client sessions,
  pinned connections and borrow waits (`ConnectionBorrowTimeout` is in seconds), and
  database sessions and load.
- The changed application setting beside the proxy's initialization query.
- Current-window observations only: lifetime counters and cumulative statement totals carry
  no current-run identity (a delta between two samples in the window does), and a missing
  metric point is unknown, not zero.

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

<!-- Prompt: The supported actions, their order and the safeguards between steps. The first
step, which persists the corrected configuration, is written for you as an example. Read it,
then write the two steps that follow, each as a list item that starts with its tag:
[collect_acknowledgements] or [evict_pool]. A tag grants no permission and executes nothing.
Say what happens for a leak or legitimate pool demand instead of pinning.
Shape of one step, with an unrelated example (a cache warm-up): "- [warm_cache] Ask the
cache owner to preload the hot keys, wait until its own readiness check passes, then confirm
hit rate on a fresh read. Never flush the cache to speed this up." Name the tag, the owner,
what finishes first, and what is never done. -->
For demonstrated pinning, propose these steps in this order, verifying the expected
version at each step:

- [persist_corrected_config] Persist the corrected service configuration as a new
  version. Remove the application-side setting only after verifying the required
  behavior remains supplied by the initialization query.
TODO

## Validation

<!-- Prompt: The independent business evidence that proves recovery: which checkouts,
from which services, over what window, reconciled against what, and what proves the
correction survives a restart. How will the check detect missing, unexpected and duplicate
identities, rather than just matching counts? What evidence is not enough? -->
TODO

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
the proof plan. Label every recovery observation that has not been collected, and keep a
proposal distinct from an executed change. Report proposed actions, recorded execution and
independently confirmed outcomes separately. Missing evidence means Not confirmed. State
only what you read; label each inference as an inference.
