import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { FREEZE_RETRY_LIMIT, freezeStep, freezeWaitLine, queuedSince } from "./pending-freeze.ts";
import { BUSY_REFUSAL, isBusyRefusal } from "./relay-contract.ts";

const AT = Date.parse("2026-11-01T01:00:00Z");

const idle = {
  queued: true,
  captured: true,
  running: false,
  accepted: false,
  canRetry: false,
  refused: false as const,
  attempts: 0,
};

describe("what a queued freeze does next", () => {
  it("holds while nothing is queued, the capture is not in, or a send is in flight", () => {
    assert.equal(freezeStep({ ...idle, queued: false }), "hold");
    assert.equal(freezeStep({ ...idle, captured: false }), "hold");
    assert.equal(freezeStep({ ...idle, running: true }), "hold");
  });

  it("sends once the capture is in, and is done once the relay accepted a freeze", () => {
    assert.equal(freezeStep(idle), "send");
    assert.equal(freezeStep({ ...idle, accepted: true }), "done");
    // Accepted wins over everything but an empty queue: the job is the queue's own freeze.
    assert.equal(freezeStep({ ...idle, accepted: true, captured: false, refused: "other" }), "done");
  });

  it("sends a busy-refused freeze again, a bounded number of times, and resends a lost one", () => {
    assert.equal(freezeStep({ ...idle, refused: "busy" }), "send-again");
    assert.equal(
      freezeStep({ ...idle, refused: "busy", attempts: FREEZE_RETRY_LIMIT - 1 }),
      "send-again",
    );
    assert.equal(freezeStep({ ...idle, refused: "busy", attempts: FREEZE_RETRY_LIMIT }), "give-up");
    assert.equal(freezeStep({ ...idle, refused: "busy", canRetry: true }), "retry");
  });

  it("gives a freeze back at once on a refusal that lasts", () => {
    assert.equal(freezeStep({ ...idle, refused: "other" }), "give-up");
    assert.equal(freezeStep({ ...idle, refused: "other", attempts: 0 }), "give-up");
  });

  it("knows the busy refusal as the page reads it", () => {
    assert.equal(isBusyRefusal(BUSY_REFUSAL), true);
    assert.equal(
      isBusyRefusal(
        "Capture this incident is still running for this lab. Try again when it finishes.",
      ),
      true,
    );
    assert.equal(isBusyRefusal("The current run changed."), false);
    assert.equal(isBusyRefusal(null), false);
  });
});

describe("a freeze waiting for the capture", () => {
  it("says how long it has waited, on a clock that starts at the press", () => {
    assert.equal(freezeWaitLine(AT, AT), "Waiting 0:00 for the capture.");
    assert.equal(freezeWaitLine(AT, AT + 72_400), "Waiting 1:12 for the capture.");
    assert.equal(freezeWaitLine(AT, AT - 5_000), "Waiting 0:00 for the capture.");
  });

  it("reads the press time this tab kept, and a value without one as waiting since now", () => {
    assert.equal(queuedSince("2026-11-01T01:00:00.000Z", AT + 9), AT);
    assert.equal(queuedSince("1", AT + 9), AT + 9);
    assert.equal(queuedSince(null, AT), null);
  });
});
