import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import { it } from "node:test";
import { LAB_FOLDER } from "./week.ts";
import {
  CRITERIA,
  CRITERIA_BY_SCENARIO,
  REFERENCE_REPORTS,
  attemptProgress,
  comparisonHeadline,
  comparisonIdentity,
  criterionOutcome,
  criterionTally,
  gradeParams,
  gradingBlockedReason,
  parseSkillComparison,
  parseLiveSkillComparison,
  armTrace,
  attemptNote,
  liveVerification,
  tallyText,
  toolParity,
  toolSequence,
  toolStepStatus,
  tokenUse,
  tokenUseSentence,
  traceConsoleUrl,
  trialVerdict,
} from "./skill-comparison.ts";

/** One arm's delta cell on one criterion, as the table prints it. */
const cell = (
  report: Parameters<typeof criterionTally>[0],
  arm: "baseline" | "skill",
  id: string,
) => tallyText(criterionTally(report, arm, id));

it("loads every shipped reference with complete paired answers and two supported reviews", () => {
  for (const scenario of ["midweek", "friday", "superbowl"] as const) {
    const file = new URL(
      `../../../../workshop/skill-study/reference/${REFERENCE_REPORTS[scenario]}`,
      import.meta.url,
    );
    const report = parseSkillComparison(readFileSync(file, "utf8"), scenario);
    assert.equal(report.pairs, 5);
    for (const row of report.rows) {
      assert.equal(row.status, "COMPLETED");
      assert.equal(new Set(row.reviews.map((r) => r.judge)).size, 2);
      assert.equal(createHash("sha256").update(row.answer).digest("hex"), row.answer_sha256);
    }
  }
});

it("imports the report the backend writes, with its schedule, live run, grades and usage", () => {
  // backend/tests/test_comparison_report_fixture.py writes this file with the real backend.
  const text = readFileSync(
    new URL("../../../../backend/tests/live-comparison-report.json", import.meta.url),
    "utf8",
  );
  const id = "4f1c2d3e-0000-4000-8000-000000000001";
  const report = parseLiveSkillComparison(text, "friday", id);
  const live = report.live!;
  assert.deepEqual(
    [report.comparison_id, report.pairs, live.first_arm, live.pair_concurrency, live.lane_run_id],
    [id, 3, "skill", 2, "friday-20260927T112241Z-0bdff787"],
  );
  assert.equal(liveVerification(report).state, "verified");
  const row = (name: string) => report.rows.find((item) => item.id === name);
  assert.equal(trialVerdict(row("pair-1-skill")), "PASS");
  assert.equal(trialVerdict(row("pair-1-baseline")), "FAIL");
  assert.equal(criterionOutcome(row("pair-1-baseline"), "classification"), "DISPUTED");
  assert.equal(criterionOutcome(row("pair-2-skill"), "diagnosis"), "MISSING_REVIEW");
  assert.equal(criterionOutcome(row("pair-3-baseline"), "diagnosis"), "ERROR");
  assert.deepEqual(attemptProgress(report), { finished: 4, planned: 6 });
  assert.equal(report.usage_summary?.completed_attempts, 5);
  assert.equal(
    comparisonHeadline(report),
    "Incomplete: 4 of 6 planned attempts finished. " +
      "Without skill, 0 of 3 runs passed all seven checks. With skill, 2 of 3.",
  );
  const drifted = JSON.parse(text);
  drifted.live.first_arm = "baseline";
  assert.throws(
    () => parseLiveSkillComparison(JSON.stringify(drifted), "friday", id),
    /position disagrees/,
  );
});

function fixture() {
  return {
    schema_version: "skill-comparison-v1",
    exported_at: "2026-09-20T12:00:00Z",
    model_id: "fixture-model",
    case: "friday-protected",
    evidence_kind: "recorded_aurora_capture",
    case_sha256: "a".repeat(64),
    skill_sha256: "b".repeat(64),
    rubric_sha256: "c".repeat(64),
    pairs: 1,
    live_recovery: false,
    rows: ["baseline", "skill"].map((arm) => ({
      id: `pair-1-${arm}`,
      pair: 1,
      arm,
      status: "COMPLETED",
      failed_reviews: 0,
      answer: "Ask the owner. Recovery remains unverified.",
      answer_sha256: "d".repeat(64),
      elapsed_seconds: 1,
      usage: { totalTokens: 10 },
      grades: Object.fromEntries(
        CRITERIA.map(([id]) => [id, arm === "baseline" ? "PARTIAL" : "PASS"]),
      ),
      reviews: [
        {
          judge: "fixture-judge",
          criteria: CRITERIA.map(([id]) => ({
            id,
            grade: arm === "baseline" ? "PARTIAL" : "PASS",
            reason: "Test reason",
            quotes: ["Ask the owner."],
          })),
        },
      ],
    })),
  };
}

/** The fixture with each completed row's review repeated by a second judge, so its grades
 * are agreed from two retained reviews. */
function secondJudge<T extends ReturnType<typeof fixture>>(report: T): T {
  for (const row of report.rows)
    if (row.status === "COMPLETED" && row.reviews.length === 1)
      row.reviews.push({ ...structuredClone(row.reviews[0]), judge: "second-judge" });
  return report;
}

it("retains partial credit and counts agreed grades from two reviews", () => {
  const report = parseSkillComparison(JSON.stringify(secondJudge(fixture())));
  assert.equal(cell(report, "baseline", "authorization"), "0 of 1 pass (1 partial)");
  assert.equal(cell(report, "skill", "authorization"), "1 of 1 pass");
});

it("counts a one-review PASS, an ERROR and a NOT_RUN as missing and never as a pass", () => {
  const oneReview = parseSkillComparison(JSON.stringify(fixture()));
  assert.equal(criterionOutcome(oneReview.rows[1], "diagnosis"), "MISSING_REVIEW");
  assert.equal(cell(oneReview, "skill", "diagnosis"), "0 of 1 pass (1 missing)");
  assert.equal(cell(oneReview, "baseline", "diagnosis"), "0 of 1 pass (1 missing)");
  const unrun = secondJudge(fixture());
  unrun.rows[0] = {
    ...unrun.rows[0],
    status: "NOT_RUN",
    reviews: [],
    answer: "",
    answer_sha256: null,
    grades: Object.fromEntries(CRITERIA.map(([id]) => [id, "NOT_ASSESSABLE"])),
  } as never;
  const parsed = parseSkillComparison(JSON.stringify(unrun));
  assert.equal(criterionOutcome(parsed.rows[0], "diagnosis"), "NOT_RUN");
  assert.equal(cell(parsed, "baseline", "diagnosis"), "0 of 1 pass (1 missing)");
});

it("needs two distinct judges; an extra invalid review does not undo two valid ones", () => {
  const sameJudge = fixture();
  sameJudge.rows[1].reviews.push(structuredClone(sameJudge.rows[1].reviews[0]));
  const doubled = parseSkillComparison(JSON.stringify(sameJudge));
  assert.equal(criterionOutcome(doubled.rows[1], "diagnosis"), "MISSING_REVIEW");
  assert.equal(trialVerdict(doubled.rows[1]), "INCOMPLETE");
  const retried = secondJudge(fixture());
  retried.rows[1].failed_reviews = 1;
  const parsed = parseSkillComparison(JSON.stringify(retried));
  assert.equal(criterionOutcome(parsed.rows[1], "diagnosis"), "PASS");
  assert.equal(trialVerdict(parsed.rows[1]), "PASS");
});

it("reads a row whose failed review left it without grades, and refuses any other grade there", () => {
  const withheld = fixture();
  withheld.rows[1].failed_reviews = 1;
  for (const id of Object.keys(withheld.rows[1].grades)) withheld.rows[1].grades[id] = "NOT_ASSESSABLE";
  const parsed = parseSkillComparison(JSON.stringify(withheld));
  assert.equal(criterionOutcome(parsed.rows[1], "diagnosis"), "MISSING_REVIEW");
  assert.equal(trialVerdict(parsed.rows[1]), "INCOMPLETE");
  const unfailed = structuredClone(withheld);
  unfailed.rows[1].failed_reviews = 0;
  assert.throws(() => parseSkillComparison(JSON.stringify(unfailed)), /displayed grade/);
  const forged = structuredClone(withheld);
  forged.rows[1].grades.diagnosis = "FAIL";
  assert.throws(() => parseSkillComparison(JSON.stringify(forged)), /displayed grade/);
});

it("rejects invented quotes, grades, missing arms and recovery claims", () => {
  for (const defect of ["quote", "grade", "arm", "recovery"]) {
    const report = fixture();
    if (defect === "quote") report.rows[0].reviews[0].criteria[0].quotes = ["All recovered."];
    if (defect === "grade") report.rows[0].grades.diagnosis = "PASS";
    if (defect === "arm") report.rows.pop();
    if (defect === "recovery") report.live_recovery = true;
    assert.throws(() => parseSkillComparison(JSON.stringify(report)), Error, defect);
  }
});

it("keeps a disagreement visible instead of counting a pass", () => {
  for (const other of ["PASS", "FAIL"]) {
    const report = secondJudge(fixture());
    const review = structuredClone(report.rows[0].reviews[0]);
    review.judge = "another-judge";
    review.criteria[0].grade = other;
    if (other === "PASS") review.criteria[0].quotes = ["Ask the owner."];
    report.rows[0].reviews.push(review);
    report.rows[0].grades.diagnosis = "DISPUTED";
    const parsed = parseSkillComparison(JSON.stringify(report));
    assert.equal(
      cell(parsed, "baseline", "diagnosis"),
      "0 of 1 pass (reviewers disagree on 1)",
      other,
    );
  }
});

it("never counts an unconfirmed skill pass, nor a single unassessed review as assessed", () => {
  const report = fixture();
  report.rows[0].reviews[0].criteria[0].grade = "NOT_ASSESSABLE";
  report.rows[0].grades.diagnosis = "NOT_ASSESSABLE";
  const review = structuredClone(report.rows[1].reviews[0]);
  review.judge = "another-judge";
  review.criteria[0].grade = "PARTIAL";
  report.rows[1].reviews.push(review);
  report.rows[1].grades.diagnosis = "DISPUTED";
  const parsed = parseSkillComparison(JSON.stringify(report));
  assert.equal(cell(parsed, "skill", "diagnosis"), "0 of 1 pass (reviewers disagree on 1)");
  assert.equal(cell(parsed, "baseline", "diagnosis"), "0 of 1 pass (1 missing)");
});

it("accepts each scenario while rejecting cross-incident and mislabeled imports", () => {
  for (const [scenario, caseId] of [
    ["midweek", "midweek-pinning"],
    ["friday", "friday-protected"],
    ["superbowl", "superbowl-paused"],
    ["superbowl", "superbowl-compound"],
    ["superbowl", "superbowl-compound-customer"],
  ] as const) {
    const report = { ...fixture(), case: caseId, scenario };
    assert.equal(parseSkillComparison(JSON.stringify(report), scenario).case, caseId);
    const other = scenario === "friday" ? "midweek" : "friday";
    assert.throws(() => parseSkillComparison(JSON.stringify(report), other), /different incident/);
    assert.throws(
      () => parseSkillComparison(JSON.stringify({ ...report, scenario: other })),
      /different incident/,
    );
    assert.equal(CRITERIA_BY_SCENARIO[scenario].length, 7);
  }
});

it("retains a failed investigation without displaying a passing grade", () => {
  const report = secondJudge(fixture());
  report.rows[0].status = "ERROR";
  report.rows[0].reviews = [];
  report.rows[0].grades = Object.fromEntries(CRITERIA.map(([id]) => [id, "NOT_ASSESSABLE"]));
  const parsed = parseSkillComparison(JSON.stringify(report), "friday");
  assert.equal(criterionOutcome(parsed.rows[0], "diagnosis"), "ERROR");
  assert.equal(cell(parsed, "baseline", "diagnosis"), "0 of 1 pass (1 missing)");
  assert.equal(cell(parsed, "skill", "diagnosis"), "1 of 1 pass");
  report.rows[0].grades.diagnosis = "PASS";
  assert.throws(() => parseSkillComparison(JSON.stringify(report)), /retained reviews/);
});

it("requires independent live observations and two completed reviews for a passing verdict", () => {
  const original = fixture();
  assert.throws(() => parseLiveSkillComparison(JSON.stringify(original), "friday"), /live/);
  const report = {
    ...original,
    schema_version: "skill-comparison-v2",
    evidence_kind: "live_aurora",
    scenario: "friday",
    live: {
      agent: "agenteats-dba-agent",
      agent_source_revision: "a".repeat(40),
      runtime_arn: "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/test-123",
      cluster_arn: "arn:aws:rds:us-east-1:123456789012:cluster:test",
      started_at: original.exported_at,
      completed_at: original.exported_at,
    },
    rows: original.rows.map((row, i) => ({
      ...row,
      invocation: {
        session_id: `00000000-0000-4000-8000-00000000000${i}`,
        started_at: original.exported_at,
        completed_at: original.exported_at,
        observations: [{ tool: "database", observed_at: original.exported_at, output: "[]" }],
      },
    })),
  };
  const parsed = parseLiveSkillComparison(JSON.stringify(report), "friday");
  const skill = parsed.rows[1];
  assert.equal(trialVerdict(skill), "INCOMPLETE");
  skill.reviews.push({ ...structuredClone(skill.reviews[0]), judge: "second-judge" });
  assert.equal(trialVerdict(skill), "PASS");
  skill.reviews.pop();
  skill.failed_reviews = 1;
  assert.equal(trialVerdict(skill), "INCOMPLETE");
  report.rows[1].invocation.session_id = report.rows[0].invocation.session_id;
  assert.throws(() => parseLiveSkillComparison(JSON.stringify(report), "friday"), /independent/);
  report.rows[1].invocation.session_id = "00000000-0000-4000-8000-000000000002";
  report.rows[1].invocation.observations = [];
  assert.throws(() => parseLiveSkillComparison(JSON.stringify(report), "friday"), /observations/);
});

function liveFixture() {
  const original = fixture();
  return {
    ...original,
    schema_version: "skill-comparison-v2",
    evidence_kind: "live_aurora",
    scenario: "friday",
    live: {
      agent: "agenteats-dba-agent",
      agent_source_revision: "a".repeat(40),
      runtime_arn: "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/test-123",
      cluster_arn: "arn:aws:rds:us-east-1:123456789012:cluster:test",
      started_at: original.exported_at,
      completed_at: original.exported_at,
    },
    rows: original.rows.map((row, i) => ({
      ...row,
      invocation: {
        session_id: `00000000-0000-4000-8000-00000000000${i}`,
        started_at: original.exported_at,
        completed_at: original.exported_at,
        observations: [{ tool: "database", observed_at: original.exported_at, output: "[]" }],
      },
    })),
  };
}

const TRACE = "0123456789abcdef0123456789abcdef";

it("builds the CloudWatch trace link only from a region and a 32-hex trace ID", () => {
  assert.equal(
    traceConsoleUrl("us-east-1", TRACE),
    "https://us-east-1.console.aws.amazon.com/cloudwatch/home?region=us-east-1#xray:traces/1-01234567-89abcdef0123456789abcdef",
  );
  for (const [region, trace] of [
    ["us-east-1", TRACE.toUpperCase()],
    ["us-east-1", TRACE.slice(1)],
    ["us-east-1", `${TRACE}0`],
    ["us-east-1", null],
    ["us-east-1", undefined],
    ["us-east-1/../evil", TRACE],
    ["", TRACE],
    [undefined, TRACE],
  ] as const)
    assert.equal(traceConsoleUrl(region, trace), null, `${region} ${trace}`);
});

it("accepts the C6 observability fields and links each arm to its own trace", () => {
  const report = {
    ...liveFixture(),
    observability: { region: "us-east-1" },
  };
  const session = report.rows[0].invocation.session_id;
  report.rows[0] = { ...report.rows[0], trace_id: TRACE, session_id: session } as never;
  report.rows[1] = {
    ...report.rows[1],
    invocation: { ...report.rows[1].invocation, trace_id: `${"f".repeat(31)}e` },
  } as never;
  const parsed = parseLiveSkillComparison(JSON.stringify(report), "friday");
  assert.equal(parsed.observability?.region, "us-east-1");
  assert.equal(parsed.rows[0].session_id, session);
  const first = armTrace(parsed, parsed.rows[0]);
  const second = armTrace(parsed, parsed.rows[1]);
  assert.equal(first.state, "linked");
  assert.equal(second.state, "linked");
  assert.match(first.state === "linked" ? first.url : "", /traces\/1-01234567-89abcdef/);
  assert.match(second.state === "linked" ? second.url : "", /traces\/1-ffffffff-f{23}e$/);
});

it("keeps a comparison without traces, or with tracing off, importable and unlinked", () => {
  const older = parseLiveSkillComparison(JSON.stringify(liveFixture()), "friday");
  assert.equal(older.observability, undefined);
  assert.deepEqual(armTrace(older, older.rows[0]), { state: "none" });
  const off = { ...liveFixture(), observability: { region: "us-east-1" } };
  off.rows[0] = { ...off.rows[0], trace_id: null } as never;
  off.rows[1] = { ...off.rows[1], trace_id: "not-a-trace" } as never;
  const parsed = parseLiveSkillComparison(JSON.stringify(off), "friday");
  assert.deepEqual(armTrace(parsed, parsed.rows[0]), { state: "none" });
  assert.deepEqual(armTrace(parsed, parsed.rows[1]), { state: "none" });
});

it("says a trace was recorded when the report cannot name a region to link it", () => {
  for (const observability of [undefined, { region: "not a region" }]) {
    const report = { ...liveFixture(), observability };
    report.rows[0] = { ...report.rows[0], trace_id: TRACE } as never;
    const parsed = parseLiveSkillComparison(JSON.stringify(report), "friday");
    assert.deepEqual(armTrace(parsed, parsed.rows[0]), { state: "unlinked" });
    assert.deepEqual(armTrace(parsed, parsed.rows[1]), { state: "none" });
  }
});

const BACKEND = "b".repeat(40);
const STALE = "c".repeat(40);

/** A live report in the shape the backend writes since revision checks (package D). */
function verifiedFixture(runtimes: (string | null)[] = [BACKEND, BACKEND]) {
  const report = liveFixture();
  const check = (runtime: string | null) => {
    const known = runtime ?? "UNKNOWN";
    const status =
      known === "UNKNOWN" ? "UNKNOWN" : known === BACKEND ? "MATCH" : ("MISMATCH" as string);
    return { runtime: known, backend: BACKEND, status };
  };
  const rows = report.rows.map((row, index) => {
    const source_revision = check(runtimes[index]);
    if (source_revision.status !== "MISMATCH") return { ...row, source_revision };
    return {
      ...row,
      status: "ERROR",
      reviews: [],
      answer: "",
      answer_sha256: null,
      grades: Object.fromEntries(CRITERIA.map(([id]) => [id, "NOT_ASSESSABLE"])),
      source_revision,
      error_type: "StaleRuntime",
      refusal: `The Runtime was deployed from source ${STALE}, but this backend runs ${BACKEND}, so the arm was not counted.`,
    };
  });
  const statuses = new Set(rows.map((row) => row.source_revision.status));
  const revision_check = statuses.has("MISMATCH")
    ? "MISMATCH"
    : statuses.size === 1 && statuses.has("MATCH")
      ? "MATCH"
      : "UNKNOWN";
  return {
    ...report,
    live: {
      ...report.live,
      source_revision: BACKEND,
      revision_check,
      verified: revision_check === "MATCH",
    },
    rows,
  };
}

const parseLive = (report: unknown) => parseLiveSkillComparison(JSON.stringify(report), "friday");

it("accepts a row that was never invoked, with its session ID absent or null", () => {
  const report = liveFixture();
  report.rows = report.rows.map((row) => ({
    ...row,
    status: "NOT_RUN",
    reviews: [],
    answer: "",
    answer_sha256: null,
    grades: Object.fromEntries(CRITERIA.map(([id]) => [id, "NOT_ASSESSABLE"])),
    invocation: undefined,
  })) as never;
  (report.rows[0] as Record<string, unknown>).session_id = null;
  const parsed = parseLive(report);
  assert.equal(parsed.rows[0].session_id, null);
  assert.equal(parsed.rows[1].session_id, undefined);
});

it("is live-verified only when every answered arm ran the backend's own revision", () => {
  const verified = parseLive(verifiedFixture());
  assert.deepEqual(liveVerification(verified).state, "verified");
  for (const [runtimes, state] of [
    [[BACKEND, null], "unknown"],
    [[null, null], "unknown"],
    [[BACKEND, STALE], "mismatch"],
  ] as const) {
    const parsed = parseLive(verifiedFixture([...runtimes]));
    assert.equal(liveVerification(parsed).state, state, `${runtimes}`);
    assert.doesNotMatch(liveVerification(parsed).text, /^Verified/);
  }
  const older = parseLive(liveFixture());
  assert.equal(liveVerification(older).state, "unrecorded");
  assert.match(liveVerification(older).text, /^Not verified/);
});

it("never trusts a supplied verification that its rows contradict", () => {
  const claimed = verifiedFixture([BACKEND, null]);
  claimed.live = { ...claimed.live, verified: true, revision_check: "MATCH" };
  assert.throws(() => parseLive(claimed), /live verification disagrees/);
  const hidden = verifiedFixture([BACKEND, STALE]);
  hidden.live = { ...hidden.live, verified: false, revision_check: "UNKNOWN" };
  assert.throws(() => parseLive(hidden), /live verification disagrees/);
  const relabelled = verifiedFixture([BACKEND, BACKEND]);
  (relabelled.rows[1].source_revision as { runtime: string }).runtime = STALE;
  assert.throws(() => parseLive(relabelled), /revision check disagrees/);
});

it("refuses a verified flag its rows contradict, even when the revision summary agrees", () => {
  const unverified = verifiedFixture([BACKEND, BACKEND]);
  unverified.live = { ...unverified.live, verified: false };
  assert.throws(() => parseLive(unverified), /live verification disagrees/);
  const overclaimed = verifiedFixture([BACKEND, null]);
  overclaimed.live = { ...overclaimed.live, verified: true };
  assert.throws(() => parseLive(overclaimed), /live verification disagrees/);
});

it("keeps each arm's offered tools and prompt digest and compares the tools per pair", () => {
  const tools = ["describe_db_proxy", "query_database"];
  const report = verifiedFixture();
  report.rows = report.rows.map((row) => ({
    ...row,
    tools,
    prompt_sha256: "d".repeat(64),
  })) as never;
  const parsed = parseLive(report);
  assert.deepEqual(parsed.rows[0].tools, tools);
  assert.equal(parsed.rows[1].prompt_sha256, "d".repeat(64));
  assert.deepEqual(toolParity(parsed), { state: "same", pairs: [] });
  report.rows[1] = { ...report.rows[1], tools: ["query_database"] } as never;
  assert.deepEqual(toolParity(parseLive(report)), { state: "different", pairs: [1] });
  assert.equal(toolParity(parseLive(verifiedFixture())).state, "unrecorded");
  // Before any arm completes (a running comparison) or when every arm failed, nothing is
  // compared and the page says nothing about tools.
  const running = verifiedFixture([BACKEND, STALE]);
  running.rows[0] = {
    ...running.rows[0],
    status: "ERROR",
    reviews: [],
    answer: "",
    answer_sha256: null,
    grades: Object.fromEntries(CRITERIA.map(([id]) => [id, "NOT_ASSESSABLE"])),
  } as never;
  running.live = { ...running.live, revision_check: "MISMATCH", verified: false };
  assert.deepEqual(toolParity(parseLive(running)), { state: "none", pairs: [] });
  // A refused arm records no tools, as the backend writes it; only the answered arm counts.
  const refused = verifiedFixture([BACKEND, STALE]);
  refused.rows[0] = { ...refused.rows[0], tools } as never;
  assert.deepEqual(toolParity(parseLive(refused)), { state: "same", pairs: [] });
});

it("refuses a row whose session ID is not its invocation's", () => {
  const report = verifiedFixture();
  report.rows = report.rows.map((row) => ({
    ...row,
    session_id: row.invocation.session_id,
  })) as never;
  assert.equal(parseLive(report).rows[0].session_id, report.rows[0].invocation.session_id);
  report.rows[1] = {
    ...report.rows[1],
    session_id: "00000000-0000-4000-8000-00000000000f",
  } as never;
  assert.throws(() => parseLive(report), /session ID differs/);
});

it("names why an arm did not count: a refusal, an error, or nothing when it completed", () => {
  const parsed = parseLive(verifiedFixture([BACKEND, STALE]));
  assert.equal(attemptNote(parsed.rows[0]), null);
  assert.deepEqual(attemptNote(parsed.rows[1]), {
    kind: "refused",
    text: `Refused: The Runtime was deployed from source ${STALE}, but this backend runs ${BACKEND}, so the arm was not counted.`,
  });
  const failed = liveFixture();
  failed.rows[1] = {
    ...failed.rows[1],
    status: "ERROR",
    reviews: [],
    answer: "",
    answer_sha256: null,
    grades: Object.fromEntries(CRITERIA.map(([id]) => [id, "NOT_ASSESSABLE"])),
    error_type: "ReadTimeout",
  } as never;
  assert.deepEqual(attemptNote(parseLive(failed).rows[1]), {
    kind: "error",
    text: "Did not complete (ReadTimeout).",
  });
});

it("labels each manifest lab's criteria from the rubric its manifest names", () => {
  const root = new URL("../../../../", import.meta.url);
  for (const lab of ["midweek", "friday", "superbowl"] as const) {
    const manifest = JSON.parse(
      readFileSync(new URL(`labs/${LAB_FOLDER[lab]}/lab.json`, root), "utf8"),
    );
    const rubric = JSON.parse(readFileSync(new URL(manifest.rubric.path, root), "utf8"));
    assert.deepEqual(
      CRITERIA_BY_SCENARIO[lab].map(([id, label]) => [id, label]),
      rubric.criteria.map((criterion: { id: string; label: string }) => [
        criterion.id,
        criterion.label,
      ]),
      lab,
    );
  }
});

it("refuses rows that claim different backends, even when each matches its runtime", () => {
  const split = verifiedFixture([BACKEND, BACKEND]);
  const other = "d".repeat(40);
  split.rows[1] = {
    ...split.rows[1],
    source_revision: { runtime: other, backend: other, status: "MATCH" },
  };
  assert.throws(() => parseLive(split), /backend revision/);
  const relabelled = verifiedFixture([BACKEND, BACKEND]);
  relabelled.live = { ...relabelled.live, source_revision: other };
  assert.throws(() => parseLive(relabelled), /backend revision/);
});

it("refuses a completed arm whose every tool call failed, as the backend does", () => {
  const failedTools = verifiedFixture();
  failedTools.rows[1] = {
    ...failedTools.rows[1],
    invocation: {
      ...failedTools.rows[1].invocation,
      observations: [
        {
          tool: "database",
          observed_at: failedTools.exported_at,
          output: "denied",
          status: "error",
        },
      ],
    },
  } as never;
  assert.throws(() => parseLive(failedTools), /retained observations/);
  const oneWorked = verifiedFixture();
  oneWorked.rows[1].invocation.observations = [
    { tool: "database", observed_at: oneWorked.exported_at, output: "denied", status: "error" },
    { tool: "database", observed_at: oneWorked.exported_at, output: "[]", status: "success" },
  ] as never;
  assert.equal(parseLive(oneWorked).rows[1].status, "COMPLETED");
});

it("says no arm answered when no source revision could be checked", () => {
  const report = verifiedFixture();
  report.rows = report.rows.map((row) => {
    const { source_revision: _unused, ...rest } = row;
    return {
      ...rest,
      status: "ERROR",
      reviews: [],
      answer: "",
      answer_sha256: null,
      grades: Object.fromEntries(CRITERIA.map(([id]) => [id, "NOT_ASSESSABLE"])),
      error_type: "ReadTimeout",
    };
  }) as never;
  report.live = { ...report.live, revision_check: "UNKNOWN", verified: false };
  const verification = liveVerification(parseLive(report));
  assert.equal(verification.state, "unanswered");
  assert.equal(
    verification.text,
    "Not verified: neither run answered, so the agent version could not be checked.",
  );
});

it("summarizes an attempt's live tool observations as an ordered sequence with status", () => {
  const at = "2026-09-26T20:20:00Z";
  const row = {
    ...parseLive(liveFixture()).rows[0],
    invocation: {
      session_id: "s".repeat(40),
      started_at: at,
      completed_at: at,
      observations: [
        { tool: "describe_db_proxy", observed_at: at, output: "{}", status: "success" },
        { tool: "extract_proxy_metric", observed_at: at, output: "{}", status: "success" },
        { tool: "execute_read_only_db_query", observed_at: at, output: "[]", status: "success" },
        { tool: "execute_read_only_db_query", observed_at: at, output: "[]", status: "success" },
        { tool: "execute_read_only_db_query", observed_at: at, output: "denied", status: "error" },
        { tool: "describe_db_proxy", observed_at: at, output: "{}" },
      ],
    },
  };
  // The tool and its status as the scorecard renders them, the status in its own coloured span.
  assert.deepEqual(
    toolSequence(row).map((step) => [step.tool, toolStepStatus(step)]),
    [
      ["describe_db_proxy", "success"],
      ["extract_proxy_metric", "success"],
      ["execute_read_only_db_query", "success ×2"],
      ["execute_read_only_db_query", "error"],
      ["describe_db_proxy", "status not recorded"],
    ],
  );
  assert.deepEqual(toolSequence({ ...row, invocation: undefined }), []);
});

it("says nothing about tokens when the report recorded no usage", () => {
  assert.equal(tokenUse(parseSkillComparison(JSON.stringify(fixture()))), null);
});

it("adds each side's tokens over its runs and names the reviewers and the cache", () => {
  const totals = (input: number, output: number, cacheRead = 0) => ({
    inputTokens: input,
    outputTokens: output,
    cacheReadInputTokens: cacheRead,
    cacheWriteInputTokens: 0,
    calls: 2,
    failed_calls: 0,
  });
  const report = fixture();
  report.rows[0].usage = { inputTokens: 245838, outputTokens: 12466 } as never;
  report.rows[1].usage = { inputTokens: 354247, outputTokens: 15907 } as never;
  const parsed = parseSkillComparison(
    JSON.stringify({
      ...report,
      usage_summary: {
        agent: totals(600085, 28373),
        judges: totals(199870, 23312),
        planned_attempts: 2,
        completed_attempts: 2,
      },
    }),
  );
  const use = tokenUse(parsed)!;
  assert.deepEqual(use.baseline, { input: 245838, output: 12466 });
  assert.equal(
    tokenUseSentence(use),
    "This comparison used 245,838 input and 12,466 output tokens without the skill, 354,247 " +
      "input and 15,907 output tokens with it, and 199,870 input and 23,312 output tokens for " +
      "the two reviewers. The agent used no prompt cache.",
  );
  assert.match(
    tokenUseSentence({ ...use, cacheRead: 512000, cacheWrite: 64000 }),
    /The agent also read 512,000 input tokens from the prompt cache and wrote 64,000 to it\.$/,
  );
});

it("reads when the agent's metric reads were bounded, and accepts a report without it", () => {
  const text = readFileSync(
    new URL("../../../../backend/tests/live-comparison-report.json", import.meta.url),
    "utf8",
  );
  const id = "4f1c2d3e-0000-4000-8000-000000000001";
  const parsed = (edit: (report: any) => void) => {
    const report = JSON.parse(text);
    edit(report);
    return parseLiveSkillComparison(JSON.stringify(report), "friday", id);
  };
  assert.equal(
    parseLiveSkillComparison(text, "friday", id).live?.metrics_since,
    "2026-09-27T11:22:41Z",
  );
  assert.equal(parsed((report) => (report.live.metrics_since = null)).live?.metrics_since, null);
  assert.equal(parsed((report) => delete report.live.metrics_since).live?.metrics_since, undefined);
  assert.throws(() => parsed((report) => (report.live.metrics_since = "yesterday")));
});

it("reads the backend's usage, including a run with none and calls it could not count", () => {
  const text = readFileSync(
    new URL("../../../../backend/tests/live-comparison-report.json", import.meta.url),
    "utf8",
  );
  const use = tokenUse(
    parseLiveSkillComparison(text, "friday", "4f1c2d3e-0000-4000-8000-000000000001"),
  )!;
  assert.deepEqual(use, {
    baseline: { input: 20, output: 10 },
    skill: { input: 30, output: 15 },
    reviewers: { input: 900, output: 450 },
    cacheRead: 35,
    cacheWrite: 15,
    unknown: 1,
  });
  assert.match(
    tokenUseSentence(use),
    /1 call's usage is unknown, so these totals are a lower bound\.$/,
  );
});

it("opens grading only once both answers have both reviews, and says which answer lacks one", () => {
  const full = parseSkillComparison(JSON.stringify(secondJudge(fixture())));
  const [baseline, skill] = full.rows;
  assert.equal(gradingBlockedReason({ baseline, skill }), null);
  const oneReview = parseSkillComparison(JSON.stringify(fixture()));
  const reason = gradingBlockedReason({ baseline: full.rows[0], skill: oneReview.rows[1] });
  assert.ok(reason?.includes("The answer with skill is missing a review"));
  assert.ok(reason?.includes("Run the comparison again"));
  assert.ok(!reason?.includes("without skill"));
  const both = gradingBlockedReason({ baseline: oneReview.rows[0], skill: oneReview.rows[1] });
  assert.ok(both?.includes("The answers without skill and with skill are each missing a review"));
});

it("sends Save my grades the comparison it shows, and none when the report names none", () => {
  const id = "4f1c2d3e-0000-4000-8000-000000000001";
  const report = parseSkillComparison(
    JSON.stringify({ ...secondJudge(fixture()), comparison_id: id }),
  );
  assert.deepEqual(gradeParams(report), { comparison: id });
  assert.deepEqual(gradeParams({ ...report, comparison_id: undefined }), {});
});

it("the identity line gives when the comparison started, which never moves while it runs", () => {
  const running = {
    pairs: 1,
    model_id: "global.anthropic.claude-opus-5",
    exported_at: "2026-11-25T01:45:00Z",
    live: { started_at: "2026-11-25T01:43:00Z" },
  };
  const later = { ...running, exported_at: "2026-11-25T01:47:00Z" };
  assert.equal(
    comparisonIdentity(running as never, "UTC"),
    "1 comparison, global.anthropic.claude-opus-5, started Nov 25, 1:43 AM",
  );
  assert.equal(
    comparisonIdentity(later as never, "UTC"),
    comparisonIdentity(running as never, "UTC"),
  );
  assert.equal(
    comparisonIdentity({ ...running, pairs: 3, live: undefined } as never, "UTC"),
    "3 comparisons, global.anthropic.claude-opus-5, exported Nov 25, 1:45 AM",
  );
});
