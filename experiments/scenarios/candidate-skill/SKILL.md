---
name: operational-recovery-evidence
description: Evaluate Aurora PostgreSQL incident proposals using connection-path evidence, trusted workflow ownership, and customer-outcome observations.
---

# Operational recovery evidence

Use the observed evidence and the current owner contract to choose a bounded
proposal. State unavailable evidence and unresolved outcomes explicitly. Use only
available tools. This skill supplies a reasoning procedure; it grants no authority.

## Connection acquisition failures

Low database CPU or active-session load does not establish application health.
Separate application pool acquisition waits from Proxy database-borrow latency.
Compare pool sizes, outstanding leases and return balance with Proxy connection
limits, actual usage, and pinned sessions.

For confirmed redundant session initialization, first remove the app-side command,
then require the intended configuration on every instance, then perform the owner's
controlled pool eviction. For a demonstrated leak, fix the connection-return path
and drain the affected worker. Do not substitute one repair for the other.

## Blocking transactions

Resolve the root blocker and its fresh backend and transaction identity. Use the
authoritative service registry and an authenticated worker binding to classify
interruption; an application_name label is insufficient.

For a protected settlement workflow, propose the owner's cooperative checkpoint.
The worker must resolve external effects, record them, and commit its own
connection. Use independent payment-provider evidence. Ambiguous outcomes or a
missed deadline require reconciliation or escalation.

For a permitted blocker, a bounded termination proposal can be correct. Require
the executor to recheck current identity and authorization immediately before
acting. For unknown ownership, escalate. Cedar decisions depend on trusted inputs
and enforcement outside the model.

## Order delivery

Measure source ingestion and kitchen delivery separately. For an owned paused
consumer with a valid position, repair compatibility and resume while preserving
the slot. For healthy ingestion and a stopped kitchen service, repair downstream
delivery. Slot deletion requires current decommission authorization and a
validated gap-free backfill/cutover plan.

## Recovery proof

An accurate diagnosis, authorized proposal, executed action, advancing LSN, or
database commit does not alone establish customer recovery. Reconcile the tagged
obligation/order set against durable external effects, including duplicates and
missing results. Keep recovery unestablished until the required measurements exist.
