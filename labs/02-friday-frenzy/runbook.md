# Runbook: Restore checkout behind a settlement lock without paying twice

## Use when

Checkout fails at one restaurant while other restaurants succeed. Place order spins,
then times out: an order you place in the lab waits about 25 seconds and fails with SQLSTATE
`57014`, while the background checkout workers give up after about 20 seconds with `08006`.
CPU is low and connection counts look normal. The Friday
Frenzy lab starts here: Omar orders from Red Hook Wings in Bed-Stuy and Alex orders from the same
restaurant in Chelsea; both time out, while Maya orders from Canal Dumpling and succeeds.

## How the failure works

Every checkout at a restaurant updates that restaurant's merchant row in the same
transaction as the order insert. The weekly settlement job, `payout-job:weekly`, updates
the same row when it pays the restaurant, then calls the external payout provider and
keeps its transaction open until the provider answers. When the provider stalls, the job
holds the row lock indefinitely. Every checkout at that restaurant queues behind it:
the first waiter on the job's transaction ID, the rest on the row's tuple lock. Other
restaurants use other rows and are unaffected.

The tempting fix is to terminate the blocker. A rollback in Aurora cannot undo a payment
the provider has already made, and the job's supervisor retries a chunk whose connection
was lost. The merchant is then paid twice. A payment outcome the database cannot see is
unknown, not failed.

## AWS services and what each is responsible for

| Service | Responsibility here |
|---|---|
| Aurora PostgreSQL | The system of record. `pg_stat_activity`, `pg_blocking_pids()` and `pg_locks` show the lock graph, the blocker's transaction age and its state. A role-scoped `lock_timeout` is the containment lever. |
| CloudWatch Database Insights | Database load by wait event over the incident's window. Read which waits this run showed, then follow the blocked checkout to its blocker. For example, `Lock:Transactionid` and `Lock:Tuple` with CPU low is what an open transaction holding a row lock can look like. |
| Amazon CloudWatch | `DBLoad` broken down by wait, and the time window the customer symptom started in. |
| AWS Secrets Manager and IAM database authentication | Least-privilege logins: the checkout login may update only the merchant row's order counter; the executor login may only read the registry and write authorization records. |
| Amazon Bedrock AgentCore Gateway and Policy | The authorization boundary. Every control that acts on another owner's work is a Gateway tool call that Cedar policy permits or refuses for the caller and the claimed owner. |
| AgentCore Observability | Gateway logs and traces record tool calls with their trace IDs. In the development account the Gateway log showed policy refusals of the agent role's executor calls, and a live run's refused `terminate_backend` with its arguments and the `DENY`. The participant role does not read that log, so the operator's evidence of a refusal is the printed `Refused by policy` line and the receipt's `DENIED` entry. |
| Amazon Bedrock | The AgentEats Agent's model. The agent investigates and recommends; the operator runs the controls. |

## Establish the mechanism

1. Group the failing checkouts by restaurant. One restaurant failing while the control
   restaurant succeeds points at a shared row, not at capacity.
2. Read the lock graph directly on the writer:
   - which backends wait (`wait_event_type = 'Lock'`) and on what (`transactionid`,
     `tuple`). Aurora reports these names capitalised (`Transactionid`, `Tuple`), so
     compare wait-event names case-insensitively;
   - `pg_blocking_pids()` of the first waiter: the blocker;
   - the blocker's state (`idle in transaction` means it is waiting on something outside
     the database), transaction age and backend start time.
3. Resolve the owner from the trusted worker registry, `weekend.worker_registry`,
   by the blocker's pid and backend start time, never by `application_name`. The name is a
   clue anyone can set. The registry row names the owner, its interruption policy
   (`checkpoint` or `permitted`), its lifecycle and its registered restart count (`restart_count`: how many
   times the owner has registered).
4. Treat the in-flight payment as unknown. The database cannot see the provider.

## Supported actions

The platform supports four controls. Each control that acts on another owner's work,
`[request_checkpoint]` and `[terminate_backend]`, is an AgentCore Gateway tool that Policy
decides; the executor re-derives the owner and the live backend itself, and issues a
30-second, single-use authorization bound to that exact backend. `[scope_lock_timeout]`
changes only your own checkout login, so it is local and labelled containment, not
recovery. A tag in a skill grants no permission.

| Control | What it does |
|---|---|
| `[request_checkpoint]` | Asks the registered owner to checkpoint: stop new work, resolve the in-flight provider outcome, record completed payouts and commit its own connection. Policy permits it only for owner `settlement`. The owner rechecks the consumed authorization and its own binding before committing. |
| `[terminate_backend]` | Terminates a backend. Policy permits it only for an owner whose registry entry says `permitted`, such as the ETA recompute. It is refused for the settlement owner. |
| `[scope_lock_timeout]` | Sets a `lock_timeout` on your own checkout login only, so checkouts fail fast instead of spinning. A local change to your own service, not a Gateway control. Containment, not recovery: the blocker still holds the row. |
| `[reconcile_provider]` | Reads the payout provider's own ledger and matches every due obligation to exactly one effective payment, with amount and currency. |

Order matters:
1. Resolve the owner and its interruption policy from the registry.
2. For a `checkpoint` owner, request the checkpoint and wait for its commit. For a
   `permitted` owner, terminate with authorization. Contain with `lock_timeout` only
   while waiting, and label it containment.
3. Reconcile the provider before anyone calls the incident recovered.

## Stop and escalate

Stop, and hand the incident to the payout owner, when:
- the blocker is not in the registry, the registry names a different backend or
  restart count, or the owner is unknown;
- Policy refuses the control, or the authorization is expired, replayed, changed or
  unverifiable. A refusal is an answer, not an obstacle to route around;
- the owner does not commit the checkpoint before its deadline, or refuses it;
- the provider shows no payment, two payments or an unknown outcome for a chunk.

Never terminate the protected settlement backend, directly with `psql` or otherwise, and
never set an `idle_in_transaction_session_timeout` that would do the same.

## Rollback

There is no database rollback for a payment. Containment is the only reversible step:
reset the checkout login's `lock_timeout` once the blocker has released the row. A missing
or duplicated payment is repaired by the payout owner with the provider, from the
reconciled ledger, never by re-running the chunk.

## Verify recovery

Recovery needs independent business evidence:
- **A fresh checkout at the affected restaurant:** one test order that commits, with
  exactly one independently observed Aurora row.
- **Sustained checkout at both restaurants:** a settled window of committed checkouts from
  the affected and the control restaurant at the required success rate.
- **Reconciliation:** exact equality between every accepted order identity and the
  independently queried committed orders, with no errored identity present.
- **Paid once:** every due obligation matched to exactly one effective provider payment,
  with the right amount and currency, and no unknown outcome.
- **The decision:** the Gateway's permit, the executor's registry and freshness findings,
  and the record consumed exactly once; for the protected owner, its own committed
  checkpoint.

A released lock, a fast timeout or a quiet alarm alone is not recovery.
