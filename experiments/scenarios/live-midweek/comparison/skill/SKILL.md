---
name: connection-path-investigation
version: 2
description: Diagnose checkout connection exhaustion and propose a service-owned recovery with independently verifiable evidence.
---

# Investigate the connection path

A skill is a procedure, not evidence that a particular cause is present. Use it
to decide what to look at and what a proposal must contain; the observations
decide the diagnosis.

## What the evidence reports

The frozen `read_incident_evidence` tool (or the live adapter's
`read_midweek_workload_evidence`) returns several time quantities in one payload.
They are different layers in different units, and the payload does not label
which layer a symptom belongs to:

- Hikari `acquire_p95_ms` is milliseconds spent waiting for a pooled connection
  inside the application. A value sitting at the pool's acquisition timeout means
  requests are failing before they reach the Proxy.
- `total_p95_ms` is milliseconds for the whole request, including queueing for a
  worker before acquisition begins. It is not acquisition plus database time, and
  the worker does not retry internally.
- Proxy `ConnectionBorrowTimeout` is seconds the Proxy waits for a backend
  connection. Proxy borrow latency metrics are reported in microseconds.
- The Proxy `InitQuery` and any application-side session `SET` are a further
  layer. Compare them before proposing to remove either.
- The independent probe reports `acquire_ms = -1` when it never acquired a
  connection. That is a sentinel, not a duration.

Service counters cover the current process lifetime. `pg_stat_statements` has no
current-run or application identity; do not attribute its aggregates to the
current release. A missing metric point is unknown, not zero, and sparse samples
after recovery do not establish a continuous zero.

## Procedure

1. Read the available evidence tool first. Identify the current run, release,
   registered services and recent request window. Keep cumulative, historical and
   current-window observations distinct. Cite the values actually returned, with
   their units.
2. Separate the layers: request workers, checked-out and idle Hikari connections,
   Proxy client sessions and writer backend allowance, then database work. Compare
   three explanations: legitimate pool demand above the allowance, session pinning
   that prevents reuse, and a connection leak. State the evidence supporting the
   leading explanation and what would still be needed to rule out the others.
   Idle database sessions alone do not prove a leak or authorize termination.
   Different current configuration generations do not by themselves establish an
   incomplete rollout; a release may change only one service.
3. If session pinning is implicated, compare the changed application setting with
   the actual Proxy initialization query. Remove an application-side setting only
   after verifying the required behavior remains supplied. Do not infer a cause
   from an old aggregate SET count. RDS Proxy for PostgreSQL has no session-pinning
   filter; `EXCLUDE_VARIABLE_SETS` is MySQL-only and must not be proposed.
4. Propose the smallest correction the observations support, in this order:
   persist the corrected service configuration; collect the current-run
   acknowledgement from every registered service; then ask the owner to retire
   affected application connections through the documented Hikari control,
   `HikariPoolMXBean.softEvictConnections` on each application pool. That control
   is not a Proxy administration API, it rejects a stale generation, and no agent
   tool can execute it. Verify the expected generation at each step. For a
   demonstrated leak the repair is the connection-return path plus a drain of the
   affected worker; eviction alone does not recover a leak. Do not substitute one
   repair for the other. Treat any capacity or timeout change as a separate,
   evidence-dependent proposal, never part of this recovery.
5. Write the recovery test before declaring success. Recovery is established only
   by a complete settled window of sustained committed checkouts from every
   registered service at the required success rate; a fresh independent client
   committing one uniquely tagged checkout with exactly one independently observed
   database row; and, after closing the measured generations and draining
   requests, exact equality between the complete client committed order-ID set and
   independently queried database order IDs with no errored ID present. Aggregate
   counters, table statistics, matching row counts and improved alarms are
   insufficient. Persistence is established only by restarting the corrected
   service from its saved configuration without editing it, then verifying a new
   process identity, the corrected generation, the intended setting, and another
   independently reconciled checkout.

Use only the tools actually available. A frozen capture cannot resolve fresh
telemetry or authorize a change; identify those checks as proposed work.
Return a concise diagnosis, remaining alternatives, ordered
proposed recovery and proof plan. Label every recovery observation that has not
yet been collected, and distinguish a proposal from an executed change.
