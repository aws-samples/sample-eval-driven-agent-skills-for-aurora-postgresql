import assert from "node:assert/strict";
import test from "node:test";
import {
  FREEZE_CHANGED_NOTE,
  finishNote,
  isFreezeRefusal,
  submitFirstNote,
  SUBMIT_FIRST_NOTE,
} from "./finish-freeze.ts";

const STOP =
  "finish needs the recovery check you froze and passed regression with: evaluator.py (sha256 4d4fbf95) changed after the current freeze (sha256 cf3facef): the live recovery check was not the frozen, regression-tested one.";

test("the freeze refusal is recognised by either of its phrases", () => {
  assert.equal(isFreezeRefusal(STOP), true);
  assert.equal(isFreezeRefusal("evaluator.py changed after the current freeze"), true);
  assert.equal(isFreezeRefusal("finish needs the recovery check you froze and passed"), true);
});

test("other refusals and missing text are not the freeze refusal", () => {
  assert.equal(isFreezeRefusal("Run live friday stop, then live superbowl start."), false);
  assert.equal(isFreezeRefusal(null), false);
  assert.equal(isFreezeRefusal(undefined), false);
  assert.equal(isFreezeRefusal(""), false);
});

test("a freeze refusal replaces the early warning with the way out", () => {
  assert.equal(finishNote(STOP, SUBMIT_FIRST_NOTE), FREEZE_CHANGED_NOTE);
  assert.equal(finishNote(STOP, null), FREEZE_CHANGED_NOTE);
  assert.equal(finishNote("Another refusal.", SUBMIT_FIRST_NOTE), SUBMIT_FIRST_NOTE);
  assert.equal(finishNote(undefined, null), null);
});

test("Submit first is said only once the evidence is read and Submit has not passed", () => {
  assert.equal(
    submitFirstNote({ canConfirm: true, reading: false, submitted: false }),
    SUBMIT_FIRST_NOTE,
  );
  assert.equal(submitFirstNote({ canConfirm: true, reading: false, submitted: true }), null);
  assert.equal(submitFirstNote({ canConfirm: true, reading: true, submitted: false }), null);
  assert.equal(submitFirstNote({ canConfirm: false, reading: false, submitted: false }), null);
});
