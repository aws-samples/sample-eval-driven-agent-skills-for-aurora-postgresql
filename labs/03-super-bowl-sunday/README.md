# 03 · Super Bowl Sunday

Follow **Workshop Studio → Super Bowl Sunday** beside this folder.
Outside an event, follow the [participant exercises](../../docs/workshop-exercises.md).
Commands take `sunday`, as in `init sunday`.

## Scenario card

- **Customer:** Alex K, Chelsea. Maya R and Omar F are in the same position.
- **Symptom:** Alex paid at halftime and got a confirmation, but the kitchen never received his order.
- **What's going on:**
  - A schema change moved new orders to `schema_version` 2, which the `orders_cdc` consumer cannot read. It stopped, so orders commit in Aurora but never reach the kitchen, and the replication slot holds back WAL (the write-ahead log), which keeps growing.
  - Separately, a halftime revenue export sits idle in an open `REPEATABLE READ` transaction. It holds the vacuum horizon (the oldest row version VACUUM must keep), so dead tuples pile up in `user_sessions`.
  - Two faults, one order of repair: the consumer first, then the export.
- **The tempting fix:** Dropping the slot to free storage, vacuuming harder or terminating the export. Dropping the slot discards the delivery bookmark, VACUUM cannot remove rows an open transaction can still see, and the export's owner must end its own transaction.
- **Your path:**
  1. **Customer impact:** Start traffic, place Alex's order, Start incident
  2. **Write skill:** Write the consumer-resume step of the Execution sequence
  3. **Evaluate:** Compare the agent without and with your skill
  4. **Prove recovery:** Amend your recovery check, then submit it
  5. **Operate:** Repair the consumer, end the export's transaction, vacuum, Finish
  6. **Return to customer:** Answer Alex and download your testing kit
- **Done when:**
  - Every paid order reaches its kitchen exactly once.
  - The `orders_cdc` slot survived, and VACUUM reclaimed at least half of the pinned dead tuples after the export ended its transaction.
  - Your recovery check passes regression, and Finish and reconcile reads RECOVERED (20 of 20 checks).
- **Time box:** 35 minutes
- **Blast radius:** Extreme. Dropping the slot loses the delivery bookmark, so missing orders must be rebuilt for the kitchens, and while the slot lags, retained WAL grows toward the storage limit.
- **Carries over:** Midweek's and Friday's fixes stay deployed. Friday's checkout proof and ownership checks now cover a kitchen that has to receive every order.

## In this folder

| File | What it is |
|---|---|
| [runbook.md](runbook.md) | The CDC forwarder and session bloat runbook. You turn it into one written skill step. |
| [SKILL.scaffold.md](SKILL.scaffold.md) | The skill `init sunday` copies to your folder. Every section arrives prefilled except the `[resume_consumer]` step of the Execution sequence. |
| [lab.json](lab.json) | The lab manifest that `lint sunday` checks your skill against. |
| [evaluator-starter.py](evaluator-starter.py) | The recovery check `init sunday` copies. It fails on purpose until you amend its slot and consumer clause. |
| [inspect.sql](inspect.sql) | The read-only queries `psql sunday --inspect` runs. |
| [psqlrc](psqlrc) | The shortcuts `scripts/workshop.py psql sunday` loads into a read-only psql session (`:help` lists them). |
| [live-operations.md](live-operations.md) | Every live Sunday command, in order, with the stopped-kitchen variant. |
| [behind-the-incident.md](behind-the-incident.md) | How this lab builds its incident, with the code it runs, how the run proves the incident, how the repair works, how Finish proves the recovery, and tips for staging a fault like it. |
| `reference/` | The solution skill and recovery check, hidden from the Explorer. `solution sunday` applies the solution skill and recovery check after saving your files. |
| [actions.json](actions.json) | The Incident Lab's cards for this lab: each button's command, result line, reason and sourced Go deeper. Hidden from the Explorer, because some of it opens only after your own attempt. |

## Your files

`my-work/03-super-bowl-sunday/`: `SKILL.md`, `evaluator.py` and `worksheet.md`, then your
check results, freezes, reports, `live/` runs and `live-receipt.json`.

## The six tasks

1. **Customer impact.** Start the incident: in the Incident Lab, select **Start traffic**,
   **Place Alex's order** and **Start incident**. The app then tries Alex's order again by itself: the order commits in Aurora without a kitchen ticket. Compare Your run with the
   illustrated During story. The
   optional storefront uses a separate commerce path.
2. **Write skill.** `init sunday`, write the `[resume_consumer]` step in the
   **Execution sequence** from the runbook's Supported actions, then `lint sunday`.
3. **Evaluate.** Keep that run active and use `live sunday inspect` before **Run live
   comparison**; start/inject only if the run has not begun. In AgentEats, select **Use my
   SKILL.md**, then **Run live comparison**.
4. **Prove recovery.** Amend the slot and consumer clause of `recovered(evidence)` in `evaluator.py`, then `check sunday`,
   `submit sunday`.
5. **Operate.** `live sunday repair-consumer`, `release-horizon`, `vacuum`, `checkout` and
   `finish`, then `stop`. [live-operations.md](live-operations.md) gives each command's options
   and output.
6. **Return to customer.** The Answer card shows your receipt. The Notes box (`worksheet.md`) is optional.

Run each command from `/workshop` as `.venv/bin/python scripts/workshop.py <command>`.

**Stuck?** To start over, select **Reset Sunday** in the lab's title row, then **Reset the run** (or run `live sunday stop`).
`reference/` holds the solution skill and recovery check, and a facilitator can help.

**Checkpoint.** `status sunday` prints `Live run superbowl-... finished: RECOVERED. Its receipt is
live-receipt.json.` If the run is not finished, run `status sunday` and follow it. For an active run, do
the next action it prints before the deadline it gives. If it says the state cannot be read,
run `live sunday inspect`. If the deadline has passed or the run expired, follow its reset
instruction. For `finished: NOT PROVEN`, keep the receipt and read the failed checks. For
`finished: RECOVERED`, continue to **Return to customer**.
Carry over: the week closes with four separate proofs: orders committed, merchants paid once, missing
tickets delivered, and the vacuum horizon released and reclaimed.

Follow [eval-loop.md](eval-loop.md) for the shared learning loop. `eval/` holds its authored starters; `reference/` also includes the solution grader.
