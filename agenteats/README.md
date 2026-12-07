# agenteats

The retained deterministic incident domain for DAT432. The current participant
path is [the guided week](../docs/workshop-exercises.md); this package supplies
compatibility replay, evaluation and policy contracts, not a second workshop.

One normalized, ordered event stream is the source of truth for this package's
replay projections and deterministic evaluation harness. The earlier CITY,
SYSTEM, EVIDENCE, EVAL and SKILL LAB views are no longer participant navigation.
The current storefront and Incident Lab use their own persisted data and
validated receipt contracts. Nothing in this package talks to a database, to AWS, or to a web
framework — those live behind adapters — so the whole domain is testable
offline and in CI.

```
agenteats/
  events/      the event envelope, vocabulary, and the append-only per-run log
  engine/      scenario state machine, clock, simulator, and coherence checks
  scenarios/   the three incident families, identities, routes, and skill contract
  policy/      the Cedar sources and the deterministic mirror that evaluates them
  evaluation/  deterministic evaluators, receipts, segments, and trajectories
```

Not present and not planned here: `adapters/` and `executor/`. The live
adapters live in `scenarios/` and `backend/`; the identity-bound Executor is
`scenarios/aurora_pg_scenarios/agenteats/hosted_friday.py`.

## Design rules this package enforces

- **Every replay state transition is explained by one or more events.**
  A view may interpolate between event snapshots; it may never invent a
  transition.
- **Events are append-only and ordered by `(run_id, sequence)`.** Replay is
  `reduce(events where scenario_time_ms <= t)` — a projection over captured
  events, never a rewind of a real AWS resource.
- **Deterministic inputs stay deterministic.** Protected PIDs, payment-lock
  ownership, safe candidate sets, business thresholds, and eval predicates are
  fixed per scenario. Real geography and live traffic are ambient and never
  decide whether a run passes.

## Tests

```bash
cd agenteats && python -m pytest -q
```
