import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { AnswerPair } from "./agent-answers";
import { labStorageKey } from "./lab-storage";
import {
  comparedLines,
  gradesHeld,
  judgementKey,
  PLAN_CHECK,
  readJudgements,
  withJudgement,
  type Judgements,
} from "./plan-judgement";
import { RUBRIC_CRITERIA } from "./skill-comparison";

const ID = "00000000-0000-4000-8000-000000000001";
const row = (grade: string) => ({
  status: "COMPLETED",
  failed_reviews: 0,
  grades: { [PLAN_CHECK]: grade },
  reviews: [{ judge: "opus" }, { judge: "sonnet" }],
});
const pair = (baseline: string, skill: string) =>
  ({ pair: 1, baseline: row(baseline), skill: row(skill) }) as unknown as AnswerPair;
const judged = { [ID]: { baseline: "PASS", skill: "PASS" } } as const;

describe("the participant's own view of the two plans", () => {
  it("holds the grades while a comparison runs and once both its runs answered", () => {
    assert.equal(gradesHeld(ID, { running: false, answered: true }, {}), true);
    assert.equal(gradesHeld(ID, { running: true, answered: false }, {}), true);
    assert.equal(gradesHeld(ID, { running: false, answered: false }, {}), false, "no answer");
    assert.equal(gradesHeld(null, { running: false, answered: true }, {}), false);
  });

  it("opens once they judged or skipped, for that comparison alone, and stays open", () => {
    const done = { running: false, answered: true };
    assert.equal(gradesHeld(ID, done, judged), false);
    assert.equal(gradesHeld(ID, done, { [ID]: "skipped" }), false);
    assert.equal(gradesHeld("another", done, judged), true);
    const both = withJudgement(judged, "another", "skipped");
    assert.equal(gradesHeld(ID, done, both), false, "reopening an earlier one asks nothing again");
    assert.equal(gradesHeld("constructor", done, both), true);
  });

  it("keeps the last ten and reads only what it wrote", () => {
    let kept: Judgements = {};
    for (let index = 0; index < 12; index += 1) kept = withJudgement(kept, `c${index}`, "skipped");
    assert.deepEqual(
      Object.keys(kept),
      Array.from({ length: 10 }, (_, index) => `c${index + 2}`),
    );
    assert.deepEqual(readJudgements(JSON.stringify(judged)), judged);
    for (const text of [
      null,
      "",
      "{",
      "null",
      "3",
      "[]",
      '{"a":null}',
      '{"a":{"baseline":"PASS"}}',
      '{"a":{"baseline":"PASS","skill":"GREAT"}}',
    ])
      assert.deepEqual(readJudgements(text), {}, String(text));
  });

  it("is forgotten when the lab starts over", () => {
    assert.equal(labStorageKey(judgementKey("friday"), "friday"), true);
    assert.equal(labStorageKey(judgementKey("friday"), "midweek"), false);
  });

  it("puts each grade beside the reviewers' result, and says when they left none", () => {
    assert.deepEqual(
      comparedLines({ baseline: "PARTIAL", skill: "FAIL" }, pair("PARTIAL", "PASS")),
      [
        "Without skill: you and the reviewers both said Partial.",
        "With skill: you said Fail; the reviewers said Pass.",
      ],
    );
    assert.deepEqual(
      comparedLines({ baseline: "PASS", skill: "PASS" }, pair("DISPUTED", "NOT_ASSESSABLE")),
      [
        "Without skill: you said Pass; the reviewers disagreed with each other.",
        "With skill: you said Pass; the reviewers left no result.",
      ],
    );
  });

  it("asks about a check every lab grades", () => {
    for (const criteria of Object.values(RUBRIC_CRITERIA))
      assert.ok(criteria.some(({ id, title }) => id === PLAN_CHECK && title === "Repair order"));
  });
});
