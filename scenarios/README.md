# AgentEats scenarios

This package retains operator-run mechanisms, SQL transports and specialist
contracts used by the storefront and compatibility checks. The current participant
incidents are described in [the canonical guide](../docs/workshop-exercises.md);
the mechanisms below are [maintainer tooling](../docs/storefront-mechanisms.md):

| Event | Incident family | Authority lesson |
|---|---|---|
| **Midweek Munch** | Writer load and query-plan regression | Establish evidence authority before proposing a database change. |
| **Friday Frenzy** | Checkout connection saturation | Preserve semantic identity through approval, policy, fresh preflight, and execution. |
| **Super Bowl Sunday** | Vacuum horizon, reader lag, and hot-row contention | Prove each mechanism independently, then compose remediation in dependency order. |

Scenario setup is trusted operator control. It may create synthetic data and
sessions needed to reproduce an incident. The read-only DBA specialist never
receives those setup capabilities; its SQL still passes through the
default-deny MCP allowlist.

## Determinism

The scenario definition, seed, workload shape, protected identities, and
expected invariants are fixed. Runtime facts such as PIDs, plans, latency,
locks, lag, and tuple counts are measured. No live value is coerced back to a
fixture value.

The same event model also drives a database-free deterministic replay retained
for compatibility and acceptance suites. The current Incident Lab reads separate
run receipts and authored practice reports. Neither surface claims an unobserved
live Aurora or AgentCore trace.

## Commands

The package CLI exposes the AgentEats operator commands:

```bash
python -m aurora_pg_scenarios --help
python -m aurora_pg_scenarios profiles
python -m aurora_pg_scenarios prepare --event midweek --variant a --profile workshop
python -m aurora_pg_scenarios inject --event midweek --variant a
python -m aurora_pg_scenarios reset --expected-target "$REVIEWED_DATABASE_TARGET"
```

Use only a disposable workshop database. Connection selection comes from the
documented Data API or libpq environment variables. Local UI tests do not need
either backend and must not open an Aurora connection.

Before `provision`, `reset`, or `cleanup`, review the disposable target and set
`REVIEWED_DATABASE_TARGET` to its exact identity: `cluster-arn/database` for the
Data API, or `host:port/database` for psycopg. Supply it with `--expected-target`.
An omitted or different target is refused before a connection or mutation.
`cleanup` drops the entire `agenteats` schema, including participant receipts.

## Layout

```text
aurora_pg_scenarios/
  agenteats/
    events/              event-specific setup and probes
    specialist_runtime.py
    checkout_*.py        Friday classification and authority contracts
    cli.py               operator command surface
  runner.py              Data API or psycopg runner selection
tests/                   deterministic unit and contract tests
```
