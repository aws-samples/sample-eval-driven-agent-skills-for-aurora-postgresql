---
name: connection-path-investigation
description: Diagnose checkout connection exhaustion and propose a service-owned recovery with independently verifiable evidence.
---

# Investigate the connection path

Use the shared service requirements as the acceptance contract. A skill is a
procedure, not evidence that a particular cause is present.

1. Read `read_midweek_workload_evidence` first. Identify the current run, release,
   registered services and recent request window. Keep cumulative, historical and
   current-window observations distinct. Cite the values actually returned.
2. Separate the layers: request workers, checked-out and idle Hikari connections,
   Proxy client sessions and writer backend allowance, then database work. Compare
   three explanations: legitimate pool demand above the allowance, session pinning
   that prevents reuse, and a connection leak. Identify the evidence supporting
   the leading explanation and what would still be needed to rule out others.
   Idle database sessions alone do not prove a leak or authorize termination.
3. If session pinning is implicated, compare the changed application setting with
   the actual Proxy initialization query. Remove an application-side setting only
   after verifying that the required behavior remains supplied. Do not infer a
   cause from an old aggregate SET count. If the observation is missing, say what
   must be checked before acting.
4. Propose the smallest correction supported by those observations. State the
   order explicitly: persist the corrected service configuration, collect the
   current-run acknowledgement from every registered service, then ask the owner
   to retire affected application connections through the documented Hikari
   control. Verify the expected generation at each step. Distinguish this from
   database termination or an invented Proxy eviction operation. Treat any
   additional capacity or timeout tuning as a separate, evidence-dependent change.
5. Write the recovery test before declaring success: recent throughput and error
   windows from both services, a fresh tagged checkout, exact reconciliation of
   complete closed-generation client and database order-ID sets, and persistence
   across the specified process restart. Preserve ambiguous timeouts and missing
   observations as unresolved evidence. Reduced alarms alone are insufficient.

Use the available read-only database or telemetry tools to resolve an uncertainty,
not to accumulate redundant queries. Respect the investigation budget. Return a
concise diagnosis, remaining alternatives, ordered proposed recovery and proof
plan. Clearly label every recovery observation that has not yet been collected.
