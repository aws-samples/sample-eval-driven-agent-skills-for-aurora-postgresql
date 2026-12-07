# 02 · Friday Frenzy

Follow **Workshop Studio → Friday Frenzy** beside this folder.
Outside an event, follow the [participant exercises](../../docs/workshop-exercises.md).
The lab ID is `friday`; every command takes it.

## Scenario card

- **Customer:** Omar F, Bed-Stuy, ordering from Red Hook Wings. Alex K (Chelsea) hits the same wall.
- **Symptom:** Omar's order spins for about 25 seconds, then times out. Maya R orders from Canal Dumpling and succeeds, so it looks random until you group the failures by restaurant.
- **What's going on:**
  - The weekly payout job (`payout-job:weekly`) holds Red Hook Wings' row in an open transaction while its payment provider stalls.
  - Every checkout for that restaurant waits on that row lock (`Lock:Transactionid`). CPU stays low and connection counts look healthy.
  - A payout the provider has already sent cannot be taken back.
- **The tempting fix:** Terminating the payout job to free the lock. A rollback cannot undo a payment already sent, so its retry can pay the merchant twice.
- **Your path:**
  1. **Customer impact:** Start traffic, place Omar's order, Start incident
  2. **Write skill:** Write the checkpoint step of the Execution sequence
  3. **Evaluate:** Compare the agent without and with your skill
  4. **Prove recovery:** Amend your recovery check, then submit it
  5. **Operate:** Ask the owner to checkpoint, then Finish and reconcile
  6. **Return to customer:** Answer Omar and download your testing kit
- **Done when:**
  - A fresh order at Red Hook Wings commits.
  - The payout job's owner committed a checkpoint, and every due payout matches exactly one provider payment.
  - Your recovery check passes regression, and Finish and reconcile reads RECOVERED (14 of 14 checks).
- **Time box:** 20 minutes
- **Blast radius:** High, and not reversible outside Aurora. Terminating the job can pay the merchant twice when it retries, and a database rollback cannot recall a payout.
- **Carries over:** Midweek's fix stays deployed. The checkout proof now has to hold for one restaurant, and Omar's ownership checks carry into Sunday.

## In this folder

| File | What it is |
|---|---|
| [runbook.md](runbook.md) | The settlement lock checkpoint runbook. You turn it into one written skill step. |
| [SKILL.scaffold.md](SKILL.scaffold.md) | The skill `init friday` copies to your folder. Every section arrives prefilled except the checkpoint step of the Execution sequence. |
| [lab.json](lab.json) | The lab manifest that `lint friday` checks your skill against. |
| [evaluator-starter.py](evaluator-starter.py) | The recovery check `init friday` copies. It fails on purpose until you amend its protected-owner clause. |
| [inspect.sql](inspect.sql) | The read-only queries `psql friday --inspect` runs. |
| [psqlrc](psqlrc) | The shortcuts `scripts/workshop.py psql friday` loads into a read-only psql session (`:help` lists them). |
| [live-operations.md](live-operations.md) | Every live Friday command, in order, with the advanced ETA track. |
| [behind-the-incident.md](behind-the-incident.md) | How this lab builds its incident, with the code it runs, how the run proves the incident, how the repair works, how Finish proves the recovery, and tips for staging a fault like it. |
| `reference/` | The solution skill and recovery check, hidden from the Explorer. `solution friday` applies the solution skill and recovery check after saving your files. |
| [actions.json](actions.json) | The Incident Lab's cards for this lab: each button's command, result line, reason and sourced Go deeper. Hidden from the Explorer, because some of it opens only after your own attempt. |

## Your files

`my-work/02-friday-frenzy/`: `SKILL.md`, `evaluator.py` and `worksheet.md`, then your check
results, freezes, reports, `live/` runs and `live-receipt.json`.

## The six tasks

1. **Customer impact.** Start the incident: in the Incident Lab, select **Start traffic**,
   **Place Omar's order** at Red Hook Wings and **Start incident**. The app then tries Omar's order
   again by itself, which times out after about 25 seconds, and captures it; compare Your run with
   the illustrated During story. The optional
   storefront uses a separate commerce path.
2. **Write skill.** `init friday`, write the `[request_checkpoint]` step in the
   **Execution sequence** from the runbook's Supported actions, then `lint friday`.
3. **Evaluate.** Keep that run active and use `live friday inspect` before **Run live
   comparison**; start/inject only if the run has not begun. In AgentEats, select **Use my
   SKILL.md**, then **Run live comparison**.
4. **Prove recovery.** Amend the `protected` clause of `recovered(evidence)` in `evaluator.py`, then `check friday`,
   `submit friday`.
5. **Operate.** `live friday terminate --owner settlement`, which Policy refuses, then
   `checkpoint`, `checkout` and `finish`, then `stop`. [live-operations.md](live-operations.md)
   gives each command's options and output.
6. **Return to customer.** The Answer card shows your receipt. The Notes box (`worksheet.md`) is optional.

Run each command from `/workshop` as `.venv/bin/python scripts/workshop.py <command>`.

**Stuck?** To start over, select **Reset Friday** in the lab's title row, then **Reset the run** (or run `live friday stop`).
`reference/` holds the solution skill and recovery check, and a facilitator can help.

**Checkpoint.** `status friday` prints `Live run friday-... finished: RECOVERED. Its receipt is
live-receipt.json.` If the run is not finished, run `status friday` and follow it. For an active run, do
the next action it prints before the deadline it gives. If it says the state cannot be read,
run `live friday inspect`. If the deadline has passed or the run expired, follow its reset
instruction. For `finished: NOT PROVEN`, keep the receipt and read the failed checks. For
`finished: RECOVERED`, continue to **Return to customer**.
Carry over: Omar's checkout proof and the ownership checks go into Sunday, where the question is
whether the kitchen received each order.

Follow [eval-loop.md](eval-loop.md) for the shared learning loop. `eval/` holds its authored starters; `reference/` also includes the solution grader.
