# AGENTS.md

Instructions for coding agents (Claude Code, Codex, Kiro and others) working in this repository.
`CLAUDE.md` imports this file. It holds rules, layout, commands and pointers. How the workshop
behaves lives in the documents under *Where facts live*; read the one your task touches.

> **Helping a participant during an event?** Follow the Workshop Studio guide for their lab.
> Their work lives in `my-work/<NN-lab>/`, such as `my-work/01-midweek-munch/`. Do not edit scenario sources, recovery check cases or
> the reference implementations. The rest of this file is for maintainers.

## What this repository is

The source for DAT432, *Build eval-driven skills for Aurora PostgreSQL operations*
(aws-samples). AgentEats is a fictional food-delivery app. Participants work three database
incidents in one AgentEats week. For each one they follow the customer symptom, write or review
an operational agent skill, and compare the AgentEats Agent without and with that skill
against live Aurora. They then write a Python recovery check that rejects incomplete fixes and
return to the customer with independent evidence.

Two repositories deliver the workshop:

| Repository | Branch | Owns |
|---|---|---|
| this repository | `main` | app, backend, scenarios, recovery check engine, participant CLI, agents, runbooks, skills, evidence |
| `build-eval-driven-skills-for-aurora-postgresql-operations` (sibling directory) | `mainline` | Workshop Studio pages, CloudFormation, host bootstrap, source-bundle pins |

A Studio event deploys a zip of this repository (the *source bundle*) to `/workshop` on the
Code Editor host.

## Where things live

| Path | Holds |
|---|---|
| `agenteats-app/` | The storefront and Incident Lab, the only UI; its own rules are in `agenteats-app/AGENTS.md` |
| `backend/` | The FastAPI backend (`workshop_backend`): relay routes, lab actions, live comparison, run journal |
| `scripts/workshop.py` | The participant CLI: `.venv/bin/python scripts/workshop.py <command> <lab>` |
| `labs/` | One folder per lab: manifest, runbook, skill scaffold, starter recovery check, cards (`actions.json`), solutions in `reference/` |
| `workshop/` | Lint and card rules (`labs/`), cases and the recovery check engine (`exercises/`), the live runs (`live/`), the coding coach (`coach/`), the skill study (`skill-study/`) |
| `agents/` | The AgentEats Agent, its AgentCore Runtime adapter, and the diagnostics and executor Gateway Lambdas |
| `experiments/scenarios/` | `scenarios.json` (the scenario source) and most repository tests (`tests/`) |
| `agenteats/`, `scenarios/`, `evals/`, `mcp-server/` | Python packages, each tested from its own directory |
| `deploy/` | Workshop templates, the editor launcher, the A2A container and the own-account path |
| `docs/` | Workshop method, contracts, evidence (`evidence/`), reviews and design specs (`superpowers/specs/`) |
| `my-work/`, `.local/` | Ignored by Git: participant work, and maintainer scratch and worktrees |

`docs/repository-guide.md` (*Repository Layout*) has the full map.

## Where facts live

Each fact has one owner. Change it there, and point to it from elsewhere.

| Topic | Owner |
|---|---|
| Rules for changing this repository | this file |
| Live-run rules, the eval loop, the participant journey, scenario internals, the agent platform, Studio stacks, current evidence, **open items** | `docs/build-reference.md` |
| Facilitator brief and the dated record of walks and decisions | `workshop.md` |
| Scenario contract | `experiments/scenarios/scenarios.json`, rendered to `docs/scenarios.md` |
| Grades, counts and labels | the rubrics, rendered to `docs/evaluation-metrics.md` |
| What each Incident Lab button runs | `labs/<NN>/actions.json`, rendered to `docs/behind-every-button.md` |
| Participant exercises, Incident Lab contract, repository maintenance | `docs/workshop-exercises.md`, `docs/incident-lab.md`, `docs/repository-guide.md` |
| Visual design and product voice | `DESIGN.md`, `PRODUCT.md` |
| Public front page | `README.md` |
| Every other document | `docs/README.md` |

## Rules

### Git and the checkout

- Maintainers commit directly to `main` here and `mainline` in the Studio repository, with no
  feature branches. Everyone else forks and opens a pull request, as `CONTRIBUTING.md` describes.
- Parallel agents may build in temporary worktrees under `.local/worktrees/`; their commits
  land on `main` after review, and the worktree and its branch are deleted.
- Keep the checkout clean. `git status` is empty between tasks. Remove what a task creates:
  build output (`agenteats-app/.output`, `agenteats-app/.vercel`), Python caches, stray
  virtualenvs and scratch files. `.local/` keeps only what a tracked file or the ledger cites
  (evidence roots, `midweek-runtime`, the test capture folders), live worktrees, the Studio
  scratch clone, `correspondence` and `studio-proposals`. Archive anything else outside the
  repository before removing it.
- Add no tool attribution to commits or pull requests: no `Co-Authored-By` trailer and no
  "Generated with" footer. The repository is public-facing.
- A reviewer or subagent sharing this worktree must not run `git checkout`, `switch`, `stash`,
  `reset`, `restore` or `clean`. Read history with `git show <ref>:<path>`, or add a separate
  worktree under `.local/`.
- Every source commit makes the Studio bundle stale. See *Workshop Studio bundle*.

### Documents

- A change to behavior, structure or scope updates `workshop.md` and the document that owns the
  area (*Where facts live*) in the same commit. When a change closes an open item in
  `docs/build-reference.md`, delete the item.
- This file changes only when a rule, a command, the layout or a document's ownership changes.
  Never record a feature, a decision, a date or evidence here; that belongs to the owner.
  `test_agent_instructions.py` holds this file under 24 KiB, because Codex reads 32 KiB of
  `AGENTS.md` text by default and `agenteats-app/AGENTS.md` needs the rest, and checks that
  every path it names exists.
- `CLAUDE.md` only imports this file. Personal or machine-specific instructions go in
  `.claude/CLAUDE.md`, which Git ignores; never point a tracked file at an ignored one.
- `README.md` is the public front page, not a feature list. Change it only when something it
  states stops being true: the labs, the six steps, the architecture, the results, the setup or
  the validation commands. Feature detail goes in the docs above, linked from its Learn more.
  `test_readme_front_page.py` holds it to 265 lines and its eleven sections; grow either only on
  purpose, by editing that test.
- Generated pages are edited at their source and re-rendered: `docs/scenarios.md`,
  `docs/evaluation-metrics.md`, `docs/behind-every-button.md` and `docs/psql-toolkit.md` (commands
  under *Validation*).

### Evidence and safety

- Keep evidence boundaries. Local, development-account and hosted-event evidence are different
  things. A recovery check that passes its cases is not live recovery. A missing observation stays
  unknown. Never replace a verdict to make a table pass.
- Nothing in the three scenarios is frozen. The three-incident structure stays. Change a
  scenario value only together with the tests that assert it.
- Keep credentials, account IDs, customer data and `.env` values out of tracked files. Source
  `.env` before AWS calls, because the machine default region may not be the event's
  (`us-east-1`, or `us-west-2` as the fallback Region).
- Public workshop files use contributor roles, not personal names, emails or local home
  paths. Sanitize imported transcripts without changing their results, record redactions
  and new hashes in provenance, and rerender generated pages. Run
  `scripts/check-public-identities.py` on both repositories; review new attributions manually.
- AWS-mutating helpers demand exact expected account and resource identifiers. Keep those
  checks. Never make an Aurora instance publicly accessible.
- When publication is requested, carry it through S3 upload, static URL synchronization, Studio
  commit and push, and a successful build. A Git push alone is not a completed build or deployed
  acceptance.

### Participant-facing copy

- Use one plain name per thing on the participant's screens (CLI output and app): recovery check
  (not gate or evaluator), solution (not reference), Without skill and With skill (not arm or
  baseline), live run (not lane), the lab's services, start the incident (not induce or inject),
  traffic (not workload), test orders (not tagged) and result (not verdict). Code identifiers,
  routes, JSON fields and the `inject` verb keep their names. A participant types `sunday` for
  the third lab; every participant CLI turns it into `superbowl` when it parses the command
  (`backend/workshop_backend/lab_names.py`) and prints `sunday` in its command hints
  (`shown_lab`), so folders, JSON lab IDs and code keep `superbowl`. The agent's tools, the seven
  checks and the receipt's checks show plain labels with their raw names beside them
  (`workshop/labs/tool-labels.json`, `check-titles.json`, `receipt-checks.json`); the raw names
  stay because CloudWatch, the reviewers and the receipt JSON use them. A receipt check shows its
  label beside its ID (`ReceiptCheckName`), and `live <lab> finish` prints each check as
  `PASS <id> (<label>): <detail>`.
- The Incident Lab's on-screen text (`components/ops`, `lib/workshop`) uses no middle dot,
  em-dash or en-dash; use the punctuation the sentence needs. `design-contract.test.ts` (copy
  rule) fails on a new one.

## Validation

`.github/workflows/ci.yml` is the authoritative job list, and `README.md` (*Validation*) lists the
local checks. CI uses Python 3.13.18 (`.python-version`), Node 22.23.5 (`.nvmrc`), JDK 21 and a
PostgreSQL 18 service; `constraints-reinvent-2026.txt` pins every Python package, development
tools included. Run the checks for what you changed, not the full suite:

```bash
# Python: one file, one suite from its own directory, or everything (about 4 minutes)
.venv/bin/python -m pytest -q experiments/scenarios/tests/test_lane.py
(cd backend && ../.venv/bin/python -m pytest -q)
.venv/bin/python scripts/run-tests.py
# Lint, format and types: stage first, with the virtualenv on PATH
git add <paths> && PATH="$PWD/.venv/bin:$PATH" pre-commit run --files <paths>
# App
(cd agenteats-app && npm run typecheck && npm run lint && npm test && npm run test:platform)
```

Before a UI push, build like CI (`export NITRO_PRESET=node-server`, then `npm run build`) and run
`npm run test:browser`: all nine browser suites, four jobs at a time, on a port of its own. Name
suites after `--` to run only those. Among them `clickthrough`, `walk`, `motion` and `fasttrack`:
the first drives Midweek to the testing kit against
`scripts/fake-lab-relay.mjs` (a labelled host for each lab, its tests in `test:platform`), the
second walks all three labs to Finish and fails at a task with no way on, or when a page's
busiest minute passes 300 API requests (half the event WAF's 3,000 in 5 minutes), the third
Midweek's folds frame by frame with animations on, the fourth Friday and Sunday fast-tracked to
the receipt. `npm run dev:lab` serves all three labs on that host (`docs/build-reference.md`,
*Local fake host*). To run one
`test:e2e:<suite>` by itself, export `AGENTEATS_UI_TEST_URL`: when `npm` is a shell alias (some nvm setups), an inline variable before
it is dropped, and a suite silently tests the dev server on port 3000.

Pitfalls:

- The checks fail on any other Python, Node or package version (`test_dependency_lock.py`,
  `node-version.test.mjs`). Rebuild `.venv` with that Python and CI's constrained `pip install`,
  or run `nvm use`; never loosen those checks or the pins to make them pass.
- `scripts/check-java-workloads.py` needs a full JDK 21. The macOS `/usr/bin/javac` stub is not
  enough.
- Export `NITRO_PRESET=node-server` before `npm run build`. An inline prefix is lost through
  some shell aliases.
- Start the app with `npm run dev` in `agenteats-app/`. Set
  `WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT=1` for a local relay, or `/api/workshop/*` answers
  401.
- Never wait for `networkidle` in Playwright. The order tracker polls every 2 seconds.
- Run the browser suites on an idle machine. Headless Chromium draws the lab's map in software,
  so another job using every CPU core can hold the page's main thread past a suite's 30 s
  waits. Compare a red suite's time with its usual one before reading its failure.
- A suite's `route.fetch` passes `maxRetries: 2`: the local server can reset a kept-alive socket
  just as a request reuses it (`ECONNRESET`), which a browser retries by itself and Playwright
  retries only when asked.
- Set `PYTHONDONTWRITEBYTECODE=1` for mutation testing, or stale bytecode can keep running the
  mutant.
- The shared `.venv` installs `agenteats`, `aurora_pg_scenarios`, `aurora_pg_guardrails`,
  `aurora_pg_evals` and `workshop_backend` in editable mode from the main checkout. In a worktree
  under `.local/worktrees/`, set `PYTHONPATH` to the worktree's package roots, or `pytest` tests
  the main checkout's code.
- Worktrees share one `agenteats-app/node_modules`, and Nitro stages its server build inside it
  (`node_modules/.nitro`). Two production builds at once can serve each other's code. Build one
  worktree at a time, and confirm the served asset hash before trusting a browser run.
- The week lanes accept a plaintext `PGSSLMODE` only for `127.0.0.1` and `localhost`. A
  development VM reaching the local server by another name sets `DAT432_DEV_PLAINTEXT_HOST`
  to it; never set it on an event host or in a Studio template.
- `test_superbowl_owner_scram_live.py` needs Linux, `AURORA_LIVE_PG_TESTS=1`, the libpq
  variables for a disposable database that `DAT432_SCRAM_ROLE` owns, `DAT432_SCRAM_PASSWORD`,
  and a `pg_hba.conf` line placed first that requires `scram-sha-256` for that role and
  database; it skips otherwise. Remove the line and reload afterwards.
- `tests_live/` needs a provisioned, disposable cluster. CI runs only the PostgreSQL 18 files
  and the week lanes' live tests, against a `postgres:18.6` container with wal2json and
  `wal_level=logical`. PostgreSQL 18.6 and later also need wal2json in
  `output_plugin_libraries`; `live superbowl start` refuses a server that cannot decode with it.

Generated pages and pinned fixtures:

- After a rubric or renderer edit, re-render `docs/evaluation-metrics.md` with
  `scripts/render-evaluation-metrics.py`, and the Studio copy
  (`content/90-appendix/02-how-grading-works/01-evaluation-metrics/index.en.md`) as below.
  Studio's `validate-content.py` fails when that page differs from what the pinned bundle renders.
- Never point `--studio-out` at a Studio page: the renderer writes the whole page with no
  participant header and no `bundled-reference` markers, which would erase its summary and
  expander. Render to a scratch path, then replace only the text between the Studio page's
  `<!-- bundled-reference:start -->` and `<!-- bundled-reference:end -->` lines with the rendered
  page minus its first five lines (front matter and the blank line). Studio's validator refuses a
  page without the markers.
- After an `actions.json` or renderer edit, re-render `docs/behind-every-button.md` with
  `scripts/render-lab-actions.py`. `test_lab_actions_content.py` fails when the page is stale,
  when a card cites a path or heading that has moved, or when a shown field copies an answer;
  fix the card, not the test.
- After a `psqlrc` or `psql-common.sql` edit, re-render `docs/psql-toolkit.md` with
  `scripts/render-psql-toolkit.py`, and the Studio appendix page `06-psql-toolkit` the same way.
- After a `scenarios.json` edit, re-render with `.venv/bin/python experiments/scenarios/render.py
  --out .local/scenario-study/rendered --docs-out docs/scenarios.md`.
- Pinned fixtures tie each writer to the app's importer. After a deliberate change to what a
  writer produces, rewrite its fixture with the flag below and review the diff:

  | Fixture | Rewrite with | In |
  |---|---|---|
  | comparison report | `DAT432_WRITE_COMPARISON_FIXTURE=1` | `backend/tests/test_comparison_report_fixture.py` |
  | lane receipts | `DAT432_WRITE_RECEIPT_FIXTURES=1` | `experiments/scenarios/tests/test_lane_receipt_fixtures.py` |
  | `backend/tests/mechanism-views.json` | `DAT432_WRITE_MECHANISM_FIXTURE=1` | `backend/tests/test_workspace_mechanism.py` |
  | `backend/tests/agent-calls-view.json` | `DAT432_WRITE_AGENT_CALLS_FIXTURE=1` | `backend/tests/test_workspace_agent_calls.py` |
  | `backend/tests/signals-views.json` | `DAT432_WRITE_SIGNALS_FIXTURE=1` | `backend/tests/test_workspace_signals.py` |
  | `experiments/scenarios/tests/calibration-examples.json` | `DAT432_WRITE_CALIBRATION_FIXTURE=1` | `test_shared_eval_loop.py` |
  | `experiments/scenarios/tests/start-progress-shapes.json` | `DAT432_WRITE_START_PROGRESS_FIXTURE=1` | the three lab runtime tests (`start_progress_pin.py`) |
  | `experiments/scenarios/tests/practice-cases.json` | `DAT432_WRITE_CASES_FIXTURE=1` | `test_practice_callouts.py` |
  | `backend/tests/fast-track-view.json` | `DAT432_WRITE_FAST_TRACK_FIXTURE=1` | `backend/tests/test_fast_track.py` |

  `backend/tests/tool-result-lines.json` holds the result lines both `observe.result_line` and
  the app's `resultLine` must give; no flag rewrites it.

## Workshop Studio bundle

**Bundle contract.** `assets/eval-skills-source.json` records `source_revision`,
`archive_sha256` and `file_count`. `contentspec.yaml` and `static/eval-skills-main.yml` carry
`SourceRevision`, `SourceArchiveSha256` and `InfrastructureRevision`. After every source commit,
run this in the Studio repository with a clean source tree, then run the gates and commit
`mainline`:

```bash
./scripts/build-source-bundle.sh
```

The seven workshop templates and the editor launcher are source-owned under `deploy/templates/`
and `deploy/editor_launcher/`. Studio's `set-source-pins.py` copies them from the pinned source
bundle at repin, and its `--check` verifies parity. `deploy/own-account/deploy.py` is the
own-account path (`check`, `publish`, `deploy`, `status`, `teardown`), documented in
`docs/run-in-your-own-account.md` with its proof under `docs/evidence/`.

Studio gates, run in the Studio repository:

```bash
./scripts/verify-source-bundle.sh ../sample-eval-driven-agent-skills-for-aurora-postgresql
python3 scripts/validate-content.py
python3 scripts/set-source-pins.py --check
python3 scripts/release_assets.py
cfn-lint -t static/eval-skills-main.yml assets/*.yml -r us-east-1,us-west-2
cfn-guard validate --rules scripts/private-origin.guard --data assets/eval-skills-code-editor.yml
cfn-guard validate --rules scripts/live-agent.guard --data assets/eval-skills-live-agent.yml
cfn-guard validate --rules scripts/executor.guard --data assets/eval-skills-agentcore.yml
python3 -m pytest scripts
git diff --check
```

The asset ZIPs under `assets/` are not in Git, and the templates there are copies of the source's
`deploy/templates/`. Assets reach an event through S3 upload, static URL sync until the console
shows **In sync**, Studio Git push, and a Studio build. The stacks themselves are described in
`docs/build-reference.md` (*Workshop Studio stacks*).

## Done means

1. The tests for what changed pass, and pre-commit passes on the changed files with no new
   warning.
2. The owning document and `workshop.md` say what the code now does, in the same commit.
3. Public files carry no personal names, home paths, account IDs or secrets
   (`scripts/check-public-identities.py`).
4. The commit is on `main`, with no attribution, and `git status` is empty.
5. If the change is to reach an event, the Studio bundle is rebuilt and the Studio gates pass.
