import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { ComparisonClock } from "./comparison-clock.ts";
import type { DoNext } from "./do-next.ts";
import { taskStatus } from "./task-status.ts";

const investigating: ComparisonClock = {
  phase: "investigating",
  seconds: 134,
  runSeconds: null,
  over: false,
  runs: 1,
};
const offerProve: DoNext = { kind: "next-task", to: "prove", reason: null };

describe("the task status line", () => {
  it("says nothing when nothing is running and no file is open in the panel", () => {
    assert.equal(
      taskStatus({
        lab: "midweek",
        running: false,
        clock: null,
        editingGrader: false,
        next: offerProve,
      }),
      null,
    );
  });

  it("says what the comparison is doing and where to spend the wait", () => {
    assert.deepEqual(
      taskStatus({
        lab: "midweek",
        running: true,
        clock: investigating,
        editingGrader: false,
        next: offerProve,
      }),
      {
        happening:
          "Comparison running: the agent is investigating, 2:14 so far (a run usually takes 3 to 4 minutes).",
        now: "Now: go on to Prove recovery; the comparison keeps running.",
      },
    );
  });

  it("does not send a participant to Operate, nor repeat the bar, while its repairs wait", () => {
    const status = taskStatus({
      lab: "superbowl",
      running: true,
      clock: investigating,
      editingGrader: false,
      next: { kind: "next-task", to: "operate", reason: null },
    });
    assert.equal(status?.now, null, "the Do next bar already says when the repairs open");
    assert.ok(!JSON.stringify(status).includes("repairs open"));
  });

  it("says both runs are investigating when a pair's two arms run together", () => {
    const status = taskStatus({
      lab: "friday",
      running: true,
      clock: { ...investigating, runs: 2 },
      editingGrader: false,
      next: null,
    });
    assert.equal(
      status?.happening,
      "Comparison running: both runs are investigating, 2:14 so far (a run usually takes 3 to 4 minutes).",
    );
  });

  it("puts the file open in the panel first, with the comparison still named", () => {
    const status = taskStatus({
      lab: "midweek",
      running: true,
      clock: { ...investigating, phase: "reviewing", seconds: 20, runSeconds: 158 },
      editingGrader: true,
      next: offerProve,
    });
    assert.equal(
      status?.happening,
      "Comparison running: the reviewers are grading, reviews 0:20 so far (usually 1 to 3 min); the agent runs took 2:38.",
    );
    assert.equal(status?.now, "Now: fix grader.py.");
  });

  it("does not repeat the running comparison on Evaluate, whose tracker shows it", () => {
    const input = {
      lab: "midweek" as const,
      running: true,
      clock: investigating,
      editingGrader: true,
      next: offerProve,
    };
    assert.deepEqual(taskStatus({ ...input, step: "evaluate" }), {
      happening: null,
      now: "Now: fix grader.py.",
    });
    assert.equal(
      taskStatus({ ...input, step: "evaluate", editingGrader: false, next: null }),
      null,
    );
    for (const step of ["skill", "prove", "operate"] as const)
      assert.match(taskStatus({ ...input, step })?.happening ?? "", /^Comparison running/);
  });

  it("names the file to edit even when no comparison runs", () => {
    assert.deepEqual(
      taskStatus({ lab: "midweek", running: false, clock: null, editingGrader: true, next: null }),
      {
        happening: null,
        now: "Now: fix grader.py.",
      },
    );
  });

  it("says when a phase runs longer than usual, and that it still ends on its own", () => {
    const status = taskStatus({
      lab: "superbowl",
      running: true,
      clock: { ...investigating, seconds: 500, over: true },
      editingGrader: false,
      next: null,
    });
    assert.equal(
      status?.happening,
      "Comparison running: the agent is investigating, 8:20 so far, longer than usual; it still ends on its own.",
    );
  });

  it("still says it runs between arms, when no phase clock reads", () => {
    assert.equal(
      taskStatus({ lab: "midweek", running: true, clock: null, editingGrader: false, next: null })
        ?.happening,
      "Comparison running.",
    );
  });

  it("uses no middle dot or dash in the words it shows", () => {
    const status = taskStatus({
      lab: "midweek",
      running: true,
      clock: investigating,
      editingGrader: true,
      next: offerProve,
    });
    const text = `${status?.happening} ${status?.now}`;
    assert.ok(!text.includes("\u00b7") && !text.includes("\u2014"));
  });
});

describe("the task status line's review time", () => {
  const reviewing: ComparisonClock = {
    phase: "reviewing",
    seconds: 250,
    runSeconds: 158,
    over: true,
    runs: 0,
  };
  const input = { lab: "midweek" as const, running: true, editingGrader: false, next: null };

  it("keeps the reviews' time apart from the runs' and says when the reviews run long", () => {
    assert.equal(
      taskStatus({ ...input, clock: reviewing })?.happening,
      "Comparison running: the reviewers are grading, reviews 4:10 so far (longer than usual; they still finish on their own); the agent runs took 2:38.",
    );
  });

  it("leaves the runs' time out when it cannot be read", () => {
    assert.equal(
      taskStatus({ ...input, clock: { ...reviewing, runSeconds: null, over: false } })?.happening,
      "Comparison running: the reviewers are grading, reviews 4:10 so far (usually 1 to 3 min).",
    );
  });
});
