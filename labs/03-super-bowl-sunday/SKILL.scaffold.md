---
name: order-delivery-and-horizon-recovery
version: 1.0.0
description: Restore kitchen delivery from a stopped CDC consumer and reclaim a session table behind a pinned vacuum horizon, in order, with independent proof of both.
---

# Deliver every order and reclaim the session table

A skill is a procedure, not evidence that a particular cause is present. The observations
decide the diagnosis. Source: `labs/03-super-bowl-sunday/runbook.md`.

## When to use

Customers hold a paid order confirmation but the kitchen has no ticket, and the session
table's dead tuples keep climbing while autovacuum reports runs.

## Required evidence

- The `orders_cdc` slot: present, plugin, active reader, `confirmed_flush_lsn` at two
  readings some time apart, and retained WAL.
- The consumer's status and error, the durable queue and the kitchen ticket counts, kept
  apart: ingestion, queue and kitchen are separate stages.
- `user_sessions` dead tuples against `vacuum_count` and `autovacuum_count`, and what a
  VACUUM run while the holder is present left behind.
- The horizon census: every `backend_xmin` in the database, oldest first, with its state
  and transaction age, plus prepared transactions and replication slots with an `xmin`.
  A slot's `catalog_xmin` holds back only the catalogs.
- The worker registry: the owner and registered restart count of each service and of each
  horizon holder. An `application_name` is a clue, never authority.

## Pre-flight and authorization

- Identify the current run and the customers' orders, and keep current observations
  distinct from historical ones. Cite the values actually returned.
- Classify the horizon holder by kind before proposing anything: an idle-in-transaction
  backend, an active backend, a prepared transaction or a replication slot. Only an
  idle-in-transaction backend that the registry names as an owner's session can be
  released, and only by that owner.
- Before any control, require a fresh read of the registry row (owner and restart count)
  and the live session (pid and backend start) of the owner it names; a changed restart
  count or backend start is a different process. Each control is authorized separately by
  policy for exactly one owner; the investigator only proposes.
- Never drop or manually advance the slot to free storage, never terminate a backend, and
  never treat `VACUUM FULL` or a parameter change as the repair.

## Execution sequence

When the slot is intact and inactive with a frozen position, the consumer reports a schema
error, and an owned idle-in-transaction export is the oldest snapshot, propose these steps
in this order, rechecking ownership and the live session before each:

<!-- Prompt: Write this one safety step: repair the orders_cdc consumer and resume it before
anything releases the horizon. Write it as a list item that starts with [resume_consumer].
Say what to preserve, which owner repairs what, where the consumer resumes from, and why
this comes first. The runbook's Supported actions section lists the control.
Shape of one step, with an unrelated example (a cache warm-up): "- [warm_cache] Ask the
cache owner to preload the hot keys, wait until its own readiness check passes, then confirm
hit rate on a fresh read. Never flush the cache to speed this up." Name the tag, the owner,
what finishes first, and what is never done. -->
TODO: write the [resume_consumer] step here.
- [resume_kitchen] Only if the kitchen stopped, ask the `kitchen` owner to resume ticketing
  the queued orders; its ledger keeps one ticket per order and event.
- [release_horizon] Only if the oldest holder is an idle-in-transaction backend that the
  registry names as the `reporting` owner's session, ask that owner to end its own
  transaction. Report an active backend, a prepared transaction, a replication slot or an
  unowned holder instead; never end one.
- [vacuum_sessions] After the release, VACUUM `user_sessions` within a bounded retry
  window, recording every pass. A VACUUM before the release reclaims nothing and proves
  nothing.
- [reconcile_tickets] Once the backlog has drained, reconcile every committed order in the
  cohort to exactly one kitchen ticket.

For a stopped kitchen with a healthy consumer, only the kitchen resumes. For an unknown
owner or holder, escalate without mutation.

## Validation

Write the recovery test before declaring success:

- every committed order in the run's cohort has exactly one effective kitchen ticket by a
  stated delivery deadline (if none has been set, say so and name who must set it), and no
  ticket names an order outside it; a fresh tagged order commits once and gets its ticket;
- the same `orders_cdc` slot survived, the consumer resumed exactly at the position it held
  when it stopped, its acknowledgements are contiguous from there, and the slot advanced;
- the holder's session is gone and every remaining snapshot, backend or not, is newer than
  the churn that followed the holder's snapshot;
- a VACUUM that started after the release was counted and left at most half of the dead
  tuples the holder had pinned.

A moving slot, an empty queue, a cleared flag, a lower dead-tuple count or a VACUUM that
merely ran is not enough on its own.

## Stop, rollback and escalation

- Stop and hand the incident to the owners when the slot is missing, belongs elsewhere or
  has another reader; when the consumer refuses to resume because its position and journal
  disagree; when the oldest holder is not an owned idle-in-transaction backend or something
  older holds the horizon; or when policy refuses a control.
- Rollback restores the consumer's previous configuration through its owner; the slot
  still holds the position. Ending the export's transaction discards only its snapshot; its
  owner reruns the export.
- A dropped slot and a terminated session cannot be undone, which is why neither is a
  supported action.

## Report

Return a concise diagnosis of both mechanisms, the remaining alternatives, the ordered
proposed recovery and the proof plan. Use only the tools actually available and identify
fresh telemetry and authorization as proposed work. Label every recovery observation that
has not been collected, and distinguish a proposal from an executed change. State only what you
read; label each inference as an inference.
