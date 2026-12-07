import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import file from "../../../../workshop/labs/receipt-checks.json" with { type: "json" };
import { parseLiveReceipt } from "./live-receipt.ts";
import { receiptCheckLabel, receiptCheckText } from "./receipt-checks.ts";
import { WEEK_IDS } from "./week.ts";

const FIXTURES: {
  receipts: Record<string, { lab: string; receipt: { mechanical: { checks: { id: string }[] } } }>;
} = JSON.parse(
  readFileSync(
    new URL("../../../../experiments/scenarios/tests/lane-receipts.json", import.meta.url),
    "utf8",
  ),
);

describe("the receipt check labels", () => {
  it("label exactly the checks each lab's pinned receipts carry, in their order", () => {
    assert.deepEqual(Object.keys(file.labs).sort(), [...WEEK_IDS].sort());
    for (const lab of WEEK_IDS) {
      const entries = Object.values(FIXTURES.receipts).filter((entry) => entry.lab === lab);
      assert.ok(entries.length > 0, lab);
      for (const entry of entries) {
        const ids = entry.receipt.mechanical.checks.map((check) => check.id);
        assert.deepEqual(Object.keys(file.labs[lab]), ids, lab);
      }
    }
  });

  it("keep each label short and free of dots and dashes the copy rule refuses", () => {
    for (const [lab, labels] of Object.entries(file.labs)) {
      for (const [id, label] of Object.entries(labels)) {
        assert.ok(label.length <= 90, `${lab} ${id}`);
        assert.doesNotMatch(label, /[\u00b7\u2014\u2013]/, `${lab} ${id}`);
      }
    }
  });

  it("answer by lab and fall back to the raw ID for a check with no label", () => {
    assert.equal(
      receiptCheckLabel("friday", "settlement_paid_once"),
      "Every due payout has exactly one effective provider payment",
    );
    assert.equal(receiptCheckLabel("midweek", "settlement_paid_once"), null);
    assert.equal(receiptCheckLabel("nowhere", "isolated_run"), null);
    assert.equal(receiptCheckLabel("friday", "toString"), null);
    assert.equal(
      receiptCheckText("midweek", "ledger_scope"),
      "Every Aurora row read belongs to this run (ledger_scope)",
    );
    assert.equal(receiptCheckText("midweek", "invented"), "invented");
  });

  it("parse with every pinned receipt, so the labels sit beside valid checks", () => {
    for (const [name, entry] of Object.entries(FIXTURES.receipts)) {
      const receipt = parseLiveReceipt(JSON.stringify(entry.receipt), entry.lab as never);
      for (const check of receipt.mechanical.checks)
        assert.ok(receiptCheckLabel(receipt.scenario, check.id), `${name} ${check.id}`);
    }
  });
});
