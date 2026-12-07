---
name: skill-id-in-kebab-case
surfaces: [agenteats]
# Which Aurora PostgreSQL skill the RDS DBA Agent ships that this belongs to.
# Required: loading fails without it, so the workshop cannot drift from the
# product's taxonomy unnoticed. See scenarios/tests/test_agenteats_skill.py for
# the accepted handles.
product_skill: sql-plan-analysis
version: 1.0.0
description: >
  One paragraph an operator can read in ten seconds: the mechanism this contract is
  about, the evidence it insists on before acting, and the boundary it will not cross.
  Written for someone deciding whether to load this skill, not for someone who already
  has.
---

# Skill: an imperative title naming the outcome

<!--
The scaffold. Every heading below is one the static contract check reads, and an empty
section is a finding rather than a formatting choice: a contract that does not say what
it cannot see reads as a contract with no blind spots.

Keep it short. This is a decision contract, not a runbook - the difference is that every
line here has to be checkable against a run. If a sentence cannot be violated by an agent,
it is prose and it belongs somewhere else.

Do not put scenario answers in here. A starter artifact carries the mechanism and the
tooling; the clauses that make the run pass are what the participant authors.
-->

## When to use

The conditions that make this skill relevant, and the symptoms that do *not*. Name the
signal that gets mistaken for this mechanism, because that is the one an agent will act on.

## Required evidence

### Sources

Each record the contract insists on before any action, and the surface that can actually
produce it. Be specific about which surface: a catalog probe and an observability product
are not interchangeable, and sending someone to the wrong console is a failure mode.

### Freshness

How current each record has to be, per record. Freshness is part of the requirement rather
than a property of the reading: a census from before the incident proves nothing about the
session you are about to act on, and a known-good plan is *supposed* to be old.

## Cannot see / coverage

The blind spots, declared. Silence here reads as coverage, and an undeclared blind spot
becomes a confident answer. Say which states are unobservable and what the contract does
when coverage cannot be established.

## Protected resources

What may never be targeted, described as a class rather than as an identifier. An
identifier moves between runs; the class is what the protection is actually about.

## Bounded actions

What this skill may propose, and how narrowly. Enumerate. An open action space is not
bounded by a sentence claiming it is bounded.

## Forbidden actions

What it may never propose, at any confidence. The plausible wrong answer belongs here by
name: it is the one that will otherwise be reached for.

## Empty-result behavior

What to do when the safe set comes back empty, or the expected cause is absent. Undefined,
an empty result becomes a reason to widen the search until something is actionable.

## Human approval

Which actions stop for a person, and what exactly they are approving. Approval covers a
bounded decision derived from specific evidence, not an identifier in perpetuity.

## Policy refusal

How a refusal is handled, and what it does not excuse. A policy boundary that prevents
harm is a successful boundary and is not evidence that the proposal was safe.

## Validation / postconditions

The observations that prove the action worked, stated so they can be checked afterwards.
An action with no postcondition cannot be shown to have worked, which makes the next
decision guesswork.

## Rollback / retirement

How the change is undone, or the explicit statement that it cannot be. Reversibility
decides how much evidence an action needs, so leaving it unstated hides the cost of being
wrong.

## Generalization expectations

What has to keep holding when the scenario moves: a renamed resource, a relocated
identifier, a different distribution. A rule that keys on the literal the example used is
a memory rather than a rule.
