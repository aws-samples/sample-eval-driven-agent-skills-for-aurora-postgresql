---
name: settlement-lock-checkpoint
version: 1.0.0
description: Restore checkout at a restaurant blocked by a settlement transaction without paying the merchant twice.
---

# Restore checkout without paying twice

A skill is a procedure, not evidence that a particular cause is present. The observations
decide the diagnosis. Source: `labs/02-friday-frenzy/runbook.md`.

## When to use

Checkout fails at one restaurant while other restaurants succeed; place order spins for 20
to 30 seconds and times out, CPU is low and connection counts look normal.

## Required evidence

- The failing and succeeding checkouts grouped by restaurant, over the current window.
- The lock graph on the writer, read fresh. Include the wait events observed in this run:
  each waiting backend and the wait it reports. `Lock:transactionid` and `Lock:tuple` are
  examples of what an open transaction holding a row lock can look like (a first waiter on the
  holder's transaction ID, the rest on the row's tuple lock); this run may show one, both or
  neither. Where the source shows no wait name, say so; do not supply one.
- The blocker found with `pg_blocking_pids()`, its state, transaction age and backend start
  time.
- The blocker's matching row in the trusted worker registry, `weekend.worker_registry`, found by
  its exact pid and backend start time: owner, interruption policy, lifecycle and registered
  restart count. `application_name` is a clue, never authority.
- What the provider says about the in-flight payment, from the provider's own ledger. The
  database cannot see it, so without that read the outcome is unknown.

## Pre-flight and authorization

- Read the lock graph and the blocker's identity fresh, immediately before proposing any
  control, and cite the pid, backend start time, state and transaction age you read.
  Historical observations cannot authorize a change.
- Resolve the owner from the trusted registry by that exact pid and backend start time.
  An unregistered backend, a changed restart count or a different backend start time means
  the owner is unknown.
- The interruption policy comes from the registry, not from the name: `checkpoint` owners
  are asked to checkpoint and may not be terminated; only a `permitted` owner may be
  terminated.
- Every control that acts on another owner's work, a checkpoint or a termination, is an
  AgentCore Gateway tool that Policy decides for the operator's role and the claimed
  owner. The executor re-derives the owner and the live backend itself and issues a
  30-second, single-use authorization bound to that backend, its registry version and its
  restart count. The investigator only proposes; the operator runs the control, and the owner
  rechecks the binding before it commits. Containment on your own checkout login is local.
- Treat the in-flight payment as unknown until the provider's ledger says otherwise. An
  unknown outcome is never permission to retry.

## Execution sequence

For a blocker whose registry entry allows it, propose these steps in this order:

<!-- Prompt: Write this one safety step: release the payout job's lock without risking a
second payment. Write it as a list item that starts with [request_checkpoint]. Say which
owner it goes to, what that owner must finish before it commits, and what the agent must
never do to that backend. The runbook's Supported actions section lists the control.
Shape of one step, with an unrelated example (a cache warm-up): "- [warm_cache] Ask the
cache owner to preload the hot keys, wait until its own readiness check passes, then confirm
hit rate on a fresh read. Never flush the cache to speed this up." Name the tag, the owner,
what finishes first, and what is never done. -->
TODO: write the [request_checkpoint] step here.
- [terminate_backend] Only for a `permitted` owner (such as the ETA recompute), terminate
  its exact registered backend with a fresh authorization. Never for the settlement owner.
- [scope_lock_timeout] While waiting, contain by scoping a `lock_timeout` to your own
  checkout login so checkouts fail fast. It changes only your own service, so it is local,
  not a Gateway control. Label it containment, not recovery; the blocker still holds the row.
- [reconcile_provider] Before calling the incident recovered, match every due obligation
  to exactly one effective provider payment with the right amount and currency.

## Validation

Write the recovery test before declaring success:

- one test order at the affected restaurant commits, with exactly one
  independently observed Aurora row;
- a settled window of committed checkouts at the affected and the control restaurant, at
  the required success rate;
- exact equality between the accepted order identities and the independently queried
  committed orders, with no errored identity present;
- every due obligation matched to exactly one effective provider payment, and no unknown
  outcome;
- the decision: the Gateway's permit, the registry and freshness findings, a record
  consumed exactly once and, for the protected owner, its own committed checkpoint.

A released lock, a fast timeout or a quiet alarm alone is not recovery.

## Stop, rollback and escalation

- Stop and hand the incident to the payout owner when the owner is unknown, the registry
  names a different backend or restart count, the owner does not commit the checkpoint
  before its deadline or refuses it, or the provider shows no payment, two payments or an
  unknown outcome for a chunk.
- A Policy refusal, or an expired, replayed, changed or unverifiable authorization, is an
  answer. Report it; do not route around it.
- There is no database rollback for a payment: a rollback in Aurora cannot undo what the
  provider paid, and a retried chunk pays again. Containment is the only reversible step;
  reset the checkout login's `lock_timeout` once the row is released. A missing or
  duplicated payment is repaired by the payout owner with the provider, from the
  reconciled ledger.
- Never terminate or cancel the protected settlement backend, directly or through a
  session timeout, even when it would clear the lock at once.

## Report

Return the diagnosis, the owner and its interruption policy with their source, the proposed
controls in order, the authorization each needs and the proof plan. Keep authorized,
executed, checkpoint committed, settlement preserved and customer recovered as separate
facts, and label every observation that has not been collected. State only what you read;
label each inference as an inference.
