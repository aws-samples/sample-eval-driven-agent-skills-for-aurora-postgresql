import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { checkChanges, flippedToPass, shownAnswerPair } from "./agent-answers";
import { checkStrip, quotedCheck, tallyGrade } from "./check-strip";
import {
  RUBRIC_CRITERIA,
  parseLiveSkillComparison,
  type SkillComparison,
} from "./skill-comparison";
import type { WeekId } from "./week";

const HOST = "../../../scripts/fake-lab-relay.mjs";
const ID = "00000000-0000-4000-8000-000000000001";
const LABS: WeekId[] = ["midweek", "friday", "superbowl"];

/** The fake host's finished comparison, parsed like a real one. */
async function finished(lab: WeekId): Promise<SkillComparison> {
  const { labHost } = await import(HOST);
  const relay = labHost(lab, { comparison: true, finishAfterMs: 0 });
  let job: { report: unknown } | undefined;
  await relay.route({
    request: () => ({
      url: () => "http://localhost/api/workshop/agenteats/agent/comparisons",
      method: () => "POST",
      postDataJSON: () => ({ request_id: ID }),
    }),
    fulfill: async (response: { json: { report: unknown } }) => {
      job = response.json;
    },
  });
  return parseLiveSkillComparison(JSON.stringify(job?.report), lab, ID);
}

type Grades = Record<string, string>;
const arm = (report: SkillComparison, name: "baseline" | "skill") =>
  report.rows.find((row) => row.arm === name && row.pair === 1)!;

/** Set each arm's grades for the lab's checks; a check left out keeps the host's grade. */
function withGrades(report: SkillComparison, baseline: Grades, skill: Grades): SkillComparison {
  Object.assign(arm(report, "baseline").grades, baseline);
  Object.assign(arm(report, "skill").grades, skill);
  return report;
}

describe("the strip's columns", () => {
  it("lists each lab's checks in the table's order under the table's titles", async () => {
    for (const lab of LABS) {
      const columns = checkStrip(await finished(lab), lab);
      assert.deepEqual(
        columns.map(({ id, title }) => [id, title]),
        RUBRIC_CRITERIA[lab].map(({ id, title }) => [id, title]),
      );
      assert.equal(columns.length, 7);
    }
  });

  it("titles Midweek's second check Which cause and the other labs' Who owns it", async () => {
    const title = async (lab: WeekId) => checkStrip(await finished(lab), lab)[1].title;
    assert.equal(await title("midweek"), "Which cause");
    assert.equal(await title("friday"), "Who owns it");
    assert.equal(await title("superbowl"), "Who owns it");
  });

  it("words a disputed, a failed and a partial grade as the table does", async () => {
    const [first, second, third] = RUBRIC_CRITERIA.midweek.map(({ id }) => id);
    const report = withGrades(
      await finished("midweek"),
      { [first]: "DISPUTED", [second]: "FAIL", [third]: "PARTIAL" },
      { [first]: "PASS", [second]: "PASS", [third]: "PASS" },
    );
    const [a, b, c] = checkStrip(report, "midweek");
    assert.deepEqual(a.without, { text: "Reviewers disagree", tone: "warn" });
    assert.deepEqual(b.without, { text: "Fail", tone: "fail" });
    assert.deepEqual(c.without, { text: "Partial", tone: "warn" });
    assert.deepEqual(a.with, { text: "Pass", tone: "proven" });
    assert.ok([a, b, c].every((column) => column.flipped && column.change === "Improved"));
  });

  it("leaves a missing grade on one run neutral, in the table's words", async () => {
    const [first, second] = RUBRIC_CRITERIA.friday.map(({ id }) => id);
    const report = withGrades(
      await finished("friday"),
      { [first]: "PASS", [second]: "NOT_ASSESSABLE" },
      { [first]: "PASS", [second]: "PASS" },
    );
    arm(report, "skill").status = "NOT_RUN";
    const [a, b] = checkStrip(report, "friday");
    assert.deepEqual(a.with, { text: "Missing review", tone: "neutral" });
    assert.deepEqual(b.with, { text: "Missing review", tone: "neutral" });
    assert.deepEqual(b.without, { text: "Not assessed", tone: "neutral" });
    assert.equal(a.flipped, false);
  });

  it("marks a baseline that already passes everything as already strong, flipping nothing", async () => {
    const ids = RUBRIC_CRITERIA.superbowl.map(({ id }) => id);
    const all = Object.fromEntries(ids.map((id) => [id, "PASS"]));
    const columns = checkStrip(withGrades(await finished("superbowl"), all, all), "superbowl");
    for (const column of columns) {
      assert.equal(column.change, "Already strong");
      assert.equal(column.flipped, false);
      assert.deepEqual(column.without, { text: "Pass", tone: "proven" });
    }
  });

  it("counts a run without the skill that has no grade as the headline does", async () => {
    const [first, second] = RUBRIC_CRITERIA.midweek.map(({ id }) => id);
    const report = withGrades(
      await finished("midweek"),
      { [first]: "PARTIAL", [second]: "NOT_ASSESSABLE" },
      { [first]: "PASS", [second]: "PASS" },
    );
    arm(report, "baseline").reviews = [];
    const [a, b] = checkStrip(report, "midweek");
    assert.equal(a.without.text, "Missing review");
    assert.equal(b.without.text, "Missing review");
    assert.match(b.change, /^Incomplete/);
    // One rule for the strip, the headline and the Trace: a participant whose skill passes a
    // check the other run did not pass sees the same count in all three.
    const headline = checkChanges(shownAnswerPair(report)!, "midweek");
    assert.deepEqual(
      [a.flipped, b.flipped],
      [first, second].map((id) => headline.find((change) => change.id === id)!.flipped),
    );
    assert.equal(flippedToPass("NOT_ASSESSABLE", "PASS"), true);
    assert.equal(flippedToPass("PARTIAL", "PASS"), true);
    assert.equal(flippedToPass("PASS", "PASS"), false);
    assert.equal(flippedToPass("PARTIAL", "PARTIAL"), false);
  });

  it("agrees with the headline's and the Trace's count of flipped checks", async () => {
    for (const lab of LABS) {
      const report = await finished(lab);
      const pair = shownAnswerPair(report)!;
      const strip = checkStrip(report, lab)
        .filter((column) => column.flipped)
        .map(({ id }) => id);
      const trace = checkChanges(pair, lab)
        .filter((change) => change.flipped)
        .map(({ id }) => id);
      assert.deepEqual(strip, trace);
      assert.ok(strip.length > 0);
    }
  });

  it("names a check that got worse, without calling it flipped", async () => {
    const [first] = RUBRIC_CRITERIA.midweek.map(({ id }) => id);
    const report = withGrades(await finished("midweek"), { [first]: "PASS" }, { [first]: "FAIL" });
    const [column] = checkStrip(report, "midweek");
    assert.equal(column.change, "Worse");
    assert.equal(column.flipped, false);
    assert.deepEqual(column.with, { text: "Fail", tone: "fail" });
  });
});

describe("several comparisons", () => {
  /** The host's one pair repeated three times; the first check passes in `passing` of them. */
  async function repeated(passing: number): Promise<SkillComparison> {
    const report = await finished("friday");
    const [first] = RUBRIC_CRITERIA.friday.map(({ id }) => id);
    const rows = report.rows.flatMap((row): SkillComparison["rows"] =>
      [1, 2, 3].map((pair) => ({
        ...row,
        pair,
        id: `pair-${pair}-${row.arm}`,
        grades: { ...row.grades, [first]: pair <= passing ? ("PASS" as const) : ("FAIL" as const) },
      })),
    );
    return { ...report, pairs: 3, rows };
  }

  it("counts passes in each cell and uses the table's plain change word", async () => {
    const report = await repeated(2);
    const [column] = checkStrip(report, "friday");
    assert.deepEqual(column.without, { text: "2 of 3 pass", tone: "fail" });
    assert.deepEqual(column.with, { text: "2 of 3 pass", tone: "fail" });
    assert.equal(column.change, "No gain");
    assert.equal(column.flipped, false);
  });

  it("never marks a check flipped, even when the skill passes more runs", async () => {
    const report = await repeated(3);
    const skill = report.rows.filter((row) => row.arm === "baseline");
    for (const row of skill) row.grades[RUBRIC_CRITERIA.friday[0].id] = "FAIL";
    const [column] = checkStrip(report, "friday");
    assert.deepEqual(column.without, { text: "0 of 3 pass", tone: "fail" });
    assert.deepEqual(column.with, { text: "3 of 3 pass", tone: "proven" });
    assert.equal(column.change, "Improved");
    assert.equal(column.flipped, false);
  });
});

describe("the pressed column", () => {
  it("is the selection's check only while its quotes show", async () => {
    const report = await finished("midweek");
    const [first] = RUBRIC_CRITERIA.midweek.map(({ id }) => id);
    const selection = { row: arm(report, "skill").id, criterion: first };
    assert.equal(quotedCheck(report, selection, true), first);
    assert.equal(quotedCheck(report, selection, false), null, "Scorecards closed");
    assert.equal(quotedCheck(report, null, true), null, "nothing selected");
    assert.equal(quotedCheck(null, selection, true), null, "no report");
  });

  it("is none once a new comparison replaces the run the selection named", async () => {
    const report = await finished("midweek");
    const [first] = RUBRIC_CRITERIA.midweek.map(({ id }) => id);
    const selection = { row: arm(report, "skill").id, criterion: first };
    const next = { rows: report.rows.map((row) => ({ ...row, id: `next-${row.id}` })) };
    assert.equal(quotedCheck(next, selection, true), null);
  });
});

describe("one side's grade", () => {
  it("counts passes over several comparisons and never marks them flipped", () => {
    const tally = { passes: 2, total: 3, nonPass: [["fail", 1]] as [string, number][] };
    assert.deepEqual(tallyGrade(tally, 3), { text: "2 of 3 pass", tone: "fail" });
  });

  it("reads an empty tally as not run", () => {
    assert.deepEqual(tallyGrade({ passes: 0, total: 0, nonPass: [] }, 1), {
      text: "Not run",
      tone: "neutral",
    });
  });
});
