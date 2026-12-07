import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { CustomerIncident } from "./customer-incident.ts";
import { coveredByNowCard, orderToast } from "./order-toast.ts";
import type { LiveReceipt } from "./live-receipt.ts";
import type { WeekId } from "./week.ts";

/** What the run recorded after Start incident: the participant's own order, by outcome. */
function incident(
  lab: WeekId,
  order: { outcome: "ERROR" | "COMMITTED"; database_rows: number; kitchen_tickets: number | null },
): CustomerIncident {
  const run = `${lab}-20261124T120000Z-0a1b2c3d`;
  return {
    lab,
    live: { lab, run_id: run },
    attempts: [
      {
        run_id: run,
        order_id: `${run}-manual-aaaaaaaa`,
        participant_attempt: true,
        incident_phase: "during",
        sqlstate: null,
        ...order,
      },
    ],
  } as unknown as CustomerIncident;
}

const FAILED = { outcome: "ERROR", database_rows: 0, kitchen_tickets: null } as const;
const NO_TICKET = { outcome: "COMMITTED", database_rows: 1, kitchen_tickets: 0 } as const;

describe("one notification per customer event", () => {
  it("holds back the storefront's failure note while the Now card shows the failure", () => {
    for (const [lab, order] of [
      ["midweek", FAILED],
      ["friday", FAILED],
      ["superbowl", NO_TICKET],
    ] as const) {
      const toast = orderToast(lab, incident(lab, order), null);
      assert.equal(toast?.tone, "fail", lab);
      assert.equal(coveredByNowCard(toast, true), true, `${lab}: Now card shown`);
    }
  });

  it("keeps the note where it is the only signal", () => {
    const toast = orderToast("friday", incident("friday", FAILED), null);
    assert.equal(coveredByNowCard(toast, false), false, "another task, or the map band folded");
    assert.equal(coveredByNowCard(null, true), false, "nothing to say");
  });

  it("never holds back a recovery note, which is not the card's failure", () => {
    const observed = incident("midweek", FAILED);
    const receipt = { recovered: true, run_id: observed.live.run_id } as unknown as LiveReceipt;
    const toast = orderToast("midweek", observed, receipt);
    assert.equal(toast?.tone, "proven");
    assert.equal(coveredByNowCard(toast, true), false);
  });
});
