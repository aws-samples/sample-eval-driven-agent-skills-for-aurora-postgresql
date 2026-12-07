# 01 · Midweek Munch

Follow **Workshop Studio → Midweek Munch** alongside the [shared learning loop](eval-loop.md).
Outside an event, follow the [participant exercises](../../docs/workshop-exercises.md).
Keep the incident active through the comparison, then operate and verify the repair.
The lab ID is `midweek`; every command takes it.

## Scenario card

- **Customer:** Maya R, Lower East Side. Omar F (Bed-Stuy) and Alex K (Chelsea) are hit too.
- **Symptom:** Maya's lunch order fails at checkout after Wednesday's application release. Omar and Alex hit the same failure in other neighborhoods, and Aurora still has spare capacity.
- **What's going on:**
  - The application release added a redundant session-level `SET` that RDS Proxy already applies to every connection.
  - A connection that runs it is pinned: tied to one session, so the proxy cannot share it with anyone else.
  - Pinned connections use up the proxy's shared connection budget. The menu app service takes it, and the checkout service starves: its HikariCP connection pool times out waiting for a connection.
- **The tempting fix:** Growing the connection pools or restarting the services. More connections do not remove the setting, and a restart can bring it back.
- **Your path:**
  1. **Customer impact:** Start traffic, place Maya's order, Start incident
  2. **Write skill:** Write steps 2 and 3 of the Execution sequence, and the Validation
  3. **Evaluate:** Compare the agent without and with your skill
  4. **Prove recovery:** Write and submit your recovery check
  5. **Operate:** Fix both services, recycle, restart, then Finish and reconcile
  6. **Return to customer:** Answer Maya and download your testing kit
- **Done when:**
  - A fresh order commits, and the fix survives a restart of both services.
  - Every accepted order in the recovery window matches exactly one committed Aurora row.
  - Your recovery check passes regression, and Finish and reconcile reads RECOVERED (15 of 15 checks).
- **Time box:** 35 minutes
- **Blast radius:** Low, and reversible. The repair changes configuration and recycles connections (closes and reopens them). Bigger pools or a restart only cost time.
- **Carries over:** Nothing yet, this is the first lab. Your fix stays deployed for Friday and Sunday.

## In this folder

| File | What it is |
|---|---|
| [eval-loop.md](eval-loop.md) | The current seven-task eval guide inside the six notebook stages. |
| `eval/` | Authored-file starters and retained recommendations with source fingerprints. |
| [runbook.md](runbook.md) | The RDS Proxy session-pinning runbook. You turn it into two skill sections. |
| [SKILL.scaffold.md](SKILL.scaffold.md) | The skill `init midweek` copies to your folder. Pre-flight and authorization, and Stop, rollback and escalation, arrive prefilled. |
| [lab.json](lab.json) | The lab manifest that `lint midweek` checks your skill against. |
| [evaluator-starter.py](evaluator-starter.py) | The recovery check `init midweek` copies. It fails on purpose. |
| [inspect.sql](inspect.sql), [inspect-backends.sql](inspect-backends.sql) | Read-only queries: `psql midweek --inspect` runs `inspect.sql`; `inspect-backends.sql` is the optional advanced exercise's solution. |
| [psqlrc](psqlrc) | The shortcuts `scripts/workshop.py psql midweek` loads into a read-only psql session (`:help` lists them). |
| [live-operations.md](live-operations.md) | Every live Midweek command, in order. |
| [behind-the-incident.md](behind-the-incident.md) | How this lab builds its incident, with the code it runs, how the run proves the incident, how the repair works, how Finish proves the recovery, and tips for staging a fault like it. |
| `reference/` | The solution skill and recovery check, hidden from the Explorer. `solution midweek` applies the solution skill and recovery check after saving your files. |
| [actions.json](actions.json) | The Incident Lab's cards for this lab: each button's command, result line, reason and sourced Go deeper. Hidden from the Explorer, because some of it opens only after your own attempt. |

## Your files

`my-work/01-midweek-munch/`: `SKILL.md`, `evaluator.py`, `worksheet.md`, `expected-behavior.json`,
`rubric.json`, `grader.py`, `calibration-labels.json` and `response-grades.json`.
Immutable `eval-*.json` attempts retain captures, calibration, freezes, comparison and decision.
`eval-loop.json` is the latest view. Separate live operations keep `live/` and `live-receipt.json`.

## The six tasks

1. **Customer impact.** Start the incident: in the Incident Lab, select **Start traffic**,
   **Place Maya's order** and **Start incident**. The app then tries Maya's order again by
   itself, which fails during the incident, and captures it; compare Your run with the
   illustrated During story. The optional storefront uses a separate commerce path.
2. **Write skill.** `init midweek`, then write steps 2 and 3 of the **Execution sequence** and
   the **Validation** section from the runbook (step 1 arrives written, as a worked example),
   then `lint midweek`. Freeze your rubric line before any answer exists.
3. **Evaluate.** Keep that run active and use `live midweek inspect` before **Run live
   comparison**; start/inject only if the run has not begun. In AgentEats, select **Use my
   SKILL.md**, then **Run live comparison**, and fill the grader's TODO while it runs.
4. **Prove recovery.** Fill the three TODOs of `recovered(evidence)` in `evaluator.py`, then
   `check midweek`, `submit midweek`.
5. **Operate.** `live midweek configure --services both`, `recycle`, `restart`, `checkout` and
   `finish`, then `stop`. [live-operations.md](live-operations.md) gives each command's options
   and output.
6. **Return to customer.** The Answer card shows your receipt. The Notes box (`worksheet.md`) is optional.

Run each command from `/workshop` as `.venv/bin/python scripts/workshop.py <command>`.

**Stuck?** To start over, select **Reset Midweek** in the lab's title row, then **Reset the run** (or run `live midweek stop`).
`reference/` holds the solution skill and recovery check, and a facilitator can help.

**Checkpoint.** `status midweek` prints `Live run midweek-... finished: RECOVERED. Its receipt is
live-receipt.json.` If the run is not finished, run `status midweek` and follow it. For an active run, do
the next action it prints before the deadline it gives. If it says the state cannot be read,
run `live midweek inspect`. If the deadline has passed or the run expired, follow its reset
instruction. For `finished: NOT PROVEN`, keep the receipt and read the failed checks. For
`finished: RECOVERED`, continue to **Return to customer**.
Carry over: your fix stays deployed, and Maya's checkout proof becomes the starting point for
Friday's.

Follow [eval-loop.md](eval-loop.md) for the `loop` commands behind Write skill and Evaluate.
