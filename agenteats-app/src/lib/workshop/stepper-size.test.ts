import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { stepperSizeChanged } from "./stepper-size";

describe("when the stepper measures again", () => {
  it("does for a new bar width, and for a new rem with the width unchanged", () => {
    assert.equal(stepperSizeChanged({ bar: 900, rem: 16 }, { bar: 840, rem: 16 }), true);
    assert.equal(stepperSizeChanged({ bar: 900, rem: 16 }, { bar: 900, rem: 20 }), true);
    assert.equal(stepperSizeChanged({ bar: 900, rem: 16 }, { bar: 900, rem: 16.4 }), true);
  });

  it("does not for a sub-pixel width wobble or an unchanged size", () => {
    assert.equal(stepperSizeChanged({ bar: 900, rem: 16 }, { bar: 900.2, rem: 16 }), false);
    assert.equal(stepperSizeChanged({ bar: 900, rem: 16 }, { bar: 900, rem: 16.001 }), false);
  });
});

describe("the stepper's observer", () => {
  const source = readFileSync(
    new URL("../../components/ops/lab-stepper.tsx", import.meta.url),
    "utf8",
  );

  it("watches a probe one rem wide, not the steps, so a change of form cannot loop", () => {
    assert.match(source, /data-stepper-rem/);
    assert.match(source, /stepperSizeChanged\(/);
    assert.match(source, /resized\.observe\(probe\)/);
    assert.doesNotMatch(source, /resized\.observe\(list\.current\)/);
  });
});
