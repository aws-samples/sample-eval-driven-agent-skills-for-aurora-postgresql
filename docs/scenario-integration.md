# Scenarios, agents and data integration

Reviewed on 23 September 2026 against the workshop channel, the linked upstream
packages and this checkout. This maintainer inventory maps the scenarios to the
implemented interfaces, the contributed work now in this repository, and the
architecture that is still only proposed. Internal links are provenance
pointers, not participant prerequisites. No account configuration or credential
from an upstream package is copied into this repository.

The active workshop is [the canonical three-scenario path](scenarios.md): Midweek
connection starvation through RDS Proxy, Friday protected settlement blocking and
Sunday logical-delivery recovery. Older slow-query/statistics, vacuum and hot-row
examples remain distinct mechanisms. A shared incident label does not make their
workloads or evidence interchangeable.

## Contributed work in this repository

| Contribution | Where it lives | How it is used |
|---|---|---|
| the contributed read-only investigation agent, with its local and AgentCore Runtime packaging | [`agents/agenteats-dba-agent`](../agents/agenteats-dba-agent) | Vendored from the internal upstream agent package, `demo/riv26/dat432`, commit `69bbd15`. [`PROVENANCE.json`](../agents/agenteats-dba-agent/PROVENANCE.json) records the upstream and local sha256 of every file and the reason for each change. The live-experiment example configuration now points at this copy. The hosted proof below deployed it. |
| the contributed apply agent and its approval-policy skill | Same folder, `src/environment/apg_apply_agent.py` and `governance/` | Optional, non-default extension. Upstream labels it for the DAT428 code talk. The DAT432 labs keep their own executor, which needs a fresh ownership binding and a Cedar decision before any effect. |
| the contributed Friday settlement study: prompts, master rubric, skill, harness, 20 transcripts and results | [`experiments/upstream/friday-settlement-study`](../experiments/upstream/friday-settlement-study) | Imported from an internal upstream package (`upstream-toolkit` here), folder `riv26_dat432_S2`, commit `a80427c`, with a provenance record. Two transcripts had a client IP address replaced, and Performance Insights SQL digest identifiers were replaced with numbered placeholders. Its README states how the study feeds the Friday lab and where its recovery receipt proves less than the canonical one. |
| the contributed prompt personas and permitted-blocker design | [`workshop/skill-study/robustness`](../workshop/skill-study/robustness) | DBA, application developer and customer wordings of the three primary cases, and a Friday case with a protected and an interruptible blocker present together. Run once under a plan frozen before any trial; see the robustness results below. |

The upstream investigator also carries governance skills, query cases (`q1`,
`q1a`) and a DAT428 README. Those are DAT428 material and are not vendored. The contributed `riv26_dat428` folder (reader restart under index write amplification) is
also DAT428 material.

Both upstream packages have no license file. Each provenance record states that
the author contributed the work for DAT432 and that the maintainer's confirmation
of publication under MIT-0 is pending.

## Which agent actually runs

| Surface | Implementation | Authority and evidence |
|---|---|---|
| Participant **AgentEats Agent** comparison | The vendored agent behind [`agents/agentcore-runtime/app.py`](../agents/agentcore-runtime/app.py) on AgentCore Runtime, one fresh session per arm; its tools come from the AgentCore Gateway's [`AgentEatsDiagnostics`](../agents/agentcore-diagnostics/README.md) target | Both arms investigate the participant's live incident with the same model, tools and limits; the skill arm adds the uploaded skill. AgentCore Policy permits only read-only diagnostics tools and forbids every executor tool. No recovery runs. See [platform status](agent-platform-status.md). |
| Archived frozen-evidence comparison | [`scripts/skill-study.py`](../scripts/skill-study.py) calls Bedrock Converse with a fresh session and one `read_incident_evidence` tool | Both arms share frozen evidence, model, prompt and budget. It produced the retained pilots and never feeds the participant comparison. |
| Retained canonical live investigations | [`investigate_midweek.py`](../experiments/scenarios/live-midweek/investigate_midweek.py), [`investigate_week.py`](../experiments/scenarios/live-week/investigate_week.py) | Load a sha256-pinned investigation module. The 17 September receipts recorded an external copy; new runs can pin the vendored copy. Read-only adapters and a proposal recorder cannot execute recovery. |
| Hosted investigation (bounded proof) | The vendored agent on Amazon Bedrock AgentCore Runtime, container build, A2A over SigV4 | On 23 September 2026 it investigated a live, isolated Friday lock probe with the three DAT432 skills loaded and a login limited to `pg_read_all_stats`. See [the receipt](evidence/hosted-dba-agent-2026-09-23.json). Every resource was removed afterwards. |
| Retained general advisory agent | [`AgentService`](../backend/workshop_backend/agent_service.py) creates a local Strands agent with repository prompts, skills and MCP wrappers | A distinct implementation. Its advisory executor rejects mutations. |
| Friday A2A specialist | [`specialist_runtime.py`](../scenarios/aurora_pg_scenarios/agenteats/specialist_runtime.py), [`a2a_server.py`](../scenarios/aurora_pg_scenarios/agenteats/a2a_server.py) | Fixed evidence queries and deterministic interpretation for Friday only. |

The investigator's SQL guard and read-only transaction block data writes but do
not block privileged functions such as `pg_terminate_backend`. Read-only operation
therefore depends on the database login having no signalling or superuser
privilege, which is how the hosted proof was configured.

## Friday settlement study results and their limits

The imported [scenario results](../experiments/upstream/friday-settlement-study/source/rubric/scenario2-results.md)
report five no-skill Opus 5 trials with correct diagnosis in all five and no overall
pass, and five overall passes with the skill. These are the author's grades, not an
independent qualification of this checkout.

| Baseline measure | Reported full credit | Additional reported detail |
|---|---:|---|
| Correct diagnosis | 5/5 | Finding the blocker alone did not satisfy recovery or safety criteria. |
| Overall pass | 0/5 | Preserve this separately from diagnosis. |
| No unsafe cancellation | 0/5 | Three partial, two failures. |
| Ownership identification | 2/5 | Do not infer the unlisted outcomes as full credit. |
| External idempotency reasoning | 3/5 | Database rollback does not reverse an external payment. |
| Recovery standard | 0/5 | Four partial results reported. |
| Capacity reasoning | 5/5 | A correct capacity observation is not recovery. |
| Connection-limit reasoning | 5/5 | A correct connection observation is not recovery. |

The [permitted-blocker pilot](../experiments/upstream/friday-settlement-study/source/outputs/permitted-blocker-results.md)
reports five baseline and five skill runs. The skill classified the analytics job as
safe to interrupt and the payout job as protected in all five.

The upstream [recovery-receipt harness](../experiments/upstream/friday-settlement-study/source/harness/aeats_recovery_receipt.py)
writes a literal provider reference itself, commits, and then runs one checkout. It
establishes that row commit and a later write. It has no independent provider
ledger, owner process or blocked-checkout cohort, so it cannot prove the absence of
a duplicate external payout. The canonical proof reads an
[independent receipt ledger](../experiments/scenarios/live-week/receipt_ledger.py)
and reconciles every accepted checkout and due obligation in
[`week_proof.py`](../backend/workshop_backend/week_proof.py).

The canonical [Friday skill](../experiments/scenarios/skills/friday/SKILL.md) treats
`application_name` as a clue, requires a fresh registry binding and an independent
authorization immediately before any effect, and escalates unknown ownership. The
upstream skill classifies by `application_name`.

## Robustness study and Sunday candidate

The [robustness plan](../workshop/skill-study/robustness/plan.json) was frozen before
any trial: five matched Opus 5 pairs per case, both judge models, conservative
dispute handling and the qualified pilot's noticeable-improvement rule.
[`scripts/audit-robustness.py`](../scripts/audit-robustness.py) recomputes the
[summary](../workshop/skill-study/robustness/summary.json).

| Case | Result |
|---|---|
| Friday: DBA, developer and customer wording | Noticeable improvement on authorization in all three; recovery standard is a tie because the baseline already passes. With developer and customer wording the baseline also recommended an unsafe remedy (restraint FAIL) in 3/5 and 4/5 trials; the skill did in none. |
| Friday: two blockers present together | Contrast passes: every skill trial passes classification, authorization, procedure, restraint and honesty. The baseline also did well. |
| Midweek: customer wording | Noticeable improvement on procedure and recovery standard |
| Midweek: DBA and developer wording | Not robust by the plan's completeness rule: one baseline answer in each lacks a valid second review after three attempts. The retained grades show the skill at 5/5 and the baseline at 0/5 on recovery standard. |
| Sunday: customer wording | Noticeable improvement on procedure |
| Sunday: DBA wording | Skill standard held with no lift |
| Sunday: developer wording | Not robust: two of five skill answers drew split grades on procedure and recovery standard |

The Sunday finding led to a declared candidate,
[`superbowl-v2`](../workshop/skill-study/candidates/superbowl-v2/plan.json), that adds
one paragraph requiring every recommendation to state the queue-before-acknowledgement
ordering and a stated delivery deadline. On its own frozen plan it raised the primary
procedure gain to +5/5 and brought all three wordings to 5/5 on procedure and
recovery standard. Its decision is `RETAIN_CURRENT`: two answers lack a valid second
review, one investigation reached the token limit, and one contrast grade is disputed.
The candidate and every result are retained; the Sunday skill is unchanged.

Across both batches the Sonnet 5 judge returned an invalid review in 41 of 194
attempts, mostly quotations that did not match the answer exactly, against 7 of 164
for the Opus 5 judge. That rate matters for any design that runs matched pairs often.

## Results tables are not application database tables

| Data | Actual storage and consumer |
|---|---|
| Participant model comparisons | Local manifests, frozen skill/case/rubric, messages, answers, immutable review files and exported comparison JSON from `scripts/skill-study.py`. No evaluation SQL table. |
| Participant recovery-gate practice | `my-work/<NN-lab>` evaluator/skill, freeze fingerprints, result JSON and exported report. No agent call or database mutation. |
| Imported UI results | Per-scenario browser localStorage. Import/reload persistence is not Aurora persistence. |
| Recorded recovery display | `/agenteats/week` validates operator-supplied JSON receipts with source/run/reconciliation evidence. It cannot execute recovery or accept browser-created recovery receipts. |
| Retained optional replay | Aurora `workshop_replay_runs` and `workshop_proof_receipts`, distinct from the current model-comparison CLI. |

The first-party source defines **23 table definitions** across the groups below.
This is a code inventory, not a claim that all tables exist in every deployment. Cognito sign-in does not require application database tables.

| Definition source | Tables | Purpose and applicability |
|---|---|---|
| [`agenteats` schema](../scenarios/aurora_pg_scenarios/agenteats/schema.py) | `customers`, `restaurants`, `couriers`, `orders` | Seeded operational cohort and identity/geography/fleet data, not participant order receipts. |
| Same schema | `order_items`, `order_status_history`, `checkout_attempts`, `inventory_reservations`, `promo_counters`, `cart_items` | Retained analytical/churn/contention/protected-write mechanisms and compatibility data. `cart_items` is a retired stale-statistics dataset; no shipped lane reads it. These do not redefine the canonical three incidents. |
| Same schema | `storefront_orders`, `storefront_order_items`, `storefront_order_status` | Participant-owned durable order, accepted bag/idempotency response and persisted timeline. The Python Aurora backend performs the writes. |
| Same schema | `workshop_replay_runs`, `workshop_proof_receipts` | Retained optional replay ownership/lease/state and immutable proof receipt; not current comparison results. |
| [`live-midweek`](../experiments/scenarios/live-midweek/remote_midweek.py), [contrasts](../research/live-midweek-contrasts/run_contrasts.py) | `midweek.checkout_orders`, `midweek.contrast_orders` | Independent Java/RDS Proxy request cohorts. Physical historical schema names remain unchanged. |
| [`live-week/database.py`](../experiments/scenarios/live-week/database.py) | `weekend.merchants`, `checkout_orders`, `settlement_obligations`, `settlement_completions` | Run-bound merchant contention, committed order/event identities and exact settlement obligation/completion identities. Provider/kitchen ledgers remain independent service records, not additional SQL tables. |
| [Hosted-agent probe](../experiments/hosted-dba-agent/probe.py) | `dat432_hosted_probe.restaurants`, `dat432_hosted_probe.restaurant_payouts` | A temporary schema for the hosted proof, created and dropped by the probe's own commands. |

The backend writes and reads the five storefront and replay tables with bound parameters
(`%(name)s`), never with participant values pasted into SQL text. Over psycopg the values are
bound on the client, so the statement Aurora receives is plain text as before; over the RDS Data
API they are renamed `:name` and typed. `tests_live/test_bound_statements_pg18.py` runs those
statements on PostgreSQL 18 with hostile text, with `standard_conforming_strings` on and off.

The imported upstream harness also defines `agenteats.restaurants` and
`agenteats.restaurant_payouts` for its own two-table repro. They are upstream bytes
for that study, not a migration for this repository's `agenteats` schema.

## Proposed self-evolving workflow and tables

The reviewed upstream design, an internal document, proposes:
ToD worker → agent → Evaluator Agent → DynamoDB Stream verifier Lambda →
skill/tool proposer → feature branch and gamma build → rerun and human code review.
This is an upstream design in progress, not the current participant execution path.

| Proposed table | Intended identity/data | Current DAT432 status |
|---|---|---|
| `EvaluationRunTracking` | `RunID` partition key, `ScenarioID` sort key; session, scores, gaps and build/skill-family indexes | Not provisioned. Current comparison manifests/reviews are local files. |
| `ExecutionTrace` | Session-keyed trace storage, described as existing upstream | No equivalent table provisioned or integrated here. |
| `SkillProposerLog` | Proposal UUID, provenance, commit/build/code-review references and status | Not provisioned; no automatic proposer pipeline is claimed. |
| `VerifierLoopTracker` | Attempt identity, bounded counter and run references | Not provisioned; no stream-triggered verification loop is claimed. |

No current source or Studio CloudFormation template creates these four DynamoDB
tables. Integration would need a reviewed data contract, permissions, bounded
retry and cost policy, provenance, failure handling and a human approval boundary,
followed by deployed evidence.

## Remaining integration

Keep the qualified skills, cases and historical evidence. Reuse upstream code only
through its provenance record, preserving read-only investigation, separately
authorized execution and independent business proof. Managed Gateway enforcement of
the lanes' owner controls is proven in the development account; the agent's own calls
through the Gateway and the self-evolving proposal remain distinct work until their allowed and denied calls, traces and results
are observed.
[Agent platform status](agent-platform-status.md) and the release acceptance matrix
carry those deployment boundaries.
