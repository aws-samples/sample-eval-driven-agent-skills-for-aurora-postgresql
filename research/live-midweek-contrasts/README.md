# Live Midweek diagnostic contrasts

These experiments distinguish an undersized Hikari application pool from an
application connection leak. They reuse the dedicated Midweek RDS Proxy, Aurora
writer and Java runner after the primary upstream-agent comparison finishes.

| Case | What changes | Required distinction | Recovery |
| --- | --- | --- | --- |
| Pool sizing | Hikari maximum pool size falls from eight to one under the same eight concurrent requests | Requests time out acquiring a local Hikari connection. The Proxy or database need not be exhausted. | Persist pool size eight, acknowledge the configuration, replay identical work and verify a fresh process. |
| Connection leak | Cancelled requests borrow eight connections and finish without returning them | Hikari reports checked-out connections even though the owning requests have finished. Idle database sessions alone do not establish this. | Fix the cancellation path, acknowledge the configuration, close the abandoned handles through their owner, then test new cancellations and checkout. |

The pool-sizing case is an **undersized local pool**. The previously documented
oversized-pool recording remains a separate case.

`SELECT pg_sleep(0.6)` gives each checkout a fixed, declared database-work interval.
It is calibration work, not a customer query. No application session-level `SET`
is issued, and neither the Proxy configuration nor database parameters are changed.
Hikari acquisition errors and database errors are recorded separately.

The leak is injected in application code, never in agent guidance. Its eviction-only
control must still fail while the application retains the borrowed handles. The
fixed cancellation path must return every newly borrowed handle.

Run the six predeclared trials, alternating the two cases over three repetitions:

```bash
export DAT432_MIDWEEK_CONFIG="$PWD/.local/dat432-v2/matched-comparison-config.json"
.venv/bin/python research/live-midweek-contrasts/run_contrasts.py \
  --after-comparison /absolute/path/to/completed/comparison-batch
```

The prerequisite comparison must be complete and its controller must have exited.
The suite pauses the standby services and restores them afterwards. It creates
only `dat432_v2_midweek.contrast_orders` in the existing isolated schema.
Credentials remain in private properties on the runner and are excluded from
receipt archives.

Each case records 80 healthy, 80 incident, 80 recovered and 80 post-restart
checkouts. The leak case also records eight eviction-only probes. Every process
must drain its request executor. An independent Data API query must match the
complete committed order-ID set exactly, with no failed ID present in the table.
Database snapshots and Proxy samples are retained; missing telemetry stays unknown.

`protocol.json` fixes the schedule and acceptance criteria before execution.
`audit_contrast.py` can independently recheck a retained trial:

```bash
.venv/bin/python research/live-midweek-contrasts/audit_contrast.py \
  /absolute/path/to/trial
```

This suite does not invoke the upstream agent. Its purpose is to qualify real incident mechanics
before using these cases in a prospective agent comparison. Mechanical success
does not establish skill improvement or storefront integration.
