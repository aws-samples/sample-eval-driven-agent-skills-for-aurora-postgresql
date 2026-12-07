import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { noticeFor, useOrderNotice } from "./order-notice.ts";
import type { CheckoutResult } from "./storefront-live.ts";
import type { Phase } from "./use-live-checkout.ts";

function result(patch: Partial<CheckoutResult>): CheckoutResult {
  return {
    succeeded: true,
    database_ms: 12,
    transport: "psycopg",
    with_promo: false,
    promo_code: null,
    customer: null,
    order_reference: "AE-1001",
    description: null,
    stages: [],
    slowest_stage: null,
    failed_stage: null,
    error: null,
    sequence: 7,
    captured_baseline: false,
    order: null,
    ...patch,
  };
}
const done = (patch: Partial<CheckoutResult>): Phase => ({ kind: "done", result: result(patch) });

describe("the storefront order note", () => {
  it("says nothing while the order is idle or still placing", () => {
    assert.equal(noticeFor({ kind: "idle" }), null);
    assert.equal(noticeFor({ kind: "placing", startedAt: 0 }), null);
  });

  it("confirms an order the checkout accepted, with its number", () => {
    const note = noticeFor(done({}));
    assert.equal(note?.tone, "proven");
    assert.equal(note?.title, "Order confirmed");
    assert.match(note?.body ?? "", /AE-1001/);
  });

  it("does not leave a gap in the sentence when no number came back", () => {
    assert.equal(
      noticeFor(done({ order_reference: null }))?.body,
      "Your order was placed. Follow it on the tracker.",
    );
  });

  it("says timed out only when the checkout's own error says so", () => {
    const slow = noticeFor(
      done({ succeeded: false, error: "canceling statement due to statement timeout" }),
    );
    assert.equal(slow?.title, "Your order timed out");
    assert.equal(slow?.tone, "fail");
    const other = noticeFor(done({ succeeded: false, error: "connection refused" }));
    assert.equal(other?.title, "Your order failed at checkout");
  });

  it("does not claim a failure or a success when no answer came back", () => {
    const note = noticeFor({ kind: "unavailable", reason: "The service could not be reached." });
    assert.equal(note?.tone, "warn");
    assert.match(note?.title ?? "", /could not confirm/);
  });

  it("never mentions the kitchen, tickets or metrics", () => {
    for (const phase of [
      done({}),
      done({ succeeded: false }),
      done({ succeeded: false, error: "timeout" }),
      { kind: "unavailable", reason: "x" } as Phase,
    ]) {
      assert.doesNotMatch(JSON.stringify(noticeFor(phase)), /kitchen|ticket|latency/i);
    }
  });

  it("shows a dismissed note again for the next order", () => {
    useOrderNotice.getState().show(noticeFor(done({ order_reference: "AE-1" })));
    useOrderNotice.getState().dismiss();
    assert.equal(useOrderNotice.getState().dismissedId, "AE-1");
    useOrderNotice.getState().show(noticeFor(done({ order_reference: "AE-2" })));
    assert.equal(useOrderNotice.getState().dismissedId, null);
  });
});
