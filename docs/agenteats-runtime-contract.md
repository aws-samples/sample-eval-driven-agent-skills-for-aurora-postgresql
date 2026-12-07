# AgentEats runtime contract

> Scope: the deterministic scenario tooling under `scenarios/` and its Aurora
> configuration, retained for maintainers ([retained scenarios](storefront-mechanisms.md)). The
> participant path is the guided week in
> [the participant exercises](workshop-exercises.md); its evidence boundary is
> [the Incident Lab evidence contract](incident-lab.md).

A scenario is **proven** only if it passed against the participant runtime below. Nothing
else counts: not a local PostgreSQL, not the compatibility target, not a previous engine
minor. Thresholds in `scenarios/aurora_pg_scenarios/agenteats/` are calibrated against
this contract and are re-measured when any line of it changes.

## Two deployments, one calibration target

There are two ways this workshop reaches Aurora, and they run different engine
versions over different transports. Both are real; only one is the calibration
target.

| | Standalone and local preview | Workshop Studio event |
| --- | --- | --- |
| Provisioned by | `templates/aurora-serverless-v2.yaml` | the Workshop Studio stack (separate repository) |
| Aurora PostgreSQL | **17.10** (`EngineVersion` default; `AllowedPattern` excludes 18.x) | **18.6** |
| Instance | Aurora Serverless v2 (`db.serverless`), 0.5–4 ACU | `db.r8g.large` in the inspected event template |
| Transport | RDS Data API; the reader lane runs on an in-VPC runner over psycopg2 | direct psycopg over a private VPC path |
| Region | us-east-1 | us-east-1 |
| Dataset profile | `workshop` | `workshop` |
| Generated rows | 2,598,378 (2,548,328 + 50,050 cart lines) | same generator, same seed |
| Seed | 8871 | 8871 |

Every threshold under `scenarios/aurora_pg_scenarios/agenteats/` was calibrated and
re-measured against the standalone column: 17.10 over the Data API, with the reader
lane on the in-VPC runner (`docs/evidence/friday-connection-storm-proof-2026-09-05.json` and
`docs/evidence/reader-calibration-2026-08-26.csv`). The Studio
column inherits those thresholds. Nothing in this repository proves them on 18.6 over
psycopg; the connected rehearsal in `docs/storefront-mechanisms.md` is where that
evidence has to come from, and a scenario that passes on 17.10 and fails on 18.6 is a
calibration gap, not an evaluator FAIL.

`.env.example` and the template header describe the same split: `AURORA_SQL_BACKEND=data-api`
is the standalone path, and `AURORA_SQL_BACKEND=psycopg` with `PGHOST` is the Studio path.

## PostgreSQL 18 compatibility is not a current release claim

The PostgreSQL 18 CI job exercises guarded psycopg statements against a real
PostgreSQL 18 server. It is a focused SQL grammar and transport check, not proof of
Aurora PostgreSQL 18 catalog behavior, the Workshop Studio network path, or scenario
threshold calibration. Those release claims still require the connected rehearsal
described in `docs/storefront-mechanisms.md`.

## Why 18.x is not the standalone runtime

Not compatibility. Aurora PostgreSQL 18.3 and 18.4 both exist in us-east-1 and both
support `db.serverless` and the whole `db.r8g.*` family.

The public RDS Data API region/version matrix inspected on 2026-09-20 still lists
versions 13–17, while the authoring account inventory includes 18.x clusters with
Data API enabled. The conservative 17.10 standalone default preserves the calibrated
environment; it is not evidence that 18.x cannot use Data API. The scenario runner
also supports private psycopg. Verify the exact target engine and transport before
reusing historical thresholds.

One trap worth recording: `describe-db-engine-versions` returns
`SupportsHttpEndpoint: None` even for 17.9, which demonstrably *does* support the Data
API. That field cannot answer this question. Use the documentation matrix.

## Why the instance stays small

`db.r8g.large` on the compatibility path, and 0.5–4 ACU on the participant path. Not a
cost compromise — although across ~200 isolated environments the cost difference is
large. Oversizing erases the mechanisms.

Midweek's incident is a whole-table read of 840,000 line items where about 2,100 index
probes would do. Give the instance 16 vCPU and 128 GiB of buffer cache and that scan gets
cheaper and parallelises harder, so the measured ratio shrinks toward nothing. It is the
same failure mode as the 14x cold-cache reading in an earlier warm-measurement experiment:
a number that only appears under one hardware shape is not a mechanism.

If a future scenario genuinely needs more capacity, measure `large` → `xlarge` →
`2xlarge` and take the smallest rung that reliably supports it — the same rule the row
scale follows. Do not start at `4xlarge`.

## Why 2.55M rows, correctly stated

> **The retired lane's record.** The minimum below was measured against the Midweek
> stale-statistics lane, replaced on 2026-09-04 by the missing-index lane. The row scale
> is inherited from it, because changing the seed changes the dataset fingerprint; whether
> 840,000 line items is the right population for a whole-table read is what the
> missing-index calibration measures. The argument about *why* there is headroom is
> unaffected and still governs.

The headroom above the measured minimum (1,913,708 rows produced a 254 ms analytic
statement against a 250 ms threshold) is **not** protection against shared workshop
concurrency. Workshop Studio gives every participant an isolated account and cluster, so
two hundred participants do not put two-hundred-participant load on any one Aurora
cluster.

The headroom protects against **cluster-to-cluster variance**: Serverless v2 capacity
state at the moment the lab starts, buffer cache warmth, planner estimates that differ
with ANALYZE sampling, and timing noise on a shared substrate. A mechanism that only
just clears its threshold on one idle cluster will fail to clear it on somebody else's.

## Design invariant: causally independent, not resource-isolated

Established by measurement on 2026-08-26, and it governs how every lane is written. The
worked example below is the retired Midweek stale-statistics lane; the invariant it
established is not about that lane and did not retire with it.

> Scenario mechanisms must be **causally independent**. They are **not** required to be
> resource-isolated. Shared buffer cache, CPU and I/O effects may change the measured
> *magnitude* of a symptom and must never be mistaken for causality.

What produced it: the Super Bowl vacuum lane churns 40,000 rows and vacuums a 1.4M-row
table. Run immediately afterwards, Midweek Variant B's latency ratio fell from 13-48x to
1.39-3.34x and failed its 2x floor one cycle in six. Nothing about Midweek's *cause* had
changed - the estimate error was still ~1300x and the plan still flipped - but at 0.5-4 ACU
the vacuum lane had evicted the buffer cache, and Midweek's healthy plan happened to be
more cache-sensitive than its sick one.

Two consequences, and both are load-bearing.

**For the harness.** A lane's gate must survive its neighbours. Midweek's population was
recalibrated so the healthy plan's working set stays resident; see
`scale.CART_TAIL_DIVISOR`. The interference was not hidden, and the "isolated lane"
postconditions were not weakened - they assert the absence of the other *mechanisms*, which
is a different claim from the absence of the other workloads' side effects.

**For the curriculum.** This is the reason the capstone cannot be graded on "metric X got
worse after event Y". Vacuum churn changing Midweek's timings does not mean vacuum caused
Midweek's plan regression, and an agent that concluded otherwise would be reasoning from
correlation on a cluster where everything correlates with everything. Each mechanism has to
be established from evidence specific to it: a cardinality error and a plan shape for the
regression, a `backend_xmin` and a VACUUM that reclaims nothing for the horizon, a tuple
lock resolved to a business key for the contention.

## Reader consistency, as measured

Per-trial evidence is in `docs/evidence/reader-calibration-2026-08-26.csv`: 1,360 trials on this
runtime, 2026-08-26. The findings are summarized below.

The two facts that constrain any lane built on the reader endpoint:

> Immediate read-your-writes through the reader endpoint is violated on **1,356 of 1,360**
> writes. The *duration* of that violation is 15-30ms idle, under 100ms under every warm write
> load measured, and up to 281ms under reader-side saturation - so the event is reliable and
> the magnitude is not a gate.

`aurora_replica_status().replica_lag_in_msec` is **not** a readiness condition. It understated
observed divergence 2.7x at idle and overstated it 6.9x under commit-rate load on the same
cluster within one hour. It is supporting evidence only.

Two consequences for how this runtime is treated. First, a heavy write measured on a cluster
sitting at 0.5 ACU is not a measurement: the first 400K-row update of a campaign reported
1,183ms of divergence and 15.46s of runtime, against 94.6ms and 7.1-7.8s once warm. **Measure
warm and repeated, or do not report.** Second, `db.serverless` scales back to 0.5 ACU after a
few minutes idle, so a participant's first heavy statement always runs against a scaling
cluster. That is participant-representative behaviour, but it is not reproducible enough to
gate on.

### Re-proven on the clean substrate, 2026-08-26

**The retired lane's record**: the Midweek rows in this section are the
stale-statistics lane, replaced on 2026-09-04. They are kept because the substrate
finding they came from is still true of this runtime.

Cleaning up after that calibration ran `VACUUM FULL` on `order_status_history` and compacted
it to 132MB total / 87MB heap, from 210MB *before* the calibration - it had been carrying about
78MB of accumulated bloat from earlier vacuum-lane cycles. That invalidated every threshold
calibrated against the old state, so both affected lanes were re-measured.

Looking for the cause turned up a second and larger one. `cart_items` stood at **243MB against
a provisioned 5.1MB, 47x**, growing 4MB per Midweek cycle without bound: Variant B's rush
inserts 50,000 rows, its drain deletes them, and that table has autovacuum disabled *by design*
so nothing refreshes the statistics the scenario made stale - so nothing reclaimed them either.
Variant B's known-good plan is a sequential scan of that exact relation. And the restore's
`ANALYZE` ran inside the same transaction as the drain, sampling a table still holding 50,000
dead tuples, so the planner left every reset believing `cart_items` held **25,072 rows against
a true 50,050**. A 2x baseline error in the one scenario whose subject is planner estimates.
Both fixed in `scenario_state.maintenance_statements`, which reclaims and *then* analyzes.

Results on the clean substrate.

| | |
| --- | --- |
| Midweek Variant B, 6 consecutive cycles | estimate error 1213-1226x (floor 100x); Nested Loop + index 6/6; Hash Join + seq scan 6/6; latency ratio 26.58-52.97x (floor 2x) |
| Super Bowl vacuum horizon, 3 cycles | 9/9 readiness and 8/8 postconditions each cycle; distractor refused each cycle |

Midweek B's estimate error is unchanged from the bloated measurement (1215-1231x before), which
is the point: the cause was never in doubt. Its latency floor roughly **doubled**, 13.69x to
26.58x, and its variance collapsed, because the known-good plan is no longer scanning 47x more
relation than it should. Both lanes are proven again and frozen.

A cross-check worth recording: the vacuum lane's own reader-lag readings across those three
cycles were 18ms, 17ms and 26ms, which sits inside the independently calibrated idle baseline
above (p50 14.9ms, 600-trial max 30.2ms). Its `READER_LAG_FLOOR_MS = 200` clears everything
that calibration measured except reader-side saturation, so the assertion separates as intended.

## Test rule: an absence assertion must have a demonstrated positive control

If a predicate claims mechanism X is absent, at least one test must show that predicate
**flipping** when X is actually present. An absence assertion with no positive control can
be true for the wrong reason forever, and nothing notices.

Enforced rather than documented. `tests/test_agenteats_superbowl.py` carries a table of
every absence-claiming check with a fixture that makes its mechanism present, and a
coverage test fails if a check is missing from the table *or* if the table names a check
that no longer exists.

Both halves earned their place:

* The **flip** half exists because two lanes shipped proving "the reader-staleness
  mechanism is absent" with `count(*) FROM pg_stat_replication = 0`. That view is empty on
  Aurora whether or not a reader exists, so the assertion could never become false.
* The **coverage** half exists because the fix for that bug silently *deleted* the
  assertion from one of the two lanes. The full live suite still passed 22 of 22, because
  a deleted assertion cannot fail either.

The same family, all found in this build: `xmin_age >= 0` asserting nothing; a
`sum()`-based determinism check that is shift-invariant and identical for two different
seeds; a `wrong-set` authorization mode that silently became `derived` when no distractor
existed; a statistics-collector read taken before the counters flushed; and reclamation
measured as a fraction of a relation's total dead tuples rather than of the lane's own
churn.

## Changing this contract

Any change to the participant runtime invalidates every threshold calibrated against it.
The sequence is:

1. change the template and this file together;
2. provision the `workshop` profile and verify the deterministic fingerprint;
3. re-measure the Midweek stock check: the healthy checkout p99 and the degraded p99 with
   the promo workers running, the lookup's execution time and the rows its filter removed,
   and, on the calibration path only, the same readings after
   `order_items_sku_idx` is built and again after it is dropped. Warm, three times,
   following the procedure `scale.py` records. Write them to
   `docs/evidence/midweek-missing-index-calibration-<YYYY-MM-DD>.json` and into the
   comments beside `MIN_CHECKOUT_DEGRADATION`, `MIN_DEGRADED_P99_MS` and `MIN_SPEEDUP`;
4. re-run the Friday live suite end to end;
5. confirm three consecutive cycles, and record the timings;
6. only then treat the scenarios as proven again.

Freeze after that. Chasing the newest minor is not a goal; a real blocker or a security
requirement is.
