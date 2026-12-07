# Source review, 10 October 2026

Reviewed source `c6b8565cd215ed14901fd3911929ef3d39d416d3` and the fixes recorded with this
review. This is a local source and regression review, not deployed acceptance or a claim that
every possible failure has been excluded.

## Scope

| Boundary | Review focus |
| --- | --- |
| Participant app | Guided card lifecycle, editable files, optimistic saves, current-run receipts, frozen rubric completion and comparison presentation |
| Backend | Authenticated relay and workspace routes, confined file reads and writes, command leases, durable request deduplication, comparison lifecycle and refusal handling |
| Evaluation | Frozen package binding, calibration, authored child execution, independent recovery evidence and portable kit export |
| Agent and SQL | Diagnostics dispatch, event scope pinning, SQL function allowlist and guarded transport regression coverage |
| Sign-in | Cognito discovery, key retrieval, token exchange, refresh and upstream timeouts |
| Release checks | CI job inventory, package suites, app checks, production build and seven browser suites |

## Fixed findings

1. **P1: Leading comments bypassed the read-only SQL filter.** The general executor allowlist
   permits approved maintenance, but the agent's additional filter checked only the raw text's
   first keyword. A comment before VACUUM, ANALYZE, CREATE INDEX, REINDEX or SET bypassed it.
   Ten regression cases reached a recording executor before the fix; no actual maintenance
   was executed. The filter now accepts only parsed PostgreSQL read statement types and fails
   closed on parse errors. Tests also prove diagnostics refuses these calls before AWS access
   and legitimate commented reads remain admitted. Deploying this fix requires replacing the
   diagnostics Lambda ZIP, which bundles the filter.
2. **P1: Editors ignored deliberate file reverts.** The skill and Python editors permanently
   ignored previously replaced hashes. Restoring one of those versions in Code Editor could
   leave the app showing a different file indefinitely. Reads now carry a save generation:
   only overlapping requests are discarded. New reads of earlier bytes are accepted or shown
   as a conflict under an unsaved draft. Browser regressions exercise both editors.
3. **P2: An unreadable freeze could complete Write skill.** A failed record read used the same
   fallback as a deployment without freezing. The task now stays incomplete until the
   supported freeze can be read. The regression failed before the fix.
4. **P2: Stopped incidents still surfaced as bare ValueError.** The incident check raised
   before the comparison could attach its fixed refusal. Both attempted rows now retain the
   plain-language incident-change reason and remain ungraded. Reproduced in all three labs.
   Failed reviewer calls also include their session and trace IDs in host logs.
5. **P2: Cognito could hang after response headers.** The timeout ended before the body was
   consumed. The deadline now covers a bounded body read, including discovery, signing keys
   and token responses. Regression tests cover a stalled stream, oversized body and retry.
6. **P2: Folding or reopening a guided card remounted its controls.** This lost component
   state, including loader result text. The card now keeps one component tree across these
   transitions. Browser checks preserve control identity and exercise motion and access.
7. **P2: SKILL.md upload validation used the wrong size unit.** Multibyte text could pass the
   browser's character limit and fail the host's byte limit. Upload validation now counts
   UTF-8 bytes and explains the actual limit before sending the file.
8. **P3: A repeated test run could break the answer-leak check.** Its reference-file reader
   tried to read generated `__pycache__` directories as text. It now scans regular files;
   the two existing answer-leak tests reproduce and cover the failure.

## Validation

The new SQL, refusal, freeze and sign-in regressions failed against the reviewed
implementation before the fixes. Final checks ran on that base plus the fixes in this commit:

| Check | Result |
| --- | --- |
| Python packages | 3,345 passed: MCP 491, scenarios 897, evals 45, AgentEats 389 and backend 1,523 |
| Experiments | 3,501 passed, 128 skipped |
| App unit and workshop tests | 1,178 passed |
| Platform tests | 74 passed |
| Browser suites | All seven passed: clickthrough, walk, motion, scenarios, food, induction and journey |
| Typecheck and lint | Passed, no lint warnings |
| Production builds | Hosted Node server and default builds passed |
| Compiled sign-in and checkout integration | Passed against a local OIDC provider, real backend and PostgreSQL 18 |
| PostgreSQL 18 integration | 30 passed in UTC and 30 in America/New_York |
| Other source gates | Pre-commit including mypy, JDK 21 workload compile and credential handoff, CloudFormation lint, release contract and preflight tests passed |
| Dependencies and public files | Python dependency check passed; production npm audit found zero vulnerabilities; public-identity checks passed |
| Diagnostics package | Rebuilt; bundled filter matches source and rejects commented maintenance statements |

The diagnostics ZIP's SHA-256 is
`34984a55af9e3e7d9e3e08797e84225d7e2b9ddb667d85cb96f153d9f15efa5d`;
its `DiagnosticsCodeSha256` is `NJhKVa+ePn2ePgh5foQiXX4rndtmfYXLlvFT2fFe+l0=`.
Logs, failing-before-fix regressions and browser captures are retained locally under
`.local/source-review-2026-10-10/`. Browser tests use labelled fake services. They establish UI
behavior, not live Aurora or model acceptance. The compiled HTTP integration uses real SQL
but a local identity provider; it is not AWS Cognito, Aurora, CloudFront or event acceptance.

## Follow-up review of these fixes

A second pass re-checked each fix against its diff and probed the SQL boundary with statements
the regression list did not hold. Findings 2 to 8 hold as recorded. Three open bugs were fixed:

1. **P1: A write under a read statement still passed both SQL layers.**
   `EXPLAIN ANALYZE SELECT * INTO t2 FROM t` passed the general allowlist, which screened
   `SELECT ... INTO` only at the top level, and the advisory filter, which judged only the top
   statement's type; EXPLAIN ANALYZE runs its statement, so it creates a table. The agent's
   read-only login would still refuse it, but neither guard did. The allowlist now applies its
   INTO screen under EXPLAIN, and the advisory filter refuses a write anywhere in the parsed
   tree (`INSERT`, `UPDATE`, `DELETE`, `MERGE`, `INTO`, `CREATE TABLE AS`, row-locking
   clauses), so it holds on its own. The diagnostics ZIP is rebuilt with it.
2. **P3: The incident-changed refusal named too few causes.** An order placed during the
   comparison or an expired run also changes the recorded state; the reason now names them and
   says to leave the incident as it is until both runs answer.
3. **P3: A refused SKILL.md save said to keep JSON valid.** SKILL.md fell back to the JSON
   files' message. It now says the 32,000-byte UTF-8 limit, as the upload check does.

## Remaining evidence and limits

- The tester's Sunday ValueError cause remains unconfirmed. The stopped-incident refusal is
  a separately reproduced source bug, not a diagnosis of that deployed failure.
- No AWS stack was deployed and no new live Sunday comparison, host journal inspection or
  deployed upload acceptance was performed for this review.
- Local checks used Python 3.13, Node 26, JDK 21 and PostgreSQL 18. CI's Node 22 runtime,
  Linux container/SCRAM jobs and isolated native ARM64 Lambda dependency imports were not run
  locally. The Docker daemon was unavailable. Packaged Python filter checks do not replace
  the ARM64 import gate.
- Participant-authored Python runs with a scrubbed environment and a bounded process group,
  but still has filesystem and network access. This existing sandbox limitation remains.
- Expert rubric calibration, private varied agent cases, repeated comparisons and human
  completion timing remain separate acceptance work. One pair is not proof of a skill effect.
