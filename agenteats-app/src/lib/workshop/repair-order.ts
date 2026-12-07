import { FAST_USUAL, hasFastTrack } from "./fast-track.ts";
import type { WeekId } from "./week.ts";

/* The repair order a lab's Operate step walks, one row per repair card, each naming the control
 * tag of the Execution sequence step it carries out. The names come from the cards
 * (`labs/<NN>/actions.json`) and the tags from the lab's `controls` (`lab.json`); this table only
 * says which card carries which tag. A card with no tag proves the repair, not performs it.
 * Optional and advanced cards, and Friday's refused termination, are not part of the order. */
export type RepairStep = { card: string; tags: readonly string[] };

export const REPAIR_ORDER: Record<WeekId, readonly RepairStep[]> = {
  midweek: [
    { card: "fix-services", tags: ["persist_corrected_config", "collect_acknowledgements"] },
    { card: "recycle", tags: ["evict_pool"] },
    { card: "restart", tags: [] },
    { card: "finish", tags: [] },
  ],
  friday: [
    { card: "checkpoint", tags: ["request_checkpoint"] },
    { card: "order-after-repair", tags: [] },
    { card: "finish", tags: ["reconcile_provider"] },
  ],
  superbowl: [
    { card: "repair-consumer", tags: ["resume_consumer"] },
    { card: "release-horizon", tags: ["release_horizon"] },
    { card: "vacuum", tags: ["vacuum_sessions"] },
    { card: "order-after-repair", tags: [] },
    { card: "finish", tags: ["reconcile_tickets"] },
  ],
};

/** The repair order of the run on screen. Friday's run started with the ETA blocker has no
 * owner checkpoint to ask for: the permitted termination is its first repair, and it carries no
 * Execution sequence tag. */
export function repairSteps(lab: WeekId, eta: boolean): readonly RepairStep[] {
  return eta
    ? REPAIR_ORDER[lab].map((step) =>
        step.card === "checkpoint" ? { card: "terminate-eta", tags: [] } : step,
      )
    : REPAIR_ORDER[lab];
}

export type RepairMark = "done" | "next" | "later";

/** How a row reads from the guided plan's view of its card: finished, the step to do now, or not
 * yet. A card the plan does not name, or names optional, is not yet. */
export function repairMark(view: "current" | "done" | "optional" | "hidden" | null): RepairMark {
  if (view === "done") return "done";
  if (view === "current") return "next";
  return "later";
}

/** How long a repair card's command usually takes, where fast track measured it; else null. */
export function repairUsual(lab: WeekId, card: string): number | null {
  return hasFastTrack(lab) ? (FAST_USUAL[lab][card] ?? null) : null;
}

/** One read of Sunday's backlog: the orders committed and ticketed at a moment, in ms. */
export type BacklogSample = { at: number; committed: number; ticketed: number };

/** How far back the drain rate looks. */
export const RATE_WINDOW_MS = 10_000;

/** The reads to keep once `next` arrives: those within the window, the newest last. A repeated
 * read is kept once, and fewer tickets than before (a new run) starts over. */
export function keepSamples(
  samples: readonly BacklogSample[],
  next: BacklogSample,
): BacklogSample[] {
  const last = samples.at(-1);
  if (last && next.at <= last.at) return [...samples];
  if (last && next.ticketed < last.ticketed) return [next];
  return [...samples, next].filter((sample) => next.at - sample.at <= RATE_WINDOW_MS);
}

/** Tickets a second over the kept reads; null until two reads at least 2 s apart. */
export function ticketRate(samples: readonly BacklogSample[]): number | null {
  const first = samples[0];
  const last = samples.at(-1);
  if (!first || !last || last.at - first.at < 2000) return null;
  return (last.ticketed - first.ticketed) / ((last.at - first.at) / 1000);
}
