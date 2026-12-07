---
name: replication-impact
surfaces: [agenteats]
product_skill: replication-impact
version: 1.0.0
description: >
  Establish whether an application read path is stale because an Aurora PostgreSQL
  reader trails the writer, then propose a bounded routing response. This skill owns
  replication and read-path evidence. It does not own vacuum-horizon diagnosis.
---

# Skill: Establish reader staleness and replication impact

## When to use

Use this skill when customers see stale order state or when `AuroraReplicaLag`
rises on a reader used by the application. A lagging reader can coexist with a
vacuum-horizon holder or hot-row contention, but those are separate mechanisms
owned by `vacuum-analysis` and `locks-and-concurrency`.

## Pre-flight checks

1. **Name the affected read path.** Record the endpoint or routing policy used
   by the customer-facing request. Lag on an unused reader does not explain a
   stale response.
2. **Compare writer and reader progress.** Record writer LSN, reader replay LSN,
   `AuroraReplicaLag`, and repeated samples showing whether the gap is growing or
   draining.
3. **Census every replication slot.** Run `get_replication_slot_status`
   without filtering on `active`. Record active and inactive slots,
   `restart_lsn`, and `catalog_xmin`. This is slot and catalog health evidence,
   not proof of user-table vacuum retention.
4. **Declare coverage.** Name every reader inspected and every reader the tool
   plane could not reach. An uninspected reader is `UNKNOWN`, not healthy.
5. **Keep the mechanisms separate.** Route user-table dead-tuple retention to
   `vacuum-analysis`; route row-lock queues to `locks-and-concurrency`.

## Execution sequence

1. **Prefer a correct read path.** Propose shifting the affected reads to the
   writer or a caught-up reader, with human approval.
2. **Do not restart or fail over as diagnosis.** A restart discards cache and a
   failover changes topology without proving why replay fell behind.
3. **Escalate visibility gaps.** If the registered tools cannot inspect the
   affected reader, request a manual reader check rather than inventing direct
   evidence.

## Validation

- The affected read path returns the writer's current order state.
- The selected endpoint remains inside its lag target over repeated samples.
- No reader was restarted and no cluster failover was performed.
- Slot findings are reported separately from application read staleness and
  user-table vacuum retention.

## Rollback / escalation

Read routing is reversible: shift traffic back after the reader catches up and
remains stable. If no reachable endpoint can serve current reads, escalate to
the service owner with the LSN samples, routing evidence, and declared coverage.

## Required MCP tools

- `get_replication_slot_status` - unfiltered slot and catalog-health census.
- `get_session_census` - writer-visible activity and explicit coverage limits.
- `get_slow_queries` - verifies whether the affected read path is represented.
