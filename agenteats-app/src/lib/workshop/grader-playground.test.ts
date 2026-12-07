import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { CalibrationRow } from "./eval-loop";
import {
  calibrationLines,
  calibrationSummary,
  compareOffer,
  exampleName,
  graderEdited,
  idChips,
  rowVerdict,
  solutionAfter,
} from "./grader-playground";

const checkout = (committed: string[]) => ({
  checkout: {
    accepted_order_ids: ["order-101", "order-102", "order-103"],
    failed_order_ids: [],
    committed_order_ids: committed,
  },
});
const row = (fields: Partial<CalibrationRow>): CalibrationRow => ({
  id: "matching_counts",
  participant: false,
  reviewed_reference: false,
  grader: true,
  agrees: false,
  reason: "Equal counts can hide a missing order.",
  ...fields,
});

describe("the grader playground", () => {
  it("marks a missing and an unexpected order where counts are equal", () => {
    const chips = idChips(checkout(["order-101", "order-102", "order-104"]))!;
    assert.deepEqual(
      chips.accepted.map((chip) => chip.state),
      ["match", "match", "missing"],
    );
    assert.deepEqual(chips.committed.at(-1), { id: "order-104", state: "unexpected" });
  });

  it("marks the second sight of an order as a duplicate", () => {
    const chips = idChips(checkout(["order-101", "order-102", "order-102", "order-103"]))!;
    assert.deepEqual(
      chips.committed.map((chip) => chip.state),
      ["match", "match", "duplicate", "match"],
    );
  });

  it("draws no chips for an example with no checkout lists", () => {
    assert.equal(idChips({}), null);
    assert.equal(idChips(undefined), null);
  });

  it("names a grader that passes what the reference rejects a false pass", () => {
    assert.equal(rowVerdict(row({})), "FALSE PASS");
    assert.equal(rowVerdict(row({ grader: false, reviewed_reference: true })), "FALSE FAIL");
    assert.equal(rowVerdict(row({ grader: null })), "ERROR");
    assert.equal(rowVerdict(row({ grader: false, agrees: true })), "agrees");
  });

  it("prints the calibration as the terminal did, failures marked", () => {
    const [line] = calibrationLines([row({})]);
    assert.equal(line.failed, true);
    assert.match(line.text, /^matching_counts\s+grader True\s+reference False\s+FALSE PASS$/);
    assert.equal(
      calibrationSummary({
        examples: 4,
        agreed: 3,
        false_passes: 1,
        false_failures: 0,
        grader_errors: 0,
      }),
      "Agreement 3/4, false passes 1, false failures 0, errors 0",
    );
  });
});

describe("when the playground offers the solution", () => {
  it("offers it only once the grader has passed", () => {
    assert.equal(compareOffer({ passed: true, graderUnreadable: false }), "offer");
    assert.equal(compareOffer({ passed: false, graderUnreadable: false }), "locked");
  });

  it("says the grader cannot be read, and offers nothing, when the page cannot tell", () => {
    assert.equal(compareOffer({ passed: false, graderUnreadable: true }), "unreadable");
  });

  it("names an example by its place, never by its key", () => {
    const examples = [
      { key: "protected_owner_terminated", evidence: {} },
      { key: "b", evidence: {} },
    ];
    assert.equal(exampleName(examples, "b"), "Example 2");
    assert.equal(exampleName(examples, "protected_owner_terminated"), "Example 1");
    assert.equal(exampleName(examples, "unknown_key"), "Another example");
    assert.equal(exampleName(null, "b"), "Another example");
  });
});

describe("the playground's edited grader and solution retry", () => {
  const SHA = "a".repeat(64);
  it("says edited only when both digests are known and differ", () => {
    assert.equal(graderEdited("b".repeat(64), { "grader.py": SHA }), true);
    assert.equal(graderEdited(SHA, { "grader.py": SHA }), false);
    assert.equal(graderEdited(undefined, { "grader.py": SHA }), false);
    assert.equal(graderEdited(SHA, { "grader.py": null }), false);
    assert.equal(graderEdited(SHA, undefined), false);
  });

  it("closes the disclosure after a locked or unavailable answer so reopening retries", () => {
    assert.deepEqual(solutionAfter({ state: "locked" }, "Not yet."), {
      state: "closed",
      note: "Not yet.",
    });
    assert.deepEqual(solutionAfter({ state: "unavailable", reason: "Offline." }, "x"), {
      state: "closed",
      note: "Offline.",
    });
    assert.deepEqual(solutionAfter({ state: "ok", value: { text: "def f(): ..." } }, "x"), {
      state: "shown",
      text: "def f(): ...",
    });
  });
});
