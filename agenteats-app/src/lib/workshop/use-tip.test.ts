import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { TIP_CLOSED, pointerMoved, tipReducer, tipShown, useTip } from "./use-tip.ts";
import type { TipEvent } from "./use-tip.ts";

describe("A tip under a resting pointer", () => {
  it("counts only a moving pointer as hover", () => {
    assert.equal(pointerMoved({ movementX: 0, movementY: 0 }), false);
    assert.equal(pointerMoved({ movementX: 3, movementY: 0 }), true);
    assert.equal(pointerMoved({ movementX: 0, movementY: -2 }), true);
  });

  it("does not open from a mouse entry alone, which a page change under the pointer sends", () => {
    assert.equal(typeof useTip, "function");
    assert.doesNotMatch(String(useTip), /onMouseEnter/);
  });
});

const after = (...events: TipEvent[]) => events.reduce(tipReducer, TIP_CLOSED);
const MOVE: TipEvent = { type: "move", moved: true };

describe("A tip under a moving pointer", () => {
  it("opens when the pointer moves onto the button, not when it rests there", () => {
    assert.equal(tipShown(after({ type: "move", moved: false })), false);
    assert.equal(tipShown(after(MOVE)), true);
  });

  it("stays closed after Escape while the pointer moves on over the button", () => {
    assert.equal(tipShown(after(MOVE, { type: "escape" }, MOVE, MOVE)), false);
    assert.equal(tipShown(after(MOVE, { type: "escape" }, { type: "leave" }, MOVE)), true);
  });

  it("stays closed after a second click while the pointer moves on over the button", () => {
    const pinned = after(MOVE, { type: "click" });
    assert.equal(tipShown(pinned), true);
    assert.equal(tipShown(after(MOVE, { type: "click" }, { type: "click" }, MOVE)), false);
  });

  it("opens on keyboard focus only, and a press elsewhere unpins it", () => {
    assert.equal(tipShown(after({ type: "focus", visible: false })), false);
    assert.equal(tipShown(after({ type: "focus", visible: true })), true);
    assert.equal(tipShown(after({ type: "click" }, { type: "outside" })), false);
  });
});
