import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  comparisonClock,
  comparisonLiveLine,
  comparisonPhase,
  comparisonTrack,
  runLead,
  RUN_USUALLY,
} from "./comparison-clock.ts";
import { clockWords } from "./live-rows.ts";
import type { SkillComparison } from "./skill-comparison.ts";

/** The row as `RowClock` composes it: the clock, then the words with their first letter lowered
 * unless they open with a number or an acronym. */
const rowText = (line: ReturnType<typeof comparisonLiveLine>, now: number) =>
  `${clockWords(line.clock!, now)}, ${line.text}`;

const START = Date.parse("2026-10-05T12:00:00Z");
const at = (seconds: number) => new Date(START + seconds * 1000).toISOString();

type RowShape = {
  arm: "baseline" | "skill";
  status: "COMPLETED" | "ERROR" | "NOT_RUN";
  reviews?: unknown[];
  failed_reviews?: number;
  invocation?: { started_at: string; completed_at: string };
  error_type?: string;
};
const row = (shape: RowShape) => ({ reviews: [], failed_reviews: 0, pair: 1, ...shape });
const reportOf = (...rows: RowShape[]) =>
  ({ rows: rows.map(row), pairs: 1, live: { started_at: at(0) } }) as unknown as SkillComparison;

const investigating = (arm: "baseline" | "skill", since: number): RowShape => ({
  arm,
  status: "ERROR",
  invocation: { started_at: at(since), completed_at: at(since) },
});
const answered = (arm: "baseline" | "skill", done: number): RowShape => ({
  arm,
  status: "COMPLETED",
  invocation: { started_at: at(0), completed_at: at(done) },
});
const inv = (from: number, to: number) => ({ started_at: at(from), completed_at: at(to) });
const reviewed = (arm: "baseline" | "skill"): RowShape => ({
  ...answered(arm, 60),
  reviews: [{ judge: "a" }, { judge: "b" }],
});

describe("the comparison's phase clock", () => {
  it("counts the investigating arm from the moment the backend started it", () => {
    const report = reportOf(investigating("baseline", 10), { arm: "skill", status: "NOT_RUN" });
    const clock = comparisonClock(report, "midweek", true, START + 144_000);
    assert.deepEqual(clock, {
      phase: "investigating",
      seconds: 134,
      runSeconds: null,
      over: false,
      runs: 1,
    });
  });
  it("counts the second arm from its own start, and keeps Sunday's longer usual run", () => {
    const report = reportOf(reviewed("baseline"), investigating("skill", 100));
    assert.equal(comparisonClock(report, "superbowl", true, START + 130_000)?.seconds, 30);
    assert.deepEqual(RUN_USUALLY, { midweek: "3 to 4", friday: "3 to 4", superbowl: "4 to 5" });
  });
  it("counts the reviews from the newest answer once the reviewers begin", () => {
    const report = reportOf(answered("baseline", 200), answered("skill", 400));
    const clock = comparisonClock(report, "friday", true, START + 420_000);
    assert.deepEqual(clock, {
      phase: "reviewing",
      seconds: 20,
      runSeconds: 400,
      over: false,
      runs: 0,
    });
  });
  it("counts the reviews from the last answer while the first is already reviewed", () => {
    const report = reportOf(reviewed("baseline"), answered("skill", 400));
    assert.equal(comparisonClock(report, "friday", true, START + 410_000)?.seconds, 10);
  });
  it("says so, once, when a phase runs longer than usual", () => {
    const report = reportOf(investigating("baseline", 0), { arm: "skill", status: "NOT_RUN" });
    const clock = comparisonClock(report, "midweek", true, START + 400_000);
    assert.deepEqual(clock, {
      phase: "investigating",
      seconds: 400,
      runSeconds: null,
      over: true,
      runs: 1,
    });
  });
  it("never goes negative when the browser clock is behind the backend's", () => {
    const report = reportOf(investigating("baseline", 30), { arm: "skill", status: "NOT_RUN" });
    assert.equal(comparisonClock(report, "midweek", true, START)?.seconds, 0);
  });
  it("shows no clock once the comparison is not running, or between arms", () => {
    const report = reportOf(investigating("baseline", 0), { arm: "skill", status: "NOT_RUN" });
    assert.equal(comparisonClock(report, "midweek", false, START + 5000), null);
    const between = reportOf(reviewed("baseline"), { arm: "skill", status: "NOT_RUN" });
    assert.equal(comparisonClock(between, "midweek", true, START + 5000), null);
  });
  it("starts from the oldest of several arms investigating at once", () => {
    const report = {
      ...reportOf(investigating("baseline", 20), investigating("skill", 50)),
      pairs: 3,
    } as unknown as SkillComparison;
    assert.equal(comparisonClock(report, "friday", true, START + 80_000)?.seconds, 60);
  });
  it("counts both of a pair's arms investigating together, from the older start", () => {
    const report = reportOf(investigating("baseline", 2), investigating("skill", 3));
    assert.deepEqual(comparisonClock(report, "midweek", true, START + 92_000), {
      phase: "investigating",
      seconds: 90,
      runSeconds: null,
      over: false,
      runs: 2,
    });
  });
  it("keeps counting the arm still investigating while the other is reviewed", () => {
    const report = reportOf(reviewed("baseline"), investigating("skill", 5));
    const clock = comparisonClock(report, "midweek", true, START + 65_000);
    assert.deepEqual(clock, {
      phase: "investigating",
      seconds: 60,
      runSeconds: null,
      over: false,
      runs: 1,
    });
  });
  it("shows nothing for a start time it cannot read", () => {
    const report = reportOf(
      {
        arm: "baseline",
        status: "ERROR",
        invocation: { started_at: "soon", completed_at: "soon" },
      },
      { arm: "skill", status: "NOT_RUN" },
    );
    assert.equal(comparisonClock(report, "midweek", true, START), null);
  });
});

describe("the comparison's progress tracker", () => {
  const paired = (...rows: RowShape[]) => {
    const report = reportOf(...rows);
    for (const item of report.rows) (item as { pair: number }).pair = 1;
    return report;
  };

  it("times each run from its invocation and reviews it from its answer", () => {
    const track = comparisonTrack(
      paired(answered("baseline", 190), investigating("skill", 5)),
      "friday",
      true,
    );
    assert.deepEqual(
      track.lanes.map(({ arm, investigating, reviewing }) => [
        arm,
        investigating.state,
        reviewing?.state,
        reviewing?.startedAt,
      ]),
      [
        ["baseline", "done", "running", at(190)],
        ["skill", "running", "waiting", null],
      ],
    );
    assert.equal(track.lanes[1].investigating.startedAt, at(5));
    assert.equal(track.lanes[1].investigating.usual, 240);
    assert.equal(track.lanes[1].investigating.longAfter, 360, "the status line's own threshold");
  });

  it("waits on a run not yet sent and drops the review of a run that never answered", () => {
    const track = comparisonTrack(
      paired(
        {
          arm: "baseline",
          status: "ERROR",
          error_type: "ReadTimeout",
          invocation: answered("baseline", 720).invocation,
        },
        { arm: "skill", status: "NOT_RUN" },
      ),
      "superbowl",
      true,
    );
    assert.equal(track.lanes[0].investigating.state, "stopped");
    assert.equal(track.lanes[0].reviewing, null);
    assert.equal(track.lanes[1].investigating.state, "waiting");
    assert.equal(track.lanes[1].investigating.usual, 300);
  });

  it("shows both runs reviewed once the reviews are in", () => {
    const track = comparisonTrack(paired(reviewed("baseline"), reviewed("skill")), "midweek", true);
    assert.deepEqual(
      track.lanes.map(({ reviewing }) => reviewing?.state),
      ["done", "done"],
    );
    assert.deepEqual([track.pair, track.pairs], [1, 1]);
  });

  it("says on the live row what the comparison is doing and how many answers are graded", () => {
    const one = comparisonLiveLine(
      paired(answered("baseline", 190), investigating("skill", 5)),
      "friday",
      true,
    );
    assert.equal(one.text, "The agent is investigating, 0 of 2 answers graded");
    const both = comparisonLiveLine(
      paired(reviewed("baseline"), investigating("skill", 5)),
      "friday",
      true,
    );
    assert.equal(both.text, "The agent is investigating, 1 of 2 answers graded");
  });

  it("counts an answer as graded only when both reviews exist, so the row agrees with the arm", () => {
    const timeout: RowShape = {
      arm: "baseline",
      status: "ERROR",
      error_type: "ReadTimeout",
      invocation: inv(0, 90),
    };
    const failedArm = comparisonLiveLine(
      paired(timeout, investigating("skill", 5)),
      "friday",
      true,
    );
    assert.equal(failedArm.text, "The agent is investigating, 0 of 2 answers graded");
    const oneReview: RowShape = {
      ...answered("baseline", 60),
      reviews: [{ judge: "a" }],
      failed_reviews: 1,
    };
    const partial = comparisonLiveLine(
      paired(oneReview, investigating("skill", 5)),
      "friday",
      true,
    );
    assert.equal(partial.text, "The agent is investigating, 0 of 2 answers graded");
    const track = comparisonTrack(paired(oneReview, investigating("skill", 5)), "friday", true);
    assert.equal(track.lanes[0].reviewing?.state, "stopped");
  });

  it("times the live row from the phase the status line times, against its usual time", () => {
    const report = paired(answered("baseline", 190), investigating("skill", 5));
    const line = comparisonLiveLine(report, "superbowl", true);
    assert.equal(line.clock?.since, comparisonPhase(report, true)?.since);
    assert.equal(line.clock?.usual, `usually ${RUN_USUALLY.superbowl} min`);
    assert.equal(comparisonLiveLine(report, "superbowl", false).clock, null);
  });
});

describe("the comparison's live row once the reviewers begin", () => {
  const report = reportOf(answered("baseline", 200), answered("skill", 400));

  it("counts the reviews from their own start and gives the agent runs' time beside it", () => {
    const line = comparisonLiveLine(report, "friday", true);
    assert.equal(line.clock?.since, at(400));
    assert.equal(line.clock?.usual, "usually 1 to 3 min");
    assert.equal(
      clockWords(line.clock!, START + 526_000),
      "Reviews 2:06 so far (usually 1 to 3 min)",
    );
  });

  it("reads as one short row, with the runs' time after the count and the reviewers named once", () => {
    const line = comparisonLiveLine(report, "friday", true);
    assert.equal(
      rowText(line, START + 526_000),
      "Reviews 2:06 so far (usually 1 to 3 min), 0 of 2 answers graded; the agent runs took 6:40",
    );
    assert.doesNotMatch(rowText(line, START + 526_000), /reviewers are grading/);
    assert.ok(rowText(line, START + 526_000).length <= 92);
  });

  it("reads longer than usual from the reviews' own time, not the whole comparison's", () => {
    const line = comparisonLiveLine(report, "friday", true);
    assert.equal(
      clockWords(line.clock!, START + 600_000),
      "Reviews 3:20 so far (usually 1 to 3 min)",
    );
    assert.equal(
      clockWords(line.clock!, START + 650_000),
      "Reviews 4:10 so far, longer than usual",
    );
    assert.equal(line.clock?.overAfter, 240);
  });

  it("gives the same two times from the status clock", () => {
    const clock = comparisonClock(report, "friday", true, START + 526_000);
    assert.equal(clock?.seconds, 126);
    assert.equal(clock?.runSeconds, 400);
    assert.equal(clock?.over, false);
  });

  it("says the reviewers take 1 to 3 minutes before the comparison runs", () => {
    assert.ok(runLead("friday").includes("usually 1 to 3 minutes more"));
  });
});

describe("a comparison of several pairs", () => {
  const rowOf = (pair: number, shape: RowShape) => ({ ...row(shape), pair });
  const three = {
    ...reportOf(),
    pairs: 3,
    rows: [
      rowOf(1, reviewed("baseline")),
      rowOf(1, reviewed("skill")),
      rowOf(2, { ...answered("baseline", 600), invocation: inv(500, 600) }),
      rowOf(2, { ...answered("skill", 650), invocation: inv(500, 650) }),
    ],
  } as unknown as SkillComparison;

  it("counts the reviews of pair 2 from its newest answer, and its runs from pair 2's own start", () => {
    const line = comparisonLiveLine(three, "midweek", true);
    assert.equal(line.clock?.since, at(650));
    assert.match(line.text, /; the agent runs took 2:30$/);
    const clock = comparisonClock(three, "midweek", true, START + 700_000);
    assert.deepEqual(clock, {
      phase: "reviewing",
      seconds: 50,
      runSeconds: 150,
      over: false,
      runs: 0,
    });
  });
});

describe("the comparison's time, said before it runs", () => {
  it("gives each lab the run time its status line gives, and no unmeasured total", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const lead = runLead(lab);
      assert.ok(lead.includes(`usually for ${RUN_USUALLY[lab]} minutes`), lab);
      assert.ok(lead.includes("usually 1 to 3 minutes more"), lab);
      assert.ok(lead.endsWith("Some comparisons take longer; each ends on its own."), lab);
      assert.doesNotMatch(lead, /About 10 minutes/, lab);
    }
    assert.match(runLead("superbowl"), /4 to 5 minutes/);
  });
});

describe("the reviews' start when the answers are graded out of order", () => {
  const rowOf = (pair: number, shape: RowShape) => ({ ...row(shape), pair });
  const graded = (arm: "baseline" | "skill", from: number, to: number): RowShape => ({
    arm,
    status: "COMPLETED",
    invocation: inv(from, to),
    reviews: [{ judge: "a" }, { judge: "b" }],
  });
  const pending = (arm: "baseline" | "skill", from: number, to: number): RowShape => ({
    arm,
    status: "COMPLETED",
    invocation: inv(from, to),
  });
  const reportOfPairs = (...rows: ReturnType<typeof rowOf>[]) =>
    ({ rows, pairs: 3, live: { started_at: at(0) } }) as unknown as SkillComparison;

  it("keeps the time at the front of a longer row that ends with the pair, and bounds its length", () => {
    const pairs = reportOfPairs(
      rowOf(1, pending("baseline", 0, 200)),
      rowOf(1, graded("skill", 0, 400)),
    );
    const row1 = rowText(comparisonLiveLine(pairs, "friday", true), START + 526_000);
    assert.equal(
      row1,
      "Reviews 2:06 so far (usually 1 to 3 min), 1 of 2 answers graded, pair 1 of 3; the agent runs took 6:40",
    );
    // The row is cut at its end (`truncate`), so the time must open it, and the longest row (a pair
    // of three, an hour-long run is not possible) must stay inside what a wide column shows.
    assert.ok(row1.startsWith("Reviews 2:06 so far"));
    assert.ok(row1.indexOf("so far") <= 20);
    assert.ok(row1.length <= 110, `${row1.length} characters`);
  });

  it("keeps the start at the newest answer when that answer is graded first", () => {
    const report = reportOfPairs(
      rowOf(1, pending("baseline", 0, 200)),
      rowOf(1, graded("skill", 0, 400)),
    );
    assert.equal(comparisonPhase(report, true)?.since, at(400));
    const clock = comparisonClock(report, "friday", true, START + 460_000);
    assert.equal(clock?.seconds, 60);
    assert.equal(clock?.runSeconds, 400);
    assert.equal(clock?.over, false);
    const line = comparisonLiveLine(report, "friday", true);
    assert.equal(
      rowText(line, START + 460_000),
      "Reviews 1:00 so far (usually 1 to 3 min), 1 of 2 answers graded, pair 1 of 3; the agent runs took 6:40",
    );
  });

  it("gives the same start before and after the newest answer's reviews finish", () => {
    const before = reportOfPairs(
      rowOf(1, pending("baseline", 0, 200)),
      rowOf(1, pending("skill", 0, 400)),
    );
    const after = reportOfPairs(
      rowOf(1, pending("baseline", 0, 200)),
      rowOf(1, graded("skill", 0, 400)),
    );
    assert.equal(comparisonPhase(before, true)?.since, comparisonPhase(after, true)?.since);
  });

  it("never lets a later pair's answers move the earlier pair's reviews", () => {
    const report = reportOfPairs(
      rowOf(1, pending("baseline", 0, 200)),
      rowOf(1, graded("skill", 0, 400)),
      rowOf(2, pending("baseline", 500, 650)),
      rowOf(2, pending("skill", 500, 650)),
    );
    const phase = comparisonPhase(report, true);
    assert.equal(phase?.pair, 1);
    assert.equal(phase?.since, at(400));
    const clock = comparisonClock(report, "friday", true, START + 460_000);
    assert.equal(clock?.runSeconds, 400);
    assert.equal(
      comparisonLiveLine(report, "friday", true).text,
      "1 of 2 answers graded, pair 1 of 3; the agent runs took 6:40",
    );
  });

  it("describes one pair when several pairs investigate at once", () => {
    const report = reportOfPairs(
      rowOf(1, investigating("baseline", 10)),
      rowOf(2, investigating("baseline", 5)),
      rowOf(2, investigating("skill", 5)),
    );
    const phase = comparisonPhase(report, true);
    assert.equal(phase?.pair, 1);
    assert.equal(phase?.runs, 1);
    assert.equal(phase?.since, at(10));
  });
});

describe("a reviewed pair whose rows carry no answer time", () => {
  const rowOf = (pair: number, shape: RowShape) => ({ ...row(shape), pair });
  const pending = (arm: "baseline" | "skill", invocation?: RowShape["invocation"]) =>
    ({ arm, status: "COMPLETED", invocation }) as RowShape;
  const reportOfRows = (...rows: ReturnType<typeof rowOf>[]) =>
    ({ rows, pairs: 1, live: { started_at: at(0) } }) as unknown as SkillComparison;

  it("shows no clock, and does not throw, when no row has completed_at", () => {
    const report = reportOfRows(rowOf(1, pending("baseline")), rowOf(1, pending("skill")));
    assert.equal(comparisonPhase(report, true), null);
    assert.equal(comparisonClock(report, "friday", true, START + 5000), null);
    assert.equal(comparisonLiveLine(report, "friday", true).clock, null);
  });

  it("shows no clock for an empty completed_at, and counts the rows that do have one", () => {
    const empty = reportOfRows(
      rowOf(1, pending("baseline", { started_at: at(0), completed_at: "" })),
      rowOf(1, pending("skill", { started_at: at(0), completed_at: "" })),
    );
    assert.equal(comparisonPhase(empty, true), null);
    const some = reportOfRows(
      rowOf(1, pending("baseline")),
      rowOf(1, pending("skill", inv(0, 300))),
    );
    assert.equal(comparisonPhase(some, true)?.since, at(300));
    assert.equal(comparisonClock(some, "friday", true, START + 330_000)?.seconds, 30);
  });

  it("shows no clock for an unreadable completed_at", () => {
    const report = reportOfRows(
      rowOf(1, pending("baseline", { started_at: at(0), completed_at: "soon" })),
      rowOf(1, pending("skill", inv(0, 300))),
    );
    assert.equal(comparisonPhase(report, true), null);
  });
});
