import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  comparisonToOpen,
  gradingChoice,
  gradingNote,
  retainedPathFor,
  parseRetained,
  retainedLabel,
  RETAINED_PATH,
  type RetainedComparison,
} from "./retained-comparisons.ts";

const ID = "4f1c2d3e-0000-4000-8000-000000000001";
const item: RetainedComparison = {
  id: ID,
  status: "COMPLETE",
  started_at: "2026-10-05T14:02:00+00:00",
  pairs: 1,
  runs_reviewed: 2,
  runs_planned: 2,
};

describe("the participant's retained comparisons", () => {
  it("asks for one lab's list through the relay", () => {
    assert.equal(RETAINED_PATH("friday"), "/api/workshop/agenteats/agent/comparisons/lab/friday");
  });
  it("keeps well-formed items in the order the backend sent them", () => {
    const other = { ...item, id: "4f1c2d3e-0000-4000-8000-000000000002", status: "INTERRUPTED" };
    assert.deepEqual(parseRetained([item, other]), [item, other]);
  });
  it("drops anything malformed rather than offering it", () => {
    const bad = [
      null,
      "x",
      { ...item, id: "not-a-uuid" },
      { ...item, status: "RUNNING!" },
      { ...item, started_at: "yesterday" },
      { ...item, runs_reviewed: -1 },
      { ...item, runs_planned: 1.5 },
      { ...item, pairs: 6 },
    ];
    assert.deepEqual(parseRetained([...bad, item]), [item]);
    assert.deepEqual(parseRetained({ not: "a list" }), []);
    assert.equal(parseRetained(Array.from({ length: 50 }, () => item)).length, 10);
  });
  it("opens a comparison still running in the lab, even one this browser never started", () => {
    const running = {
      ...item,
      id: "4f1c2d3e-0000-4000-8000-000000000003",
      status: "RUNNING" as const,
    };
    assert.equal(comparisonToOpen(null, [running, item]), running.id);
    assert.equal(comparisonToOpen(ID, [running, item]), running.id);
    assert.equal(comparisonToOpen(ID, [item]), ID);
    assert.equal(comparisonToOpen(ID, []), ID);
  });
  it("opens the newest finished comparison of the current run when this browser saved none", () => {
    const mine = { ...item, lane_run_id: "friday-20261030T140000Z-aaaaaaaa", current_run: true };
    const older = { ...mine, id: "4f1c2d3e-0000-4000-8000-000000000004" };
    const newer = {
      ...mine,
      id: "4f1c2d3e-0000-4000-8000-000000000005",
      started_at: "2026-10-05T15:30:00+00:00",
    };
    const stopped = {
      ...mine,
      id: "4f1c2d3e-0000-4000-8000-000000000006",
      started_at: "2026-10-05T16:00:00+00:00",
      status: "ERROR" as const,
    };
    // A comparison of a run that ended, or of the lab before Start over: the backend keeps it,
    // the page never opens it by itself.
    const earlierRun = {
      ...item,
      id: "4f1c2d3e-0000-4000-8000-000000000007",
      started_at: "2026-10-05T17:00:00+00:00",
      lane_run_id: "friday-20261030T120000Z-99999999",
      current_run: false,
    };
    assert.equal(comparisonToOpen(null, [newer, older]), newer.id);
    assert.equal(comparisonToOpen(null, [older, newer]), newer.id);
    assert.equal(comparisonToOpen(null, [stopped, earlierRun, newer, older]), newer.id);
    assert.equal(comparisonToOpen(null, [earlierRun, stopped]), null);
    assert.equal(comparisonToOpen(null, [item]), null, "a list that does not say is left alone");
    assert.equal(comparisonToOpen(null, []), null);
    assert.equal(comparisonToOpen(older.id, [newer, older]), older.id);
    assert.deepEqual(
      parseRetained([mine, earlierRun]),
      [mine, earlierRun],
      "the run fields are kept",
    );
    assert.deepEqual(
      parseRetained([{ ...mine, current_run: "yes" }]),
      [],
      "a malformed flag is dropped",
    );
  });
  it("does not reopen a saved comparison the list says belongs to an earlier run", () => {
    const earlier = {
      ...item,
      id: "4f1c2d3e-0000-4000-8000-000000000008",
      lane_run_id: "friday-20261030T120000Z-99999999",
      current_run: false,
    };
    const mine = {
      ...item,
      id: "4f1c2d3e-0000-4000-8000-000000000009",
      started_at: "2026-10-05T15:30:00+00:00",
      lane_run_id: "friday-20261030T140000Z-aaaaaaaa",
      current_run: true,
    };
    // After Start over typed in the terminal the browser still holds the earlier ID.
    assert.equal(comparisonToOpen(earlier.id, [earlier]), null);
    assert.equal(comparisonToOpen(earlier.id, [mine, earlier]), mine.id);
    assert.equal(comparisonToOpen(mine.id, [mine, earlier]), mine.id);
    const stoppedMine = { ...mine, status: "ERROR" as const };
    assert.equal(comparisonToOpen(stoppedMine.id, [stoppedMine, earlier]), stoppedMine.id);
  });
  it("tries the saved ID when the list could not be read, and when it does not list it", () => {
    assert.equal(comparisonToOpen(ID, null), ID);
    assert.equal(comparisonToOpen(null, null), null);
    assert.equal(comparisonToOpen(ID, []), ID);
  });
  it("labels an item by when it started, how far it got and how it ended", () => {
    const at = new Date(item.started_at).toLocaleString([], {
      month: "short",
      day: "numeric",
      hour: "numeric",
      minute: "2-digit",
    });
    assert.equal(retainedLabel(item), `${at}, 2 of 2 runs reviewed, finished`);
    assert.match(
      retainedLabel({ ...item, runs_reviewed: 1, status: "ERROR" }),
      /1 of 2 runs reviewed, stopped$/,
    );
    assert.match(retainedLabel({ ...item, status: "INTERRUPTED" }), /interrupted$/);
    assert.match(retainedLabel({ ...item, status: "RUNNING" }), /still running$/);
  });
});

describe("which comparison Save my grades grades", () => {
  const NEW = "4f1c2d3e-0000-4000-8000-000000000003";
  const OLD = "4f1c2d3e-0000-4000-8000-000000000004";
  const OLDER = "4f1c2d3e-0000-4000-8000-000000000005";
  const listed = (id: string, at: string, over: Partial<RetainedComparison> = {}) => ({
    ...item,
    id,
    started_at: at,
    current_run: true,
    grade_target: false,
    grade_skip: null,
    ...over,
  });
  const newer = listed(NEW, "2026-10-05T15:00:00+00:00", { grade_skip: "missing_review" });
  const older = listed(OLD, "2026-10-05T14:00:00+00:00", { grade_target: true });
  const oldest = listed(OLDER, "2026-10-05T13:00:00+00:00");

  it("reads what the backend says grade takes, and why another is skipped", () => {
    const parsed = parseRetained([newer, older]);
    assert.equal(parsed[0].grade_skip, "missing_review");
    assert.equal(parsed[1].grade_target, true);
    assert.deepEqual(parseRetained([{ ...older, grade_target: "yes" }]), []);
    assert.deepEqual(parseRetained([{ ...older, grade_skip: 3 }]), []);
  });

  it("keeps the comparison on screen when the backend has nothing against it", () => {
    assert.deepEqual(
      gradingChoice([{ ...newer, grade_skip: null, grade_target: true }, oldest], NEW),
      {
        kind: "shown",
      },
    );
    const gradable = { ...newer, grade_skip: null };
    assert.deepEqual(gradingChoice([gradable, { ...older, grade_target: true }], NEW), {
      kind: "shown",
    });
  });

  it("switches to the comparison the backend names when the one on screen has a missing review", () => {
    const choice = gradingChoice([newer, older, oldest], NEW);
    assert.equal(choice.kind === "switch" && choice.target.id, OLD);
  });

  it("is the terminal's choice when a reopened older comparison is the one on screen", () => {
    const shown = { ...older, grade_target: false, grade_skip: "missing_review" };
    const choice = gradingChoice([newer, shown, { ...oldest, grade_target: true }], OLD);
    assert.equal(choice.kind === "switch" && choice.target.id, OLDER);
  });

  it("never grades a comparison the rule rejects, even one with every review", () => {
    for (const skip of ["another_skill", "another_rubric", "another_freeze", "stale_freeze"]) {
      const rejected = { ...newer, grade_skip: skip };
      const choice = gradingChoice([rejected, older], NEW);
      assert.equal(choice.kind, "switch", skip);
      const alone = gradingChoice([rejected], NEW);
      assert.equal(alone.kind, "blocked", skip);
      assert.ok(alone.kind === "blocked" && alone.reason.length > 20, skip);
    }
  });

  it("blocks in plain words for each reason, naming what to do", () => {
    const reasons = new Map<string, RegExp>([
      ["another_skill", /different SKILL\.md/],
      ["another_rubric", /different rubric/],
      ["another_freeze", /earlier freeze/],
      ["stale_freeze", /Freeze again/],
      ["another_run", /earlier run/],
      ["not_verified", /verified/],
    ]);
    for (const [skip, pattern] of reasons) {
      const choice = gradingChoice([{ ...newer, grade_skip: skip }], NEW);
      assert.ok(choice.kind === "blocked" && pattern.test(choice.reason), skip);
      assert.doesNotMatch(
        choice.kind === "blocked" ? choice.reason : "",
        /[\u00b7\u2013\u2014]|\b(left|right|above|below)\b/i,
      );
    }
  });

  it("leaves a missing review to the page's own message when none can be graded", () => {
    assert.deepEqual(gradingChoice([newer, oldest], NEW), { kind: "shown" });
  });

  it("fails closed: nothing is graded before the list is read, or when it cannot say", () => {
    assert.deepEqual(gradingChoice(null, NEW), { kind: "unread" });
    const absent = gradingChoice([older], NEW);
    assert.ok(absent.kind === "absent" && /not in your saved list/.test(absent.reason));
    const silent = gradingChoice([{ ...item, id: ID }], ID);
    assert.ok(silent.kind === "blocked" && /could not say/.test(silent.reason));
  });

  it("asks for the comparison on screen by ID, so the list limit cannot hide it", () => {
    assert.equal(
      retainedPathFor("friday", ID),
      `/api/workshop/agenteats/agent/comparisons/lab/friday?include=${ID}`,
    );
  });

  it("says which comparison is graded and why the other cannot be, in plain words", () => {
    const note = gradingNote(older, newer, "missing_review");
    assert.match(
      note,
      /^Grading the comparison from .+\. The comparison from .+ cannot be graded: it has a missing review\.$/,
    );
    assert.match(gradingNote(older, newer, "another_skill"), /it used a different SKILL\.md\.$/);
    assert.doesNotMatch(note, /[\u00b7\u2013\u2014]|\b(left|right|above|below)\b/i);
    assert.notEqual(retainedLabel(older), retainedLabel(newer));
  });
});
