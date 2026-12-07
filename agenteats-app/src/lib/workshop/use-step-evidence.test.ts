import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { frozenEvidence, receiptEvidence, type PageEvidence } from "./use-step-evidence.ts";
import type { LiveReceipt } from "./live-receipt.ts";

const RUN = "friday-20260927T112241Z-0bdff787";
const OTHER_RUN = "friday-20260927T120000Z-aaaaaaaa";

describe("Write skill needs a readable frozen rubric", () => {
  it("does not turn a failed record read into the deployment-without-freezing fallback", () => {
    const work = { relay: true, reading: false, unavailable: true, freeze: null };
    assert.equal(frozenEvidence(work), false);
    assert.equal(frozenEvidence({ ...work, reading: true, unavailable: false }), false);
    assert.equal(frozenEvidence({ ...work, relay: false }), null);
    assert.equal(
      frozenEvidence({ ...work, unavailable: false, freeze: {} } as PageEvidence["work"]),
      true,
    );
  });
});

function receipt(recovered: boolean, runId = RUN): LiveReceipt {
  return { run_id: runId, recovered } as LiveReceipt;
}

describe("the receipt evidence stepStates needs (I2's confirmed-run gate)", () => {
  it("is nothing without a confirmed receipt", () => {
    assert.deepEqual(receiptEvidence(null, RUN, null), { receipt: null, finished: false });
    assert.deepEqual(receiptEvidence(null, undefined, RUN), { receipt: null, finished: false });
  });

  it("never turns Operate done from a confirmed receipt without a named current run", () => {
    assert.deepEqual(receiptEvidence(receipt(true), undefined, null).receipt, null);
    assert.deepEqual(receiptEvidence(receipt(true), null, null).receipt, null);
  });

  it("carries the confirmed receipt's own recovered flag once the current run is a string", () => {
    assert.deepEqual(receiptEvidence(receipt(true), RUN, null).receipt, { recovered: true });
    assert.deepEqual(receiptEvidence(receipt(false), RUN, null).receipt, { recovered: false });
  });

  it("is finished only when the stored finish names the confirmed receipt's own run", () => {
    assert.equal(receiptEvidence(receipt(true), RUN, RUN).finished, true);
    assert.equal(receiptEvidence(receipt(true), RUN, OTHER_RUN).finished, false);
    assert.equal(receiptEvidence(receipt(true), RUN, null).finished, false);
  });
});
