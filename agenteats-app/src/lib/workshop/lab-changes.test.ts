import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { whatChanged } from "./lab-changes.ts";

describe("the What changed card", () => {
  it("is for Friday and Sunday, never Midweek", () => {
    assert.equal(whatChanged("midweek"), null);
    for (const lab of ["friday", "superbowl"] as const) {
      const card = whatChanged(lab);
      assert.equal(card?.title, "What changed since Wednesday");
      assert.ok(card && card.lines.length >= 2 && card.lines.length <= 4, lab);
      for (const line of card.lines) assert.ok(line.trim().length > 0, `${lab} has an empty line`);
    }
  });

  it("uses short plain sentences with no dash or middle dot", () => {
    for (const lab of ["friday", "superbowl"] as const)
      for (const line of whatChanged(lab)!.lines) {
        assert.ok(line.length <= 110, line);
        assert.doesNotMatch(
          line,
          new RegExp(`[${String.fromCharCode(0xb7, 0x2013, 0x2014)}]`),
          line,
        );
        assert.doesNotMatch(line, /\b(gate|evaluator|arm|baseline|lane|harness|rubric)\b/i, line);
      }
  });

  it("says exactly the maintainer's wording", () => {
    assert.deepEqual(whatChanged("friday")!.lines, [
      "Same six tasks as Wednesday. The fix from Wednesday is still in place.",
      "New today: a weekly payout job pays the restaurants.",
      "New today: the payment happens outside the database, where Aurora cannot see it.",
    ]);
    assert.deepEqual(whatChanged("superbowl")!.lines, [
      "Same six tasks as Wednesday. The fixes from Wednesday and Friday are still in place.",
      "New today: two problems at the same time. Fixing one does not fix the other.",
      "Alex will report one of them. No customer will report the other, so you have to find it.",
    ]);
  });
});
