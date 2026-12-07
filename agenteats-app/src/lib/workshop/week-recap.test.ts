import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { readFileSync } from "node:fs";
import contract from "../../../../workshop/exercises/report-contract.json" with { type: "json" };
import { parseLiveReceipt, type LiveReceipt } from "./live-receipt.ts";
import { parseParticipantReport, type ParticipantReport } from "./participant-report.ts";
import { parseLiveSkillComparison, type SkillComparison } from "./skill-comparison.ts";
import type { WeekId } from "./week.ts";
import type { ReceiptFile, ReportFile } from "./workspace-files.ts";
import {
  checkLines,
  readComparison,
  checkOf,
  liftNote,
  liftOf,
  newestFinished,
  readWeekLab,
  receiptOf,
  rowCheckLines,
  rowSentence,
  runsLabel,
  weekMarkdown,
  weekRow,
  weekRows,
  weekStarted,
  weekSummary,
  weekTiles,
  type ComparisonInput,
  type LabWeekInput,
  type ReceiptInput,
  type ReportInput,
  type WeekRow,
} from "./week-recap.ts";

const json = (path: string) =>
  JSON.parse(readFileSync(new URL(`../../../../${path}`, import.meta.url), "utf8"));
const RECEIPTS = json("experiments/scenarios/tests/lane-receipts.json").receipts;
const CASES: Record<WeekId, { name: string; suite: string; expected: boolean }[]> = json(
  "experiments/scenarios/tests/practice-cases.json",
);
const EXPECTED = Object.fromEntries(
  Object.entries(CASES).map(([lab, cases]) => [
    lab,
    cases.map(({ name, suite, expected }) => ({ name, suite, expected })),
  ]),
) as Record<WeekId, { name: string; suite: string; expected: boolean }[]>;
const COMPARISON_ID = "4f1c2d3e-0000-4000-8000-000000000001";
const EVALUATOR = "a".repeat(64);

/** A fixture receipt, moved onto `run`. */
function receipt(name: string, run?: string): LiveReceipt {
  const body = structuredClone(RECEIPTS[name].receipt);
  if (run) body.run_id = run;
  return parseLiveReceipt(JSON.stringify(body), body.scenario);
}

function receiptFile(body: LiveReceipt, current: string | null): ReceiptFile {
  return {
    lab: body.scenario,
    current_run_id: current,
    receipt_run_id: body.run_id,
    matches_current_run: body.run_id === current,
    receipt: body,
  };
}

/** A report `submit` would write for `lab`: every case passes unless named in `failing`. */
function report(
  lab: WeekId,
  {
    failing = [] as string[],
    suites = ["practice", "regression"] as ("practice" | "regression")[],
  } = {},
): ParticipantReport {
  const at = "2026-10-06T12:00:00+00:00";
  return parseParticipantReport(
    JSON.stringify({
      schema_version: 1,
      evidence_kind: "authored_practice",
      scenario: lab,
      exported_at: at,
      artifacts: { "SKILL.md": "b".repeat(64), "evaluator.py": EVALUATOR },
      suites: suites.map((suite) => {
        const outcomes = contract[lab][suite].map((name: string) => ({
          case: name,
          passed: !failing.includes(name),
        }));
        return {
          suite,
          completed_at: at,
          result_file: `result-${suite}-123456789abc.json`,
          freeze: suite === "regression" ? "freeze-123456789abc.json" : null,
          passed: outcomes.every((row: { passed: boolean }) => row.passed),
          outcomes,
        };
      }),
      history: { results: 2, failed: 0 },
      agent_invoked: false,
      skill_semantics_evaluated: false,
      live_recovery: false,
    }),
    lab,
  );
}

function reportFile(body: ParticipantReport, current = EVALUATOR): ReportFile {
  return {
    lab: body.scenario,
    file: "report-0123456789ab.json",
    exported_at: body.exported_at,
    report: body,
    report_evaluator_sha256: body.artifacts["evaluator.py"],
    current_evaluator_sha256: current,
    matches_current_evaluator: body.artifacts["evaluator.py"] === current,
  };
}

/** The backend's Friday comparison cut to its first pair, which both reviewers graded: without
 * the skill five of seven checks pass (classification disputed, restraint failed). */
/** The digest of the skill the fixture comparison ran with. */
const SKILL_RAN: string = JSON.parse(onePairTextRaw()).skill_sha256;

function onePairTextRaw(): string {
  return JSON.stringify(json("backend/tests/live-comparison-report.json"));
}

/** The eval-artifacts answer holding only SKILL.md with `sha256`. */
function skillFile(sha256: string) {
  return { files: { "SKILL.md": { text: "# skill\n", sha256 } } };
}

function onePairText(): string {
  const raw = json("backend/tests/live-comparison-report.json");
  raw.rows = raw.rows.filter((row: { pair: number }) => row.pair === 1);
  raw.pairs = 1;
  raw.live.pair_concurrency = 1;
  delete raw.usage_summary;
  return JSON.stringify(raw);
}
const onePair = (): SkillComparison =>
  parseLiveSkillComparison(onePairText(), "friday", COMPARISON_ID);
/** The backend's three-pair comparison: one run errored and one review is missing. */
const threePairs = (): SkillComparison =>
  parseLiveSkillComparison(
    readFileSync(
      new URL("../../../../backend/tests/live-comparison-report.json", import.meta.url),
      "utf8",
    ),
    "friday",
    COMPARISON_ID,
  );

const comparisonOf = (report: SkillComparison | null): ComparisonInput =>
  report ? { state: "report", report } : { state: "none" };
const RUN = "friday-20260927T112241Z-0bdff787";
const OTHER = "friday-20261001T090000Z-0a0b0c0d";

function friday(
  parts: { comparison?: boolean; receipt?: boolean; report?: boolean },
  over: Partial<LabWeekInput> = {},
): LabWeekInput {
  const recovered = receipt("friday-checkpoint", RUN);
  return {
    comparison: comparisonOf(parts.comparison ? onePair() : null),
    receipt: parts.receipt
      ? { state: "file", file: receiptFile(recovered, RUN) }
      : { state: "missing" },
    report: parts.report
      ? { state: "file", file: reportFile(report("friday")) }
      : { state: "missing" },
    cases: parts.report ? EXPECTED.friday : null,
    ...over,
  };
}

const NOTHING: LabWeekInput = {
  comparison: { state: "none" },
  receipt: { state: "missing" },
  report: { state: "missing" },
  cases: null,
};

describe("Your week: one lab's row", () => {
  for (const comparison of [false, true])
    for (const hasReceipt of [false, true])
      for (const hasReport of [false, true])
        it(`comparison ${comparison}, receipt ${hasReceipt}, report ${hasReport}`, () => {
          const row = weekRow(
            "friday",
            friday({ comparison, receipt: hasReceipt, report: hasReport }),
          );
          const any = comparison || hasReceipt || hasReport;
          assert.equal(row.state, any ? "started" : "empty");
          assert.deepEqual(
            row.lift,
            comparison
              ? { kind: "graded", without: 5, with: 7, total: 7, pairs: 1 }
              : { kind: "none" },
          );
          assert.deepEqual(
            row.receipt,
            hasReceipt ? { kind: "recovered", passed: 14, total: 14 } : { kind: "none" },
          );
          if (hasReport)
            assert.deepEqual(row.check, {
              kind: "rejected",
              rejected: 23,
              incomplete: 23,
              practice: { rejected: 6, incomplete: 6 },
              regression: { rejected: 17, incomplete: 17 },
              example: "A terminated settlement session",
            });
          else assert.deepEqual(row.check, { kind: "none" });
          if (!any) assert.equal(rowSentence(row), "Friday Frenzy, Omar F: not yet done.");
        });

  it("names the lab's day, lead customer and place", () => {
    const rows = weekRows({ midweek: NOTHING, friday: NOTHING, superbowl: NOTHING });
    assert.deepEqual(
      rows.map((row) => [row.day, row.title, row.customer, row.place]),
      [
        ["Wednesday", "Midweek Munch", "Maya R", "Lower East Side"],
        ["Friday", "Friday Frenzy", "Omar F", "Bed-Stuy"],
        ["Sunday", "Super Bowl Sunday", "Alex K", "Chelsea"],
      ],
    );
    assert.equal(weekStarted(rows), false);
  });
});

describe("Your week: the live receipt", () => {
  it("shows a NOT PROVEN receipt of the current run as not proven, with its counts", () => {
    const failed = receipt("friday-psql-bypass", RUN);
    assert.deepEqual(receiptOf({ state: "file", file: receiptFile(failed, RUN) }, "friday"), {
      kind: "not-proven",
      passed: 10,
      total: 14,
    });
    const row = weekRow("friday", {
      ...NOTHING,
      receipt: { state: "file", file: receiptFile(failed, RUN) },
    });
    assert.equal(row.state, "started");
    assert.match(rowSentence(row), /live recovery NOT PROVEN, 10 of 14 checks passed/);
  });

  it("never counts a receipt from another run", () => {
    const recovered = receipt("friday-checkpoint", RUN);
    const files: ReceiptFile[] = [
      receiptFile(recovered, OTHER),
      receiptFile(recovered, null),
      // The route's label says current, but the receipt itself names another run.
      { ...receiptFile(recovered, RUN), receipt: { ...recovered, run_id: OTHER } },
      { ...receiptFile(recovered, RUN), matches_current_run: false },
      { ...receiptFile(recovered, RUN), receipt_run_id: OTHER },
    ];
    for (const file of files)
      assert.deepEqual(receiptOf({ state: "file", file }, "friday"), { kind: "none" });
    const row = weekRow("friday", { ...NOTHING, receipt: { state: "file", file: files[0] } });
    assert.equal(row.state, "empty", "an earlier run's receipt is not a result");
  });

  it("never counts a receipt that fails the receipt checks or belongs to another lab", () => {
    const recovered = receipt("friday-checkpoint", RUN);
    const broken = { ...receiptFile(recovered, RUN), receipt: { ...recovered, recovered: false } };
    assert.deepEqual(receiptOf({ state: "file", file: broken }, "friday"), { kind: "none" });
    const midweek = receipt("midweek-recovered");
    assert.deepEqual(receiptOf({ state: "confirmed", receipt: midweek }, "friday"), {
      kind: "none",
    });
  });

  it("takes the open lab's own confirmed receipt as Return holds it", () => {
    const own: ReceiptInput = { state: "confirmed", receipt: receipt("superbowl-recovered") };
    assert.deepEqual(receiptOf(own, "superbowl"), { kind: "recovered", passed: 20, total: 20 });
    assert.deepEqual(receiptOf({ state: "confirmed", receipt: null }, "superbowl"), {
      kind: "none",
    });
  });
});

describe("Your week: the agent comparison", () => {
  it("says how many runs each lift rests on and that it is not proof of an effect", () => {
    assert.equal(runsLabel(1), "one run each");
    assert.equal(runsLabel(3), "3 runs each");
    assert.match(
      liftNote(1),
      /^One run without and one with the skill\..*not proof of a skill effect\.$/,
    );
    assert.match(
      liftNote(5),
      /^5 runs without and 5 with the skill\..*not a measured skill effect\.$/,
    );
  });

  it("counts every check of every run without and with the skill", () => {
    const report = threePairs();
    assert.deepEqual(liftOf({ state: "report", report }, "friday"), { kind: "none" });
    const finished = structuredClone(report);
    const skillGrades = finished.rows.find((row) => row.arm === "skill" && row.pair === 1)!.grades;
    for (const row of finished.rows) {
      row.status = "COMPLETED";
      row.failed_reviews = 0;
      if (row.arm === "skill") row.grades = { ...skillGrades };
      row.reviews = [
        { judge: "judge-a", criteria: [] },
        { judge: "judge-b", criteria: [] },
      ] as never;
      if (row.arm === "baseline" && row.pair === 3) row.grades = { ...finished.rows[0].grades };
    }
    assert.deepEqual(liftOf({ state: "report", report: finished }, "friday"), {
      kind: "graded",
      without: 15,
      with: 21,
      total: 21,
      pairs: 3,
    });
    const row = weekRow("friday", {
      ...NOTHING,
      comparison: { state: "report", report: finished },
    });
    assert.match(rowSentence(row), /passed 21 of 21 check results \(without it, 15; 3 runs each\)/);
  });

  it("shows nothing for another lab's comparison or one that could not be read", () => {
    assert.deepEqual(liftOf({ state: "report", report: onePair() }, "midweek"), { kind: "none" });
    assert.deepEqual(liftOf({ state: "unread" }, "friday"), { kind: "unread" });
  });

  it("picks the newest comparison whose every planned run was reviewed", () => {
    const item = (id: string, status: string, reviewed: number) => ({
      id: `4f1c2d3e-0000-4000-8000-00000000000${id}`,
      status: status as "COMPLETE",
      started_at: "2026-10-06T12:00:00+00:00",
      pairs: 1,
      runs_reviewed: reviewed,
      runs_planned: 2,
    });
    const items = [item("1", "RUNNING", 0), item("2", "COMPLETE", 1), item("3", "COMPLETE", 2)];
    assert.equal(newestFinished(items)?.id, items[2].id);
    assert.equal(newestFinished(items.slice(0, 2)), null);
    assert.equal(newestFinished([item("4", "INTERRUPTED", 2)]), null);
  });
});

describe("Your week: the recovery check", () => {
  const counted = (input: ReportInput, lab: WeekId = "midweek") =>
    checkOf(input, EXPECTED[lab], lab);

  it("counts each incomplete fix the check rejected, by suite", () => {
    const check = counted({ state: "file", file: reportFile(report("midweek")) });
    assert.deepEqual(check, {
      kind: "rejected",
      rejected: 15,
      incomplete: 15,
      practice: { rejected: 6, incomplete: 6 },
      regression: { rejected: 9, incomplete: 9 },
      example: "The same service listed twice",
    });
    assert.deepEqual(checkLines(check), [
      "Rejected 15 incomplete fixes",
      "6 practice, 9 new cases, for example: The same service listed twice",
    ]);
  });

  it("says how many it rejected when it accepted an incomplete fix", () => {
    const failing = ["only_one_service_acknowledged", "same_service_acknowledged_twice"];
    const check = counted({ state: "file", file: reportFile(report("midweek", { failing })) });
    assert.equal(check.kind, "rejected");
    assert.deepEqual(checkLines(check), [
      "Rejected 13 of 15 incomplete fixes",
      "5 of 6 practice, 8 of 9 new cases, for example: Orders accepted but never committed",
    ]);
  });

  it("does not count a complete fix the check wrongly rejected", () => {
    const check = counted(
      {
        state: "file",
        file: reportFile(report("superbowl", { failing: ["complete_recovery"] })),
      },
      "superbowl",
    );
    assert.equal(check.kind === "rejected" && check.rejected, 23);
  });

  it("says the new cases have not run when submit stopped at practice", () => {
    const check = counted({
      state: "file",
      file: reportFile(report("midweek", { suites: ["practice"] })),
    });
    assert.deepEqual(
      checkLines(check)[1].split(", for example")[0],
      "6 practice, new cases not run yet",
    );
  });

  it("gives the report's own case counts when the expected results are unknown", () => {
    const input: ReportInput = { state: "file", file: reportFile(report("midweek")) };
    const check = checkOf(input, null, "midweek");
    assert.deepEqual(check, {
      kind: "cases",
      practice: { passed: 7, total: 7 },
      regression: { passed: 9, total: 9 },
    });
    assert.equal(checkLines(check)[0], "Practice 7 of 7, new cases 9 of 9 passed");
    const partial = EXPECTED.midweek.filter((item) => item.name !== "restart_unknown");
    assert.equal(checkOf(input, partial, "midweek").kind, "cases");
  });

  it("does not count a report that tested an earlier evaluator.py", () => {
    const flagged = { ...reportFile(report("midweek")), matches_current_evaluator: false };
    assert.deepEqual(counted({ state: "file", file: flagged }), { kind: "earlier" });
    const stale = reportFile(report("midweek"), "f".repeat(64));
    assert.deepEqual(counted({ state: "file", file: stale }), { kind: "earlier" });
    const relabelled = {
      ...stale,
      matches_current_evaluator: true,
      report_evaluator_sha256: "f".repeat(64),
    };
    assert.deepEqual(counted({ state: "file", file: relabelled }), { kind: "earlier" });
    assert.deepEqual(counted({ state: "loaded", report: report("midweek"), earlier: true }), {
      kind: "earlier",
    });
    const row = weekRow("midweek", { ...NOTHING, report: { state: "file", file: stale } });
    assert.equal(row.state, "started");
    assert.match(rowSentence(row), /tested an earlier evaluator\.py/);
  });

  it("takes the open lab's own loaded report, and ignores another lab's", () => {
    const own: ReportInput = { state: "loaded", report: report("midweek"), earlier: false };
    assert.equal(counted(own).kind, "rejected");
    assert.deepEqual(counted({ state: "loaded", report: report("friday"), earlier: false }), {
      kind: "none",
    });
    assert.deepEqual(counted({ state: "loaded", report: null, earlier: false }), { kind: "none" });
  });
});

describe("Your week: rows that could not be read", () => {
  it("never says Not yet done for a lab it could not read", () => {
    const row = weekRow("superbowl", {
      comparison: { state: "unread" },
      receipt: { state: "unread" },
      report: { state: "unread" },
      cases: null,
    });
    assert.equal(row.state, "unread");
    assert.equal(rowSentence(row), "Super Bowl Sunday, Alex K: not read.");
  });

  it("shows what it read beside a part it could not", () => {
    const row = weekRow("friday", friday({ receipt: true }, { comparison: { state: "unread" } }));
    assert.equal(row.state, "started");
    assert.match(
      rowSentence(row),
      /^Friday Frenzy, Omar F: agent comparison not read; live recovery RECOVERED/,
    );
  });
});

/** The 6 October development results with the solution skills: every lab finished. */
function finishedWeek(): WeekRow[] {
  const graded = (lab: WeekId, without: number) => ({
    kind: "graded" as const,
    without,
    with: 7,
    total: 7,
    pairs: 1,
  });
  return weekRows({
    midweek: {
      comparison: { state: "none" },
      receipt: { state: "confirmed", receipt: receipt("midweek-recovered") },
      report: { state: "file", file: reportFile(report("midweek")) },
      cases: EXPECTED.midweek,
    },
    friday: friday({ comparison: true, receipt: true, report: true }),
    superbowl: {
      comparison: { state: "none" },
      receipt: { state: "confirmed", receipt: receipt("superbowl-recovered") },
      report: { state: "file", file: reportFile(report("superbowl")) },
      cases: EXPECTED.superbowl,
    },
  }).map((row) =>
    row.lab === "friday" ? row : { ...row, lift: graded(row.lab, row.lab === "midweek" ? 4 : 2) },
  );
}

describe("Your week: the totals and what is shared", () => {
  it("limits its run count to the graded labs when a lab was fast-tracked", () => {
    const rows = finishedWeek().map((row) =>
      row.lab === "friday" ? { ...row, lift: { kind: "fast-tracked" as const } } : row,
    );
    const checks = weekTiles(rows).find((tile) => tile.id === "checks");
    assert.match(checks?.label ?? "", /one run each per graded lab\)$/);
    assert.equal(checks?.complete, false);
  });

  it("sums only what each lab's results hold", () => {
    assert.deepEqual(weekTiles(finishedWeek()), [
      {
        id: "recovered",
        value: "3 of 3",
        label: "incidents recovered on your own runs",
        complete: true,
      },
      {
        id: "checks",
        value: "21 of 21",
        label: "agent checks passed with your skills (without: 11; one run each per lab)",
        complete: true,
      },
      {
        id: "rejected",
        value: "61 of 61",
        label: "incomplete fixes your recovery checks rejected",
        complete: true,
      },
    ]);
    const empty = weekRows({ midweek: NOTHING, friday: NOTHING, superbowl: NOTHING });
    assert.deepEqual(weekTiles(empty), [
      {
        id: "recovered",
        value: "0 of 3",
        label: "incidents recovered on your own runs",
        complete: false,
      },
    ]);
  });

  it("is green only where every lab is complete: all 21 checks, every incomplete fix rejected", () => {
    const tile = (rows: WeekRow[], id: string) => weekTiles(rows).find((item) => item.id === id);
    const missed = finishedWeek().map((row) =>
      row.lab === "superbowl" && row.lift.kind === "graded"
        ? { ...row, lift: { ...row.lift, with: 5 } }
        : row,
    );
    assert.deepEqual(
      [tile(missed, "checks")?.value, tile(missed, "checks")?.complete],
      ["19 of 21", false],
    );
    const twoLabs = finishedWeek().map((row) =>
      row.lab === "friday" ? { ...row, lift: { kind: "none" } as const } : row,
    );
    assert.deepEqual(
      [tile(twoLabs, "checks")?.value, tile(twoLabs, "checks")?.complete],
      ["14 of 14", false],
    );
    const accepted = finishedWeek().map((row) =>
      row.lab === "midweek" && row.check.kind === "rejected"
        ? { ...row, check: { ...row.check, rejected: 13 } }
        : row,
    );
    assert.deepEqual(
      [tile(accepted, "rejected")?.value, tile(accepted, "rejected")?.complete],
      ["59 of 61", false],
    );
  });

  it("copies the three rows, the kit line and the limits, and nothing that names a person or run", () => {
    const rows = finishedWeek();
    rows[2] = weekRow("superbowl", NOTHING);
    const text = weekSummary(rows);
    assert.equal(
      text,
      [
        "My AgentEats week",
        "Midweek Munch, Maya R: with my skill the agent passed 7 of 7 checks (without it, 4; one run each); live recovery RECOVERED, 15 of 15 checks; my recovery check rejected 15 incomplete fixes.",
        "Friday Frenzy, Omar F: with my skill the agent passed 7 of 7 checks (without it, 5; one run each); live recovery RECOVERED, 14 of 14 checks; my recovery check rejected 23 incomplete fixes.",
        "Super Bowl Sunday, Alex K: not yet done.",
        "Testing kit: one ZIP per lab, with your skill, rubric, cases, evidence and the standalone Python harness. Its check runs without AWS.",
        "Each lab's agent result comes from its comparison's runs without and with the skill (one run each by default). Agent answers vary from run to run, so these numbers are not proof of a skill effect. The customers are fictional.",
      ].join("\n"),
    );
    for (const shared of [text, weekMarkdown(rows)]) {
      assert.doesNotMatch(shared, /(midweek|friday|superbowl)-\d{8}T\d{6}Z/, "no run ID");
      assert.doesNotMatch(shared, /\d{12}|arn:|@/, "no account ID, ARN or email");
    }
  });

  it("downloads the same week as a Markdown table", () => {
    const rows = finishedWeek();
    rows[1] = weekRow("friday", {
      ...NOTHING,
      receipt: { state: "file", file: receiptFile(receipt("friday-psql-bypass", RUN), RUN) },
    });
    const markdown = weekMarkdown(rows).split("\n");
    assert.equal(markdown[0], "# My AgentEats week");
    assert.equal(
      markdown[2],
      "| Day | Lab | Customer | Agent checks passed | Live recovery | Recovery check |",
    );
    assert.equal(
      markdown[4],
      "| Wednesday | Midweek Munch | Maya R | Without skill 4 of 7, With skill 7 of 7 (one run each) | RECOVERED, 15 of 15 checks on your own run | Rejected 15 incomplete fixes (6 practice, 9 new cases, for example: The same service listed twice) |",
    );
    assert.equal(
      markdown[5],
      "| Friday | Friday Frenzy | Omar F | No finished comparison yet | NOT PROVEN, 10 of 14 checks passed on your own run | No recovery check report yet |",
    );
  });
});

describe("Your week: reading a lab", () => {
  type Answer = [number, unknown];
  function host(routes: Record<string, Answer>) {
    const asked: string[] = [];
    const fetchImpl = (async (url: string) => {
      const path = url.replace("/api/workshop", "");
      asked.push(path);
      const [status, body] = routes[path] ?? [503, { error: "unavailable" }];
      return new Response(JSON.stringify(body), { status });
    }) as typeof fetch;
    return { asked, options: { fetchImpl } };
  }
  const listed = (reviewed: number) => [
    {
      id: COMPARISON_ID,
      status: "COMPLETE",
      started_at: "2026-09-27T11:30:00+00:00",
      pairs: 1,
      runs_reviewed: reviewed,
      runs_planned: 2,
      lane_run_id: RUN,
      current_run: true,
    },
  ];

  it("reads the comparison, receipt, report and cases through the loaders", async () => {
    const { asked, options } = host({
      "/agenteats/agent/comparisons/lab/friday": [200, listed(2)],
      [`/agenteats/agent/comparisons/${COMPARISON_ID}`]: [
        200,
        { id: COMPARISON_ID, status: "COMPLETE", phase: "done", report: JSON.parse(onePairText()) },
      ],
      "/agenteats/workspace/friday/receipt": [
        200,
        receiptFile(receipt("friday-checkpoint", RUN), RUN),
      ],
      "/agenteats/workspace/friday/report": [200, reportFile(report("friday"))],
      "/agenteats/workspace/friday/cases": [200, { lab: "friday", cases: EXPECTED.friday }],
      "/agenteats/workspace/friday/eval-artifacts": [200, skillFile(SKILL_RAN)],
    });
    const row = weekRow("friday", await readWeekLab("friday", null, options));
    assert.deepEqual(row.lift, { kind: "graded", without: 5, with: 7, total: 7, pairs: 1 });
    assert.deepEqual(row.receipt, { kind: "recovered", passed: 14, total: 14 });
    assert.equal(row.check.kind === "rejected" && row.check.rejected, 23);
    assert.equal(
      asked.length,
      9,
      "the list and the receipt are read again to confirm the run, and the fast-track list once",
    );
  });

  // Start over moves SKILL.md to the archive; a comparison of a skill the lab no longer holds
  // is not this week's result, as Grade the answers and Record my decision already hold.
  it("counts a comparison only while SKILL.md is the skill it ran with", async () => {
    const { options } = host({
      "/agenteats/agent/comparisons/lab/friday": [200, listed(2)],
      [`/agenteats/agent/comparisons/${COMPARISON_ID}`]: [
        200,
        { id: COMPARISON_ID, status: "COMPLETE", phase: "done", report: JSON.parse(onePairText()) },
      ],
      "/agenteats/workspace/friday/eval-artifacts": [200, skillFile("b".repeat(64))],
      "/agenteats/workspace/friday/receipt": [404, { error: "missing" }],
      "/agenteats/workspace/friday/report": [404, { error: "missing" }],
    });
    const row = weekRow("friday", await readWeekLab("friday", null, options));
    assert.deepEqual(row.lift, { kind: "none" });
    assert.equal(row.state, "empty");
  });

  it("reads a receipt of another run as no receipt, and reads no cases without a report", async () => {
    const { asked, options } = host({
      "/agenteats/agent/comparisons/lab/friday": [200, listed(1)],
      "/agenteats/workspace/friday/receipt": [
        200,
        receiptFile(receipt("friday-checkpoint", RUN), OTHER),
      ],
      "/agenteats/workspace/friday/report": [
        404,
        { error: "missing", command: ".venv/bin/python scripts/workshop.py submit friday" },
      ],
    });
    const input = await readWeekLab("friday", null, options);
    const row = weekRow("friday", input);
    assert.deepEqual(
      [row.lift, row.receipt, row.check],
      [{ kind: "none" }, { kind: "none" }, { kind: "none" }],
    );
    assert.equal(row.state, "empty");
    assert.ok(!asked.includes(`/agenteats/agent/comparisons/${COMPARISON_ID}`));
    assert.ok(!asked.includes("/agenteats/workspace/friday/cases"));
  });

  it("uses the open lab's own receipt and report instead of reading them again", async () => {
    const { asked, options } = host({
      "/agenteats/agent/comparisons/lab/midweek": [200, []],
      "/agenteats/workspace/midweek/cases": [200, { lab: "midweek", cases: EXPECTED.midweek }],
    });
    const own = {
      lab: "midweek" as const,
      receipt: receipt("midweek-missing-row"),
      report: report("midweek"),
      earlier: false,
    };
    const row = weekRow("midweek", await readWeekLab("midweek", own, options));
    assert.deepEqual(row.receipt, { kind: "not-proven", passed: 14, total: 15 });
    assert.equal(row.check.kind, "rejected");
    assert.deepEqual(asked.sort(), [
      "/agenteats/agent/comparisons/lab/midweek",
      "/agenteats/workspace/midweek/cases",
    ]);
  });

  it("marks what it could not read as unread", async () => {
    const { options } = host({});
    const row = weekRow("superbowl", await readWeekLab("superbowl", null, options));
    assert.equal(row.state, "unread");
  });

  it("says a lab was fast-tracked when its current run's agent ran once, and never counts it", async () => {
    const tracked = (status: string, lane: string) => [
      {
        id: "6a1f0c2e-1111-4222-8333-444455556666",
        status,
        started_at: "2026-10-15T12:06:00+00:00",
        lane_run_id: lane,
      },
    ];
    const read = async (list: unknown) => {
      const { options } = host({
        "/agenteats/agent/comparisons/lab/friday": [200, []],
        "/agenteats/agent/fast-track/lab/friday": [200, list],
        "/agenteats/workspace/friday/receipt": [
          200,
          receiptFile(receipt("friday-checkpoint", RUN), RUN),
        ],
        "/agenteats/workspace/friday/report": [404, { error: "missing" }],
      });
      return weekRow("friday", await readWeekLab("friday", null, options));
    };
    const row = await read(tracked("COMPLETE", RUN));
    assert.deepEqual(row.lift, { kind: "fast-tracked" });
    assert.equal(row.state, "started");
    assert.match(
      rowSentence(row),
      /fast-tracked, so the agent ran once with the skill, not graded/,
    );
    assert.match(
      weekMarkdown([row]),
      /Fast-tracked: the agent ran once with the skill, not graded/,
    );
    assert.ok(!weekTiles([row]).some((tile) => tile.id === "checks"), "no checks are counted");
    assert.deepEqual((await read(tracked("RUNNING", RUN))).lift, { kind: "none" });
    assert.deepEqual((await read(tracked("COMPLETE", OTHER))).lift, { kind: "none" });
  });
});

describe("Your week: a comparison belongs to the current run", () => {
  type Answer = [number, unknown];
  type Route = Answer | (() => Answer);
  function host(routes: Record<string, Route>) {
    const asked: string[] = [];
    const fetchImpl = (async (url: string) => {
      const path = url.replace("/api/workshop", "");
      asked.push(path);
      const route = routes[path] ?? [503, { error: "unavailable" }];
      const [status, body] = typeof route === "function" ? route() : route;
      return new Response(JSON.stringify(body), { status });
    }) as typeof fetch;
    return { asked, options: { fetchImpl } };
  }
  const LIST = "/agenteats/agent/comparisons/lab/friday";
  const JOB = `/agenteats/agent/comparisons/${COMPARISON_ID}`;
  const item = (fields: Record<string, unknown>) => ({
    id: COMPARISON_ID,
    status: "COMPLETE",
    started_at: "2026-09-27T11:30:00+00:00",
    pairs: 1,
    runs_reviewed: 2,
    runs_planned: 2,
    ...fields,
  });
  // Run A graded 5/7 then 7/7 and its skill is still the lab's skill. A new run B follows.
  const RUN_B = "friday-20261002T090000Z-0b0b0b0b";
  const tracked = (lane: string) => [
    {
      id: "6a1f0c2e-1111-4222-8333-444455556666",
      status: "COMPLETE",
      started_at: "2026-10-02T09:06:00+00:00",
      lane_run_id: lane,
    },
  ];
  function routes(list: unknown, over: Record<string, Route> = {}): Record<string, Route> {
    return {
      [LIST]: [200, list],
      [JOB]: [
        200,
        { id: COMPARISON_ID, status: "COMPLETE", phase: "done", report: JSON.parse(onePairText()) },
      ],
      "/agenteats/agent/fast-track/lab/friday": [200, tracked(RUN_B)],
      "/agenteats/workspace/friday/eval-artifacts": [200, skillFile(SKILL_RAN)],
      "/agenteats/workspace/friday/receipt": [
        200,
        receiptFile(receipt("friday-checkpoint", RUN_B), RUN_B),
      ],
      "/agenteats/workspace/friday/report": [404, { error: "missing" }],
      ...over,
    };
  }
  const read = async (list: unknown, over: Record<string, Route> = {}) => {
    const { asked, options } = host(routes(list, over));
    return { asked, row: weekRow("friday", await readWeekLab("friday", null, options)) };
  };

  it("shows Fast-tracked, not run A's grades, when run B with the same skill is fast-tracked", async () => {
    const { asked, row } = await read([item({ lane_run_id: RUN, current_run: false })]);
    assert.deepEqual(row.lift, { kind: "fast-tracked" });
    assert.deepEqual(row.receipt, { kind: "recovered", passed: 14, total: 14 });
    assert.ok(!asked.includes(JOB), "run A's report is not read for run B");
    const tiles = weekTiles([row]);
    assert.ok(!tiles.some((tile) => tile.id === "checks"), "no graded pair is counted");
    assert.doesNotMatch(weekSummary([row]), /passed 7 of 7/);
    assert.match(
      weekMarkdown([row]),
      /Fast-tracked: the agent ran once with the skill, not graded/,
    );
    assert.doesNotMatch(weekMarkdown([row]), /5 of 7|7 of 7/);
  });

  it("keeps a genuine completed comparison of run B when Fast track then finishes B", async () => {
    const { row } = await read([item({ lane_run_id: RUN_B, current_run: true })], {
      [JOB]: [
        200,
        {
          id: COMPARISON_ID,
          status: "COMPLETE",
          phase: "done",
          report: {
            ...JSON.parse(onePairText()),
            live: { ...JSON.parse(onePairText()).live, lane_run_id: RUN_B },
          },
        },
      ],
    });
    assert.deepEqual(row.lift, { kind: "graded", without: 5, with: 7, total: 7, pairs: 1 });
  });

  it("corroborates an older payload with no current-run flag by the run it names", async () => {
    const other = await read([item({ lane_run_id: RUN })]);
    assert.deepEqual(other.row.lift, { kind: "fast-tracked" }, "names run A, not B");
    const unverifiable = await read([item({})]);
    assert.deepEqual(unverifiable.row.lift, { kind: "fast-tracked" }, "names no run: no grade");
  });

  it("never counts a flagged comparison whose run another record contradicts", async () => {
    const { row } = await read([item({ lane_run_id: RUN, current_run: true })]);
    assert.deepEqual(row.lift, { kind: "fast-tracked" });
  });

  const RUN_B_JOB: Route = [
    200,
    {
      id: COMPARISON_ID,
      status: "COMPLETE",
      phase: "done",
      report: {
        ...JSON.parse(onePairText()),
        live: { ...JSON.parse(onePairText()).live, lane_run_id: RUN_B },
      },
    },
  ];

  it("attaches nothing when the run changed during the fetch, as after Start over", async () => {
    let lists = 0;
    const { options } = host(
      routes([], {
        [LIST]: () => [200, [item({ lane_run_id: RUN_B, current_run: lists++ === 0 })]],
        "/agenteats/workspace/friday/receipt": [
          200,
          receiptFile(receipt("friday-checkpoint", RUN_B), RUN_B),
        ],
        [JOB]: [
          200,
          {
            id: COMPARISON_ID,
            status: "COMPLETE",
            phase: "done",
            report: {
              ...JSON.parse(onePairText()),
              live: { ...JSON.parse(onePairText()).live, lane_run_id: RUN_B },
            },
          },
        ],
      }),
    );
    const row = weekRow("friday", await readWeekLab("friday", null, options));
    assert.ok(lists >= 2, "the list was read again after the report");
    assert.notEqual(row.lift.kind, "graded");
    assert.equal(row.lift.kind, "fast-tracked", "run B, which the reload reads, was fast-tracked");
  });

  it("shows nothing of the superseded run when the run keeps changing during the fetch", async () => {
    let lists = 0;
    const { options } = host(
      routes([], {
        [LIST]: () => [200, [item({ lane_run_id: RUN_B, current_run: lists++ % 2 === 0 })]],
        [JOB]: RUN_B_JOB,
      }),
    );
    const input = await readWeekLab("friday", null, options);
    assert.ok(lists >= 2, "the list was read again after the report");
    const row = weekRow("friday", input);
    assert.deepEqual(row.receipt, { kind: "unread" }, "run B's receipt is not carried over");
    assert.deepEqual(row.lift, { kind: "unread" }, "no Fast-tracked for the superseded run");
    assert.equal(row.state, "unread");
    assert.doesNotMatch(weekMarkdown([row]), /Fast-tracked|RECOVERED|14 of 14|graded/);
  });

  it("reads the new run's row when the run changed during the fetch and then held", async () => {
    const RUN_C = "friday-20261003T090000Z-0c0c0c0c";
    let lists = 0;
    let receipts = 0;
    const { options } = host(
      routes([], {
        [LIST]: () => [200, [item({ lane_run_id: RUN_B, current_run: lists++ === 0 })]],
        [JOB]: RUN_B_JOB,
        "/agenteats/workspace/friday/receipt": () => {
          const run = receipts++ === 0 ? RUN_B : RUN_C;
          return [200, receiptFile(receipt("friday-checkpoint", run), run)];
        },
        "/agenteats/agent/fast-track/lab/friday": [200, tracked(RUN_C)],
      }),
    );
    const input = await readWeekLab("friday", null, options);
    assert.equal(input.receipt.state === "file" && input.receipt.file.current_run_id, RUN_C);
    const row = weekRow("friday", input);
    assert.deepEqual(row.receipt, { kind: "recovered", passed: 14, total: 14 });
    assert.deepEqual(row.lift, { kind: "fast-tracked" });
  });

  it("drops the row when the receipt route names another run by the end of the fetch", async () => {
    let receipts = 0;
    const { options } = host(
      routes([], {
        "/agenteats/workspace/friday/receipt": () => {
          const run = receipts++ === 0 ? RUN_B : null;
          return [200, receiptFile(receipt("friday-checkpoint", RUN_B), run)];
        },
      }),
    );
    const row = weekRow("friday", await readWeekLab("friday", null, options));
    assert.deepEqual(row.receipt, { kind: "none" }, "no receipt names the current run");
    assert.notEqual(row.lift.kind, "fast-tracked");
  });

  it("gives the key takeaways no earlier run's grades either", async () => {
    const { options } = host(routes([item({ lane_run_id: RUN, current_run: false })]));
    assert.deepEqual(await readComparison("friday", options), { state: "none" });
  });
});

describe("Your week: a fast-tracked lab's recovery check is the solution's", () => {
  const lent = (lab: WeekId, origin: "solution" | "unknown") =>
    finishedWeek().map((row) => (row.lab === lab ? { ...row, checkOrigin: origin } : row));
  const fridayRow = (rows: WeekRow[]) => rows.find((row) => row.lab === "friday")!;

  it("says the solution's check was used on the card and never credits it to the participant", () => {
    const row = fridayRow(lent("friday", "solution"));
    assert.deepEqual(rowCheckLines(row), [
      "Fast-tracked: the solution's recovery check was used",
      "This does not show that your own recovery check rejects an incomplete fix.",
    ]);
    assert.doesNotMatch(rowCheckLines(row).join(" "), /Rejected|\d+ incomplete/);
  });

  it("keeps a lab done by hand exactly as it was", () => {
    const row = fridayRow(finishedWeek());
    assert.equal(row.checkOrigin, "own");
    assert.deepEqual(rowCheckLines(row), checkLines(row.check));
    assert.match(rowCheckLines(row)[0], /^Rejected 23 incomplete fixes$/);
  });

  it("counts only the labs whose recovery check is the participant's own", () => {
    const rejected = weekTiles(lent("friday", "solution")).find((tile) => tile.id === "rejected");
    assert.deepEqual(rejected, {
      id: "rejected",
      value: "38 of 38",
      label: "incomplete fixes your recovery checks rejected (fast-tracked labs not counted)",
      complete: false,
    });
  });

  it("says none plainly when every lab's check was the solution's", () => {
    const rows = finishedWeek().map((row) => ({ ...row, checkOrigin: "solution" as const }));
    assert.deepEqual(
      weekTiles(rows).find((tile) => tile.id === "rejected"),
      {
        id: "rejected",
        value: "None yet",
        label: "incomplete fixes your recovery checks rejected (fast-tracked labs not counted)",
        complete: false,
      },
    );
  });

  it("does not count a check whose origin the records cannot place", () => {
    const rejected = weekTiles(lent("friday", "unknown")).find((tile) => tile.id === "rejected");
    assert.equal(rejected?.value, "38 of 38");
    assert.deepEqual(rowCheckLines(fridayRow(lent("friday", "unknown"))), [
      "Fast-tracked: could not tell whose recovery check ran",
      "It is not counted as yours.",
    ]);
  });

  it("says so in the Markdown row and in the copied sentence", () => {
    const rows = lent("friday", "solution");
    const line = weekMarkdown(rows)
      .split("\n")
      .find((text) => text.startsWith("| Friday |"))!;
    assert.match(
      line,
      /\| Fast-tracked: the solution's recovery check was used\. This does not show that your own recovery check rejects an incomplete fix\. \|$/,
    );
    assert.doesNotMatch(line, /Rejected 23/);
    assert.match(
      rowSentence(fridayRow(rows)),
      /fast-tracked, so the solution's recovery check was used, not mine\.$/,
    );
    assert.doesNotMatch(rowSentence(fridayRow(rows)), /my recovery check rejected/);
    assert.match(weekMarkdown(rows), /Rejected 15 incomplete fixes/, "a lab by hand keeps its row");
  });

  describe("reading the records", () => {
    const RUN_F = "friday-20261015T120000Z-0a1b2c3d";
    const SOLUTION = "c".repeat(64);
    const MINE = "d".repeat(64);
    const wrote = (sha256: string) => ({
      name: `20261015T120500000001Z-${"a".repeat(12)}.json`,
      request_id: null,
      argv: ["solution", "friday", "--only", "evaluator"],
      locked: true,
      started_at: "2026-10-15T12:05:00+00:00",
      finished_at: "2026-10-15T12:05:05+00:00",
      exit_code: 0,
      outcome: "done",
      stop: null,
      policy_refusal: null,
      summary: {},
      files: [{ path: "evaluator.py", sha256, bytes: 100 }],
      files_omitted: 0,
      policy: [],
      run_id: RUN_F,
    });
    const tracked = (lane: string) => [
      {
        id: "6a1f0c2e-1111-4222-8333-444455556666",
        status: "COMPLETE",
        started_at: "2026-10-15T12:06:00+00:00",
        lane_run_id: lane,
      },
    ];
    /** Friday's records on a fast-tracked run; `over` replaces a route, and null makes it 503. */
    const read = async (
      journal: unknown[],
      saved: string,
      { whole = true, over = {} as Record<string, unknown> } = {},
    ) => {
      const routes: Record<string, unknown> = {
        "/agenteats/agent/comparisons/lab/friday": [],
        "/agenteats/agent/fast-track/lab/friday": tracked(RUN_F),
        "/agenteats/workspace/friday/receipt": receiptFile(
          receipt("friday-checkpoint", RUN_F),
          RUN_F,
        ),
        "/agenteats/workspace/friday/report": reportFile(report("friday")),
        "/agenteats/workspace/friday/cases": { lab: "friday", cases: EXPECTED.friday },
        "/agenteats/workspace/friday/journal": {
          lab: "friday",
          records: journal,
          unreadable: 0,
          omitted: whole ? 0 : 3,
        },
        "/agenteats/workspace/friday/eval-artifacts": {
          files: { "evaluator.py": { text: "", sha256: saved } },
        },
        ...over,
      };
      const fetchImpl = (async (url: string) => {
        const body = routes[url.replace("/api/workshop", "")];
        return new Response(JSON.stringify(body ?? { error: "unavailable" }), {
          status: body == null ? 503 : 200,
        });
      }) as typeof fetch;
      return weekRow("friday", await readWeekLab("friday", null, { fetchImpl }));
    };
    const FAST = "/agenteats/agent/fast-track/lab/friday";

    it("takes the solution's check from the journal, by the Evidence trail's rule", async () => {
      assert.equal((await read([wrote(SOLUTION)], SOLUTION)).checkOrigin, "solution");
    });

    it("leaves an evaluator.py the participant saved over, or wrote first, as their own", async () => {
      assert.equal((await read([wrote(SOLUTION)], MINE)).checkOrigin, "own");
      assert.equal((await read([], MINE)).checkOrigin, "own");
    });

    it("claims nothing when the journal may have left the solution's record out", async () => {
      assert.equal((await read([], MINE, { whole: false })).checkOrigin, "unknown");
    });

    it("still credits the solution when its record is listed though older ones are omitted", async () => {
      const row = await read([wrote(SOLUTION)], SOLUTION, { whole: false });
      assert.equal(row.checkOrigin, "solution");
    });

    it("never credits the participant when the fast-track list cannot be read", async () => {
      assert.equal(
        (await read([wrote(SOLUTION)], SOLUTION, { over: { [FAST]: null } })).checkOrigin,
        "unknown",
      );
      const garbled = await read([wrote(SOLUTION)], SOLUTION, { over: { [FAST]: { no: "list" } } });
      assert.equal(garbled.checkOrigin, "unknown");
    });

    it("never credits the participant when the receipt, and so the run, cannot be read", async () => {
      const row = await read([wrote(SOLUTION)], SOLUTION, {
        over: { "/agenteats/workspace/friday/receipt": null },
      });
      assert.equal(row.checkOrigin, "unknown");
    });

    it("never credits the participant when the journal or the saved files cannot be read", async () => {
      const journal = await read([wrote(SOLUTION)], SOLUTION, {
        over: { "/agenteats/workspace/friday/journal": null },
      });
      assert.equal(journal.checkOrigin, "unknown");
      const files = await read([wrote(SOLUTION)], SOLUTION, {
        over: { "/agenteats/workspace/friday/eval-artifacts": null },
      });
      assert.equal(files.checkOrigin, "unknown");
    });

    it("keeps its own graded comparison of the same run and still names the solution's check", async () => {
      const job = { ...JSON.parse(onePairText()) };
      const row = await read([wrote(SOLUTION)], SOLUTION, {
        over: {
          "/agenteats/agent/comparisons/lab/friday": [
            {
              id: COMPARISON_ID,
              status: "COMPLETE",
              started_at: "2026-10-15T12:00:00+00:00",
              pairs: 1,
              runs_reviewed: 2,
              runs_planned: 2,
              lane_run_id: RUN_F,
              current_run: true,
            },
          ],
          [`/agenteats/agent/comparisons/${COMPARISON_ID}`]: {
            id: COMPARISON_ID,
            status: "COMPLETE",
            phase: "done",
            report: { ...job, live: { ...job.live, lane_run_id: RUN_F } },
          },
          "/agenteats/workspace/friday/eval-artifacts": {
            files: {
              "SKILL.md": { text: "# skill\n", sha256: SKILL_RAN },
              "evaluator.py": { text: "", sha256: SOLUTION },
            },
          },
        },
      });
      assert.equal(row.lift.kind, "graded");
      assert.equal(row.checkOrigin, "solution");
    });

    it("stays the participant's own on a lab with no fast track for the run", async () => {
      const row = await read([], MINE, { over: { [FAST]: [] } });
      assert.equal(row.checkOrigin, "own");
    });
  });
});
