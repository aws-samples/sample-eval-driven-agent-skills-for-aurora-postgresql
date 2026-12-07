import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { parseLiveReceipt, receiptOutcomes, type LiveReceipt } from "./live-receipt.ts";
import { groupCounts, outcomeDrawing } from "./receipt-drawing.ts";
import type { WeekId } from "./week.ts";

/* The receipts the lanes write (test_lane_receipt_fixtures.py pins them), with their counts. */
const RECEIPTS = JSON.parse(
  readFileSync(
    new URL("../../../../experiments/scenarios/tests/lane-receipts.json", import.meta.url),
    "utf8",
  ),
).receipts as Record<string, { lab: WeekId; receipt: unknown }>;

function receipt(name: string): LiveReceipt {
  const { lab, receipt: value } = RECEIPTS[name];
  return parseLiveReceipt(JSON.stringify(value), lab);
}

const bars = (drawn: ReturnType<typeof outcomeDrawing>) =>
  drawn?.bars.map(({ label, value, tone }) => [label, value, tone]);

describe("the receipt drawn", () => {
  it("draws Sunday's kitchen tickets and dead tuples against their rules", () => {
    const sunday = receipt("superbowl-recovered");
    assert.deepEqual(bars(outcomeDrawing(sunday, "kitchen")), [
      ["Paid orders", 6, "neutral"],
      ["Kitchen tickets", 6, "proven"],
    ]);
    const reclaimed = outcomeDrawing(sunday, "reclaimed");
    assert.deepEqual(bars(reclaimed), [
      ["Pinned at the release", 41000, "warn"],
      ["VACUUM after the release", 120, "proven"],
    ]);
    assert.deepEqual(reclaimed?.rule, {
      label: "Rule: at most half of what the export pinned, 20,500",
      value: 20500,
    });
    assert.equal(reclaimed?.scale, 41000);
  });

  it("explains a failed kitchen check even when the two bars have equal counts", () => {
    const sunday = receipt("superbowl-recovered");
    const kitchen = sunday.mechanical.checks.find((item) => item.id === "kitchen_reconciled")!;
    kitchen.passed = false;
    sunday.mechanical.passed = false;
    sunday.recovered = false;
    kitchen.measures = {
      orders: 6,
      tickets: 6,
      missing: 0,
      duplicate: 0,
      unexpected: 0,
      mismatched: 1,
    };
    assert.equal(
      outcomeDrawing(sunday, "kitchen")?.note,
      "0 missing, 0 duplicate, 1 with the wrong event ID",
    );
    kitchen.measures = { ...kitchen.measures, missing: 1, unexpected: 1, mismatched: 0 };
    assert.equal(
      outcomeDrawing(sunday, "kitchen")?.note,
      "1 missing, 0 duplicate, 1 for an unexpected order",
    );

    // Older receipts carry just four counts. Keep them drawable without inventing a reason.
    kitchen.measures = { orders: 6, tickets: 6, missing: 0, duplicate: 0 };
    const older = parseLiveReceipt(JSON.stringify(sunday), "superbowl");
    assert.equal(
      outcomeDrawing(older, "kitchen")?.note,
      "0 missing, 0 duplicate. This receipt does not include all failure counts.",
    );
  });

  it("draws a release that did not occur as missing, not as a count of 0", () => {
    const sunday = receipt("superbowl-recovered");
    const never: LiveReceipt = {
      ...sunday,
      mechanical: {
        ...sunday.mechanical,
        checks: sunday.mechanical.checks.map((item) =>
          item.id === "dead_tuples_reclaimed"
            ? {
                ...item,
                passed: false,
                detail:
                  "Release did not occur. There is no count at release or post-release VACUUM measurement.",
                measures: { release_occurred: 0 },
              }
            : item,
        ),
      },
    };
    const drawn = outcomeDrawing(never, "reclaimed");
    assert.deepEqual(
      drawn?.bars.map(({ label, text, tone }) => [label, text, tone]),
      [["Pinned at the release", "Release did not occur", "neutral"]],
    );
    assert.equal(drawn?.rule, null);
    assert.equal(
      drawn?.note,
      "After VACUUM, at most half the dead tuples counted at release may remain. This run has no release count to compare against.",
    );
  });

  it("keeps a measured zero when the release occurred", () => {
    const sunday = receipt("superbowl-recovered");
    const zero: LiveReceipt = {
      ...sunday,
      mechanical: {
        ...sunday.mechanical,
        checks: sunday.mechanical.checks.map((item) =>
          item.id === "dead_tuples_reclaimed"
            ? { ...item, passed: false, measures: { dead_at_release: 0, limit: 0, dead_after: 0 } }
            : item,
        ),
      },
    };
    const drawn = outcomeDrawing(zero, "reclaimed");
    assert.deepEqual(
      drawn?.bars.map(({ label, value, text }) => [label, value, text]),
      [
        ["Pinned at the release", 0, undefined],
        ["VACUUM after the release", 0, undefined],
      ],
    );
    assert.equal(drawn?.rule?.label, "Rule: at most half of what the export pinned, 0");
  });

  it("draws a failed count in the fail tone: Friday's second payment", () => {
    const bypass = receipt("friday-psql-bypass");
    const paid = outcomeDrawing(bypass, "payments");
    assert.deepEqual(bars(paid), [
      ["Payouts owed", 1, "neutral"],
      ["Payments made", 2, "fail"],
    ]);
    assert.equal(paid?.note, "1 duplicate, 0 missing");
    assert.deepEqual(bars(outcomeDrawing(bypass, "checkout")), [
      ["Failed during the incident", 30, "fail"],
      ["Committed after the lock cleared", 400, "proven"],
    ]);
  });

  it("draws Midweek's missing order", () => {
    const drawn = outcomeDrawing(receipt("midweek-missing-row"), "checkout");
    assert.deepEqual(bars(drawn), [
      ["Accepted orders", 4001, "neutral"],
      ["Committed in Aurora", 4000, "fail"],
    ]);
    assert.equal(drawn?.note, "1 missing");
  });

  it("draws nothing it has no counts for", () => {
    const sunday = receipt("superbowl-recovered");
    assert.equal(outcomeDrawing(sunday, "slot"), null);
    const bare = {
      ...sunday,
      mechanical: {
        ...sunday.mechanical,
        checks: sunday.mechanical.checks.map(({ id, passed, detail }) => ({ id, passed, detail })),
      },
    };
    for (const outcome of ["checkout", "kitchen", "reclaimed"])
      assert.equal(outcomeDrawing(bare, outcome), null, outcome);
  });

  it("separates the counts in a receipt's outcome sentences like the drawn ones", () => {
    const midweek = receipt("midweek-recovered");
    const details = receiptOutcomes(midweek).map((row) => row.detail);
    assert.ok(
      details.some((text) => /4,001 of 4,001 accepted orders committed/.test(text)),
      details.join(" | "),
    );
    for (const text of details) assert.doesNotMatch(text, /(?<![\d,])\d{4,}(?![\d,])/, text);
  });

  it("lets a count of one agree with its noun", () => {
    assert.equal(
      groupCounts("1 obligations, 1 effective payments; 0 missing"),
      "1 obligation, 1 effective payment; 0 missing",
    );
    assert.equal(
      groupCounts("slot intact; 1 contiguous acknowledgements"),
      "slot intact; 1 contiguous acknowledgement",
    );
    assert.equal(groupCounts("11 obligations, 21 tickets"), "11 obligations, 21 tickets");
  });

  it("groups only counts in free text", () => {
    assert.equal(
      groupCounts("25083 of 25083 accepted orders committed; 0 missing"),
      "25,083 of 25,083 accepted orders committed; 0 missing",
    );
    assert.equal(groupCounts("slot advanced 1234567 bytes"), "slot advanced 1,234,567 bytes");
    assert.equal(groupCounts("25083 rows, then 4001."), "25,083 rows, then 4,001.");
    for (const text of [
      "version 2 acknowledged by 2 services",
      "SQLSTATE 57014 after 25 s",
      "2026-10-23T12:00:00Z",
      "midweek-20261023T120000Z-0123abcd",
      "pid 12345 ended",
      "00123 rows",
      "1.5 s",
    ])
      assert.equal(groupCounts(text), text);
  });

  it("refuses counts that are not whole, named and few", () => {
    const { lab, receipt: value } = RECEIPTS["superbowl-recovered"];
    const broken = structuredClone(value) as { mechanical: { checks: { measures?: unknown }[] } };
    const kitchenCheck = broken.mechanical.checks.find((item) => item.measures);
    for (const measures of [{}, { Orders: 6 }, { orders: -1 }, { orders: 1.5 }, { orders: "6" }]) {
      kitchenCheck!.measures = measures;
      assert.throws(
        () => parseLiveReceipt(JSON.stringify(broken), lab),
        Error,
        JSON.stringify(measures),
      );
    }
  });
});
