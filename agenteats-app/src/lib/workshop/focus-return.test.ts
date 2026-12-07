import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { focusReturn, type FocusTarget } from "./focus-return";

function control(connected = true): FocusTarget & { focused: number } {
  return {
    isConnected: connected,
    focused: 0,
    focus() {
      this.focused += 1;
    },
  };
}

describe("returning focus when a tour closes", () => {
  it("gives the control held at the start the focus back once focus is lost", () => {
    const opener = control();
    const held = focusReturn();
    held.hold(opener);
    assert.equal(held.release(true), true);
    assert.equal(opener.focused, 1);
  });

  it("keeps the first control while later stops ask to hold another", () => {
    const first = control();
    const inside = control();
    const held = focusReturn();
    held.hold(first);
    held.hold(inside);
    held.release(true);
    assert.equal(first.focused, 1);
    assert.equal(inside.focused, 0);
  });

  it("leaves focus where the participant moved it", () => {
    const opener = control();
    const held = focusReturn();
    held.hold(opener);
    assert.equal(held.release(false), false);
    assert.equal(opener.focused, 0);
  });

  it("skips a control that left the page, and holds nothing twice", () => {
    const gone = control(false);
    const held = focusReturn();
    held.hold(gone);
    assert.equal(held.release(true), false);
    assert.equal(gone.focused, 0);
    assert.equal(held.release(true), false);
    held.hold(null);
    assert.equal(held.release(true), false);
  });

  it("forgets the control after one return", () => {
    const opener = control();
    const held = focusReturn();
    held.hold(opener);
    held.release(true);
    held.release(true);
    assert.equal(opener.focused, 1);
  });
});
