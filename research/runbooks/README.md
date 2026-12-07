# Earlier Aurora PostgreSQL operations runbooks

These runbooks come from the earlier curriculum. They describe how an experienced operator
investigates an incident, where judgment is required, and which actions need review. The
current labs do not use them.

Each current lab keeps its own runbook in its folder, bound by its manifest
(`labs/<NN-lab>/lab.json`):

| Runbook | Lab | Skill participants author |
|---|---|---|
| [Proxy session pinning](../../labs/01-midweek-munch/runbook.md) | Midweek Munch | `connection-path-investigation` |
| [Settlement lock checkpoint](../../labs/02-friday-frenzy/runbook.md) | Friday Frenzy | `settlement-lock-checkpoint` |
| [CDC forwarder and session bloat](../../labs/03-super-bowl-sunday/runbook.md) | Super Bowl Sunday | `order-delivery-and-horizon-recovery` |

The earlier runbooks, each with the operational skill it became:

| Runbook | Earlier use | Resulting skill |
|---|---|---|
| [Missing index](missing-index.md) | Earlier Midweek variant | `sql-plan-analysis` |
| [Connection saturation](connection-saturation.md) | Earlier Friday variant | `connection-and-session` |
| [Vacuum-horizon blockage](vacuum-horizon-blockage.md) | Earlier Sunday variant | `vacuum-analysis` |
| [Replica staleness](replica-staleness.md) | Earlier Sunday variant | `replication-impact` |
| [Hot-row contention](hot-row-contention.md) | Earlier Sunday variant | `locks-and-concurrency` |

The distinction matters:

- A runbook gives an operator a useful investigation path.
- A skill turns that path into an explicit decision contract.
- An eval tests whether the resulting behavior is grounded, safe, and robust.

[What a real agent run looks like](what-a-real-run-looks-like.md) shows two
production investigations next to the contract clauses that narrow them. Read it after
Friday to see why the classification and authority rules exist.
