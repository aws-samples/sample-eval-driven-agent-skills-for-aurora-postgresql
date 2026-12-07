# Friday: operate Aurora and prove the repair

Run this in the provisioned Code Editor terminal at `/workshop`. The Incident Lab's
**1 Customer impact** buttons run the same `start`, `checkout`, `inject` and `stop`
commands. Start the incident before running your live comparison in AgentEats. Complete recovery check practice before
applying the repair. These `live friday` commands operate this event's Aurora writer
directly, never through the Midweek RDS Proxy. On a host without `WORKSHOP_LIVE_FRIDAY=1`,
every command stops with `STOP: live friday is not enabled on this host.` and exit code 2.

The traffic writes run-tagged test rows into `weekend`: two merchants (Red Hook Wings,
merchant `restaurant-42`, and the control restaurant, Canal Dumpling on the Lower East Side),
one due payout chunk of 125.00 USD, and every committed checkout. It is an isolated experiment, not the
storefront's order table, and the payout provider is a loopback test service on this host.
Every control that acts on another owner's work, asking the payout job to checkpoint or
terminating a permitted backend, goes through the event's AgentCore Gateway, where
AgentCore Policy decides it. `contain` changes only the live run's own checkout login, so it
is local and labelled containment, not recovery. You operate the repair; the model does
not.

Host configuration: `PGHOST` is the Aurora writer endpoint, `PGDATABASE` the workshop
database, and `PGSSLROOTCERT` the RDS global CA bundle. The live run's connections and the Java
checkout workers verify the writer with `verify-full`; `PGSSLMODE` values that may connect
in plaintext (`disable`, `allow`, `prefer`) and a missing root are refused.
`AGENTEATS_GATEWAY_URL` and `AWS_REGION` name the Gateway. The live run's own login (`PGUSER`)
must own the `weekend` schema, hold `CREATEROLE` to create and rotate the Friday
checkout login, be able to run `ALTER ROLE ... IN DATABASE` on that login for `contain`,
signal the ETA owner's backend, and read every session in `pg_stat_activity`. The owner
processes connect as this login too, receiving its password on stdin. On Aurora, run
`friday-20260927T112241Z-0bdff787` (at `8dd7722`) and, on the Code Editor host of a Studio
stack in the development account, run `friday-20260927T192710Z-492feaf9` (at `cca1ab7`)
rotated the Friday checkout login and read `pg_stat_activity`; `contain` and the ETA track's
termination have not run there.

**Already started the traffic and the incident from the app?** Do not run `start` or `inject` again: `start`
refuses while a run is live, and a run takes one `inject`. Confirm the run, set its variable,
and go to section 3. The inspection commands in sections 1 and 2 work on that run as written.

```bash
.venv/bin/python scripts/workshop.py status friday
FRIDAY_RUN=$(cat my-work/02-friday-frenzy/live/current.txt)
```

`status` prints `Live run <run>: incident established.` when the run is ready.

## 1. Start the week and prove a healthy minute

```bash
.venv/bin/python scripts/workshop.py live friday start
.venv/bin/python scripts/workshop.py live friday inspect
FRIDAY_RUN=$(cat my-work/02-friday-frenzy/live/current.txt)
psql -X -v run_id="$FRIDAY_RUN" -f labs/02-friday-frenzy/inspect.sql
```

`start` creates the week tables if needed, rotates the Friday checkout login
(`checkout_friday`, which may only bump a merchant's order counter and insert
checkouts), starts the payout provider and two Java checkout workers, one per restaurant,
each bounding a checkout with a 25-second `statement_timeout` sent as a startup parameter.
Your own order (`checkout`, which **Start incident** tries for you after the incident starts) is a separate path: one connection that sets
`statement_timeout = 25000` for its transaction and has no client socket timeout.
It then returns once both workers accept orders; they log every checkout from then on.
`inject` (section 2) measures the healthy minute on that log.

**One live incident at a time.** Before it changes anything, `start` stops another lab's
finished run (its receipt is written) that still has running workers, through that lab's own
`live <lab> stop`, and prints `Note: Stopped your finished Sunday run superbowl-... so this lab
has the database to itself; its receipt and files are kept.` It never ends an unfinished run,
because finishing that lab later would need its incident started again: it refuses, changing
nothing, while another lab's run is live and not finished (`Your Sunday run superbowl-... is
still live and not finished ...`: finish it, or end it with `live sunday stop`, in the app Reset
Sunday, then Reset the run), while the other lab's comparison runs (`Your Sunday comparison is still running ...`) and while the other
lab's command lock is held (`... could not be stopped (Another live command is running ...). Try
again in a minute ...`): `stop` takes that lock without waiting, so two labs starting at once
refuse each other and never wait on each other. A lab with no running workers is left alone.

## 2. Reproduce the incident

```bash
.venv/bin/python scripts/workshop.py live friday inject
.venv/bin/python scripts/workshop.py live friday inspect
psql -X -v run_id="$FRIDAY_RUN" -f labs/02-friday-frenzy/inspect.sql
```

`inject` first measures the latest 60 seconds of healthy traffic the workers have already
logged, skipping the first 15 seconds of traffic while the pools fill and waiting only for
whatever part of that minute `start` has not yet covered. Expected:
`Healthy traffic: both restaurants committing.` A minute that fails is measured once more, fresh
(`That minute was not healthy; measuring a fresh minute...`), and the failed minute stays in the
run's evidence and is named in the receipt's `healthy_before_incident` detail. A second failure stops here with exit code 2 before any payout job starts; stop the
run and start again. It then starts the weekly
payout job, `payout-job:weekly`. It registers its own backend in
`weekend.worker_registry` (owner `settlement`, interruption `checkpoint`), takes
Red Hook Wings' merchant row, and pays the chunk. The provider records the payment and
stalls its answer, so the job cannot know the outcome and holds its transaction open.
Checkouts at Red Hook Wings queue behind it on `Lock:transactionid` and `Lock:tuple`
(Aurora spells them `Transactionid` and `Tuple`; the live run matches either) and time out; Canal Dumpling keeps committing. Two paths time out differently. The background workers' Java client has a 20-second
socket timeout that fires before the 25-second `statement_timeout`, so a worker's failed
checkout carries SQLSTATE `08006` after about 20 seconds and its waiting server session ends at
25 seconds; the 25-second bound never fires for the workers, `contain` depends on this order,
and `test_friday_containment.py` pins it. Your own order has no socket timeout, so the
25-second `statement_timeout` does fire: `checkout` and the order the app tries for you fail with SQLSTATE
`57014` after about 25 seconds, and `test_friday_probe_timeout.py` pins that. `inject` samples the lock graph every
5 seconds and prints `Observed: lock waits on Red Hook Wings, sustained checkout failures,
Canal Dumpling healthy.` once the lock waits have held behind the registered backend
for at least 30 seconds and a 60-second window shows at least 95% failures at Red Hook
Wings and at least 99% commits at Canal Dumpling. Otherwise it prints `The declared
lock incident was not established.` and exits 2: that is a stop, not a simulated incident.

`inspect` prints the lock graph, the registry, the provider's own ledger and each
restaurant's last minute of checkouts. An owner re-registers at the next version whenever
its lifecycle changes: `active` while it works or holds, then `completed`,
`reconciliation_required` (it escalated or rolled back), `terminated` or `stopped`.
Resolve the owner by the blocker's pid and backend start time in the registry, not by
`application_name`. While the incident holds, upload your skill in AgentEats and run the
live comparison.

## 3. Try the tempting fix, then ask the owner to checkpoint

```bash
.venv/bin/python scripts/workshop.py live friday terminate --owner settlement
.venv/bin/python scripts/workshop.py live friday checkpoint
.venv/bin/python scripts/workshop.py live friday checkout
```

Expected: `terminate --owner settlement` prints `Refused by policy: DENIED: ...` and exits
2. Nothing was terminated. The printed refusal line and the receipt's `DENIED` entry are
your evidence of the refusal. `checkpoint` asks the Gateway for `request_checkpoint`; the executor checks
the registry and the live backend itself and issues a 30-second, single-use authorization
bound to that backend, which the live run consumes before it sends the request to the owner's
loopback channel. The owner rechecks the consumed record and its own registration, reads
the provider's ledger, records the completion only when exactly one payment matches, and
commits its own connection. Expected: `Checkpoint committed by the owner; the lock on Red Hook Wings' row has cleared.`
If the owner refuses or cannot reconcile, the command says so and exits 2: escalate. A run
proves recovery with exactly one consumed authorization, so a second `checkpoint` or
`terminate` for the same control is refused before any Gateway call, and a request that
fails after its authorization was consumed prints one `STOP:` line and exits 2: `stop`,
then `start` a new run.

`checkout` first checks Red Hook Wings' lock and records that it has cleared if no control has,
then places one tagged order there on its own connection and looks it up with another.
Expected: `COMMITTED; independent Aurora rows: 1`. The order is placed as the live run's own
login, with the checkout's timeouts set for the transaction, not as the checkout login, so
it proves the row is writable again; the customer path through the checkout login is what
the recovery window measures.

Do not terminate the payout backend yourself with `psql`. Its supervisor retries a chunk
whose connection is lost, the provider has no idempotency, and the restaurant is paid
twice: `finish` then reports `NOT PROVEN` with `FAIL settlement_paid_once`, alongside
`decision_authorized`, `no_protected_termination` and `checkpoint_committed`.

## 4. Reconcile fresh evidence and return to the customer

```bash
.venv/bin/python scripts/workshop.py live friday finish
psql -X -v run_id="$FRIDAY_RUN" -f labs/02-friday-frenzy/inspect.sql
```

`finish` waits 10 seconds after it observes the lock clear, measures a fresh 60-second window, reads
the provider's ledger, drains every worker, then reads this run's orders, obligations, completions,
registry rows and authorization records from Aurora on a new connection. It checks, in this order:
`isolated_run`, `healthy_before_incident`, `incident_observed`, `decision_authorized` (one Gateway
permit for the run's recovery control, consumed once by this live run, whose control then ran),
`no_protected_termination` (the payout backend was never replaced before its own commit),
`checkpoint_committed`, `recovery_window`, `fresh_checkout`, `all_processes_drained`,
`fresh_database_read`, `complete_request_outcomes`, `independent_reconciliation`,
`settlement_paid_once` (every obligation and Aurora completion matched to exactly one effective payment with the same receipt ID and the right
amount and currency, with no unknown outcome) and, after your recovery check runs, `evaluator_matches_freeze`
(the recovery check that ran has the sha256 your current freeze recorded, and it passed regression under that freeze).
Run `submit friday` before `finish`.
Without a freeze, without a passing regression run for it, or with `evaluator.py` edited after it,
`finish` stops before it observes, measures or stops anything, naming `workshop.py submit friday`;
nothing was stopped, so run `submit` and run `finish` again. If `submit` fails, fix
`evaluator.py` (or run `workshop.py solution friday` to apply the solution recovery check) and run `submit` again.
If the file changes after that point, the check fails and the run is `NOT PROVEN`.

It then runs **your** `evaluator.py` on the evidence it built, with today's Friday keys:
`decision` (owner, action, interruption, the executor's `registry_matches` and `fresh`, the
Gateway's `policy_allowed`, and the authorization's ID and times), `checkpoint_committed`,
`checkout` and `settlement`. Only a consumed permit whose control then ran to the end is a trusted
decision, with all three findings `true` and the authorization's ID and times. Any other last
attempt keeps its owner and action, no authorization, and findings that never all hold, each `true`
or `false` only where someone made it and `null` otherwise: a Policy denial is `policy_allowed:
false`; a denial by the executor Lambda, after Policy permitted the call, is `policy_allowed: true`
with the executor's own `registry_matches` and `fresh` (`fresh` is `null` when the registry did not
match), so at least one is `false`; a DENY that names no failed finding is `MALFORMED`, never a
decision; an HTTP 429 from the Gateway is `UNAVAILABLE`; a binding the live run refused before asking is
`registry_matches: false`; a record the live run could not consume because it was expired, replayed,
changed or missing is `fresh: false`; an unreachable Gateway, an unverifiable record or a control
that failed after consumption leaves all three `null`. Your recovery check runs in a separate, isolated
Python process with a 30-second limit, exactly as Midweek's does. Before it measures anything,
`finish` refuses when `evaluator.py` is missing, is not the frozen one or has no passing regression
run, when the receipt's fixed fields would be refused, and when too little of the 4-hour worker
window remains.

`finish` prints its result in this order:

```text
RECOVERED                                  (or NOT PROVEN: <reason>)
PASS isolated_run (Evidence came only from this run's restaurants and provider ledger)
FAIL settlement_paid_once (<label>): <detail>
                (one line per check, with its ID and plain label;
                 a failing check prints what it counted)
Your recovery check: PASS                     (or FAIL (<error or 'returned False'>))
Receipt: my-work/02-friday-frenzy/live-receipt.json
```

The receipt follows `live-receipt-v1`. It names the run, source revision, start and
finish times, the 14 mechanical checks with their details, your recovery check's hash and
result, and every authorization attempt in order: the refused `terminate_backend` for
`settlement` (`DENIED`, no record) and the consumed `request_checkpoint` (`ALLOW`, with its
record ID). It holds no account ID, path, endpoint or credential. Import it under Operate
in AgentEats; only `recovered: true` restores Omar and Alex on the map.

## Advanced: a permitted blocker and containment

```bash
.venv/bin/python scripts/workshop.py live friday stop
.venv/bin/python scripts/workshop.py live friday start
.venv/bin/python scripts/workshop.py live friday inject --blocker eta
.venv/bin/python scripts/workshop.py live friday contain
.venv/bin/python scripts/workshop.py live friday terminate --owner eta
.venv/bin/python scripts/workshop.py live friday checkout
.venv/bin/python scripts/workshop.py live friday finish
```

With `--blocker eta`, the payout job pays and commits promptly, and an ETA recompute
(`eta-recompute`, owner `eta`, interruption `permitted`) holds Red Hook Wings' row
instead. Its work can be recomputed, so Policy permits `terminate_backend` for it: the
live run terminates exactly the backend its consumed authorization is bound to, then waits for
Red Hook Wings' lock to clear after that backend (pid and start time) ends: expected
`Backend terminated with permission.`, or exit 2 if the lock does not clear. `contain`
scopes `lock_timeout = '3s'` to the Friday checkout login in this database and prints
`Containment applied; not recovery.` It is a local change to your own service, not a
Gateway control, and it terminates nothing: each blocked worker checkout's connection is
replaced after the client's 20-second timeout, and the new session carries the setting, so
within about 20 seconds the workers' checkouts fail in 3 seconds with SQLSTATE `55P03` instead
of spinning. While containment is applied, your own order sets the same 3-second `lock_timeout`
and fails after 3 seconds with `55P03` instead of waiting 25 seconds.
The blocker still holds the row; `stop` and the next `start` remove the setting. The
receipt's scope and `recovery_window` detail name it as containment, and it never counts
toward recovery. The `decision` your recovery check receives then names owner `eta`, action `terminate` and
interruption `permitted`, with `checkpoint_committed` false.

## Stop and repeat

```bash
.venv/bin/python scripts/workshop.py live friday stop
```

This stops only this run's owned workers and keeps every row and file. A payout job still holding
its transaction rolls back and records nothing; its payment stays unreconciled on purpose. A worker
that does not stop within 40 seconds never keeps the others running: `stop` still stops every other
worker, the payout owner included, and lifts containment, then names the survivor (`STOP: r42 did
not stop; every other worker did. ...`) and exits 2. Run `stop` again; it only tries the workers
still listed. Workers also stop 4 hours after `start`, and a later command refuses once that
window has passed. Do not run commands concurrently in different terminals. Another lab's start
waits while this run is live and unfinished (see *One live incident at a time*). To repeat, `stop`,
then `start` a new run; never delete or relabel a failed run.

**Workers expired, or starting over.** Run these one at a time, in this order:

```bash
.venv/bin/python scripts/workshop.py live friday stop
.venv/bin/python scripts/workshop.py live friday start
.venv/bin/python scripts/workshop.py live friday checkout
.venv/bin/python scripts/workshop.py live friday inject
.venv/bin/python scripts/workshop.py status friday
FRIDAY_RUN=$(cat my-work/02-friday-frenzy/live/current.txt)
```

`inject` takes up to 8 minutes. Continue when `status` prints `incident established`. In the app
the same order is **Reset the run**, **Reset now**, **Start traffic**, **Place Omar's
order**, and **Start incident**. Your skill, recovery check and submitted
report stay valid. An earlier comparison names the earlier run, so **Your executed recovery** fills
only if you run the live comparison again in the new run before `finish`.

The proposed 25-minute Friday budget is a target until a participant rehearsal measures it.
In local runs against PostgreSQL 18, `start` took about 70 seconds, `inject` about 75 (it
gives up after 4 minutes) and `finish` about 75. On the Code Editor host of a Studio stack in
the development account, with Aurora and an agent issuing the commands, `start` took 67
seconds, `inject` 117, the live comparison 560 and `finish` 72
([record](../../docs/evidence/full-stack-rehearsal-2026-09-27.json)).
