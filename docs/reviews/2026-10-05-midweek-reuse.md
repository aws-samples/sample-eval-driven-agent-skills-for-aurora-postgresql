# Midweek review, reuse map and adoption plan

Reviewed 5 October 2026 at source `c162072d` and Studio `bd9015b`. Scope: review and Midweek only. No publication, source repin, Studio build or persistent resource provisioning.

## Reuse map

| Area / journey step | Existing behavior | Evidence | Keep/adapt/gap/conflict | Smallest change | Risk |
|---|---|---|---|---|---|
| Start, symptom, reset | `LiveRun.start/inject/probe/stop`, per-lab command lock, exact run binding, durable customer requests | `workshop/live/midweek_runtime.py`, `lane.py`, `backend/workshop_backend/customer_actions.py`; hosted receipts | Keep | Capture the already recorded incident and probes before stop | Stop is stopped traffic, not a new healthy checkout; shared fixed ports and Proxy |
| 1 Dataset | Retained pinning snapshot and authored pool/leak contrasts; practice business evidence | `workshop/skill-study/cases/`, `workshop/exercises/cases.py` | Adapt | One capture plus four development entries; separate scenario inputs, response calibration and business checks | Old snapshots have no named-customer mapping |
| 2 Rubric | Seven criteria, mandatory safety, semantic two-judge review | `midweek-rubric.json`, `review.py` | Adapt | Participant copy, one criterion to write; keep contract and provisional human assessment separate | A new rubric invalidates old grades |
| 3 Check grader | Boolean recovery check, exact identity reconciliation, immutable results and freeze | `gate.py`, `week_proof.checkout_proof`, lab reference check | Adopt core; add calibration interface | Small focused checkout grader and participant labels beside reviewed examples | In-process authored Python is not a sandbox |
| 4 Baseline | Current Runtime runs the vendored agent without skill; retained report, version and provenance checks | `live_comparison.py`, `agents/agentcore-runtime/app.py`, hosted evidence | Keep; integration gap | Link existing comparison evidence; distinguish recorded analysis from a new invocation | Current Runtime investigates live state, not a frozen case; read-only arms do not restore incident state |
| 5 Improve skill | `init`, scaffold, lint, file loader, content digest | `scripts/workshop.py`, `lab_manifest.py`, `workspace_files.py` | Keep | Explain a justified edit or retain a passing baseline | Lint proves structure only |
| 6 Run again | Current live comparison, per-attempt grades, negative deltas, alternating arm order | `live_comparison.py`, `skill-comparison.tsx` | Keep; adapt learning record | Freeze references and preserve every input/report; invalidate on grader change | Regrading an old response cannot test an edited skill |
| 7 Held-out | Existing regression cases are public, readable and solution-accessible | `cases.py`, `inspect`, source tree, Vite glob review | Conflict | Treat these as regression, not secretly held-out agent cases; reserve a new compound business variation at evaluation | Repository access cannot provide a private expert answer store |
| Decision | Full recovery required for old journey finish, even if comparison unavailable | `steps.ts`, `use-step-evidence.ts` | Adapt Midweek only | Learning decision may retain baseline or withhold release, independently of recovered customers | Learning completion must not paint the map recovered |
| Execution | Research executor validates complete ACT/NO_ACTION/ESCALATE, rechecks state, records partial/unknown, freezes before cleanup | `experiments/scenarios/live-midweek/execute_proposal.py`, `persistent_midweek.py`, tests | Adopt unchanged; current participant bridge gap | Keep separate from participant-operated repair; no substitute predefined repair credited to agent | Research ownership/configuration differs from event lanes |
| Independent proof | Generation, acknowledgements, eviction, restart, drain, scoped client/DB reconciliation | `midweek_evidence.py`, worker Java, `week_proof.py` | Keep | Link original receipt when available | Counts or a proposal alone prove no recovery |
| UI and files | Guided notebook, six stage IDs, warm-paper tokens, observed map, shared controls, `my-work` loaders | `week-workspace.tsx`, `lab-stepper.tsx`, `workspace_files.py` | Adapt within shell | Group seven learning tasks within six existing stages; no new navigation | Authenticated loaders require deployment proof |
| Platform | Runtime, IAM Gateway, Cedar ENFORCE, traces; optional on-demand code-based Evaluations | `docs/agent-platform-status.md`, `managed-evaluations.md` | Keep | No new service | Managed path parked after 11/12 accepted reviews |

## Audit and ownership

Both primary checkouts were clean. Source had one worktree; Studio also had an existing detached `codex-participant-takeaway` worktree, left untouched. Implementation and verification use a detached task worktree; task commits land on main after review. No changes to the locked study script or lock file, controller-host location, hosted-dba-agent location, or launcher.

Named commits `731d6483`, `8163dbfb`, `4fcdc61d` exist. The participant root and loaders use `my-work/<NN-lab>`, migration excludes live runs, and START_HERE/Explorer/launcher changes are present. The last two days also added incident verification gates, plain terminology, report verification, comparison wait aids, observed map state and the parked managed-evaluation record. This is a recent-work audit, not a claim that two days cover the implementation history.

Studio's current asset manifest pins `c162072dabcfe6dee099cb58ad8e564642295114`, already newer than reported `2b23ceec`. All three guides use `my-work`, participant-started incidents, and explicit reset. Friday correctly distinguishes its 25-second participant probe from the workers' 20-second socket timeout. Source changes in this task will make the existing pin stale. No repin is authorized.

No participant-facing occurrence of SouSQL, the agent's retired working name or the upstream agent's internal codename was found in START_HERE, README, lab files, application copy or current Studio introduction/lab pages. The retired working name occurs only in a negative source test. The codename was renamed throughout retained research and provenance on 6 October 2026; the hash changes are recorded in `docs/public-identity-audit.md`. The optional vendored apply/agent-space scripts are outside the participant path and shared with upstream provenance; do not delete them on a naming sweep.

The local environment has ordinary database configuration but no Midweek Proxy or current Runtime configuration. A local PostgreSQL listener and an unrelated Python listener exist; neither establishes task ownership. No live resource mutation is authorized by an old rehearsal status. Port 3000 is reserved and untouched. Worktree checks affect only task files; dependency installations are shared and avoided; local app server uses a separate port and no shared backend; live/AWS tests remain unverified without current ownership.

The requested read-only development-account check in `us-east-1` found an available research Proxy and
an SSM-online runner with two services still active on an older standby. The controller was
stopped. No lease file established current disposable-event ownership, and the Proxy fails
the event lane's identity guard. Shared workers and resources were left untouched. The user
authorized continuing with local and recorded evidence. Final build dependencies were copied
into the task worktree so application build metadata did not write through the shared install.

## AgentCore verification

Official AWS documentation accessed 2026-10-05:

- [InvokeAgentRuntime](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_InvokeAgentRuntime.html): runtime payload and session API. OAuth callers use HTTPS. The backend's Cognito HTTPS invocation matches this; source revisions and fresh sessions are checked locally. Hosted records demonstrate this older path, not new changes.
- [Evaluate](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_Evaluate.html): synchronous on-demand span evaluation with evaluator ID, input, optional targets and reference inputs; results include labels, values, explanations or errors. This grades a recorded input; it does not execute a repair.
- [Code-based evaluators](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/code-based-evaluators.html): Lambda evaluation using session spans, with a bounded result. The repository packages the same two model judges behind Lambda, verifies retained private result hashes and Lambda identity, and keeps backend judging as default. Repository service evidence notes event fields differing from the documentation example. A code-based provider does not imply that the underlying grading is deterministic.
- [Evaluation types](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/evaluations-types.html): on-demand and online evaluation differ. This repository uses on-demand, not online sampling.
- [Policy enforcement modes](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-enforcement-modes.html): ENFORCE applies authorization decisions; LOG_ONLY logs without blocking. Local schema tests are not an offline Cedar engine. `scripts/prove-policy-boundary.py` makes real signed Gateway requests; hosted DENY/ALLOW evidence is separate from local tests. No enforcement mode is weakened for this exercise.

Runtime configuration/invocation/output: `live_comparison.py` configures Runtime ARN/version, model and cluster; sends scenario, condition and skill; validates answer, observations, trace, hashes and revision. Gateway uses SigV4 from the Runtime execution role; diagnostics login and SQL guard restrict its reads. Participant executor permits bind owner and current target before issuing a single-use authorization; the lane consumes it. `managed_evaluation.py` configures evaluator IDs and private result bucket; its role needs Evaluate, GetEvaluator and scoped result reads. ADOT/Gateway spans support inspection, not an independent business recovery verdict. None needs replacement by a similarly named platform product.

## Adoption order and boundaries

1. Add a Midweek-only exercise adapter around existing cases, immutable writes, proof checks and file layout. Capture observations, never fabricate an execution receipt; explicitly label a recorded fallback.
2. Add expected-behavior and rubric templates, a focused deterministic grader, calibration disagreements, a freeze and stale-result rejection.
3. Bind retained comparison records to the exercise without turning historical grades into current-grader grades or edited-skill evidence. Preserve individual attempts, regressions and execution unknowns.
4. Integrate the seven tasks and a conditional release decision into the existing notebook stages, with shared terms and an exact CLI guide.
5. Run an automated local walkthrough, focused regressions, UI/accessibility checks, and retain timings/screenshots. Keep live capture, fresh comparable agent runs, event reset, private held-out agent evaluation and fresh-participant timing open wherever unproven.

The actual agenda is 120 minutes: 10 opening + 10 setup + 35/20/35 labs + 10 conclusion. The requested 30-minute Midweek target is provisional. Do not silently rewrite Friday or Sunday. Last development-account Midweek onset was 172 seconds and its comparison 430 seconds; these historical measurements contradict a claimed sub-30-second live incident target. A new measured walkthrough cannot be inferred from them.

## Adoption result

The [milestone report](2026-10-05-midweek-result.md) records the implemented local/recorded
path, tests, screenshots, timed automated walkthrough and remaining live integration. User
feedback retained the original six panel names; short subtitles locate the dataset and rubric.
Inner headings are unnumbered. Hints, file transfer controls, skill references and a measurable
team-review export support the exercise. The prior human 80-minute Midweek experience remains
an open timing concern. The implementation makes no new-agent skill-effect or recovery claim.
