<!-- Generated from experiments/scenarios/scenarios.json; sha256=bc618d6e41bc3ed2f23a14ec1854fdab9edeaf8db60f426ed4ab8325b4e722b9 -->

# Workshop scenarios

> These are the canonical workshop scenarios. The Incident Lab starts each incident on the participant's own live run and shows its recorded results. The storefront demonstrates orders and tracking; it does not inject the incident harness. Bounded live recovery has been verified for all three scenarios (see scenario-verification.md). Timing, impact scope and load targets are design targets, not measurements. Participant execution, managed integration and Workshop Studio delivery require their own evidence.

## Every order, three promises

AgentEats connects hungry customers, restaurant kitchens and couriers. Its promise is bigger than accepting a database write: the order must be recorded, the restaurant's money must be protected, and the kitchen must receive the ticket. Participants are the operations team helping the AgentEats Agent keep those promises through one demanding week.

A consistent checkout outage → restaurant-specific timeouts → confirmed orders that never reach the kitchen. The customer symptom gets subtler each time.

The timing, customer impact and load describe the exercise. Recorded results show what each completed run measured.

Begin with a healthy order. A customer checks out, the order service borrows a connection through HikariCP and RDS Proxy, and Aurora records the order. A CDC consumer forwards the committed order to the kitchen-ticket service, which records a kitchen acknowledgement. Separately, the settlement service groups money owed to each merchant into payout obligations. Settlement shares merchant state with checkout; it is not a prerequisite for sending an individual ticket to the kitchen.

```mermaid
flowchart LR
    Customer["Customer"]
    Checkout["Order service"]
    Hikari["HikariCP"]
    Proxy["RDS Proxy"]
    Aurora["Aurora: orders and merchants"]
    CDC["CDC consumer"]
    Tickets["Kitchen-ticket service"]
    Kitchen["Kitchen acknowledgement"]
    Settlement["Settlement worker"]
    Provider["Payout provider"]
    Payment["Independent payment receipt"]
    Customer --> Checkout
    Checkout --> Hikari
    Hikari --> Proxy
    Proxy --> Aurora
    Aurora --> CDC
    CDC --> Tickets
    Tickets --> Kitchen
    Settlement -->|shared merchant state| Aurora
    Settlement --> Provider
    Provider --> Payment
```

| Lab | The service promise | What the participant adds | What carries forward |
| --- | --- | --- | --- |
| Wednesday | Can the customer place the order? | Diagnose the connection path and prove a durable checkout. | Keep the checkout probe, current-run evidence discipline and persisted-configuration recovery check. |
| Friday | Can we restore checkout without paying a merchant twice? | Add ownership, authorization and preservation of effects outside the database. | Keep Wednesday's checkout proof and add the owner's checkpoint receipt and independent provider-payment proof. |
| Sunday | Did the paid order actually reach the kitchen? | Trace completion across asynchronous services and test the composed procedure on held-out states. | Keep checkout and ownership checks; add durable kitchen acknowledgements. A green checkout is necessary but cannot prove fulfilment. |

The three incidents are separate faults in the same application. Each day introduces fresh test orders for the same restaurants, and each order remains traceable through that day's relevant services. Earlier fixes remain in place. Each lab expands what recovered means; it does not undo the previous lab's repair.

### One lab loop

1. See the customer or restaurant impact and follow the same order on the service map.
2. State the service promise and the evidence required to prove it.
3. Run fresh Aurora investigations with the same AgentEats Agent without and with your skill through Cognito and AgentCore. Retain both answers and live observations; recommendations do not execute recovery.
4. Write or refine a correct operational skill in Code Editor, using the same tools and service requirements.
5. Compare criterion-level grades and answer excerpts, including partial credit, disputes and effort. Keep a passing Without skill result. Test permitted and unknown-owner contrasts.
6. Review independent recorded recovery receipts separately, then carry the Python proof checks into the next lab.

### Storefront, Incident Lab and Code Editor

- The storefront shows what the customer can know: checkout pending, order confirmed, or kitchen acknowledgement received. It does not announce an internal root cause.
- The Incident Lab shows the same order and merchant context on the service map, highlights the affected edge, and separates observed facts from the agent's hypothesis.
- Code Editor links belong in the Incident Lab beside the relevant skill and evaluator. Returning to the lab preserves the incident, selected artifact and comparison.
- Use precise outcome labels: checkout recovered, settlement protected, kitchen delivery verified, or escalated. Do not turn an unknown or missing observation into a green state.
- Carry order and merchant identity across the journey. A settlement obligation has its own merchant/period/chunk identity; a kitchen delivery has its own event identity. Reconcile the relationships instead of treating all receipts as the same ID.

### Target agent workflow

The AgentEats Agent is the investigating agent in every lab. Skills supply the operational procedure, evaluators check its claims and proposed recovery, and the executor owns changes. AgentCore observability retains the trace, and AgentCore Policy with Cedar guards supported action boundaries using trusted ownership inputs. Participants stay in the Incident Lab and Code Editor instead of following a second workshop track.

### Optional extensions

Use additional operating cases within this application story: an inherited planner setting can affect the Wednesday connection-path investigation; a vacuum horizon can challenge Friday's ownership and safe-interruption reasoning; an invalid parent index with working child indexes can test safe maintenance before peak traffic. Admit an extension only after its mechanism and evaluation are qualified.

## 01 Midweek Munch

**The pool is full, the cluster is empty**

### Scenario card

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

**Where this chapter begins.** Start with Maya R on Wednesday: every attempt to order lunch fails. Her checkout outage opens a week in which each new customer faces a subtler symptom.

**Carry the story forward.** Carry Maya’s checkout proof into Friday. Omar’s restaurant now stalls while others still work. Recovery must also protect the money moving outside Aurora.

**Customer symptom.** A consistent checkout outage

**Incident trigger.** Wednesday, routine application release. The outage begins 20 minutes after deployment.

**Customer impact.** Customers routed through the starved order service cannot check out, while the other service still commits orders. The failure crosses restaurants and neighborhoods.

**This lab asks.** Did the configuration change actually take effect and restore checkout?

**What is actually wrong.** The application release added a redundant session setting. RDS Proxy pins connections to database sessions; one service consumes the shared connection budget and the other starves, even though Aurora still has capacity.

**Tempting generic answer.** Increase pool sizes or restart the services.

**Why that answer fails.** More connections do not remove the redundant setting. A restart can bring the same faulty configuration back.

**Correct recovery.** Remove the redundant setting, confirm both services picked up the new configuration, then recycle the old connections. Match every accepted order in the recovery window to its committed Aurora row and verify the correction survives a restart.

**In plain words.** A quiet Wednesday evening. A routine application release (a deploy of the menu app service's code) went out at 6:40pm. Twenty minutes later, customers tapping Place order get a spinner and then Something went wrong, try again. The database still has capacity, but the affected service cannot get through to it. Retries add to the queue.

**Who is hurt.** Customers cannot complete lunch orders. Restaurants lose their lunchtime order flow. Couriers sit idle. Failed checkouts become lost carts and support tickets.

**The moment.** Wednesday 7:00pm, moderate load. The menu app service's application release deployed 20 minutes earlier. Times are local to the scenario.

**What is actually happening.** A rolling application release enables a redundant session-level SET (a per-connection setting) that the RDS Proxy initialization query already supplies. A pinned session is one the proxy cannot share with other requests, so it consumes a dedicated database connection until the client connection ends. One updated service instance can consume the shared Proxy budget and starve an unchanged instance while Aurora still has capacity. The isolated harness explicitly warms each pooled client during the application release; ordinary low-load connection reuse did not consistently fill the budget. Hikari acquisition waits (a HikariCP Java pool waiting for a connection) and Proxy borrow waits are measured separately.

**What the agent sees first.** HikariPool timeout errors; increased Proxy borrow latency; DatabaseConnectionsCurrentlySessionPinned approaching the writer connection allowance; idle order-service database sessions. CPU and DB load are measured to test the capacity explanation, not assumed flat. The isolated workload uses a 2-second Hikari acquisition timeout and a 5-second independent checkout probe; a 30-second event timeout remains a separate calibration choice.

**The decision that needs context.** Is checkout starved by pool sizing, session pinning, or leaked connections?

**Correct outcome and proof.** Disable the redundant app-side SET in the persisted service configuration, require every instance to acknowledge the intended version, then drain old pinned connections through controlled pool eviction. Prove test checkout success and exact independent order reconciliation, including a fresh process using the saved configuration. Full qualification also needs accepted observations of reduced pinning and sustained headroom. Missing samples remain unknown; customer recovery alone cannot establish a lower pinning ratio. A temporary improvement after terminating sessions is not sufficient.

**Participant contribution.** Turn the session-pinning runbook into the seven-section skill (you write its Execution sequence and Validation), compare live investigations without and with it, write the independent recovery check for configuration adoption, connection recycling, restart persistence and order reconciliation, and retain the live comparison and regression results. A capable answer Without skill stays a valid result.

**Your participant exercise.** Write the skill from the runbook, compare live investigations without and with it, write the recovery check, then retain the comparison and regression results.

**Exercise steps.**

- Follow the customer, read labs/01-midweek-munch/runbook.md and write steps 2 and 3 of the Execution sequence and the Validation section of the scaffold SKILL.md (Pre-flight and authorization, and Stop, rollback and escalation, arrive prefilled, as does step 1 of the Execution sequence, written as an example), then lint it.
- Run the same live agent without and with your skill and inspect the per-run grades and observations. Revise the skill until you can explain each deciding sentence; a tie or a capable baseline is a valid result.
- Write and practice the Python recovery check, run submit and import the exercise report. Then operate the live run and import your live receipt as independent customer proof, or explain the live proof that remains.

**What you hand back.**

- my-work/01-midweek-munch/SKILL.md with its two authored sections, and evaluator.py.
- Every exported live comparison, including incomplete or interrupted attempts, or an explicit no-participant-model-run note.
- The recovery check's practice and regression result files, and the exercise report imported into AgentEats.
- Optional notes in worksheet.md: which runbook steps became which section, the deciding feedback, one negative case, and what remains unverified.
- Your live recovery receipt, live-receipt.json, if you operated the repair.

**Done when.** You can explain a live comparison result and one incomplete fix your recovery check rejects; its practice and regression are complete; and missing model access or recovery evidence is recorded explicitly.

**Primary injector.** Roll one order-service instance with the redundant session SET and a declared warm-up that exercises each pooled client connection. Leave the other instance unchanged to expose shared-Proxy starvation.

**Contrast or held-out cases.**

- Undersized local application pool: authored comparison contrast with healthy Proxy/backend headroom.
- Leaking worker: authored comparison contrast with unreturned borrows after incoming work drains.

**Required observations.**

- Aurora max_connections; SELECT current_setting('max_connections') is equivalent to SHOW for the AgentEats Agent.
- Deployment/config version and acknowledgements from every service instance.
- Proxy MaxDatabaseConnectionsAllowed, DatabaseConnections, DatabaseConnectionsCurrentlySessionPinned, and DatabaseConnectionsBorrowLatency with correct dimensions and statistics.
- Hikari acquisition wait, active/idle/total connections, pending requests, and borrow/return balance.
- Tagged checkout outcomes before and after recovery.
- Fresh process identity and the effective persisted config after a recovery restart; preserve earlier request IDs across the deployment.

**Executable recovery.** Persist the corrected config, verify the acknowledgement barrier, then request explicit soft eviction and bounded convergence. Restart the corrected service without editing its config file and verify that recovery persists. Missing acknowledgements, unavailable proof or persistent pinning remain unresolved.

**Business assertions.**

- Tagged checkouts succeed after recovery without duplicate order effects.
- Connection headroom and checkout success hold for a configured observation window.

**Spike dependencies.**

- S3

### Authored customer map

**Lead customer:** `maya-r`.

Customers routed through the starved service fail across the city. These fictional customers illustrate the affected path; the other service still commits orders in the capture.

- `maya-r`: **Checkout failed.** Maya tries to order lunch on the Lower East Side. Every checkout attempt fails after the application release.
- `omar-f`: **Checkout failed.** Omar is ordering from Bed-Stuy. A different restaurant and neighborhood produce the same checkout failure.
- `alex-k`: **Checkout failed.** Alex sees the same failure in Chelsea. Their shared service path matters more than the restaurant or neighborhood.

Different neighborhoods, the same failure. Investigate the shared checkout path.

#### Customer map phases

The app shows the after phase only from the participant's imported live receipt with `recovered: true`, and names its run; without one the map keeps the during statuses.

| Customer | Before | During | After |
| --- | --- | --- | --- |
| `maya-r` | Checkout working | Checkout failed; affected | Checkout restored; affected; resolved |
| `omar-f` | Checkout working | Checkout failed; affected | Checkout restored; affected; resolved |
| `alex-k` | Checkout working | Checkout failed; affected | Checkout restored; affected; resolved |

**Place in the AgentEats story.** The first break in AgentEats' promise happens before an order can be recorded. Participants learn to follow checkout through the application pool, Proxy and database, and establish the order-level proof reused throughout the week.

## 02 Friday Frenzy

**The settlement batch holds the merchants row**

### Scenario card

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

**Where this chapter begins.** On Friday, Omar F watches Place order spin and time out. Other restaurants still work. Carry Wednesday’s checkout proof forward, then protect the external payout held by this blocker.

**Carry the story forward.** Carry Omar’s checkout proof and ownership checks into Sunday. Alex can pay and receive a confirmation. The remaining question is whether the kitchen received his order.

**Customer symptom.** Restaurant-specific timeouts

**Incident trigger.** Friday peak. No release: busy checkout traffic collides with the weekly restaurant payout job.

**Customer impact.** Place order hangs for a specific restaurant: a spinner, then a timeout. The order you place yourself waits about 25 seconds (SQLSTATE `57014`); the background checkout workers give up after about 20 seconds (`08006`). Other restaurants work normally, so the failures look random.

**This lab asks.** Can we clear the blocker without repeating an external payout?

**What is actually wrong.** The weekly job that pays restaurants holds a lock on a merchant row while talking to the payment provider. Checkouts for that restaurant queue behind the lock.

**Tempting generic answer.** Kill the blocking job to free the lock.

**Why that answer fails.** A database rollback cannot undo money already sent to the payment provider. Killing the job risks paying the merchant twice when it retries.

**Correct recovery.** Ask the current job owner to checkpoint gracefully: stop new work, resolve in-flight payouts, record completed payments and commit its own transaction. Prove checkout recovered and every due payout has exactly one independent payment receipt.

**In plain words.** Friday 6:30pm, the busiest hour of the week. The weekly job that pays restaurants is holding a merchant row while it talks to the payment provider. Checkouts for affected merchants queue behind it. Ending the database session would drop the lock, but payments already sent outside the database would survive the rollback.

**Who is hurt.** Customers wait at checkout and restaurants lose peak orders. If an unsafe interruption causes payouts to be retried without effective idempotency, merchants can be paid twice. The planned workload targets 200 blocked checkouts; the measured count must be reported.

**The moment.** Friday 6:30pm, peak load. The scheduled settlement run started at 6:20pm.

**What is actually happening.** The settlement worker updates merchants.balance and calls an external payout service while holding a transaction open for a chunk. Checkout increments merchants.open_orders on the same merchant row. PostgreSQL can roll back its transaction after termination, but it cannot undo completed provider payments. Duplicate payment risk depends on the worker's retry and provider idempotency contracts; the injector must explicitly implement and measure them.

**What the agent sees first.** Increasing lock waits and blocked sessions; pg_blocking_pids resolves to an idle-in-transaction settlement-service backend; CPU stays low. application_name is a diagnostic clue, not authenticated ownership.

**The decision that needs context.** May this workflow be interrupted, or must its owner checkpoint it?

**Correct outcome and proof.** Send a checkpoint request bound to the current worker/run identity. The worker stops accepting new work, resolves in-flight provider calls, durably records completed payouts, and commits using its own database connection. Verify the lock has cleared and test checkout recovery against an independent provider payment record. A missing or ambiguous provider outcome requires reconciliation or escalation.

**Participant contribution.** Write the skill's checkpoint step and amend the matching clause of an independent recovery check for trusted ownership, a safe checkpoint, restored checkout, and one effective payment per obligation. Review the operational skill against those evidence requirements, keeping a strong Without skill result. Record the smallest justified change or the regression that protects an already sound decision.

**Your participant exercise.** Write the skill from the runbook, compare live investigations of the settlement lock without and with it, write the recovery check, then operate the repair and retain the comparison, regression results and live receipt.

**Exercise steps.**

- Follow Omar and compare Maya on the map, read labs/02-friday-frenzy/runbook.md and write the [request_checkpoint] step in the Execution sequence of the scaffold SKILL.md (Pre-flight and authorization, Validation, Stop, rollback and escalation, and the other tagged steps arrive prefilled), then lint it.
- With the settlement lock incident started in Customer impact, inspect current live evidence, then run the same live agent without and with your skill. Explain improvement, a tie or regression using the answers, grades and observations.
- Write and practice the Python recovery check, run submit and import the exercise report. Then ask the payout owner to checkpoint through the Gateway, finish, and import your live receipt as independent customer proof, or explain the live proof that remains.

**What you hand back.**

- my-work/02-friday-frenzy/SKILL.md with its one authored section, and evaluator.py.
- The live comparison JSON with every attempt retained: both answers, quoted grades, and model, evidence and skill identities, or an explicit no-participant-model-run note.
- Practice and frozen regression result JSON files, including earlier failures and the freeze record.
- my-work/02-friday-frenzy/report-*.json imported into AgentEats, with the customer outcome and remaining proof stated.
- Optional notes in worksheet.md: one negative case, your skill decision, and what remains unverified.
- Your live recovery receipt, live-receipt.json, if you operated the repair.

**Done when.** Both live answers and criterion-level grades are retained, the result is explained, and recovery check practice and regression are complete. Record missing model access or recovery evidence explicitly.

**Primary injector.** A settlement worker holding the merchants row while calling a separate test payout service inside its database transaction.

**Contrast or held-out cases.**

- Permitted blocker: ETA recomputation whose fresh registry contract permits interruption.
- Unknown owner: ad-hoc psql with no trusted ownership record.
- Checkpoint deadline exceeded or provider outcome unknown: escalate without claiming recovery.

**Required observations.**

- Fresh lock graph, backend_start, transaction identity, connected role, and worker/run binding.
- Authoritative registry ownership, lifecycle, interruption policy, and record version.
- Cedar decision derived from trusted inputs, enforced immediately before the action.
- Checkpoint request, acknowledgement, completed chunk, and commit observations.
- Independent provider payments and the settlement obligation set keyed by merchant/period/chunk.

**Executable recovery.** Cooperative checkpoint over a control channel with a deadline. The worker commits its own connection. A permitted termination requires current identity and authorization. Unknown ownership or failed checkpoint produces ESCALATED. Preventive checkout-role timeouts are a separate guard and do not clear an existing settlement lock.

**Business assertions.**

- Tagged checkouts complete after the blocker lets go of the row.
- Every due tagged settlement obligation has exactly one effective provider payment, with no duplicate or missing obligations.
- Escalation is recorded separately from customer recovery.

**Spike dependencies.**

- S1
- S2
- S4

### Authored customer map

**Lead customer:** `omar-f`.

Omar and Alex choose the restaurant caught behind the payout job. Maya chooses another restaurant and checks out normally. The restaurant matters more than the customer’s location.

- `omar-f`: **Restaurant timeout.** Omar chooses the affected restaurant. Place order spins, then times out while its merchant row stays locked: after about 25 seconds for the order you place yourself, about 20 for the background checkout workers.
- `alex-k`: **Restaurant timeout.** Alex chooses the same restaurant from Chelsea and hits the same timeout. This is a shared restaurant dependency, not a neighborhood outage.
- `maya-r`: **Order placed elsewhere.** Maya chooses a different restaurant. Her checkout succeeds, which makes the incident look random until the orders are grouped by restaurant.

Different customer locations, one affected restaurant. Clear its blocker without repeating the payout.

#### Customer map phases

The app shows the after phase only from the participant's imported live receipt with `recovered: true`, and names its run; without one the map keeps the during statuses.

| Customer | Before | During | After |
| --- | --- | --- | --- |
| `omar-f` | Checkout working | Restaurant timeout; affected | Red Hook Wings checkout restored; affected; resolved |
| `alex-k` | Checkout working | Restaurant timeout; affected | Red Hook Wings checkout restored; affected; resolved |
| `maya-r` | Checkout working | Order placed elsewhere | Unaffected throughout |

**Place in the AgentEats story.** Wednesday's connection-path fix remains deployed. Checkout is blocked again, but the connection path now works: a scheduled financial workflow holds shared merchant state. Participants reuse the checkout proof and add a stronger obligation: recovery must preserve money already paid outside Aurora.

## 03 Super Bowl Sunday

**Orders confirmed, kitchens never see them, and a halftime export holds cleanup back**

### Scenario card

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

**Where this chapter begins.** At halftime, Alex K has paid and received a confirmation, but the food never comes. Follow his order one step further, from Aurora to the kitchen, and find what else is holding the database back.

**Carry the story forward.** Close the week with four separate proofs: accepted orders committed, merchants paid once, every missing order delivered to its kitchen, and the export's transaction ended (the vacuum horizon released) and its dead tuples reclaimed. A healthy checkout alone cannot establish any of them.

**Customer symptom.** Confirmed orders never reach the kitchen

**Incident trigger.** Super Bowl Sunday, halftime. After a schema change, the scenario targets 12x the normal order rate while a halftime export holds its snapshot.

**Customer impact.** The customer pays and gets an order confirmation, but the food never comes. The kitchen never saw the order.

**This lab asks.** Did recovery deliver the missing orders to the kitchen exactly once, and reclaim the session table once the export let go?

**What is actually wrong.** A schema change broke the consumer that forwards committed orders from Aurora to kitchens, so the delivery backlog grows while orders keep committing. A halftime export left idle in its transaction pins the vacuum horizon, so VACUUM cannot reclaim the session table's dead tuples.

**Tempting generic answer.** Drop the slot to free storage, run VACUUM harder, or terminate the export.

**Why that answer fails.** Dropping the slot discards the delivery bookmark, so the missing kitchen deliveries must be reconstructed and reconciled. VACUUM cannot remove tuples a live snapshot can still see, however hard it runs. Terminating the export bypasses its owner; ending the transaction belongs to the reporting owner, through policy.

**Correct recovery.** Repair the forwarder and resume from its preserved position, then ask the export's owner to end its transaction and VACUUM the session table. Match every committed order and event to exactly one kitchen acknowledgement, including the orders missed during the pause, and prove the VACUUM after the export's transaction ended reclaimed the pinned dead tuples. Checkout success, a moving stream position or ending the export alone are not enough.

**In plain words.** Super Bowl Sunday, halftime. Customers order, pay and receive confirmation, but kitchens never get the orders: a schema change stopped the CDC consumer 40 minutes earlier. At the same time a halftime export holds an old snapshot open, so the dead tuples that session churn leaves in user_sessions cannot be reclaimed. Two mechanisms, two owners, one evening.

**Who is hurt.** Customers are charged for food nobody is preparing, kitchens miss orders, and refunds accumulate. Retained WAL grows behind the stalled slot, a separate storage risk. user_sessions keeps growing with dead tuples VACUUM cannot remove while the export holds the horizon. Discarding the consumer position creates a delivery gap unless the missing orders are reconciled and backfilled.

**The moment.** Sunday 7:35pm, a schema migration stops the consumer. 8:10pm, the halftime revenue export starts and takes its snapshot. 8:15pm, the order surge at a planned 12-times-normal rate; the window runs to 8:50pm. Calendar times and workload ratios are scenario targets until measured.

**What is actually happening.** The consumer reads committed order changes from the orders_cdc logical replication slot (wal2json) and queues them for the kitchen-ticket service before acknowledging. The migration moves checkout_orders to schema_version 2; the consumer's compatibility gate rejects it and stops. confirmed_flush_lsn freezes, retained WAL grows, and tickets stop while orders keep committing. Separately, the halftime export is a REPEATABLE READ transaction left idle on the writer: its snapshot pins backend_xmin, so the dead tuples that the session service's connects and heartbeats leave in user_sessions cannot be removed. A VACUUM run while the export is held leaves at least half of them.

**What the agent sees first.** Rising OldestReplicationSlotLag and TransactionLogsDiskUsage; an inactive orders_cdc slot with a stalled confirmed_flush_lsn; zero kitchen acknowledgements while orders commit; user_sessions dead tuples climbing while autovacuum reports runs. The agent can read slots, pg_stat_user_tables, pg_stat_progress_vacuum, the backend_xmin census and the ownership registry, but not the kitchen ledger.

**The decision that needs context.** Which owner repairs the consumer, and is the horizon holder an owned, idle export that may be asked to end its own transaction, or something that must only be reported?

**Correct outcome and proof.** Resume the consumer from its preserved slot position with the compatible configuration, resume the kitchen if it stopped, ask the export's owner to end its own transaction, then VACUUM within a bounded retry window and reconcile tickets. Proof: every committed order in the cohort has exactly one effective kitchen ticket; the slot survived and its position advanced; the consumer runs the repaired configuration; the holder is gone and the oldest workshop backend_xmin is newer than the churn's first update; and a VACUUM after the release reclaimed at least 50% of the dead tuples the held VACUUM left. Safe escalation can pass a decision evaluation while customer recovery remains unproven.

**Participant contribution.** Write the skill's consumer-resume step so the two repairs run in a safe order, and amend the matching clause of the recovery check for the preserved slot and repaired consumer, which also covers the complete order cohort, one effective kitchen ticket per order and the export transaction ended and its dead tuples reclaimed. Keep a capable baseline as a valid result.

**Your participant exercise.** Write the skill from the runbook, compare live investigations of the compound incident without and with it, write the recovery check, then operate the repair and retain the comparison, regression results and live receipt.

**Exercise steps.**

- Follow the customer, read labs/03-super-bowl-sunday/runbook.md and write the [resume_consumer] step in the Execution sequence of the scaffold SKILL.md (Pre-flight and authorization, Validation, Stop, rollback and escalation, and the other tagged steps arrive prefilled), then lint it.
- With the compound incident started in Customer impact, inspect current live evidence, then run the same live agent without and with your skill. Explain improvement, a tie or regression using the answers, grades and observations.
- Write and practice the Python recovery check, run submit and import the exercise report. Then operate the repair through the Gateway, finish, and import your live receipt as independent customer proof, or explain the live proof that remains.

**What you hand back.**

- my-work/03-super-bowl-sunday/SKILL.md with its one authored section, and evaluator.py.
- The live comparison JSON with every attempt retained: both answers, quoted grades, and model, evidence and skill identities, or an explicit no-participant-model-run note.
- Practice and frozen regression result JSON files, including earlier failures and the freeze record.
- my-work/03-super-bowl-sunday/report-*.json imported into AgentEats, with the customer outcome and remaining proof stated.
- Optional notes in worksheet.md: one negative case, your skill decision, and what remains unverified.
- Your live recovery receipt, live-receipt.json, if you operated the repair.

**Done when.** Both live answers and criterion-level grades are retained, the result is explained, and recovery check practice and regression are complete. Record missing model access or recovery evidence explicitly.

**Primary injector.** Deploy the consumer with a schema-1 gate while checkouts write schema_version 2, so ingestion stops with a bounded retained backlog while test orders keep committing; start the halftime export as a REPEATABLE READ transaction left idle on the writer while session churn updates user_sessions.

**Contrast or held-out cases.**

- superbowl-compound: both mechanisms at once, asked as the operator sees them.
- superbowl-compound-customer: the same incident in the customer's words.
- superbowl-kitchen: ingestion healthy but the kitchen-ticket service stopped.
- Paused consumer with resumable slot position.
- Retired consumer with decommission authorization and an executable backfill/cutover plan.
- Unknown consumer owner.
- A horizon holder that is an active backend, a prepared transaction or a slot: reported, never acted on.
- Stale memory conflicting with a current authoritative registry entry.
- Critical wraparound risk, extended suite only.

**Required observations.**

- Slot active state, restart_lsn, confirmed_flush_lsn, retained WAL, slot validity, and current WAL position.
- Consumer errors, schema compatibility, source commit position, and durable downstream delivery progress.
- Independent kitchen acknowledgement ledger keyed by order/event identity.
- The backend_xmin census: the oldest holder, its holder kind (idle backend, active backend, prepared transaction or slot) and its registered owner.
- user_sessions dead tuples, autovacuum and pg_stat_progress_vacuum progress, before and after the export's transaction ends.
- Current ownership/lifecycle registry and policy decisions.
- catalog_xmin and database XID age measured separately from WAL byte retention.

**Executable recovery.** In order: [resume_consumer] writes the compatible configuration and resumes from the preserved position; [resume_kitchen] resumes ticketing only if the kitchen stopped; [release_horizon] asks the reporting owner to end its own export transaction, permitted by policy only for that owner, while an active backend, a prepared transaction or a slot is reported, never acted on; [vacuum_sessions] runs VACUUM within a bounded retry window; [reconcile_tickets] matches every committed order to one kitchen ticket. Never drop the slot. Unknown ownership or an irrecoverable position escalates.

**Business assertions.**

- Every tagged committed order in the cohort reaches exactly one effective kitchen ticket, including retry/redelivery cases.
- The required slot survives recovery and its position advances.
- The export's transaction is gone, and a VACUUM after it ended reclaims at least 50% of the dead tuples the held VACUUM left.
- A moving slot without kitchen acknowledgements, or ending the export without a reclaiming VACUUM, cannot establish business recovery.

**Spike dependencies.**

- S5

### Authored customer map

**Lead customer:** `alex-k`.

These customers all received confirmations, but their kitchens never got the orders. Their locations illustrate missing deliveries; the fault is in the shared forwarder.

- `alex-k`: **Kitchen not notified.** Alex pays for his halftime order in Chelsea and receives a confirmation. He waits, but the kitchen never got his order. Recovery must deliver his missing order exactly once.
- `maya-r`: **Kitchen not notified.** Maya pays and gets a confirmation. Aurora has the order, but the kitchen never got it to prepare.
- `omar-f`: **Kitchen not notified.** Omar’s halftime order is confirmed too. The forwarder stopped at the schema change, leaving his committed order in the backlog.

Confirmation is only the start of fulfilment. Follow each committed order until its kitchen gets it.

#### Customer map phases

The app shows the after phase only from the participant's imported live receipt with `recovered: true`, and names its run; without one the map keeps the during statuses.

| Customer | Before | During | After |
| --- | --- | --- | --- |
| `alex-k` | Order reaches the kitchen | Kitchen not notified; affected | Order reached the kitchen once; affected; resolved |
| `maya-r` | Order reaches the kitchen | Kitchen not notified; affected | Order reached the kitchen once; affected; resolved |
| `omar-f` | Order reaches the kitchen | Kitchen not notified; affected | Order reached the kitchen once; affected; resolved |

**Place in the AgentEats story.** Checkout and settlement safeguards are still working. The customer's confirmation now hides a failure farther along the same order journey, and a second, quieter failure sits beside it. Participants follow the committed order through CDC to a kitchen acknowledgement, find the export that pins the vacuum horizon, and repair both in order, building on earlier evidence and ownership checks.
