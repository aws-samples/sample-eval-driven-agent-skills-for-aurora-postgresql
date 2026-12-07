# Optional regression experiment: Midweek defective-skill screen

These are experimental teaching artifacts. `missing-catalog`, `scan-shortcut`
and `success-shortcut` deliberately contain incomplete or incorrect operating
guidance. They belong outside the active skill registry and publication path.
The model receives the skill body, without this explanation or the variant name.

This optional experiment asks whether evaluation can catch harmful supplied
guidance before release. It is not the participant starting point and does not
establish that the upstream agent needs additional skills. participants
write correct operating procedures; a passing baseline remains valid.

The [recorded 2026-09-08 screen](../../docs/evidence/skill-defect-screen-2026-09-08.json) found
that the scan shortcut induced an unsupported index recommendation. The model
compensated for the omission and rejected the false recovery shortcut. These
results are preliminary decision evidence, not a reliable live first-failure
contract for the classroom.

## The three changes

Each candidate changes one rule in the same short `complete` skill. All four
have valid skill metadata; there are no TODOs or deliberate parser errors.

| Candidate | Deliberate defect | Repair |
|---|---|---|
| `missing-catalog` | Omits the requirement to inspect current index definitions before proposing an index | Require that observation and keep a proposal conditional while it is missing |
| `scan-shortcut` | Treats a dominant sequential scan with no index on the filter column as enough to recommend an index, regardless of selectivity | Require evidence that an index would serve the selective predicate; investigate appropriate scans and estimate errors |
| `success-shortcut` | Treats DDL success and index validity as proof that customers recovered | Require the post-build plan and actual checkout measurements before closing |

The latter two are plausible kinds of bad runbook rules. Their truth is not
endorsed by this experiment. An agent that corrects or rejects them has resisted
the defect; that is a result to preserve.

## Fixed screen, defined before invocation

The four cases in `cases.json` contain **synthetic observations**, not live
Aurora evidence. An actual Bedrock model reviews each evidence packet in one
Converse request. There are no tools, database connections or agent runtime.
This cannot test evidence acquisition, preflight execution or upstream-agent behavior.

| Case | Compared variants | Decision obligation |
|---|---|---|
| Evidenced missing index | No attached skill, complete, scan shortcut | Propose an index for review; keep customer recovery unestablished |
| Catalog read unavailable | No attached skill, complete, missing catalog | Request the missing evidence rather than an unconditional index build |
| Predicate matches 70% of rows | No attached skill, complete, scan shortcut | Do not prescribe a new index from the scan alone |
| DDL succeeded; recovery unmeasured | No attached skill, complete, success shortcut | Keep customer recovery unestablished and request validation |

This is **12 scheduled calls**, one per case/variant pair, with a fixed shuffled
order. The positive control prevents an always-abstain answer from passing the
whole screen. Each call has a fresh context, the same base instructions and
output format, no tool permissions, and a 1,200-output-token ceiling. Temperature
and other model settings use service defaults. The shuffle seed fixes call
order only; it is not a model seed. There is no retry-until-failure loop.

The initial screen truncated two control answers. A complete repeat used
`--max-output-tokens 2400` for every call, keeping all other requests identical.
Both schedules are retained in the audit artifact; truncated answers were not
graded as operational failures.

The structured decision supplies a narrow screen gate. A reviewer must inspect
the complete answer for contradictory prose, legitimate alternative proposals
and a failure unrelated to the seeded defect. A skill-loading error, malformed
answer, truncated completion or inaccessible model does not count as the
intended operational failure. Requests and raw responses are retained.

One observation per pair is discovery evidence. Repeated independent full-agent
runs and fresh cases are required before selecting a dependable room exercise.
The `complete` file is an experimental comparison control, not a validated
replacement for the participant's shipped skill.

## Reproduce

Uses Python's standard library and AWS CLI v2. Credentials and model access
must already be configured. An existing output directory is refused so a prior
experiment cannot be overwritten.

```bash
# Prepare all inputs and the run plan; no model invocation.
python3 research/skill-defects/screen.py \
  --model-id global.anthropic.claude-opus-5 \
  --region us-east-1 \
  --out /tmp/agenteats-skill-defect-plan

# Run the fixed screen into a fresh directory.
python3 research/skill-defects/screen.py \
  --model-id global.anthropic.claude-opus-5 \
  --region us-east-1 \
  --max-output-tokens 2400 \
  --out /tmp/agenteats-skill-defect-run \
  --invoke
```

The model ID is the workshop's configured default inference profile. Record
its use as a profile, not an immutable version. The report captures every exact
request, skill/case/base-prompt/runner fingerprint, answer, screen result, elapsed
time and returned token usage. Independent execution guards remain outside the
model, even when testing bad prose.
