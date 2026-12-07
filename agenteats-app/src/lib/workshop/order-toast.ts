import { participantOrder, type CustomerIncident } from "./customer-incident";
import { GUIDES_KEY } from "./guides";
import { leadFirstName } from "./lead-name";
import type { LiveReceipt } from "./live-receipt";
import type { StepId } from "./steps";
import { RESTORED, type WeekId } from "./week";

/* The note the lab raises when its customer's own order ends the way the incident or the repair
 * says it should: the order tried again after Start incident fails (or, on Sunday, never reaches
 * the kitchen), and a RECOVERED receipt for the current run means checkout came back. It is built
 * only from what the run recorded: the order's outcome, its rows, its kitchen tickets and its
 * SQLSTATE, and the receipt confirmed as this run's. It claims no timing the run did not record. */

export type OrderToast = {
  /** Changes with each order and each run, so a dismissed note never hides the next one. */
  key: string;
  tone: "fail" | "proven";
  title: string;
  body: string;
  /** Whether the note offers the way to Customer impact, where the order is recorded. */
  see: boolean;
  /** A good outcome leaves by itself after this long; a failure waits to be dismissed. */
  hideAfterMs: number | null;
};

const TIMED_OUT = "57014";
/** A failed order's note hides by itself: the Customer impact card and the map keep the result. */
const FAILED_TOAST_MS = 12_000;

/** The note for this lab now, or null when there is nothing to say. */
export function orderToast(
  lab: WeekId,
  observed: CustomerIncident | null,
  receipt: LiveReceipt | null,
): OrderToast | null {
  const lead = leadFirstName(lab);
  const run = observed?.live.run_id ?? null;
  if (receipt?.recovered === true && run && receipt.run_id === run) {
    const back = RESTORED[lab];
    return {
      key: `recovered:${run}`,
      tone: "proven",
      title: `${lead}'s order went through`,
      body: `${back.charAt(0).toUpperCase()}${back.slice(1)}: your receipt reads RECOVERED.`,
      see: false,
      hideAfterMs: 6000,
    };
  }
  const order = observed ? participantOrder(observed, lab, "during") : undefined;
  if (!order) return null;
  if (order.outcome === "ERROR") {
    const how = order.sqlstate === TIMED_OUT ? "Checkout timed out" : "Checkout failed";
    return {
      key: order.order_id,
      tone: "fail",
      title: `${lead}'s order didn't go through`,
      body:
        order.database_rows === 0
          ? `${how} and no order was recorded, so ${lead} was not charged.`
          : `${how}.`,
      see: true,
      hideAfterMs: FAILED_TOAST_MS,
    };
  }
  if (order.kitchen_tickets === 0)
    return {
      key: order.order_id,
      tone: "fail",
      title: `${lead}'s order never reached the kitchen`,
      body: "The order was paid and confirmed, but the kitchen got no ticket.",
      see: true,
      hideAfterMs: FAILED_TOAST_MS,
    };
  return null;
}

/** Whether the lab's own Now card already tells this note's failure, so the note is not raised
 * as well. Customer impact's Now card shows the customer's failed order, and the arriving message
 * and its Reply sit on it, which a note docked over the panel covered. Where that card is not on
 * screen (another task, or the map band folded below 1024 px) the note is the only signal and
 * stays. A recovery note is never the card's failure, so it is not held back. */
export function coveredByNowCard(toast: OrderToast | null, nowCardShown: boolean): boolean {
  return toast !== null && toast.tone === "fail" && nowCardShown;
}

/** Whether the lab raises its notes here: always for a participant, and under browser
 * automation only when `agenteats-guides` is `on`, so the browser suites see the lab unchanged. */
export function toastsAllowedHere(): boolean {
  if (typeof window === "undefined") return false;
  if (!window.navigator.webdriver) return true;
  try {
    return window.localStorage.getItem(GUIDES_KEY) === "on";
  } catch {
    return false;
  }
}

const DISMISSED = "agenteats-order-toast:";

/** The key of the note last dismissed in this lab, or null. */
export function dismissedToast(lab: WeekId): string | null {
  try {
    return window.localStorage.getItem(DISMISSED + lab);
  } catch {
    return null;
  }
}

export function dismissToast(lab: WeekId, key: string): void {
  try {
    window.localStorage.setItem(DISMISSED + lab, key);
  } catch {
    /* The note shows again after a reload; nothing else depends on it. */
  }
}

/** The tasks whose left panel holds an editor with Save pinned at its foot. */
const EDITOR_PANELS: ReadonlySet<StepId> = new Set(["skill", "evaluate", "prove"]);

/** Which bottom corner the note takes from 1024 px, where the page is two columns: over the
 * panel (left) where the panel is a view, so it never covers the step column's Next button (a
 * newcomer walk found the recovery note over Operate's "Next: Return to customer"), and over the
 * steps (right) where the panel is an editor, so it never covers Save while the order tried again
 * by itself lands during Write skill. */
export function toastDock(open: StepId | null): "left" | "right" {
  return open !== null && EDITOR_PANELS.has(open) ? "right" : "left";
}
