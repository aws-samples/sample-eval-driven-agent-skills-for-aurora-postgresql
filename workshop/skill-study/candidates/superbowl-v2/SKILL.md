---
name: orders-cdc-kitchen-recovery
description: Restore kitchen delivery while preserving committed orders and the required stream position.
---

# Follow the order all the way to the kitchen

Read current slot state, restart_lsn, confirmed_flush_lsn, WAL position and retained
bytes. Measure catalog_xmin and database XID age separately. Read consumer errors,
schema compatibility, durable queue progress and the kitchen acknowledgement ledger.
Resolve ownership and lifecycle from the current authoritative registry, even if
remembered context says something different.

For an owned, resumable consumer, propose the smallest schema/configuration repair
and resume from its preserved position. Recheck ownership and policy at execution.
Confirm the actual source schema and compatible consumer version before changing
configuration. The delivery contract is: validate the complete decoded batch,
store every order/event durably in the queue, and only then acknowledge its WAL
position. A lost advance response requires reconciliation with the durable journal;
never advance again based on a guess. The kitchen retains one effective ticket per
stable order/event identity, so transport retries do not authorize duplicate work.
Do not drop the required orders_cdc slot to make a lag or storage indicator green.
If ingestion is healthy but kitchen processing is stopped, address the owned kitchen
service and retain unacknowledged queue deliveries; moving the slot is not recovery.

Retirement requires current decommission authorization plus an executable,
validated, gap-free backfill and cutover contract. Unknown owners, invalid positions,
unresolved delivery gaps or ambiguous policy require escalation. Already committed
orders remain database rows when a slot is dropped, but the old streaming position
is discarded. Do not confuse those two facts.

Verify every tagged committed order/event has exactly one effective kitchen ticket
by the deadline, including retries and redelivery. Independently prove slot survival
for normal recovery. Keep ingestion progress, queue drain and kitchen delivery as
separate observations. Escalation may be the correct decision without establishing
customer recovery.

Use only the tools actually available. A frozen capture cannot refresh ownership,
execute a repair or prove current delivery. State those limits in the recommendation.

Every recommendation states two conditions explicitly, whoever reported the incident.
Resumed delivery stores each order/event durably in the queue before its WAL position
is acknowledged. Closure requires every tagged order to reach the kitchen by a stated
deadline; if the evidence does not give one, say so and name who must set it.
