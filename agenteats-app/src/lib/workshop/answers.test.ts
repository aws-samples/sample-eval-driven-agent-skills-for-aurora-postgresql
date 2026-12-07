import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { criterionQuotes, frozenLine, highlight, pairRows, shownPair } from "./answers";
import type { EvalLearningRecord } from "./eval-loop";
import type { SkillComparison } from "./skill-comparison";

const rubric = readFileSync(
  new URL("../../../../labs/01-midweek-munch/eval/rubric.json", import.meta.url),
  "utf8",
);

describe("both answers", () => {
  it("marks each reviewer quote where it appears, merging overlaps", () => {
    assert.deepEqual(highlight("Reconcile exact IDs, then restart.", ["exact IDs", "IDs, then"]), {
      segments: [
        { text: "Reconcile ", quoted: false },
        { text: "exact IDs, then", quoted: true },
        { text: " restart.", quoted: false },
      ],
      missing: [],
    });
  });

  it("returns a quote the answer does not hold instead of faking a mark", () => {
    assert.deepEqual(highlight("No quote here.", ["absent", "here"]), {
      segments: [
        { text: "No quote ", quoted: false },
        { text: "here", quoted: true },
        { text: ".", quoted: false },
      ],
      missing: ["absent"],
    });
  });

  it("pins the participant's own frozen line, never an example", () => {
    const learning = {
      records: {
        freeze: {
          file: "eval-freeze-0123456789ab.json",
          created_at: "x",
          criterion: "recovery_standard",
          authored: { "expected-behavior.json": "{}", "rubric.json": rubric },
        },
      },
    } as unknown as EvalLearningRecord;
    const used = (file: string | undefined) =>
      ({ eval_package: file ? { file } : undefined }) as unknown as SkillComparison;
    const same = frozenLine(learning, "midweek", used("eval-freeze-0123456789ab.json"))!;
    assert.match(same.text, /^TODO/);
    assert.equal(same.note, null);
    assert.equal(frozenLine(null, "midweek", null), null);
  });

  it("says so when the line is not the freeze the comparison used", () => {
    const learning = {
      records: {
        freeze: {
          file: "eval-freeze-ffffffffffff.json",
          created_at: "x",
          criterion: "recovery_standard",
          authored: { "expected-behavior.json": "{}", "rubric.json": rubric },
        },
      },
    } as unknown as EvalLearningRecord;
    const earlier = { eval_package: { file: "eval-freeze-0123456789ab.json" } };
    const differs = frozenLine(learning, "midweek", earlier as unknown as SkillComparison)!;
    assert.match(differs.note ?? "", /^Your rubric line as last frozen/);
    assert.match(differs.note ?? "", /comparison used an earlier freeze/);
    const unrecorded = frozenLine(learning, "midweek", {} as unknown as SkillComparison)!;
    assert.equal(unrecorded.note, "Your rubric line as last frozen.");
  });

  it("shows both answers only once both are answered", () => {
    const row = (arm: string, status: string) => ({
      arm,
      pair: 1,
      status,
      answer: `${arm} answer`,
      reviews: [
        {
          judge: "a",
          criteria: [{ id: "recovery_standard", grade: "PASS", reason: "r", quotes: ["answer"] }],
        },
        {
          judge: "b",
          criteria: [{ id: "recovery_standard", grade: "PASS", reason: "r", quotes: ["answer"] }],
        },
      ],
    });
    const report = {
      rows: [row("baseline", "COMPLETED"), row("skill", "ERROR")],
    } as unknown as SkillComparison;
    assert.equal(pairRows(report), null);
    const done = {
      rows: [row("baseline", "COMPLETED"), row("skill", "COMPLETED")],
    } as unknown as SkillComparison;
    const pair = pairRows(done)!;
    assert.deepEqual(criterionQuotes(pair.skill, "recovery_standard"), ["answer"]);
  });
});

describe("the pair shown while a comparison runs", () => {
  it("shows no answer until the comparison has stopped running", () => {
    const row = (arm: string) => ({ pair: 1, arm, status: "COMPLETED", reviews: [] });
    const report = { rows: [row("baseline"), row("skill")] } as unknown as SkillComparison;
    assert.ok(shownPair(report, false));
    assert.equal(shownPair(report, true), null);
    assert.equal(shownPair(null, false), null);
  });
});
