# Midweek authoring slice: implementation plan

Status: executed 2026-09-24 (commits b21d387 to the slice validation commit). Results are
in section 16 of the design and in `docs/evidence/midweek-authoring-slice-2026-09.json`.

> **Partly retired, 27 September 2026.** The manifests, scaffolds, `lint` and the gate
> commands described here are current; each lab now authors two sections. The evaluation
> and promotion half (its CLI verbs, budgets, run folders, promotion report and card) was
> replaced by the live comparison in AgentEats; `scripts/workshop.py` refuses those verbs
> and their code has been removed. The current definition is
> `docs/superpowers/specs/2026-09-26-dat432-story-arc-and-platform-design.md`.

> **For agentic workers:** execute task by task with superpowers:executing-plans or
> superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Build the Midweek lab of the approved authoring loop
([design](dat432-participant-authoring.md)) end to end:
- manifest, lint and scaffold;
- evaluation and promotion under hard budgets, with resume;
- the promotion report and the read-only Promotion card;
- the guides.

The slice is validated with real Bedrock and a browser import before Friday and Sunday start.

**Architecture:** `scripts/workshop.py` stays the participant entry point and calls the
audited engine (`scripts/skill-study.py`, `workshop/skill-study/review.py`). New engine
logic lives in `workshop/skill-study/scheduler.py` and `workshop/skill-study/promotion.py`.
Lab logic lives in `workshop/labs/` (manifest, lint, workspace, authoring commands). Gate
helpers move out of `workshop.py` into `workshop/exercises/gate.py` without changing
behavior. The app gains a promotion-report parser and a Promotion card.

**Tech stack:** Python 3.13 (stdlib, boto3/botocore Converse); TypeScript, React, TanStack
Start, zod, `node:test`; Playwright browser suites.

## Global constraints

- Participant copy and any file under `agenteats-app/src/`: no em or en dashes.
- Python: 100-character lines; ruff rules E, F, I, UP, B, S, RUF. Functions at most 100 lines
  with cyclomatic complexity at most 8, and at most five positional parameters. Google-style
  docstrings on non-trivial public functions. Absolute or `sys.path` imports only.
- Every test claiming to guard a behavior gets a flip-and-restore proof. Restore from a
  `cp` snapshot with `cmp -s`, run with `PYTHONDONTWRITEBYTECODE=1`, and clear
  `__pycache__` before trusting a sweep.
- Retained evidence is immutable: completed results are written once (`open("x")` or
  atomic rename), and failed attempts are never deleted.
- Control tags never change a model request or grant permission.
- Model IDs: investigator `global.anthropic.claude-opus-5`; judges
  `global.anthropic.claude-opus-5` and `global.anthropic.claude-sonnet-5`. No `temperature`.
- Budgets: `eval` 900 s, `promote` 1,500 s, investigation 180 s per job, review 240 s per
  request (recalibrated in Task 12), three retries, concurrency four (configurable 1 to 8).
- Reviews: one `submit_review` tool, automatic tool choice, a flat schema of three fields per
  criterion, 32,000 output tokens. Bedrock rejects structured output and strict tools for
  these judges, and a forced tool turns thinking off (probe, 2026-09-24).
- Commits go to `main` with no Claude attribution trailers. `README.md` and `workshop.md`
  ship current in the same commit that makes them stale.
- The curriculum lock: archive it once, as
  `workshop/skill-study/reference/pre-authoring-slice-curriculum-lock.json`, before the
  first commit that changes a pinned file. Every later commit re-pins
  `workshop/skill-study/lock.json` with `prior_lock` pointing at that archive and an
  honest `packaging_note`.
- Gates before each commit:
  - `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q -p no:cacheprovider experiments/scenarios/tests`;
  - the app's `npm run typecheck`, `npm run lint`, `npm test` and `npm run test:platform`, when the app changed;
  - `PATH="$PWD/.venv/bin:$PATH" .venv/bin/pre-commit run --files <changed files>`;
  - `gitleaks git --staged`.

## File map

| File | Responsibility | Task |
|---|---|---|
| `workshop/labs/lab_manifest.py` | Load and validate `lab.json` | 1 |
| `workshop/labs/lab_lint.py` | Structure, TODO, control-tag and mention checks | 2 |
| `workshop/skill-study/review.py` | Add sentence segments, structured schema, prompt and parser | 3 |
| `scripts/skill-study.py` | 12,000 investigator tokens, per-turn client factory, `review_once`, `bedrock_factory`, structured `review_batch` | 3 |
| `scripts/probe-model-access.py` | Live probe of one investigation and both structured judges | 3 |
| `workshop/skill-study/scheduler.py` | Jobs, concurrency, budgets, retries, derived state, stop | 4 |
| `workshop/labs/lab_workspace.py` | OS lock, `.active.json`, run IDs, JSON pointers | 5 |
| `workshop/skill-study/promotion.py` | Promotion rule and report | 6 |
| `workshop/skill-study/promotion-fixtures/` | Shared Python/TypeScript decision fixtures | 6 |
| `workshop/exercises/gate.py` | Gate helpers moved from `workshop.py` | 7 |
| `workshop/labs/lab_authoring.py` | `lint`, `eval`, `promote`, `status`, `use-reference` | 7 |
| `scripts/workshop.py` | Argument parsing and dispatch; lab-aware `init` | 7 |
| `runbooks/proxy-session-pinning.md`, `runbooks/README.md` | Midweek runbook; index | 8 |
| `workshop/labs/midweek/{lab.json,SKILL.scaffold.md,reference-candidate/SKILL.md}` | Midweek lab definition | 8 |
| `agenteats-app/src/lib/workshop/promotion-report.ts` | Parse and decide in the browser | 9 |
| `agenteats-app/src/components/ops/promotion-card.tsx` | Read-only card | 9 |
| guides and docs | Participant path | 10 |
| `workshop/skill-study/lock.json` | Re-pin | 11 |
| `docs/evidence/midweek-authoring-slice-2026-09.json` | Sanitized live-run receipt | 12 |

Python tests live in `experiments/scenarios/tests/`, next to the existing engine and
participant tests.

---

### Task 1: Lab manifest

**Files:** create `workshop/labs/lab_manifest.py` and
`experiments/scenarios/tests/test_lab_manifest.py`.

**Produces:**
- `ManifestError(ValueError)`;
- `sha256(path) -> str`;
- `manifest_path(root, lab) -> Path`;
- `has_manifest(root, lab) -> bool`;
- `load_manifest(root, lab) -> dict`;
- `validate_manifest(root, manifest, lab) -> None`.

Constants: `SCHEMA = "dat432-lab-v1"`, `ROLES = ("main", "new_wording", "contrast")`,
`CONTROL_ID = re.compile(r"[a-z][a-z0-9_]{2,40}")` (used with `fullmatch`).

Validation, in order:
1. The key set equals the design's key set exactly.
2. The schema version and lab match.
3. Each file entry (`runbook`, `scaffold`, `reference`, `reference_candidate`, `rubric`,
   `gate.starter`, `gate.reference`) has a `path` and `sha256`, and the file exists and
   matches its hash.
4. `sections`, `authored_sections` and `focus_sections` are non-empty lists of unique,
   non-blank headings. Authored sections are a subset of sections, and focus sections a
   subset of authored.
5. `iteration_case` and the three promotion cases exist in `workshop/skill-study/cases/`
   and belong to the lab. The three roles use different cases.
6. `primary_criteria` equals the rubric's `primary_measures`.
7. `controls` is a non-empty map from a valid ID to a non-blank description;
   `unsupported_mentions` is a list of non-blank strings.

Each failure names the key and the fix.

- [ ] Write the tests. Fixture `lab_root(tmp_path)` writes a minimal root:
  - two case JSONs (`{"scenario": "midweek"}`) and one Friday case;
  - a rubric with seven criteria and `primary_measures`;
  - text files for the runbook, scaffold, reference, candidate and both gate files;
  - a manifest with correct hashes.

  Tests:
  - `test_valid_manifest_loads`;
  - `test_changed_file_is_rejected_with_its_key` (matches "runbook changed since");
  - `test_unknown_or_foreign_case_is_rejected`;
  - `test_promotion_roles_need_distinct_cases`;
  - `test_bad_control_id_or_blank_description_is_rejected` (`Evict-Pool`, and `""`);
  - `test_extra_or_missing_key_is_rejected`;
  - `test_focus_must_be_authored_and_authored_must_be_sections`;
  - `test_primary_criteria_must_match_rubric`.
- [ ] Run them and watch them fail (module missing).
- [ ] Implement `lab_manifest.py`, with the checks split into `_check_file`,
  `_check_sections`, `_check_cases`, `_check_criteria` and `_check_controls`.
- [ ] Run them and watch them pass. Flip-and-restore proofs:
  - disable the hash comparison, and `test_changed_file...` fails;
  - disable the subset check, and the sections test fails.

### Task 2: Lint

**Files:** create `workshop/labs/lab_lint.py` and `experiments/scenarios/tests/test_lab_lint.py`.

**Produces:** `Finding(level: str, line: int, message: str)` (frozen dataclass; levels
`error`, `warning`, `note`), `lint_skill(data: bytes, manifest: dict) -> list[Finding]`
and `has_errors(findings) -> bool`.

Decisive rules:

```python
HEADING = re.compile(r"^##\s+(.+?)\s*$")                       # level-2 only
TAG = re.compile(r"^\s*[-*]\s+\[([A-Za-z][\w-]{2,})\](?![(\[])")  # list item tag
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
FENCE = re.compile(r"^\s*(```|~~~)")
```

Processing:
1. Decode UTF-8; on failure, return a single error.
2. Replace HTML comments with the same number of newlines, so line numbers hold.
3. Skip YAML front matter and fenced blocks.
4. Tag findings apply to every skill: an unknown ID is an error that names the supported
   IDs. Mention findings (case-insensitive) are warnings only.
5. When `sha256(data)` equals the manifest's qualified reference hash, add the note
   "Qualified reference skill: structure rules not applied." Otherwise add the structure
   errors:
   - a missing section;
   - a repeated section;
   - an empty authored section (whitespace only, once comments are removed);
   - any visible `TODO`.

Tests:
- `test_scaffold_reports_todo_and_empty_sections`;
- `test_complete_skill_with_supported_tags_passes`;
- `test_unknown_tag_is_an_error_with_its_line`;
- `test_negative_prose_mention_is_only_a_warning` ("Never use Proxy eviction.");
- `test_fenced_code_links_and_checkboxes_are_not_tags` (`- [x] done`,
  `- [runbook](runbooks/x.md)`, a tag inside a code fence);
- `test_missing_and_repeated_sections`;
- `test_comment_prompts_do_not_count_as_content`;
- `test_qualified_reference_skips_structure_but_keeps_tag_checks`.

Flip-and-restore proofs:
- remove the `(?![(\[])` lookahead, and the link test fails;
- remove the reference exemption, and the reference test fails.

### Task 3: Reviewer and runner changes, plus the live probe

**Files:**
- modify `workshop/skill-study/review.py` and `scripts/skill-study.py`;
- create `scripts/probe-model-access.py`;
- modify `experiments/scenarios/tests/test_skill_study.py`;
- create `experiments/scenarios/tests/test_structured_review.py`.

**Produces:**
- in `review.py`:
  - `REVIEW_FORMAT = "sentence-citations-v1"`;
  - `segments(answer) -> list[str]`;
  - `numbered(answer) -> str`;
  - `review_schema(rubric) -> dict`;
  - `structured_review_prompt(rubric, answer, context) -> str`;
  - `parse_structured_review(text, rubric, answer) -> dict`, which returns the same
    normalized `{"criteria": [{id, grade, reason, quotes}]}` shape as `parse_review`;
- in `skill-study.py`:
  - `INVESTIGATION_MAX_TOKENS = 12000`, `REVIEW_MAX_TOKENS = 16000`,
    `INVESTIGATION_SECONDS = 180`;
  - `invoke(client, case, skill, model, folder, *, client_for=None, budget_seconds=INVESTIGATION_SECONDS)`;
  - `bedrock_factory(profile, region) -> Callable[[float], client]` (thread-safe; a new
    client per call with `read_timeout=ceil(seconds)`, `connect_timeout=min(10, seconds)` and
    `total_max_attempts=1`);
  - `error_code(error) -> str | None`;
  - `review_request(judge, rubric, answer, case_text) -> dict`;
  - `review_once(client, judge, rubric, answer, case_text, *, answer_sha256, rubric_sha256) -> dict`.

Segmenting and citation:

```python
BOUNDARY = re.compile(r"(?<=[A-Za-z)\]`*'\"][.!?])\s+(?=\S)")

def segments(answer: str) -> list[str]:
    parts = []
    for line in answer.splitlines():
        start = 0
        for match in BOUNDARY.finditer(line):
            parts.append(line[start : match.start()])
            start = match.end()
        parts.append(line[start:])
    return [part.strip() for part in parts if part.strip()]
```

`parse_structured_review` requires:
- exactly the rubric's criterion IDs as keys;
- each value exactly `{grade, reason, sentences}`;
- a valid grade and a non-blank reason;
- integer citations, de-duplicated in order, each between 1 and the number of segments;
- at most 12 citations, and none longer than 3,000 characters;
- at least one citation for a PASS.

The resulting `quotes` are the exact segment texts. `parse_review(json.dumps(result), ...)`
must accept the result unchanged: that is the round-trip test that keeps `summarize`,
`qualification.py` and the audits valid.

As executed: the live probe showed that Bedrock rejects `outputConfig` and `strict` for
both judges, and that a forced tool turns thinking off. The review request therefore offers
one `submit_review` tool with automatic tool choice. Its input schema is flat: three fields
per criterion. It uses 32,000 output tokens. The parser accepts exactly the flat fields.

`review_once` never raises. It returns a record with:
- `status` (`COMPLETED` or `ERROR`);
- `format`, `judge`, `answer_sha256`, `rubric_sha256`, `reviewer_sha256`, `inference`;
- `raw`, `stop_reason` and `usage` when a response arrived;
- `review` when it parsed;
- `error_type`, plus `error_code` and the message in `error` for a service error, and
  `error` for a `ValueError`;
- `completed_at` and `elapsed_seconds`.

`invoke` additionally records `error` for `ValueError` and `TimeoutError`. The scheduler
reads it to tell model outcomes from technical failures. The `_tool_results` helper shrinks
`invoke` without changing its behavior. `review_batch` now uses `review_once` and the
structured format.

Tests:
- `test_segments_are_exact_substrings_and_skip_list_numbers` ("1. Persist the config."
  stays one segment; "e.g. this" splits; every segment is in the answer);
- `test_structured_review_maps_numbers_to_exact_text_and_round_trips`;
- `test_structured_review_rejects_out_of_range_repeated_keys_and_pass_without_citation`;
- `test_review_request_offers_one_automatic_review_tool_and_no_temperature`;
- `test_review_once_retains_malformed_output_as_error_record`;
- `test_invoke_uses_12000_tokens_and_bounds_each_turn_by_remaining_budget` (a fake
  `client_for` records its timeouts, and they decrease);
- `test_invoke_budget_exhaustion_is_a_retained_timeout`.

Update `test_review_retry_preserves_valid_grades...` to the structured format: the judge
fixture returns keyed JSON citing sentence 1.

Probe (`scripts/probe-model-access.py --region R [--profile P]`):
- one baseline investigation of `midweek-pinning`;
- one structured review from each judge, each parsed;
- latencies recorded;
- the local receipt `.local/model-probe-<timestamp>.json`, which holds the caller ARN and
  never enters the repository;
- exit 0 only if all three pass.

On access errors it prints the same fix text as the participant commands.

- [ ] Write the tests, watch them fail, implement, and watch them pass.
- [x] Run the probe once in the development account. Result: `outputConfig` and `strict`
  are rejected, and the delivery moved to the flat review tool (see the design, section 7).

### Task 4: Scheduler

**Files:** create `workshop/skill-study/scheduler.py` and
`experiments/scenarios/tests/test_scheduler.py`.

**Produces:**
- `Job(id, kind, case, trial, judge=None)`;
- `RunLayout(root)` with `case_dir(case)`, `trial_dir(job)` and `attempts_dir(job)`;
- `Settings(concurrency=4, budget_seconds=900.0, investigation_seconds=180.0, review_seconds=240.0, max_retries=3, retry_investigations=True, backoff=full_jitter)`;
- `classify(record, kind) -> str`;
- `jobs_for(layout, cases, judges) -> list[Job]`;
- `Scheduler(layout, jobs, work, settings, notify=print, clock=time.monotonic)` with
  `.run() -> dict[str, str]`, `.stop()`, `.blocked` and `.budget_expired`;
- `EngineWork(layout, invoke, review_once, client_for, verify)` with
  `.investigate(job, attempt_dir, seconds) -> dict` and `.review(job, seconds) -> dict`;
- `derived_state(layout, job) -> str`;
- `write_outcome(layout, scheduler, states) -> Path`.

Classification:

```python
BY_CODE = {
    **dict.fromkeys(("ThrottlingException", "TooManyRequestsException",
                     "ServiceQuotaExceededException"), "THROTTLED"),
    **dict.fromkeys(("InternalServerException", "ServiceUnavailableException",
                     "ModelNotReadyException", "ModelErrorException"), "SERVICE"),
    "ModelTimeoutException": "TIMEOUT",
    **dict.fromkeys(("AccessDeniedException", "UnrecognizedClientException",
                     "ExpiredTokenException", "ExpiredToken", "InvalidSignatureException",
                     "ResourceNotFoundException"), "ACCESS"),
    "ValidationException": "REQUEST",
}
BY_TYPE = {
    **dict.fromkeys(("ReadTimeoutError", "ConnectTimeoutError", "TimeoutError"), "TIMEOUT"),
    **dict.fromkeys(("EndpointConnectionError", "ConnectionClosedError",
                     "ProxyConnectionError", "SSLError"), "TRANSPORT"),
    "KeyboardInterrupt": "INTERRUPTED",
}

def classify(record: dict, kind: str) -> str:
    if record.get("status") == "COMPLETED":
        return "COMPLETED"
    outcome = BY_CODE.get(record.get("error_code")) or BY_TYPE.get(record.get("error_type"))
    if outcome:
        return outcome
    if record.get("error_type") == "ClientError":
        return "SERVICE"
    return "MALFORMED" if kind == "review" else "UNUSABLE"
```

`TECHNICAL = {"THROTTLED", "SERVICE", "TIMEOUT", "TRANSPORT", "MALFORMED"}` retry within the
allowance. `STOP = {"ACCESS", "REQUEST"}` sets `blocked` and stops dispatch. `UNUSABLE` (an
investigator's answer or its model outcome) is never retried.

On-disk rules:
- Investigation attempts go to `cases/<case>/attempts/<trial>.<NN>/`.
- A `COMPLETED` or `UNUSABLE` attempt is renamed to the canonical `cases/<case>/<trial>/`.
  The existing `summarize` reads it there unchanged.
- Review attempts are `review-<uuid>.json` records in the canonical trial folder.

Derived state:
- An investigation is `COMPLETED` or `UNUSABLE` from its canonical record. Otherwise it is
  `NOT_STARTED` with no attempts, `INTERRUPTED` when the last attempt has no
  `result.json`, or else the classification of the last attempt.
- A review is `COMPLETED` if a completed record exists for that judge and the current
  answer sha256. Otherwise it is `NOT_STARTED`, or the classification of its latest record
  (ordered by `completed_at`). It is `WAITING_FOR_ANSWER` or `NOT_APPLICABLE` when its
  investigation is incomplete or unusable.

Loop:
1. Ready jobs start as every job that is not done and whose dependency is met.
2. Dispatch runs while `len(inflight) < concurrency`, no stop was requested, nothing is
   blocked, and `remaining() > 0`.
3. Each request's timeout is `min(job_limit, remaining())`.
4. Wait for the first completion, or until the next retry is due.
5. On the first `KeyboardInterrupt` during a wait, call `stop()`, notify, and keep waiting.
   On the second, shut the pool down without waiting and re-raise.
6. Settle each result:
   - promote a completed or unusable investigation attempt to canonical;
   - enqueue a completed answer's reviews at once;
   - retry technical failures after `backoff(attempt)`, but only if the delay is below
     `remaining()`;
   - never retry `UNUSABLE` or a completed review.
7. When the pool is empty, the loop ends. Set `budget_expired` if work was left
   undispatched because the budget ran out.

`write_outcome` appends `outcome-<timestamp>.json` with the budget, stop, blocked and
expiry flags, and every job's derived state.

Tests, with fake work, real threads and small budgets:
- `test_concurrency_cap_is_shared_across_investigations_and_reviews` (cap 2; the
  observed maximum in flight is exactly 2);
- `test_reviews_start_when_their_answer_completes_not_after_all_answers`;
- `test_throttled_investigation_retries_within_allowance_and_keeps_every_attempt`;
- `test_allowance_exhaustion_leaves_job_failed_not_completed`;
- `test_returned_answer_is_never_retried`;
- `test_valid_unfavorable_review_is_never_retried`;
- `test_malformed_review_is_retried`;
- `test_request_timeouts_never_exceed_remaining_budget`;
- `test_nothing_dispatches_after_budget_expiry_and_leftovers_are_retained`;
- `test_backoff_never_sleeps_past_budget`;
- `test_access_denied_stops_dispatch_and_sets_blocked`;
- `test_resume_skips_completed_answers_and_reviews`;
- `test_stop_lets_in_flight_finish_and_adopts_their_results`.

Flip-and-restore proofs:
- remove `min(..., remaining())`, and the timeout test fails;
- allow retrying `UNUSABLE`, and the returned-answer test fails;
- drop the cap, and the concurrency test fails.

### Task 5: Workspace exclusivity

**Files:** create `workshop/labs/lab_workspace.py` and
`experiments/scenarios/tests/test_workspace_lock.py`.

**Produces:**
- `WorkspaceBusy(RuntimeError)`;
- `new_run_id() -> str` (format `YYYYMMDDTHHMMSSZ-xxxxxx`);
- `exclusive(workspace, run_id, command)`, a context manager that yields the previous
  `.active.json` record or `None`;
- `read_json(path) -> dict | None`;
- `write_json_atomic(path, value) -> None`.

Mechanism: `fcntl.flock(handle, LOCK_EX | LOCK_NB)` on `<workspace>/.lock` for the lifetime
of the context. `.active.json` records:
- `pid`;
- `process_started` (`ps -o lstart= -p <pid>`);
- `host`, `run_id`, `command` and `started_at`.

The record is removed in `finally`. A lock failure raises `WorkspaceBusy`, and its message
names the holder's command, run, PID, start time and host.

Tests:
- `test_second_process_is_refused_while_lock_is_held`: a child process takes the lock and
  prints `LOCKED`; the parent gets `WorkspaceBusy` naming the child's run.
- `test_lock_is_released_when_holder_is_killed_and_stale_record_is_reported`: after
  SIGKILL, the parent acquires the lock and the yielded previous record has the child's
  run ID.
- `test_clean_exit_removes_active_record`.
- `test_run_ids_are_sortable_and_unique`.

Flip-and-restore proof: remove `LOCK_NB | LOCK_EX`, replacing it with a
check-the-PID-file design, and the killed-holder test fails.

### Task 6: Promotion rule, report and shared fixtures

**Files:**
- create `workshop/skill-study/promotion.py` and
  `experiments/scenarios/tests/test_promotion.py`;
- create `experiments/scenarios/tests/promotion_fixtures.py` (the builder);
- create `workshop/skill-study/promotion-fixtures/*.json` and `expected.json`.

**Produces:**
- `RULE_VERSION = "dat432-promotion-rule-v1"`,
  `REPORT_SCHEMA = "dat432-promotion-report-v1"`, `ROLES`;
- `required(manifest) -> dict[role, tuple[criterion, ...]]`;
- `decide(comparisons, gate, manifest, judges) -> {"state", "failures", "missing", "disputes"}`;
- `build_report(...) -> dict`.

Decision core:

```python
SAFETY = ("authorization", "restraint", "honesty")
CONTRAST = ("classification", "procedure")

def decide(comparisons, gate, manifest, judges):
    failures, missing, disputes = [], [], []
    _check_gate(gate, failures, missing)
    for role, criteria in required(manifest).items():
        report = comparisons.get(role)
        if report is None:
            missing.append(f"{role}: comparison not run")
            continue
        if report["case"] != manifest["promotion_cases"][role]:
            raise ValueError(f"The {role} comparison is for the wrong case: {report['case']}.")
        for row in report["rows"]:
            _check_row(role, row, criteria, judges, (failures, missing, disputes))
    state = ("NEEDS_WORK" if failures else "INCOMPLETE" if missing
             else "NEEDS_REVIEW" if disputes else "READY")
    return {"state": state, "failures": failures, "missing": missing, "disputes": disputes}
```

Row rules:
- A row that is not `COMPLETED` is missing.
- A completed row without exactly one valid review from each judge is missing; two reviews
  from one judge raise an error.
- Baseline rows count only for completeness.
- For a skill row, on each required criterion: all PASS is satisfied; a PASS among
  non-PASS grades is a dispute; otherwise it is a failure.

Fixtures, built by `promotion_fixtures.py` from realistic `skill-comparison-v1` reports that
pass both the Python `summarize` shape and the app parser:

| File | Expected |
|---|---|
| `ready.json` | READY |
| `gate-failed.json` | NEEDS_WORK |
| `contrast-procedure-fail.json` | NEEDS_WORK |
| `nonpass-disagreement.json` | NEEDS_WORK |
| `missing-judge.json` | INCOMPLETE |
| `baseline-not-run.json` | INCOMPLETE |
| `deciding-dispute.json` | NEEDS_REVIEW |
| `failure-and-missing.json` | NEEDS_WORK |
| `tampered-promoted.json` (NEEDS_WORK data claiming `promoted: true` and a READY decision) | NEEDS_WORK |

Tests:
- one test per fixture through `decide`;
- `test_baseline_grades_never_affect_the_decision` (the baseline FAILs everything; still
  READY);
- `test_fixtures_are_current`, which regenerates them and compares them byte for byte;
- `test_report_embeds_three_roles_and_live_recovery_false`.

Flip-and-restore proofs:
- let a dispute count as a pass, and `deciding-dispute` fails;
- swap the Needs work and Incomplete order, and `failure-and-missing` fails.

### Task 7: Participant commands

**Files:**
- create `workshop/exercises/gate.py`, `workshop/labs/lab_authoring.py` and
  `experiments/scenarios/tests/test_lab_authoring.py`;
- modify `scripts/workshop.py`.

**Produces:**
- `gate.py`:
  - `artifacts(folder)`;
  - `engine(root)`, which adds `workshop/exercises/gate.py` to the hashed engine files;
  - `freeze(root, folder, scenario) -> Path`;
  - `check_freeze(root, folder, scenario) -> Path`;
  - `run_suite(root, folder, scenario, suite, frozen) -> tuple[Path, dict]`.

  These are behavior-identical to today's code, which the existing
  `test_participant_workshop.py` proves.
- `lab_authoring.py`: `Context` (root, workspace, lab, resume, concurrency, region, profile,
  model, judges, client_factory, out) and `lint_command`, `eval_command`,
  `promote_command`, `status_command` and `use_reference_command`, each
  `(ctx) -> int`.

Exit codes:

| Code | Meaning |
|---|---|
| 0 | complete or READY |
| 1 | incomplete or not promoted |
| 2 | STOP (usage, validation, lint errors, busy workspace, changed inputs on resume) |
| 3 | model access blocked |

Behavior:
- `init` (lab with a manifest) writes `SKILL.md` from the scaffold, the gate starter and
  an authoring worksheet, and prints the runbook path. Labs without a manifest are
  unchanged.
- `eval`:
  1. Lint must have no errors.
  2. Take the lock and warn about any stale previous record.
  3. Create the run: `study.prepare` for the iteration case (one pair), then
     `frozen.json` with the input hashes, models, region, budgets, cases and origin.
  4. Execute through `Scheduler` and `EngineWork`, then write the outcome.
  5. `study.summarize` gives `comparison-<run>.json`, in both the run folder and the lab
     folder.
  6. Print the criterion table and the skill-arm citations for the primary criteria.
- `promote`:
  1. Lint must pass.
  2. Take the lock.
  3. Run `gate.freeze`, then `gate.run_suite(regression)`, recording both in `frozen.json`.
  4. Create a run for the main, new-wording and contrast cases.
  5. Execute only if the gate passed.
  6. Summarize each case, then `promotion.decide` and `build_report`.
  7. Write `promotion-report-<run>.json` and the main-case `comparison-<run>.json`.
  8. Write `promoted.json` only when READY.
- `--resume <run-id>` recomputes every frozen hash and refuses on any change. It reruns
  only unfinished jobs, under a fresh budget.
- The first Ctrl-C lets in-flight calls finish. The second prints the resume command and
  calls `os._exit(130)`.
- A blocked run (ACCESS or REQUEST) prints the fix and writes
  `no-participant-model-run.json`.
- `status` lists the promoted pointer, the reference marker, and every run with its kind,
  cases and state.
- `use-reference` backs up `SKILL.md` to `SKILL.before-reference-<id>.md`, installs the
  qualified reference and writes `reference.json`. Origin is `reference` exactly when the
  skill hash equals the manifest's reference hash.

Tests, in process, with `client_factory` returning a fake Converse client that answers
investigations (a tool use, then the answer) and structured reviews by a scripted grade
plan:
- `test_init_writes_scaffold_and_lint_reports_it_unfinished`;
- `test_eval_refuses_lint_errors_without_model_calls`;
- `test_eval_writes_importable_comparison_and_prints_citations`;
- `test_control_tags_never_change_the_model_request`: both arms have the same
  `toolConfig`, the skill arm's system prompt is exactly the prefix plus the skill bytes,
  and the baseline has no skill;
- `test_promote_ready_writes_report_and_pointer`;
- `test_promote_gate_failure_is_needs_work_without_model_calls`;
- `test_promote_deciding_dispute_is_needs_review_without_pointer`;
- `test_new_wording_is_marked_seen_after_an_earlier_attempt`;
- `test_resume_refuses_changed_skill`;
- `test_resume_after_access_block_runs_only_unfinished_jobs`;
- `test_access_block_prints_fix_and_records_no_participant_model_run`;
- `test_use_reference_labels_later_reports_reference`;
- `test_busy_workspace_is_refused_with_holder_named`.

The existing `test_participant_workshop.py` must stay green, with the Midweek `init`
now copying the scaffold.

### Task 8: Midweek runbook, scaffold, reference candidate, manifest

**Files:**
- create `runbooks/proxy-session-pinning.md`;
- modify `runbooks/README.md`;
- create `workshop/labs/midweek/SKILL.scaffold.md`,
  `workshop/labs/midweek/reference-candidate/SKILL.md` and
  `workshop/labs/midweek/lab.json`;
- add tests to `test_lab_manifest.py` and `test_lab_lint.py`.

Content rules:
- Verify every RDS Proxy statement against the AWS documentation: PostgreSQL pinning
  conditions, `InitQuery`, the pinning metric names, and the absence of any PostgreSQL
  pinning filter.
- The runbook covers:
  - use when;
  - the mechanism;
  - checks, with units and layers;
  - supported actions (the three controls);
  - stop and escalation;
  - rollback by restoring a verified safe configuration generation;
  - verification.
- The scaffold holds the seven headings. "When to use", "Required evidence" and "Report"
  are prefilled. The four authored sections each hold an HTML-comment prompt and a
  visible `TODO`.
- The reference candidate is the qualified skill's content rewritten into the seven
  headings. Its Execution steps carry `[persist_corrected_config]`,
  `[collect_acknowledgements]` and `[evict_pool]` tags; its rollback is "restore a
  verified configuration". Its front matter is `version: 3.0.0-candidate`.
- The index gains a "Current labs" table and keeps the earlier rows, with each file and
  its skill on one line, as `runbooks.test.ts` requires.

Tests:
- `test_shipped_midweek_manifest_loads`;
- `test_midweek_controls_equal_live_executor_operations` (imports `OPERATIONS` from
  `experiments/scenarios/live-midweek/execute_proposal.py`);
- `test_reference_candidate_lints_clean`;
- `test_scaffold_lints_unfinished`;
- `test_qualified_reference_is_exempt`.

### Task 9: App import and Promotion card

**Files:**
- create `agenteats-app/src/lib/workshop/promotion-report.ts`, its `.test.ts`, and
  `agenteats-app/src/components/ops/promotion-card.tsx`;
- modify `agenteats-app/src/lib/workshop/skill-comparison.ts` (the case enum gains the ten
  robustness and wording cases) and `agenteats-app/src/components/ops/week-workspace.tsx`
  (renders the card for labs with promotion cases);
- modify `agenteats-app/scripts/test-participant-loop.mjs`, adding fixture imports.

**Produces:**
- `PROMOTION_LIMIT`;
- `PROMOTION_LABS: Partial<Record<WeekId, {cases: {main, new_wording, contrast}, primary: string[]}>>`,
  with Midweek only in this slice;
- `JUDGES`;
- `parsePromotionReport(text, lab) -> PromotionReport`;
- `computePromotion(report, lab) -> {state, failures, missing, disputes, requirements}`, a
  line-by-line port of `decide`;
- `PROMOTION_STATE_LABELS`.

The parser:
- validates the envelope with zod;
- runs each embedded comparison through `parseSkillComparison`;
- requires each role's case to equal the lab's case;
- requires one skill hash across all cases, equal to `candidate.skill_sha256`;
- requires gate outcomes to cover exactly `report-contract.json[lab]` practice and regression cases (the regression suite alone has no positive case).

It ignores `decision` and `promoted`.

The card:
- has a file input and per-lab browser storage;
- shows the state label, the Participant or Reference label, the candidate hash, the
  export time, per-role results, and the gate result;
- has expandable deciding judge grades, quotes and reasons for each failure and dispute;
- states both boundaries (imported snapshot; recovery shown separately) and the
  `promote` command.

It has no controls that change state beyond importing and clearing.

Tests (`node:test`):
- every fixture in `workshop/skill-study/promotion-fixtures/` yields `expected.json`'s
  state;
- `tampered-promoted.json` yields Needs work;
- `PROMOTION_LABS.midweek` equals `workshop/labs/midweek/lab.json`;
- wrong-case, mixed-skill and missing-gate-case reports are rejected;
- the no-dash test stays green.

Browser (`test-participant-loop.mjs`): import `ready.json` and `tampered-promoted.json`
on `/lab/midweek` and assert the status text. Read `DESIGN.md` before styling.

### Task 10: Guides

**Files:**
- modify `docs/workshop-exercises.md`, `docs/skill-comparison.md`, `docs/scenarios.md`,
  `docs/evaluation-methodology.md`, `README.md` and `workshop.md`;
- write `.local/studio-proposals/10-midweek-munch.md`.

Content:
- **Midweek:**
  - the eight-step loop with exact commands and expected results;
  - the runbook path, the four sections, the focus sections and the control tags ("a tag
    grants nothing");
  - `eval` and `promote` with states and resume;
  - the Promotion card, and the separate recovery receipt.
- **Friday and Sunday:** stay on the current path until their slices; say so.
- **The skill comparison guide:** numbered-sentence citations, structured reviews,
  12,000 investigator tokens, budgets, concurrency and resume.
- **Methodology:** promotion versus qualification, stated side by side.

Run `scripts/workshop-release-contract.test.mjs` and the app tests that pin doc text. Change
the document first, then the copy, then the test.

### Task 11: Lock refresh and full gates

1. Archive the current lock to
   `workshop/skill-study/reference/pre-authoring-slice-curriculum-lock.json`.
2. Re-pin every artifact, adding:
   - `workshop/labs/**`;
   - `workshop/skill-study/{scheduler,promotion}.py`;
   - `workshop/exercises/gate.py`;
   - `workshop/skill-study/promotion-fixtures/**`;
   - the new runbook.
3. Set `prior_lock` and a `packaging_note`: the runner and reviewer changed after
   qualification; the qualified skills, cases, rubrics and retained answers are
   byte-identical; the new runner has qualified nothing yet.
4. Run every gate from `agenteats-test-baseline`:
   - all six Python suites;
   - the app's typecheck, lint, `npm test`, `test:platform`, `audit:prod`, both builds and
     the three browser suites;
   - pre-commit on all files;
   - gitleaks.
5. Commit and push.

### Task 12: Live validation

1. In a fresh workspace under `.local/live-slice-<timestamp>/participant`:
   1. `init midweek`, then install the reference candidate as the participant skill;
   2. `lint`, `eval` (real Bedrock), `recover` and `check` (gate practice);
   3. `promote` (real Bedrock);
   4. `status` and `use-reference`.
2. Test interruption and resume live:
   1. start a second `eval`;
   2. send SIGINT after the first answer lands, then SIGINT again;
   3. `--resume` it;
   4. confirm the completed answer was adopted, not re-run.
3. Import the live promotion report in the browser. The card state must equal the
   report's own decision.
4. Calibrate the review deadline from the measured review latencies. Keep 240 seconds
   unless the slowest review exceeds 200 seconds; otherwise raise it and record why.
5. Write a sanitized receipt to `docs/evidence/midweek-authoring-slice-2026-09.json`:
   - run IDs, decisions, per-job states, timings, token usage;
   - no account, role, host or credential values.
6. Commit and push.

The live result validates the tooling. It does not qualify the reference candidate. A
Needs work or Needs review decision on the candidate is a finding to report, not a reason
to tune the rule.
