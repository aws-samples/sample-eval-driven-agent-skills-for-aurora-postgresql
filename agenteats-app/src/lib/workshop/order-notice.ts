import { create } from "zustand";
import type { Phase } from "./use-live-checkout.ts";

/* The small note the storefront shows when the participant's own order ends.
 *
 * It is built only from what the checkout returned: the result's `succeeded`, its `error` and its
 * `failed_stage`, or an answer that never arrived. It claims nothing the order did not report,
 * so it never says the kitchen has or lacks a ticket: the storefront's result carries no kitchen
 * data. It shows no metrics. */

export type NoticeTone = "proven" | "warn" | "fail";
export type OrderNotice = {
  /** Changes with each new order, so a dismissed note does not hide the next one. */
  id: string;
  tone: NoticeTone;
  title: string;
  body: string;
};

const TIMED_OUT = /timed? ?out|timeout|canceling statement|57014|08006/i;

/** The note for a finished checkout, or null while it is still idle or placing. */
export function noticeFor(phase: Phase): OrderNotice | null {
  if (phase.kind === "done") {
    const { result } = phase;
    const id = result.order_reference ?? `seq-${result.sequence}`;
    if (result.succeeded)
      return {
        id,
        tone: "proven",
        title: "Order confirmed",
        body: result.order_reference
          ? `Your order ${result.order_reference} was placed. Follow it on the tracker.`
          : "Your order was placed. Follow it on the tracker.",
      };
    const timedOut = TIMED_OUT.test(`${result.error ?? ""} ${result.failed_stage ?? ""}`);
    return timedOut
      ? {
          id: `seq-${result.sequence}`,
          tone: "fail",
          title: "Your order timed out",
          body: "Checkout did not finish in time. You were not charged, and your bag is saved.",
        }
      : {
          id: `seq-${result.sequence}`,
          tone: "fail",
          title: "Your order failed at checkout",
          body: "Checkout did not complete. You were not charged, and your bag is saved.",
        };
  }
  if (phase.kind === "unavailable")
    return {
      id: `unavailable-${phase.reason}`,
      tone: "warn",
      title: "We could not confirm your order",
      body: "No answer came back, so the order may or may not have been placed. Check your order status before trying again.",
    };
  return null;
}

type NoticeState = {
  notice: OrderNotice | null;
  dismissedId: string | null;
  show: (notice: OrderNotice | null) => void;
  dismiss: () => void;
};

/** In memory only: a note belongs to the page session in which the order ended. */
export const useOrderNotice = create<NoticeState>((set, get) => ({
  notice: null,
  dismissedId: null,
  show: (notice) => set({ notice, dismissedId: null }),
  dismiss: () => set({ dismissedId: get().notice?.id ?? null }),
}));
