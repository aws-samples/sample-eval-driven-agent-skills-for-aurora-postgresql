/* How often the customer's tracker asks. The rest of the tracker's behaviour, its stages, its
 * live marker and what it never shows, is checked in the browser by `scripts/test-food-ui.mjs`. */

import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { TRACKER_POLL_MS } from "./use-live-tracker.ts";

describe("polling", () => {
  it("asks the storefront tracker no more than every five seconds", () => {
    assert.equal(TRACKER_POLL_MS, 5000);
  });
});
