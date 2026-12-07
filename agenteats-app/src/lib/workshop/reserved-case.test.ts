import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { EvalLearningRecord } from "./eval-loop";
import { reservedCaseResult } from "./reserved-case";

const learning = (heldOut: { passed: boolean; explanation: string } | undefined, stale = false) =>
  ({ grader_stale: stale, records: { "held-out": heldOut } }) as unknown as EvalLearningRecord;

describe("reservedCaseResult", () => {
  it("says the grader handled the case correctly, with the record's explanation", () => {
    const result = reservedCaseResult(learning({ passed: true, explanation: "Two things broke." }));
    assert.equal(result?.passed, true);
    assert.equal(
      result?.text,
      "Your grader handled the reserved case correctly: it rejected it. Two things broke.",
    );
  });

  it("says the grader did not handle it when the record did not pass", () => {
    const result = reservedCaseResult(
      learning({ passed: false, explanation: "Two things broke." }),
    );
    assert.equal(result?.passed, false);
    assert.match(result?.text ?? "", /did not handle the reserved case correctly/);
    assert.match(result?.text ?? "", /Two things broke\.$/);
  });

  it("says nothing before the case ran or for a grader that changed since", () => {
    assert.equal(reservedCaseResult(null), null);
    assert.equal(reservedCaseResult(learning(undefined)), null);
    assert.equal(reservedCaseResult(learning({ passed: true, explanation: "x" }, true)), null);
  });
});
