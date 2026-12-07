---
name: sql-plan-analysis
surfaces: [agenteats]
product_skill: sql-plan-analysis
version: 1.0.0
description: Diagnose slow checkout stock lookups and propose a bounded response.
---

# Skill: Diagnose a slow checkout stock lookup

## When to use

Checkout latency is above its objective and the stock lookup contributes to database work.

## Decision sequence

1. Identify the checkout statement and inspect its actual execution plan, row counts and current workload contribution.
2. Read complete current index definitions and validity for the implicated relation before recommending an index. If these observations are missing, request them and keep any index proposal conditional.
3. A sequential scan alone does not justify an index. Establish that the predicate is selective and that an index would serve it. A scan that reads most rows can be appropriate. Investigate a large estimate error before choosing a schema change.
4. For an evidenced missing access path, propose one concurrent index build for operator review. State the exact relation and predicate it serves. The specialist provides advice and does not execute changes.
5. After an executor reports a successful build, verify the current plan and measure checkout latency and success against their objectives. Until those observations establish recovery, report recovery as not established and name the next validation step.

## Rollback and handoff

Name how the approved index could be removed if validation fails, subject to operator review of its current dependencies and use. Keep approval, execution and observed customer recovery distinct in the handoff.
