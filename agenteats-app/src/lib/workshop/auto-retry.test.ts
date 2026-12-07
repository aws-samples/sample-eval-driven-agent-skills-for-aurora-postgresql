import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { AUTO_RETRY_LIMIT, autoBusyStep, resendStep, shownRefusal } from "./auto-retry.ts";
import { BUSY_REFUSAL } from "./relay-contract.ts";

const NAMED = "Place Maya's order is still running for this lab. Try again when it finishes.";
const refused = {
  armed: true,
  error: NAMED as string | null,
  running: false,
  canRetry: false,
  tries: 0,
};

describe("what an automatic run does after the lab refuses it", () => {
  it("waits and sends again when the lab was busy, with either busy wording", () => {
    assert.equal(autoBusyStep(refused), "wait");
    assert.equal(autoBusyStep({ ...refused, error: BUSY_REFUSAL }), "wait");
    assert.equal(autoBusyStep({ ...refused, tries: AUTO_RETRY_LIMIT - 1 }), "wait");
  });

  it("gives a clear failure after the limit", () => {
    assert.equal(autoBusyStep({ ...refused, tries: AUTO_RETRY_LIMIT }), "give-up");
  });

  it("keeps any other refusal final", () => {
    assert.equal(autoBusyStep({ ...refused, error: "The current run changed." }), "give-up");
    assert.equal(
      autoBusyStep({
        ...refused,
        error: "Workspace files are off outside a single-participant deployment.",
      }),
      "give-up",
    );
  });

  it("does nothing without a refusal, while a send is out, or for a press the participant made", () => {
    assert.equal(autoBusyStep({ ...refused, error: null }), "idle");
    assert.equal(autoBusyStep({ ...refused, running: true }), "idle");
    assert.equal(autoBusyStep({ ...refused, armed: false }), "idle");
  });

  it("leaves a lost answer to Retry, which sends the same request ID", () => {
    assert.equal(autoBusyStep({ ...refused, canRetry: true }), "idle");
  });
});

describe("whether a waiting automatic run may send itself again at its tick", () => {
  const waiting = { relay: true, fired: "order-1", current: "order-1" as string | null };

  it("sends again while the relay is present and the key that fired is still the run's key", () => {
    assert.equal(resendStep(waiting), "send");
  });

  it("does not end the wait for a transient block or for the participant moving on", () => {
    // Neither the card's `blocked` text ("Reading your records..." while the order that held the
    // lab settles) nor which card is in view is an input: only the run's own key is.
    assert.equal(resendStep({ ...waiting }), "send");
  });

  it("stops when the relay is absent, the key is gone (the work is done) or changed", () => {
    assert.equal(resendStep({ ...waiting, relay: false }), "stop");
    assert.equal(resendStep({ ...waiting, current: null }), "stop");
    assert.equal(resendStep({ ...waiting, current: "order-2" }), "stop");
    assert.equal(resendStep({ ...waiting, fired: null }), "stop");
  });
});

describe("the refusal a card shows after its wait ended", () => {
  it("hides the busy refusal a changed or finished run left behind", () => {
    assert.equal(shownRefusal(NAMED, NAMED), null);
  });

  it("shows any other refusal, and every refusal when none was left behind", () => {
    assert.equal(shownRefusal("The current run changed.", NAMED), "The current run changed.");
    assert.equal(shownRefusal(NAMED, null), NAMED);
    assert.equal(shownRefusal(null, NAMED), null);
  });
});
