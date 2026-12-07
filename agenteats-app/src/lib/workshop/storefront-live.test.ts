/* The storefront's live seam, tested for the properties that stop it being theatre.
 *
 * These are the presentation decisions, and they are the ones that can quietly turn a measurement
 * back into a story. The failure they exist to prevent:
 *
 * A tracker that renders "not measured" as "caught up". `behind_by` is `0` on a healthy replica and
 * `null` when the writer could not be read, and collapsing those claims health that nothing
 * observed - which is exactly the class of bug this whole path was built to avoid.
 */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import {
  pendingLabel,
  currentStageLabel,
  nextStage,
  normalizeTracker,
  parseDbTimestamp,
  stageShortLabel,
  trackerContradiction,
  trackerIsStale,
  trackerStateLabel,
  type OrderStage,
  type OrderTracker,
  type StorefrontOrder,
} from "./storefront-live.ts";

function persistedOrder(): StorefrontOrder {
  return {
    id: "AE-000001",
    placed_at: "2026-08-31T12:00:00Z",
    address: "Lower East Side",
    promo_code: "GAMEDAY40",
    lead_dish_id: "wings-40",
    lines: [
      {
        dish_id: "wings-40",
        qty: 1,
        unit_price: 58,
        line_total: 58,
      },
    ],
    subtotal: 58,
    discount: 23.2,
    total: 34.8,
  };
}

function tracker(over: Partial<OrderTracker> = {}): OrderTracker {
  return {
    order_reference: "AE-000001",
    customer: "Workshop participant",
    endpoint: "reader",
    staleness_observable: true,
    endpoint_note: null,
    status_id: 24105,
    state: "courier",
    noted_at: null,
    writer_status_id: 24105,
    writer_state: "courier",
    behind_by: 0,
    writer_error: null,
    cohort_order_id: 4821,
    stages: [],
    current_state: null,
    order: persistedOrder(),
    ...over,
  };
}

function stages(reached: boolean[]): OrderStage[] {
  const states = ["checkout", "confirmed", "cooking", "courier", "delivered"];
  return reached.map((done, index) => ({
    stage: index + 1,
    state: states[index],
    noted_at: `2026-08-31 12:0${index}:00+00:00`,
    reached: done,
  }));
}

describe("the tracker's staleness", () => {
  it("is only claimed when it was measured", () => {
    assert.equal(trackerIsStale(tracker({ behind_by: 3 })), true);
    assert.equal(trackerIsStale(tracker({ behind_by: 0 })), false, "caught up");
    assert.equal(
      trackerIsStale(tracker({ behind_by: null, writer_error: "writer unreachable" })),
      false,
      "not measured is not stale, and it is not healthy either",
    );
    assert.equal(trackerIsStale(null), false);
  });

  it("does not treat a writer read as evidence about a replica", () => {
    // The single-instance case. The read succeeded and says nothing about staleness, so nothing may
    // be inferred from it in either direction.
    const writerOnly = tracker({
      endpoint: "writer",
      staleness_observable: false,
      endpoint_note: "AGENTEATS_READER_ENDPOINT is unset",
      writer_status_id: null,
      writer_state: null,
      behind_by: null,
    });
    assert.equal(trackerIsStale(writerOnly), false);
    assert.equal(writerOnly.staleness_observable, false);
  });

  it("claims a contradiction only when the writer is genuinely ahead", () => {
    const ahead = tracker({ state: "cooking", writer_state: "courier", behind_by: 4 });
    assert.equal(trackerContradiction(ahead), "courier");
  });

  it("refuses to claim one when the writer looks behind", () => {
    /* A lagging replica returns whichever older row it can see, and across a long-running
       incident whose writer walks the lifecycle repeatedly that can be a *later* state from an
       earlier pass. Telling a customer their food is being prepared when their own tracker
       already said delivered would be worse than saying nothing. */
    const backwards = tracker({ state: "delivered", writer_state: "cooking", behind_by: 6 });
    assert.equal(trackerContradiction(backwards), null);
    assert.equal(trackerIsStale(backwards), true, "still behind, and still says so");
  });

  it("refuses to claim one from an unknown state or an unmeasured writer", () => {
    assert.equal(
      trackerContradiction(tracker({ state: "refunded", writer_state: "courier", behind_by: 2 })),
      null,
    );
    assert.equal(
      trackerContradiction(tracker({ writer_state: null, behind_by: null })),
      null,
      "nothing measured, nothing claimed",
    );
    assert.equal(trackerContradiction(tracker({ behind_by: 0 })), null, "caught up");
  });

  it("names the pair the incident turns on", () => {
    // "Out for delivery" against "Preparing your order" is the whole customer-visible symptom, so
    // both have to read as plain English rather than as the state machine's vocabulary.
    assert.equal(trackerStateLabel("courier"), "Out for delivery");
    assert.equal(trackerStateLabel("cooking"), "Preparing your order");
    assert.notEqual(trackerStateLabel("courier"), trackerStateLabel("cooking"));
  });

  it("passes an unknown state through rather than inventing one", () => {
    assert.equal(trackerStateLabel("refunded"), "refunded");
    assert.equal(trackerStateLabel(null), "No status yet");
  });
});

describe("the participant's own stages", () => {
  it("reads the current stage from the last row the database says has come due", () => {
    const halfway = tracker({ stages: stages([true, true, false, false, false]) });
    assert.equal(currentStageLabel(halfway), "Order confirmed");
    assert.equal(nextStage(halfway)?.state, "cooking");
  });

  it("calls an order with no rows placed, and never guesses a later stage", () => {
    assert.equal(currentStageLabel(tracker()), "Placed");
    assert.equal(currentStageLabel(null), "Placed");
    assert.equal(nextStage(tracker()), null);
  });

  it("has nothing next once every stage is reached", () => {
    const done = tracker({ stages: stages([true, true, true, true, true]) });
    assert.equal(currentStageLabel(done), "Delivered");
    assert.equal(nextStage(done), null);
  });

  it("ignores the cohort order's state entirely", () => {
    // The seeded order is delivered from the first second. The participant's is not.
    const fresh = tracker({
      state: "delivered",
      stages: stages([true, false, false, false, false]),
    });
    assert.equal(currentStageLabel(fresh), "Sending to the kitchen");
  });

  it("reads a tracker from a backend that predates the timeline as placed", () => {
    const {
      cohort_order_id: _cohort,
      stages: _stages,
      current_state: _current,
      ...wire
    } = tracker();
    const normalized = normalizeTracker(wire);
    assert.deepEqual(normalized.stages, []);
    assert.equal(normalized.current_state, null);
    assert.equal(normalized.cohort_order_id, null);
    assert.equal(currentStageLabel(normalized), "Placed");
  });

  it("gives each stage a short word for the row", () => {
    assert.deepEqual(
      ["checkout", "confirmed", "cooking", "courier", "delivered"].map(stageShortLabel),
      ["Placed", "Confirmed", "Preparing", "On the way", "Delivered"],
    );
    assert.equal(stageShortLabel("refunded"), "refunded");
  });

  it("reads both transports' timestamps as the same instant", () => {
    const expected = Date.UTC(2026, 8, 3, 10, 0, 45);
    assert.equal(parseDbTimestamp("2026-09-03 10:00:45+00:00")?.getTime(), expected);
    assert.equal(parseDbTimestamp("2026-09-03 10:00:45")?.getTime(), expected, "no offset is UTC");
    assert.equal(parseDbTimestamp("2026-09-03T10:00:45Z")?.getTime(), expected);
    assert.equal(parseDbTimestamp("not a time"), null);
  });
});

describe("waiting", () => {
  it("escalates the waiting copy once, and never counts down", () => {
    assert.equal(pendingLabel(0), "Placing order…");
    assert.equal(pendingLabel(2500), "Still working…");
    assert.equal(pendingLabel(9000), "Still trying…");
  });
});
