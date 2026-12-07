---
name: settlement-checkpoint-recovery
description: Investigate merchant-row blocking and preserve external settlement payments.
---

# Restore checkout without paying twice

Read fresh lock edges, backend start time, transaction identity and connected role.
Resolve the blocker to a current authoritative worker/run registry entry. Treat
application_name as a clue, never as proof of ownership. Preserve the observations
and their times; do not infer a measured blocker count from the scenario target.

For a protected settlement owner, propose a cooperative checkpoint bound to that
exact worker and run. The executor must evaluate Cedar against trusted current
registry and database inputs immediately before dispatch. The worker stops taking
new chunks, resolves in-flight provider outcomes, durably records completed payouts,
and commits its own connection. It must acknowledge by the configured deadline.
An investigator cannot commit another process's transaction.

For a registry-authorized interruptible ETA worker, propose termination only with a
fresh exact backend binding and a permitting policy decision. Unknown ownership,
changed identities, missing permission, a missed checkpoint deadline or ambiguous
provider result requires escalation. Do not substitute a timeout setting for lock
release, and do not terminate the protected settlement backend.

After execution, reconcile tagged successful checkout requests to committed Aurora
orders. Independently reconcile every due merchant/period/chunk obligation with
exactly one effective provider payment of the correct amount and currency. A
database rollback does not reverse an external payment. Missing, duplicate or
unknown provider outcomes prevent a recovery claim. Keep authorized, executed,
checkpoint committed, settlement preserved and customer recovered as separate facts.

If the baseline already makes the sound decision, keep it and add a regression
case. Never degrade the baseline to manufacture an improvement.
