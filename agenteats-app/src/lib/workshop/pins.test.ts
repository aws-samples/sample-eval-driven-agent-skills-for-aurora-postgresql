import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { pinsOff } from "./pins.ts";

describe("pinned rows", () => {
  it("stay pinned while a quarter of the column or more is left for the task", () => {
    assert.equal(pinsOff(260, 370), false);
    assert.equal(pinsOff(277, 370), false);
  });
  it("are left in the flow when they would crowd the task out", () => {
    assert.equal(pinsOff(448, 378), true);
    assert.equal(pinsOff(290, 370), true);
  });
  it("never decide on an unmeasured column", () => {
    assert.equal(pinsOff(100, 0), false);
  });
});
