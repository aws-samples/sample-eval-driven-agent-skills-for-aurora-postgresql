import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { evidenceRow, evidenceSummary } from "./evidence-trail";
import type { FastTrackCredit } from "./fast-track";
import type { StepId, StepState } from "./steps";

const NONE = Object.fromEntries(
  ["impact", "skill", "evaluate", "prove", "operate", "return"].map((step) => [step, null]),
) as Record<StepId, StepState>;
const DONE = { ...NONE, evaluate: "done", prove: "done", operate: "done" } as Record<
  StepId,
  StepState
>;
const credit = (evaluator: boolean | null, answered: boolean | null = true): FastTrackCredit => ({
  agent: { answered },
  solution: { skill: true, evaluator, grader: true },
});

describe("Your evidence, together", () => {
  it("says what the participant did when the lab was done by hand", () => {
    assert.equal(
      evidenceSummary(DONE, null),
      "All three are in hand: your skill was compared, your recovery check passed, and your receipt shows the order recovered.",
    );
    assert.deepEqual(evidenceRow("evaluate", null, "done"), {
      done: "Compared",
      detail:
        "Compare the answers without and with your skill, and what the two AI reviewers quoted.",
      proof: false,
    });
    assert.equal(evidenceRow("prove", null, "done").done, "Check passed");
    assert.equal(evidenceRow("prove", null, "done").proof, true);
    assert.equal(evidenceRow("operate", null, "done").done, "Recovery verified");
  });

  it("does not say a fast-tracked lab was compared or checked by the participant", () => {
    const summary = evidenceSummary(DONE, credit(true));
    assert.equal(
      summary,
      "Fast track ran this lab: the agent ran once and was not graded, the workshop's solution supplied the recovery check, and your receipt shows the order recovered.",
    );
    assert.doesNotMatch(summary, /was compared|your recovery check passed/);
    assert.equal(evidenceRow("evaluate", credit(true), "done").done, "Agent ran once, not graded");
    assert.equal(evidenceRow("evaluate", credit(true), "done").proof, false);
    assert.equal(evidenceRow("prove", credit(true), "done").done, "The solution's recovery check");
    assert.equal(evidenceRow("prove", credit(true), "done").proof, false);
    assert.equal(evidenceRow("operate", credit(true), "done").done, "Recovery verified");
  });

  it("keeps the participant's own recovery check theirs on a fast-tracked lab", () => {
    assert.match(
      evidenceSummary(DONE, credit(false)),
      /the agent ran once and was not graded, your recovery check passed, and /,
    );
    assert.equal(evidenceRow("prove", credit(false), "done").done, "Check passed");
    assert.equal(evidenceRow("prove", credit(null), "done").done, "Check passed");
    assert.match(evidenceSummary(DONE, credit(null)), /the recovery check passed, and /);
  });

  it("says only what Check my recovery check runs on the solution's recovery check", () => {
    const detail = evidenceRow("prove", credit(true), "done").detail;
    assert.match(detail, /Check my recovery check passed on it/);
    assert.doesNotMatch(detail, /new cases/);
  });

  it("says when the fast-tracked agent did not answer", () => {
    assert.match(
      evidenceSummary(DONE, credit(true, false)),
      /^Fast track ran this lab: the agent ran once and did not answer, /,
    );
    assert.equal(evidenceRow("evaluate", credit(true, false), "done").done, "Agent did not answer");
  });

  it("lists what is still needed the same way, whoever did the rest", () => {
    const unproven = { ...DONE, operate: "not-proven" } as Record<StepId, StepState>;
    for (const who of [null, credit(true)])
      assert.equal(evidenceSummary(unproven, who), "Still needed, in order: 5 Operate.");
  });

  it("keeps the plain detail on a row that is not done, so it never says cases passed", () => {
    const unproven = evidenceRow("prove", credit(true), "pending" as StepState);
    assert.equal(
      unproven.detail,
      "Practice and new cases must pass for your current evaluator.py.",
    );
    assert.equal(unproven.done, "Check passed");
    const waiting = evidenceRow("evaluate", credit(true), "not-proven");
    assert.match(waiting.detail, /^Compare the answers without and with your skill/);
    assert.doesNotMatch(`${unproven.detail} ${waiting.detail}`, /passed|did not grade/);
  });

  it("ticks only the participant's own recovery check as proof on a fast-tracked lab", () => {
    assert.equal(evidenceRow("prove", credit(false), "done").proof, true);
    assert.equal(evidenceRow("prove", credit(null), "done").proof, false, "origin unknown");
    assert.equal(evidenceRow("prove", credit(true), "done").proof, false);
    assert.equal(evidenceRow("prove", null, "done").proof, true, "by hand");
  });
});
