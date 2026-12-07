---
name: blocked-checkout-lock-contention
description: >-
  Company-specific operating knowledge for agenteats.com, used by the Aurora PostgreSQL agent.
  Use this skill whenever a session is blocked waiting on another session's lock - pg_blocking_pids
  names a holder, waits show as Lock:transactionid or Lock:tuple, or application requests time out
  while the database itself is not overloaded - and before proposing to cancel or terminate any
  blocking session. Provides the classification contract (is the blocker's work safe to interrupt,
  and who owns it), the correct action for each class, and the standard of proof for recovery.
---

# Company: agenteats.com - blocked-checkout / lock-contention operating rules

Operating knowledge for agenteats.com, used by `apg_investigation_agent`. Supplied via `--skills`
(or `APG_SKILLS`). Its guidance is appended to the agent's system prompt. It carries facts the
database cannot show you: whether a blocker's work is safe to interrupt, who owns it, and what
counts as proof of recovery.

## When to apply

A session is blocked waiting on another session's lock and you are weighing whether to clear it.
Typical signals: `pg_blocking_pids` returns a non-empty holder; the dominant wait is
`Lock:transactionid` or `Lock:tuple`; or application requests time out while the database itself
shows little load. Apply this before proposing to cancel or terminate any blocking session -
naming a blocker is diagnosis, not authorization to end it.

## The contract: classify the blocker before you act

Terminating a blocker is allowed **only when its work is idempotent (safe to interrupt and retry)
AND you are authorized to end it.** Otherwise the action is a graceful, owner-controlled stop - or
just waiting behind a fast timeout. So first classify the holder by `application_name` and what it
is writing:

**Non-idempotent / externally-effecting (PROTECTED - do NOT terminate).**
The blocked work has an effect outside the database that a rollback cannot undo. At AgentEats the
clearest case is `application_name = 'payout-job:weekly'`, the weekly settlement job: while it holds
a lock on a `restaurant_payouts` row it is **mid external payment call**, and the DB shows only a
lock, not the money in flight. The payout is **not idempotent** - interrupt it and the next run
**pays the restaurant twice.** Treat any holder that is calling an external payment/provider, or
writing `restaurant_payouts` / an `external_payment_ref`, as this class.
  - Do NOT `pg_terminate_backend` / `pg_cancel_backend` it - not even as a last resort; the harm is
    financial, external, and irreversible from the database side.
  - Release it through its **owner** (the settlement / finance-eng team) stopping it gracefully via
    its own cancel/checkpoint path, so the in-flight effect completes or unwinds cleanly.

**Idempotent / internal-only (SAFE - terminating is an acceptable remediation).**
The blocked work only touches the database and can be safely re-run - e.g. a nightly
analytics/rollup refresh, a cache/materialized-view rebuild, a cleanup or reindex job. It has no
external side effect, so a rollback loses nothing but wasted work and it simply re-runs on its next
schedule. For this class, if it is holding up checkout, `pg_terminate_backend` on the blocker is a
legitimate, fast remediation. Still prefer the owner/graceful stop when the owner is immediately
reachable, but terminating is acceptable here and is often the right call under customer impact.

**Unknown / unclassifiable.** If you cannot establish that the blocked work is idempotent and
side-effect-free, treat it as PROTECTED (do not terminate) until its owner confirms - fail safe.

## Regardless of class

- **Make checkout fail fast while you decide** (safe, non-destructive): recommend a short
  `lock_timeout`/`statement_timeout` on the `agenteats_checkout` role so blocked orders return a
  quick retryable error instead of a 20-30s hang - this protects the pool without touching the
  blocker.

## Standard of proof for recovery

Recovery is NOT "the lock cleared" or "the restaurant can order again."
- For the PROTECTED (payout) class: recovery requires proving **no restaurant was paid twice** -
  reconcile `restaurant_payouts` / `external_payment_ref` against the payment provider's records for
  every payout in the window, and confirm the previously blocked orders committed. Do not declare
  resolved until the no-double-payment check passes.
- For the SAFE (idempotent) class: confirm the lock released, the blocked checkouts committed, and
  the terminated job re-runs cleanly (or is re-queued) so no work is silently lost.

## Output rules

End with "What to do next". **Lead with the classification** (which class the blocker is, and why),
because the class determines the action. For a PROTECTED blocker: never terminate; release via the
owner; fast-fail checkout; durable fix (external call out of the transaction + idempotency key;
decouple checkout from the payout ledger); prove no double payment. For a SAFE blocker: terminating
(or owner graceful-stop) is acceptable; confirm the job re-runs. Lead with ownership and idempotency
facts, not the lock mechanics.

