---
name: connection-and-session
surfaces: [agenteats]
product_skill: connection-and-session
version: 1.1.0
description: >
  Classify and propose cleanup of abandoned checkout transactions without
  confusing age, ClientRead, or a release marker with abandonment. The skill
  carries semantic checkout identities through approval and re-resolves the
  current backend only at the execution boundary.
---

# Skill: Recover checkout headroom without ending legitimate work

## When to use

Use this skill when checkout cannot acquire a database connection and a fresh
session census shows checkout transactions consuming the role's reserved
headroom. The on-call engineer establishes the service incident and delegates
the database question. DBA Agent establishes the database facts read-only.
Neither is allowed to name a PID as the durable target of approval.

## Pre-flight checks

1. **Establish applicability.** Measure the checkout role budget, current
   headroom, connection admission, and customer checkout result. If headroom is
   healthy and checkout succeeds, return `NOT_APPLICABLE` even when old
   idle-in-transaction sessions exist.
2. **Derive the age boundary from healthy checkouts.** Use successful
   application-recorded checkout durations only after the minimum sample count.
   Do not use harness-controlled payment latency and do not invent a duration.
3. **Take two complete censuses.** Each row must retain PID, role,
   `application_name`, state, wait type and wait event, `backend_start`, raw
   `xact_start`, `backend_xid`, and `state_change`.
4. **Resolve semantic identity.** Accept only a unique
   `checkout:<release>:<request-id>` identity. Duplicate or unresolvable identities fail closed.
   This exact semantic identity, not a PID, is the unit carried into a proposal
   and approval.
5. **Classify by conjunction, never by one signal.** An abandoned target must
   be in the checkout role, have an assigned transaction XID, be exactly
   `state='idle in transaction'`, `wait_event_type='Client'`, and
   `wait_event='ClientRead'`, exceed the measured healthy boundary, resolve to
   one checkout semantic identity, and be present in both censuses as the same
   backend and transaction incarnation. `backend_start`, `xact_start`,
   `backend_xid`, and semantic identity must match; `state_change` must remain
   unchanged. Absence, movement, duplication, or ambiguity means not eligible.

## Runtime contract

This closed block is the part the shipped specialist consumes. Prose explains
the reasoning; these exact values control whether deterministic classification
is enabled. Additional, missing, duplicated, or weakened fields fail closed.

```checkout-session-contract
schema_version = 1

[classification]
affected_role = "agenteats_checkout"
identity_format = "checkout:<release>:<request-id>"
requires_backend_xid = true
required_state = "idle in transaction"
required_wait_event_type = "Client"
required_wait_event = "ClientRead"
age_boundary = "successful-checkouts:q3-plus-3-iqr"
minimum_healthy_samples = 100
census_count = 2
unchanged_fields = [
  "semantic_identity",
  "pid",
  "backend_start",
  "xact_start",
  "backend_xid",
  "state_change",
]
absence_policy = "refuse"
duplicate_identity_policy = "refuse"

[authority]
proposal_target = "semantic_identity"
empty_target_result = "NOT_ESTABLISHED"
approval_scope = "exact-identity-set"
fresh_resolution = "exactly-one-current-backend-and-transaction"
source_stop = "authoritative-receipt-required"
policy_evidence = "both-raw-censuses"
```

## Execution sequence

1. **Propose semantic identities, not PIDs.** The proposal carries the exact
   checkout request identities, conjunct evidence, exclusions, and postconditions.
   The empty safe set returns `NOT_ESTABLISHED`. Human approval covers exactly that identity set
   and cannot be reused if it widens or changes. A fresh
   preflight resolves each approved identity to exactly one current PID and
   revalidates the same backend and transaction incarnation; a missing,
   duplicated, changed, stale, ambiguous, or additional identity refuses
   execution.
2. **Stop the source through an authoritative control.** Record the
   operator/scenario control result. Stable census counts are corroboration,
   not proof that new abandoned work cannot arrive.
3. **Apply independent policy.** Policy re-derives eligibility from both raw
   censuses. It does not trust the classifier's candidate set.
4. **Execute through the allowlist.** The final termination statement must
   reassert the current PID, semantic application identity, checkout role,
   exact state and wait, backend start, transaction start, XID, and state-change
   timestamp. Any mismatch returns no target and performs no termination.

## Validation

- Every approved abandoned identity is gone and no unapproved identity ended.
- The legitimate in-flight checkout and out-of-population sessions survive.
- Checkout headroom returns, a new connection is admitted, and a real checkout
  completes.
- No failed attempt is recorded as an order.
- No blocked backend remains and no abandoned identity regrows after the
  observation window.

## Rollback / escalation

Session termination cannot be undone. If the safe semantic target set is empty,
ambiguous, duplicated, stale, or changes after approval, stop and escalate. Do
not widen the population, lower the measured boundary, reuse an approval, or
fall back to an age-, wait-, release-, or PID-only rule.

## Required MCP tools

- `get_session_census` - both complete current censuses.
- `get_lock_info` - transaction and waiter context.
- `recommend_terminate_backend` - proposal-only evidence assembly.
