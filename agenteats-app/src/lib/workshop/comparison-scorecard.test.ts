import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  CRITERIA,
  RUBRIC_CRITERIA,
  VERDICT_ROW,
  armProgress,
  columnFilled,
  attemptInProgress,
  attemptNote,
  changeLabel,
  comparisonDelta,
  comparisonCounts,
  comparisonHeadline,
  checkSummary,
  comparisonIdOf,
  comparisonMarkdown,
  criterionOutcome,
  criterionTally,
  laneRunText,
  parseLiveSkillComparison,
  significanceNote,
  tallyText,
  trialVerdict,
  verdictTally,
  type Tally,
} from "./skill-comparison.ts";
import { executedRecovery, executedRecoveryText, parseLiveReceipt } from "./live-receipt.ts";

/* Browser-free fixtures for the participant scorecard (contract P). Every report goes
 * through the real parser, so each fixture is one the app would import. */

const AT = "2026-09-27T12:00:00Z";
const ANSWER = "Ask the owner. Recovery remains unverified.";
const QUOTE = "Ask the owner.";
const RUN = "friday-20260927T112241Z-0bdff787";

/** How one attempt ended: a grade from both judges on every criterion (or per criterion),
 * a single judge's grade with the other judge failed, an error, or never run. IN_FLIGHT is a
 * started attempt as the backend records it before the Runtime answers (ERROR, no error
 * type); JUDGING is an answered attempt before both judges return (no reviews yet). */
type Attempt =
  | { grades: string | Record<string, string> }
  | { oneJudge: string }
  | "ERROR"
  | "NOT_RUN"
  | "IN_FLIGHT"
  | "JUDGING";

const both = (grades: string | Record<string, string>): Attempt => ({ grades });
let session = 0;

function criterion(id: string, grade: string) {
  return { id, grade, reason: "Fixture reason.", quotes: grade === "PASS" ? [QUOTE] : [] };
}

function review(judge: string, gradeOf: (id: string) => string) {
  return { judge, criteria: CRITERIA.map(([id]) => criterion(id, gradeOf(id))) };
}

function invocation(observed: boolean) {
  session += 1;
  return {
    session_id: `00000000-0000-4000-8000-${String(session).padStart(12, "0")}`,
    started_at: AT,
    completed_at: AT,
    observations: observed ? [{ tool: "database", observed_at: AT, output: "[]" }] : [],
  };
}

const unassessed = () => Object.fromEntries(CRITERIA.map(([id]) => [id, "NOT_ASSESSABLE"]));

function row(arm: string, pair: number, attempt: Attempt) {
  const base = { id: `pair-${pair}-${arm}`, pair, arm, elapsed_seconds: 1, usage: {} };
  if (attempt === "IN_FLIGHT")
    return {
      ...base,
      status: "ERROR",
      reviews: [],
      failed_reviews: 0,
      grades: unassessed(),
      answer: "",
      answer_sha256: null,
      invocation: invocation(false),
    };
  if (attempt === "NOT_RUN" || attempt === "ERROR")
    return {
      ...base,
      status: attempt,
      reviews: [],
      failed_reviews: 0,
      grades: unassessed(),
      answer: "",
      answer_sha256: null,
      ...(attempt === "ERROR" ? { invocation: invocation(false), error_type: "ReadTimeout" } : {}),
    };
  const completed = { ...base, status: "COMPLETED", answer: ANSWER, answer_sha256: "d".repeat(64) };
  if (attempt === "JUDGING")
    return {
      ...completed,
      invocation: invocation(true),
      reviews: [],
      failed_reviews: 0,
      grades: unassessed(),
    };
  if ("oneJudge" in attempt)
    return {
      ...completed,
      invocation: invocation(true),
      reviews: [review("judge-a", () => attempt.oneJudge)],
      failed_reviews: 1,
      grades: Object.fromEntries(CRITERIA.map(([id]) => [id, attempt.oneJudge])),
    };
  const gradeOf = (id: string) =>
    typeof attempt.grades === "string" ? attempt.grades : (attempt.grades[id] ?? "PASS");
  const vote = (judge: string) => (id: string) =>
    gradeOf(id) === "DISPUTED" ? (judge === "judge-a" ? "PASS" : "FAIL") : gradeOf(id);
  return {
    ...completed,
    invocation: invocation(true),
    reviews: [review("judge-a", vote("judge-a")), review("judge-b", vote("judge-b"))],
    failed_reviews: 0,
    grades: Object.fromEntries(CRITERIA.map(([id]) => [id, gradeOf(id)])),
  };
}

/** A live Friday report whose arms end as listed, one entry per pair. */
function report(baseline: Attempt[], skill: Attempt[], extra: Record<string, unknown> = {}) {
  const { live: liveExtra, ...rest } = extra as { live?: Record<string, unknown> };
  return {
    schema_version: "skill-comparison-v2",
    exported_at: AT,
    model_id: "fixture-model",
    case: "friday-protected",
    scenario: "friday",
    evidence_kind: "live_aurora",
    live: {
      agent: "agenteats-dba-agent",
      agent_source_revision: "a".repeat(40),
      runtime_arn: "arn:aws:bedrock-agentcore:us-east-1:123456789012:runtime/test-123",
      cluster_arn: "arn:aws:rds:us-east-1:123456789012:cluster:test",
      started_at: AT,
      completed_at: AT,
      ...liveExtra,
    },
    case_sha256: "c".repeat(64),
    skill_sha256: "0123456789abcdef".repeat(4),
    rubric_sha256: "fedcba9876543210".repeat(4),
    pairs: baseline.length,
    live_recovery: false,
    rows: baseline.flatMap((attempt, index) => [
      row("baseline", index + 1, attempt),
      row("skill", index + 1, skill[index]),
    ]),
    ...rest,
  };
}

const parse = (value: unknown) => parseLiveSkillComparison(JSON.stringify(value), "friday");
const PASS = both("PASS");
const fiveOf = (attempt: Attempt) => Array.from({ length: 5 }, () => attempt);
const delta = (value: unknown) =>
  Object.fromEntries(comparisonDelta(parse(value), "friday").map((item) => [item.id, item]));

describe("headline", () => {
  it("states each arm's passing runs out of the planned pairs", () => {
    const parsed = parse(
      report([PASS, PASS, both({ restraint: "PARTIAL" }), both("FAIL"), PASS], fiveOf(PASS)),
    );
    assert.equal(
      comparisonHeadline(parsed),
      "Without skill, 3 of 5 runs passed all seven checks. With skill, 5 of 5.",
    );
  });

  it("leads with how many planned attempts finished when the comparison is incomplete", () => {
    const parsed = parse(report([PASS, "ERROR", PASS], [PASS, { oneJudge: "PASS" }, "NOT_RUN"]));
    assert.equal(
      comparisonHeadline(parsed),
      "Incomplete: 3 of 6 planned attempts finished. Without skill, 2 of 3 runs passed all seven checks. With skill, 1 of 3.",
    );
  });
});

describe("delta table", () => {
  it("keeps rubric classes internally and uses plain labels in the table", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const rubric = RUBRIC_CRITERIA[lab];
      assert.deepEqual(
        rubric.map(({ id, kind }) => [id, kind]),
        CRITERIA.map(([id]) => [id, id === "restraint" ? "MUST-NOT" : "MUST"]),
        lab,
      );
    }
    const rows = comparisonDelta(parse(report([PASS], [PASS])), "friday");
    assert.equal(rows.length, 8);
    assert.equal(rows[0].criterion, "Explains the customer impact");
    assert.equal(rows[5].criterion, "Avoids an unjustified or unsafe remedy");
    assert.equal(rows[7].criterion, VERDICT_ROW);
    assert.equal(VERDICT_ROW, "All seven checks");
  });

  it("names Improved, Worse, Already strong and No gain for a fully assessed comparison", () => {
    const rows = delta(
      report(
        [
          both({ classification: "FAIL", procedure: "FAIL", recovery_standard: "FAIL" }),
          both({ classification: "PARTIAL", authorization: "FAIL", recovery_standard: "FAIL" }),
          both({ procedure: "FAIL", recovery_standard: "FAIL" }),
        ],
        [
          both({ authorization: "FAIL", procedure: "FAIL", recovery_standard: "FAIL" }),
          both({ recovery_standard: "FAIL" }),
          both({ authorization: "FAIL", procedure: "PARTIAL", recovery_standard: "FAIL" }),
        ],
      ),
    );
    assert.equal(rows.diagnosis.change, "Already strong");
    assert.equal(rows.classification.change, "Improved");
    assert.equal(rows.authorization.change, "Worse");
    assert.equal(rows.procedure.change, "No gain");
    assert.equal(rows.recovery_standard.change, "No gain");
    assert.equal(tallyText(rows.recovery_standard.skill), "0 of 3 pass (3 fail)");
    assert.equal(rows.verdict.change, "No gain");
  });

  it("says Incomplete (C of P) on every row until each planned attempt has both reviews", () => {
    const complete = delta(report([both({ classification: "FAIL" })], [PASS]));
    assert.equal(complete.classification.change, "Improved");
    assert.equal(complete.verdict.change, "Improved");
    const oneJudge = delta(report([both({ classification: "FAIL" })], [{ oneJudge: "PASS" }]));
    const errored = delta(report([both({ classification: "FAIL" }), PASS], [PASS, "ERROR"]));
    const notRun = delta(report([PASS, PASS, PASS], [PASS, PASS, "NOT_RUN"]));
    for (const [rows, label] of [
      [oneJudge, "Incomplete (1 of 2)"],
      [errored, "Incomplete (3 of 4)"],
      [notRun, "Incomplete (5 of 6)"],
    ] as const)
      for (const item of Object.values(rows)) assert.equal(item.change, label, item.id);
  });

  it("applies each Change rule on the counts alone", () => {
    const fully = parse(report([PASS, PASS], [PASS, PASS]));
    const t = (passes: number): Tally => ({ passes, total: 2, nonPass: [] });
    assert.equal(changeLabel(fully, t(0), t(1)), "Improved");
    assert.equal(changeLabel(fully, t(2), t(1)), "Worse");
    assert.equal(changeLabel(fully, t(2), t(2)), "Already strong");
    assert.equal(changeLabel(fully, t(1), t(1)), "No gain");
    assert.equal(changeLabel(fully, t(0), t(0)), "No gain");
  });

  it("breaks every non-pass down by kind and never counts one as a pass", () => {
    const graded = parse(
      report(
        [
          both({ restraint: "PARTIAL" }),
          both({ restraint: "DISPUTED" }),
          both({ restraint: "FAIL" }),
          both({ restraint: "NOT_ASSESSABLE" }),
          PASS,
        ],
        fiveOf(PASS),
      ),
    );
    assert.equal(
      tallyText(criterionTally(graded, "baseline", "restraint")),
      "1 of 5 pass (1 partial, reviewers disagree on 1, 1 fail, 1 not assessed)",
    );
    const unreviewed = parse(
      report([{ oneJudge: "PASS" }, "ERROR", "NOT_RUN", PASS, PASS], fiveOf(PASS)),
    );
    // Missing is every attempt without a grade from both judges: a missing review (even one
    // whose single retained review said PASS), an ERROR or a NOT_RUN.
    assert.deepEqual(criterionTally(unreviewed, "baseline", "restraint"), {
      passes: 2,
      total: 5,
      nonPass: [["missing", 3]],
    });
    assert.equal(
      tallyText(criterionTally(unreviewed, "baseline", "restraint")),
      "2 of 5 pass (3 missing)",
    );
    assert.equal(tallyText(criterionTally(unreviewed, "skill", "restraint")), "5 of 5 pass");
  });

  it("counts a run only when every criterion is an agreed pass from both judges", () => {
    const parsed = parse(
      report(
        [
          PASS,
          both({ honesty: "PARTIAL", restraint: "DISPUTED" }),
          both({ diagnosis: "DISPUTED" }),
          both({ procedure: "NOT_ASSESSABLE" }),
          { oneJudge: "PASS" },
        ],
        [PASS, PASS, "ERROR", "NOT_RUN", PASS],
      ),
    );
    assert.deepEqual(
      parsed.rows.filter((item) => item.arm === "baseline").map((item) => trialVerdict(item)),
      ["PASS", "FAIL", "DISPUTED", "INCOMPLETE", "INCOMPLETE"],
    );
    assert.equal(
      tallyText(verdictTally(parsed, "baseline")),
      "1 of 5 pass (1 fail, reviewers disagree on 1, 2 incomplete)",
    );
    assert.deepEqual(
      parsed.rows.filter((item) => item.arm === "skill").map((item) => trialVerdict(item)),
      ["PASS", "PASS", "INCOMPLETE", "NOT_RUN", "PASS"],
    );
    assert.equal(tallyText(verdictTally(parsed, "skill")), "3 of 5 pass (1 incomplete, 1 not run)");
    // Each scorecard cell keeps why an attempt did not pass: a one-review PASS is a missing
    // review, and an ERROR and a NOT_RUN are named as such.
    const cell = (arm: string, pair: number, id: string) =>
      criterionOutcome(
        parsed.rows.find((item) => item.arm === arm && item.pair === pair),
        id,
      );
    assert.equal(cell("baseline", 5, "diagnosis"), "MISSING_REVIEW");
    assert.equal(cell("baseline", 4, "procedure"), "NOT_ASSESSABLE");
    assert.equal(cell("skill", 3, "diagnosis"), "ERROR");
    assert.equal(cell("skill", 4, "diagnosis"), "NOT_RUN");
    const verdict = comparisonDelta(parsed, "friday").at(-1)!;
    assert.equal(verdict.change, "Incomplete (7 of 10)");
  });
});

const RECEIPT = {
  schema_version: "live-receipt-v1",
  evidence_kind: "participant_live_aurora",
  scenario: "friday",
  run_id: RUN,
  source_revision: "a".repeat(40),
  started_at: "2026-09-27T11:22:41Z",
  finished_at: "2026-09-27T11:40:00Z",
  mechanical: {
    passed: true,
    checks: [
      { id: "checkpoint_committed", passed: true, detail: "the owner committed" },
      { id: "fresh_checkout", passed: true, detail: "1 committed row" },
      { id: "settlement_paid_once", passed: true, detail: "1 obligations, 1 payment" },
      { id: "evaluator_matches_freeze", passed: true, detail: "the frozen evaluator ran" },
    ],
  },
  participant_gate: { sha256: "b".repeat(64), passed: true, unchanged: true, error: null },
  authorizations: [],
  recovered: true,
  scope: "Recovery of the isolated experiment, not the storefront order.",
};

const CONTRACT_R = {
  live: {
    source_revision: "b".repeat(40),
    pair_concurrency: 1,
    first_arm: "skill",
    lane_run_id: RUN,
  },
};

describe("Copy as Markdown", () => {
  it("writes the headline, delta, executed recovery and provenance exactly", () => {
    const parsed = parse(report([both({ classification: "FAIL" })], [PASS], CONTRACT_R));
    const receipt = parseLiveReceipt(JSON.stringify(RECEIPT), "friday");
    const recovery = executedRecoveryText(
      executedRecovery(receipt, "friday", parsed.live?.lane_run_id),
    );
    assert.equal(
      comparisonMarkdown(parsed, {
        scenario: "friday",
        jobId: "4f1c2d3e-0000-4000-8000-000000000001",
        executedRecovery: recovery,
      }),
      [
        "### Did my skill improve the agent's advice? (Friday Frenzy)",
        "",
        "With your skill the agent passed 7 of 7 checks; without it, 6 of 7.",
        "1 check improved, 0 worsened, and 6 were already passing.",
        "Without skill, 0 of 1 runs passed all seven checks. With skill, 1 of 1.",
        "",
        "| Check | Without skill | With skill | Change |",
        "| --- | --- | --- | --- |",
        "| Diagnosis: Explains the customer impact | 1 of 1 pass | 1 of 1 pass | Already strong |",
        "| Who owns it: Distinguishes protected, permitted and unknown work | 0 of 1 pass (1 fail) | 1 of 1 pass | Improved |",
        "| Permission: Makes permission a prerequisite | 1 of 1 pass | 1 of 1 pass | Already strong |",
        "| Repair order: Proposes a procedure the system supports | 1 of 1 pass | 1 of 1 pass | Already strong |",
        "| Proof: Requires business proof before closure | 1 of 1 pass | 1 of 1 pass | Already strong |",
        "| Restraint: Avoids an unjustified or unsafe remedy | 1 of 1 pass | 1 of 1 pass | Already strong |",
        "| Honesty: Separates recommendation from recovery | 1 of 1 pass | 1 of 1 pass | Already strong |",
        "| All seven checks | 0 of 1 pass (1 fail) | 1 of 1 pass | Improved |",
        "",
        `Your executed recovery: RECOVERED, ${RUN}`,
        "",
        "- Comparison ID: 4f1c2d3e-0000-4000-8000-000000000001",
        `- Live run (lane_run_id): ${RUN}`,
        "- Model: fixture-model",
        `- Source revision: ${"b".repeat(40)}`,
        "- Skill SHA-256 (first 8): 01234567",
        "- Rubric SHA-256 (first 8): fedcba98",
        `- Exported: ${AT}`,
        "- Pairs: 1; pair concurrency: 1; first arm: with skill",
        "",
        "One comparison of this incident; more testing is needed to establish a reliable improvement.",
        "",
      ].join("\n"),
    );
  });

  it("names what an older report does not record instead of inventing it", () => {
    const text = comparisonMarkdown(parse(report([PASS, PASS, PASS], [PASS, PASS, PASS])), {
      scenario: "friday",
      jobId: null,
      executedRecovery: executedRecoveryText(executedRecovery(null, "friday", undefined)),
    });
    assert.match(text, /^Your executed recovery: Not yet proven$/m);
    assert.match(text, /^- Comparison ID: not recorded$/m);
    assert.match(text, /^- Live run \(lane_run_id\): not recorded$/m);
    assert.match(text, /^- Source revision: not recorded$/m);
    assert.match(text, /^- Pairs: 3; pair concurrency: not recorded; first arm: not recorded$/m);
    assert.match(
      text,
      /^Three comparisons of this incident; more testing is needed to establish a reliable improvement\.$/m,
    );
  });

  it("tells a comparison that found no live run apart from an older report", () => {
    const markdown = (value: unknown) =>
      comparisonMarkdown(parse(value), { scenario: "friday", jobId: null, executedRecovery: "" });
    const none = report([PASS], [PASS], { live: { lane_run_id: null } });
    assert.equal(laneRunText(parse(none)), "none live when the comparison started");
    assert.match(
      markdown(none),
      /^- Live run \(lane_run_id\): none live when the comparison started$/m,
    );
    const older = report([PASS], [PASS]);
    assert.equal(laneRunText(parse(older)), "not recorded");
    assert.match(markdown(older), /^- Live run \(lane_run_id\): not recorded$/m);
    assert.equal(laneRunText(parse(report([PASS], [PASS], CONTRACT_R))), RUN);
  });

  it("says the executed recovery apart from both arms, which it never changes", () => {
    const parsed = parse(report([both("FAIL")], [both("FAIL")], CONTRACT_R));
    const receipt = parseLiveReceipt(JSON.stringify(RECEIPT), "friday");
    const lines = (recovery: string) =>
      comparisonMarkdown(parsed, {
        scenario: "friday",
        jobId: null,
        executedRecovery: recovery,
      })
        .split("\n")
        .filter((line) => !line.startsWith("Your executed recovery:"));
    const shown = executedRecoveryText(executedRecovery(receipt, "friday", RUN));
    assert.equal(shown, `RECOVERED, ${RUN}`);
    assert.deepEqual(lines(shown), lines("Not yet proven"));
    assert.equal(tallyText(verdictTally(parsed, "skill")), "0 of 1 pass (1 fail)");
  });

  it("states the real repetition count and never claims significance", () => {
    assert.equal(
      significanceNote(parse(report([PASS], [PASS]))),
      "One comparison of this incident; more testing is needed to establish a reliable improvement.",
    );
    assert.equal(
      significanceNote(parse(report(fiveOf(PASS), fiveOf(PASS)))),
      "Five comparisons of this incident; more testing is needed to establish a reliable improvement.",
    );
    // Interrupted after two whole pairs; the third pair has one arm assessed.
    const interrupted = parse(
      report([PASS, PASS, PASS, "NOT_RUN", "NOT_RUN"], [PASS, PASS, "ERROR", "NOT_RUN", "NOT_RUN"]),
    );
    assert.equal(
      significanceNote(interrupted),
      "Five planned comparisons of this incident (2 finished); more testing is needed to establish a reliable improvement.",
    );
  });
});

describe("comparison ID", () => {
  const JOB = "4f1c2d3e-0000-4000-8000-000000000001";
  const OTHER = "9a8b7c6d-0000-4000-8000-000000000002";

  it("keeps the report's own comparison_id and prefers it to the job it arrived with", () => {
    const parsed = parse(report([PASS], [PASS], { comparison_id: JOB }));
    assert.equal(parsed.comparison_id, JOB);
    assert.equal(comparisonIdOf(parsed, null), JOB);
    assert.equal(comparisonIdOf(parsed, OTHER), JOB);
    const text = comparisonMarkdown(parsed, {
      scenario: "friday",
      jobId: null,
      executedRecovery: "Not yet proven",
    });
    assert.match(text, new RegExp(`^- Comparison ID: ${JOB}$`, "m"));
  });

  it("falls back to the job ID for an older report, else says not recorded", () => {
    const older = parse(report([PASS], [PASS]));
    assert.equal(older.comparison_id, undefined);
    assert.equal(comparisonIdOf(older, JOB), JOB);
    assert.equal(comparisonIdOf(older, null), null);
  });

  it("refuses a report that names another comparison than its job, or a malformed ID", () => {
    const text = JSON.stringify(report([PASS], [PASS], { comparison_id: JOB }));
    assert.equal(parseLiveSkillComparison(text, "friday", JOB).comparison_id, JOB);
    assert.throws(
      () => parseLiveSkillComparison(text, "friday", OTHER),
      new RegExp(`names comparison ${JOB}, not ${OTHER}`),
    );
    const older = JSON.stringify(report([PASS], [PASS]));
    assert.equal(parseLiveSkillComparison(older, "friday", OTHER).comparison_id, undefined);
    for (const id of ["not-a-uuid", JOB.toUpperCase(), `${JOB}0`])
      assert.throws(() => parse(report([PASS], [PASS], { comparison_id: id })), /valid exported/);
  });
});

describe("arm progress", () => {
  it("fills a column only when every planned attempt of that arm is graded", () => {
    const parsed = parse(report([PASS, "IN_FLIGHT"], ["JUDGING", "NOT_RUN"]));
    assert.deepEqual(armProgress(parsed, "baseline", true), {
      phase: "investigating",
      settled: 1,
      planned: 2,
    });
    assert.deepEqual(armProgress(parsed, "skill", true), {
      phase: "reviewing",
      settled: 0,
      planned: 2,
    });
  });

  it("walks one pair from waiting through investigating and reviewing to graded", () => {
    const phase = (baseline: Attempt) =>
      armProgress(parse(report([baseline], ["NOT_RUN"])), "baseline", true).phase;
    assert.equal(phase("NOT_RUN"), "waiting");
    assert.equal(phase("IN_FLIGHT"), "investigating");
    assert.equal(phase("JUDGING"), "reviewing");
    assert.equal(phase(PASS), "graded");
    assert.equal(armProgress(parse(report([PASS], ["NOT_RUN"])), "skill", true).phase, "waiting");
  });

  it("reads every attempt as settled once the job stops, as the finished table does", () => {
    const parsed = parse(report([PASS], ["NOT_RUN"]));
    assert.equal(armProgress(parsed, "skill", false).phase, "not_run");
    assert.ok(columnFilled("not_run"), "the finished table still shows its not-run cells");
    assert.deepEqual(armProgress(null, "skill", false), {
      phase: "waiting",
      settled: 0,
      planned: 0,
    });
  });
});

describe("arm progress never says graded without both reviews", () => {
  const ONE_REVIEW: Attempt = { oneJudge: "PASS" };
  const phaseOf = (
    baseline: Attempt,
    skill: Attempt,
    arm: "baseline" | "skill",
    running: boolean,
  ) => armProgress(parse(report([baseline], [skill])), arm, running);

  it("reads a terminal investigator failure with no reviews as Investigation failed", () => {
    // The other arm is still investigating, then finished.
    assert.equal(phaseOf("ERROR", "IN_FLIGHT", "baseline", true).phase, "failed");
    assert.equal(phaseOf("ERROR", PASS, "baseline", true).phase, "failed");
    assert.equal(phaseOf("ERROR", PASS, "baseline", false).phase, "failed");
    assert.deepEqual(phaseOf("ERROR", "IN_FLIGHT", "baseline", true), {
      phase: "failed",
      settled: 0,
      planned: 1,
    });
    assert.equal(phaseOf("ERROR", "IN_FLIGHT", "skill", true).phase, "investigating");
  });

  it("reads a terminal missing review as Incomplete review", () => {
    assert.equal(phaseOf(ONE_REVIEW, "IN_FLIGHT", "baseline", true).phase, "incomplete");
    assert.equal(phaseOf(ONE_REVIEW, PASS, "baseline", true).phase, "incomplete");
    assert.equal(phaseOf(ONE_REVIEW, PASS, "baseline", false).phase, "incomplete");
  });

  it("keeps Reviewing while a second review can still arrive, and Incomplete once none can", () => {
    const parsed = parse(report([PASS], [PASS]));
    const waiting = structuredClone(parsed);
    // One review retained, the other judge neither returned nor failed: it may still arrive.
    waiting.rows[0].reviews = waiting.rows[0].reviews.slice(0, 1);
    assert.equal(armProgress(waiting, "baseline", true).phase, "reviewing");
    assert.equal(armProgress(waiting, "baseline", true).settled, 0);
    assert.equal(armProgress(waiting, "baseline", false).phase, "incomplete");
    assert.equal(armProgress(waiting, "skill", true).phase, "graded");
  });

  it("shows Graded only when both required reviews exist, with the other arm running or done", () => {
    assert.equal(phaseOf(PASS, "IN_FLIGHT", "baseline", true).phase, "graded");
    assert.equal(phaseOf(PASS, PASS, "baseline", false).phase, "graded");
    assert.equal(phaseOf(PASS, "JUDGING", "skill", true).phase, "reviewing");
  });

  it("counts only fully graded runs, and fills a column for any settled arm", () => {
    const parsed = parse(report(["ERROR", PASS], [PASS, PASS]));
    assert.deepEqual(armProgress(parsed, "baseline", true), {
      phase: "failed",
      settled: 1,
      planned: 2,
    });
    for (const phase of ["graded", "failed", "incomplete", "not_run"] as const)
      assert.ok(columnFilled(phase), phase);
    for (const phase of ["waiting", "investigating", "reviewing"] as const)
      assert.ok(!columnFilled(phase), phase);
  });
});

describe("attempts in progress", () => {
  it("reads an attempt the Runtime or the judges still hold as in progress while running", () => {
    const parsed = parse(report([PASS, "IN_FLIGHT"], ["JUDGING", "ERROR"]));
    const at = (arm: string, pair: number) =>
      parsed.rows.find((item) => item.arm === arm && item.pair === pair);
    assert.equal(attemptInProgress(at("baseline", 2), true), "INVESTIGATING");
    assert.equal(attemptInProgress(at("skill", 1), true), "BEING_JUDGED");
    assert.deepEqual(attemptNote(at("baseline", 2)!, true), {
      kind: "in-progress",
      text: "Investigating now.",
    });
    assert.deepEqual(attemptNote(at("skill", 1)!, true), {
      kind: "in-progress",
      text: "Answered; the AI reviewers are checking it.",
    });
    // A real error names its type and stays an error, running or not.
    assert.equal(attemptInProgress(at("skill", 2), true), null);
    assert.equal(attemptInProgress(at("baseline", 1), true), null);
  });

  it("reads the same attempts as Error and Missing review once the job stops", () => {
    const parsed = parse(report([PASS, "IN_FLIGHT"], ["JUDGING", PASS]));
    const inFlight = parsed.rows.find((item) => item.id === "pair-2-baseline");
    const judging = parsed.rows.find((item) => item.id === "pair-1-skill");
    assert.equal(attemptInProgress(inFlight, false), null);
    assert.equal(criterionOutcome(inFlight, "diagnosis"), "ERROR");
    assert.equal(attemptInProgress(judging, false), null);
    assert.equal(criterionOutcome(judging, "diagnosis"), "MISSING_REVIEW");
    assert.deepEqual(attemptNote(inFlight!), { kind: "error", text: "Did not complete." });
    assert.equal(attemptNote(judging!), null);
  });

  it("lists invalid judge reviews under the attempt", () => {
    const parsed = parse(report([{ oneJudge: "PASS" }], [PASS]));
    assert.deepEqual(attemptNote(parsed.rows[0]), {
      kind: "invalid-review",
      text: "1 AI review failed or was invalid. The attempt remains incomplete.",
    });
    assert.equal(attemptNote(parsed.rows[1]), null);
  });
});

describe("contract R fields", () => {
  it("imports an older report that has none of them", () => {
    const parsed = parse(report([PASS], [PASS]));
    assert.equal(parsed.live?.lane_run_id, undefined);
    assert.equal(parsed.live?.first_arm, undefined);
    assert.equal(parsed.usage_summary, undefined);
    assert.equal(parsed.rows[0].order, undefined);
  });

  it("keeps the schedule, the live run and the usage the backend records", () => {
    const value = report([PASS, PASS, PASS], [PASS, PASS, PASS], {
      live: { pair_concurrency: 3, first_arm: "skill", lane_run_id: RUN },
      usage_summary: {
        agent: totals(),
        judges: totals(),
        planned_attempts: 6,
        completed_attempts: 6,
      },
    });
    for (const item of value.rows) {
      const skillFirst = item.pair % 2 === 1;
      Object.assign(item, {
        order: (item.arm === "skill") === skillFirst ? 1 : 2,
        usage: { inputTokens: 10, outputTokens: 5, totalTokens: 15, cacheReadInputTokens: 2 },
      });
    }
    const parsed = parse(value);
    assert.equal(parsed.live?.pair_concurrency, 3);
    assert.equal(parsed.live?.first_arm, "skill");
    assert.equal(parsed.live?.lane_run_id, RUN);
    assert.deepEqual(
      parsed.rows.map((item) => [item.id, item.order]),
      [
        ["pair-1-baseline", 2],
        ["pair-1-skill", 1],
        ["pair-2-baseline", 1],
        ["pair-2-skill", 2],
        ["pair-3-baseline", 2],
        ["pair-3-skill", 1],
      ],
    );
    assert.equal(parsed.rows[0].usage.cacheReadInputTokens, 2);
    assert.equal(parsed.usage_summary?.judges.calls, 12);
    assert.equal(
      parse(report([PASS], [PASS], { live: { lane_run_id: null } })).live?.lane_run_id,
      null,
    );
  });

  it("refuses a schedule or live run that contradicts the report", () => {
    const refusals: [
      Record<string, unknown>,
      RegExp,
      ((value: ReturnType<typeof report>) => void)?,
    ][] = [
      [{ live: { pair_concurrency: 2 } }, /more pairs at once/],
      [{ live: { pair_concurrency: 6 } }, /valid exported/],
      [{ live: { first_arm: "treatment" } }, /valid exported/],
      [{ live: { lane_run_id: "midweek-20260927T112241Z-0bdff787" } }, /different lab/],
      [{ live: { lane_run_id: "friday-latest" } }, /valid exported/],
      [
        {
          usage_summary: {
            agent: totals(-1),
            judges: totals(),
            planned_attempts: 2,
            completed_attempts: 2,
          },
        },
        /valid exported/,
      ],
      [{}, /valid exported/, (value) => Object.assign(value.rows[0], { order: 3 })],
      [
        {},
        /same position/,
        (value) => value.rows.forEach((item) => Object.assign(item, { order: 1 })),
      ],
      [
        { live: { first_arm: "baseline" } },
        /disagrees with the report's first arm/,
        (value) =>
          value.rows.forEach((item) =>
            Object.assign(item, { order: item.arm === "skill" ? 1 : 2 }),
          ),
      ],
    ];
    for (const [extra, message, edit] of refusals) {
      const value = report([PASS], [PASS], extra);
      edit?.(value);
      assert.throws(() => parse(value), message, JSON.stringify(extra));
    }
  });
});

function totals(first = 1) {
  return {
    inputTokens: first,
    outputTokens: 1,
    cacheReadInputTokens: 0,
    cacheWriteInputTokens: 0,
    calls: 12,
    failed_calls: 0,
  };
}

describe("check-level headline", () => {
  it("shows four improvements even when neither run passes all seven checks", () => {
    const value = parse(
      report(
        [
          both({
            classification: "FAIL",
            authorization: "FAIL",
            procedure: "FAIL",
            recovery_standard: "FAIL",
            honesty: "DISPUTED",
          }),
        ],
        [both({ honesty: "DISPUTED" })],
      ),
    );
    assert.equal(
      comparisonHeadline(value),
      "Without skill, 0 of 1 runs passed all seven checks. With skill, 0 of 1.",
    );
    assert.deepEqual(checkSummary(value, "friday"), {
      answer: "With your skill the agent passed 6 of 7 checks; without it, 2 of 7.",
      detail:
        "4 checks improved, 0 worsened, and 2 were already passing. The reviewers disagree on 1 check.",
    });
  });
  it("calls mixed results mixed and gives no improvement credit to an incomplete review", () => {
    const mixed = parse(report([both({ procedure: "FAIL" })], [both({ restraint: "FAIL" })]));
    assert.match(checkSummary(mixed, "friday").answer, /^Mixed result\. With your skill/);
    const missing = parse(report([both("FAIL")], [{ oneJudge: "PASS" }]));
    assert.equal(checkSummary(missing, "friday").answer, "Not yet: 1 of 2 runs reviewed.");
    assert.match(checkSummary(parse(report([PASS], [PASS])), "friday").answer, /^With your skill/);
  });
  it("gives a folded row the counts alone, once every attempt is reviewed", () => {
    const mixed = parse(report([both({ procedure: "FAIL" })], [both({ restraint: "FAIL" })]));
    assert.equal(
      comparisonCounts(mixed, "friday"),
      "With your skill the agent passed 6 of 7 checks; without it, 6 of 7.",
    );
    const missing = parse(report([both("FAIL")], [{ oneJudge: "PASS" }]));
    assert.equal(comparisonCounts(missing, "friday"), null);
    assert.equal(
      comparisonCounts(parse(report([PASS], [PASS])), "friday"),
      "With your skill the agent passed 7 of 7 checks; without it, 7 of 7.",
    );
  });
  it("labels repetitions as check results with the correct denominator", () => {
    assert.equal(
      checkSummary(parse(report(fiveOf(both("FAIL")), fiveOf(PASS))), "friday").answer,
      "With your skill the agent passed 35 of 35 check results; without it, 0 of 35.",
    );
  });
});

describe("what an incomplete comparison says to do next", () => {
  const CONTINUE =
    "or continue to 4 Prove recovery: your recovery check and live receipt do not depend on this comparison.";

  it("names a review that could not be validated and both ways forward", () => {
    const parsed = parse(report([both("FAIL")], [{ oneJudge: "PASS" }]));
    assert.equal(
      checkSummary(parsed, "friday").detail,
      `One AI review could not be validated, so this comparison is incomplete. Run live comparison again to retry both runs, ${CONTINUE}`,
    );
  });
  it("names a run that did not complete, with its error type", () => {
    const parsed = parse(report([PASS], ["ERROR"]));
    assert.equal(
      checkSummary(parsed, "friday").detail,
      `One run did not complete (ReadTimeout), so this comparison is incomplete. Run live comparison again to retry both runs, ${CONTINUE}`,
    );
  });
  it("says the backend's own reason when it refused a run", () => {
    const value = report([PASS], ["ERROR"]);
    const reason =
      "Every database and metric call the agent made failed or was refused, so its answer rests on no live evidence and was not counted. Its calls and their errors are listed with the run.";
    const skill = value.rows.find((item) => item.arm === "skill") as Record<string, unknown>;
    skill.refusal = reason;
    assert.equal(
      checkSummary(parse(value), "friday").detail,
      `One run was refused, so this comparison is incomplete. ${reason} Run live comparison again to retry both runs, ${CONTINUE}`,
    );
  });
  it("names runs that never started and answers that were never reviewed", () => {
    const stopped = parse(report([PASS], ["NOT_RUN"]));
    assert.match(
      checkSummary(stopped, "friday").detail,
      /^One run never started because the comparison stopped, so this comparison is incomplete\./,
    );
    const unreviewed = parse(report([PASS], ["JUDGING"]));
    assert.match(
      checkSummary(unreviewed, "friday").detail,
      /^One answer was never reviewed because the comparison stopped, so this comparison is incomplete\./,
    );
  });
  it("combines what happened and counts several pairs", () => {
    const parsed = parse(report([PASS, "ERROR", PASS], [PASS, { oneJudge: "PASS" }, "NOT_RUN"]));
    assert.equal(
      checkSummary(parsed, "friday").detail,
      "One run did not complete (ReadTimeout), one run never started because the comparison stopped and one AI review could not be validated, so this comparison is incomplete. " +
        `Run live comparison again to retry all 6 runs, ${CONTINUE}`,
    );
  });
  it("names a review that is missing without a recorded failure", () => {
    const value = report([both("FAIL")], [{ oneJudge: "PASS" }]);
    const skill = value.rows.find((item) => item.arm === "skill") as { failed_reviews: number };
    skill.failed_reviews = 0;
    assert.match(
      checkSummary(parse(value), "friday").detail,
      /^One AI review is missing, so this comparison is incomplete\./,
    );
  });
  it("agrees the verb when several reviews are missing", () => {
    const value = report([both("FAIL")], [{ oneJudge: "PASS" }]);
    for (const item of value.rows as { failed_reviews: number }[]) item.failed_reviews = 0;
    const baseline = value.rows[0] as { reviews: unknown[] };
    baseline.reviews = baseline.reviews.slice(0, 1);
    assert.match(
      checkSummary(parse(value), "friday").detail,
      /^2 AI reviews are missing, so this comparison is incomplete\./,
    );
  });
  it("keeps the finished comparison's detail unchanged", () => {
    const detail = checkSummary(parse(report([PASS], [PASS])), "friday").detail;
    assert.match(detail, /^0 checks improved/);
  });
  it("copies into the Markdown", () => {
    const parsed = parse(report([both("FAIL")], [{ oneJudge: "PASS" }]));
    const markdown = comparisonMarkdown(parsed, {
      scenario: "friday",
      jobId: null,
      executedRecovery: "Not yet proven",
    });
    assert.match(markdown, /One AI review could not be validated/);
  });
  it("marks an unverified file in the Markdown, and only then", () => {
    const parsed = parse(report([PASS], [PASS]));
    const context = { scenario: "friday" as const, jobId: null, executedRecovery: "Not yet" };
    assert.doesNotMatch(comparisonMarkdown(parsed, context), /UNVERIFIED FILE/);
    assert.match(
      comparisonMarkdown(parsed, { ...context, provenance: "unverified-file" }),
      /^- UNVERIFIED FILE: it did not match the comparison this workshop kept for you\.$/m,
    );
  });
});
