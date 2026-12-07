import type { WeekId } from "./week";

/* What is new in Friday and Sunday compared with Midweek, said once where the lab starts. A line
 * names what is new about the incident and never a symptom, a repair, a repair order or a proof
 * the lab asks the participant to choose; `no-answer-leaks.test.ts` holds every line to that.
 * Midweek is the lab that sets the method, so it has no card. */

export type WhatChanged = { title: string; lines: readonly string[] };

export const WHAT_CHANGED: Partial<Record<WeekId, WhatChanged>> = {
  friday: {
    title: "What changed since Wednesday",
    lines: [
      "Same six tasks as Wednesday. The fix from Wednesday is still in place.",
      "New today: a weekly payout job pays the restaurants.",
      "New today: the payment happens outside the database, where Aurora cannot see it.",
    ],
  },
  superbowl: {
    title: "What changed since Wednesday",
    lines: [
      "Same six tasks as Wednesday. The fixes from Wednesday and Friday are still in place.",
      "New today: two problems at the same time. Fixing one does not fix the other.",
      "Alex will report one of them. No customer will report the other, so you have to find it.",
    ],
  },
};

/** The card for a lab, or null where the lab has none. */
export function whatChanged(lab: WeekId): WhatChanged | null {
  return WHAT_CHANGED[lab] ?? null;
}
