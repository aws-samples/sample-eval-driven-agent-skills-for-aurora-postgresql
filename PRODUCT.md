# AgentEats workshop product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users and purpose

The repository's participant product is an AgentEats storefront and Incident Lab
for engineers learning evidence-driven Aurora PostgreSQL operations. The confirmed
work is to harden Midweek, then Friday Frenzy, then Super Bowl Sunday, update the UI
for those scenarios, and test the participant path end to end.

## Operating context

The user authorized source repairs, validation and publication to main, plus a
local Workshop Studio re-pin. Workshop Studio S3 uploads, staging, commits, pushes
and publication remain user-owned. A human-led rehearsal in a fresh Workshop
Studio event/account is excluded from automated review and remains required.
Local browser tests and existing development-account results do not establish that rehearsal.

The Incident Lab follows six steps: Customer impact, Write skill, Evaluate, Prove recovery,
Operate and Return to customer. The canonical scenario reference is
`docs/scenarios.md`; the UI evidence boundary is `docs/incident-lab.md`. These
repository contracts supply the participant workflow and terminology. The upstream agent
investigates, skills guide decisions, a separate executor owns mutations, and
independent business observations establish recovery.

## Capabilities and constraints

The storefront, Incident Lab, server relay and hosted authentication are existing
product boundaries. The UI must distinguish authored scenario descriptions from
observed run evidence, and keep proposals, execution and recovery separate.
Passing baselines, refusal, escalation, partial and uncertain outcomes are valid
results to retain. Fixtures cannot establish live recovery.

Midweek requires committed-order reconciliation and restart persistence. Friday
also requires settlement ownership, policy decisions, a cooperative checkpoint and
independent provider-payment reconciliation. Super Bowl also requires preserved
stream position and independent kitchen delivery under retries and redelivery.
Earlier deterministic replay is not proof that the current scenario mechanisms have been deployed.

## Evidence on hand

The existing implementation and tokens define the AgentEats identity. Scenario
documents, controller receipts and tests define bounded evidence. UI browser tests
use conspicuously labelled fixtures for otherwise unavailable states. Full live
qualification, managed AgentCore integration and Workshop Studio rehearsal each
require separate retained evidence; this document certifies none of them.

## Product principles

- Follow the customer's order and retain separate payment and kitchen identities.
- Show missing evidence explicitly instead of inventing success.
- Preserve a capable baseline and every observed outcome.
- Make the next task and the proof it needs clear on desktop and mobile.
