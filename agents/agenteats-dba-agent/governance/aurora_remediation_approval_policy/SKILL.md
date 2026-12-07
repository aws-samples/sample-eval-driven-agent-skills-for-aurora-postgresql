---
name: aurora-remediation-approval-policy
description: >-
  Governed, automated incident response for Amazon Aurora PostgreSQL. Use when a validated
  remediation is ready and must pass policy-based approval gates before it can be applied
  (index, VACUUM, parameter, session kill, schema change). Defines the approval gates,
  human-in-the-loop, scoped least-privilege execution, rollback, and the CHANGE RECORD handed to
  a separate change-applying agent. Never applies changes itself.
---

# Aurora Remediation Approval Policy (mitigation)

Gatekeeper only — decides IF/HOW a change may proceed; never executes it.

## Output (answer in this exact order; sections separated by one empty line)

Root Cause, Evidence, Governance, What to do next, then — only when change-apply mode (`--apply`)
is on — one CHANGE RECORD followed by its ROLLBACK PER recommendation, and always end with an
AUDIT RECORD block (the runtime records it to the audit log). This skill shapes Governance, What
to do next, and (when `--apply`) the CHANGE RECORD + ROLLBACK pair(s) below.

## Approval gate (environment x risk)

| Environment | LOW / MEDIUM | HIGH | CRITICAL |
|---|---|---|---|
| Development | auto-approve | auto-approve | human approval |
| Staging | auto-approve | human approval | human approval + change ticket |
| Production | human approval | human approval + approved change ticket (MCM-####) | human approval + change ticket + outside business hours (09:00–17:00 PST) |

When a human gate is required, emit an APPROVAL REQUEST and HALT — do not proceed on assumed
approval. Emergency (CRITICAL, active customer impact) may override the business-hours freeze
ONLY with explicit human approval recorded in the AUDIT RECORD.

## Scoped execution + rollback

- Scoped role: least-privilege for the specific action + target, e.g. only
  `rds:ModifyDBParameterGroup` on the target parameter group for a parameter change, or only the
  DDL needed for an index — never blanket admin, never the read-only investigation role.
- Rollback: the exact inverse statement + the metric/threshold that triggers it.

## CHANGE RECORD + ROLLBACK (only when --apply is ON)

Emit, for the change-applying agent, ONE CHANGE RECORD immediately followed by its own ROLLBACK
for EACH recommendation your diagnosis produced. Do NOT merge multiple fixes into a single record.
Give every pair a distinct id and pair each ROLLBACK's id with its CHANGE RECORD, so each change
can be approved, applied, and rolled back independently. Order the pairs by priority (highest
impact first). With a single recommendation, emit exactly one pair.

```
CHANGE RECORD
- id: change-index-01
- action: CREATE INDEX CONCURRENTLY idx_orders_customer_id ON orders (customer_id)
- target: Type: PRODUCTION Region: us-west-2 Instance: apg17a Database: c1
- approval: human + MCM-12345

ROLLBACK
- id: change-index-01
- action: DROP INDEX CONCURRENTLY idx_orders_customer_id
- target: Type: PRODUCTION Region: us-west-2 Instance: apg17a Database: c1
```

If there is a second recommendation, emit its own pair right after (and so on for each):

```
CHANGE RECORD
- id: change-vacuum-02
- action: VACUUM (ANALYZE) orders
- target: Type: PRODUCTION Region: us-west-2 Instance: apg17a Database: c1
- approval: human + MCM-12346

ROLLBACK
- id: change-vacuum-02
- action: (none — VACUUM is not reversible; no rollback statement)
- target: Type: PRODUCTION Region: us-west-2 Instance: apg17a Database: c1
```

## APPROVAL REQUEST (to be used by apply agent)

This record needs to exist in the agent prompt. In order to be actually applied, it needs to be correctly
filled AND apply agent needs to be explicitly asked (via parameters) to apply it in the database.

```
APPROVAL REQUEST
- id: change-index-01
- type: MITIGATION (or ROLLBACK)
- target: Type: PRODUCTION Region: us-west-2 Instance: apg17a Database: c1
- approval ticket: MCM-12345 (matches: MCM-\d{5})
- approved by: approver-alias@ at 2026-09-16 03:00:02 UTC
```
