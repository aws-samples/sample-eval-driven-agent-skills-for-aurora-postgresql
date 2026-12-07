import { createContext, useContext } from "react";
import type { GuidedPlan, GuidedView } from "./guided-cards";
import { NO_PLAN_CHANGE, type PlanChange } from "./guided-motion";

/** The plan, what its last change did, so a card that appears can wait for the one before it to
 * fold (`revealOf`), whether a step is still to do (`guidedBusy`), and whether the run's receipt
 * reads RECOVERED, for a reveal that claims it. */
export type GuidedState = {
  plan: GuidedPlan;
  change: PlanChange;
  busy: boolean;
  /** The cards whose command runs while the participant goes on (`guidedMovedOn`). */
  movedOn: ReadonlySet<string>;
  recovered: boolean;
  /** The run started with Friday's ETA blocker (`etaOnRun`), computed once for the plan. */
  eta: boolean;
  /** `eta`, or null while no run is known (`etaKnownOnRun`). */
  etaKnown: boolean | null;
};
export const GuidedContext = createContext<GuidedState | null>(null);

/** A card's view in the open task, or null before the task's plan is known. A card the plan
 * does not name is hidden. */
export function useGuidedView(cardId: string): GuidedView | null {
  const guided = useContext(GuidedContext);
  return guided ? (guided.plan[cardId] ?? "hidden") : null;
}

/** The open task's plan, or null before it is known. */
export function useGuidedPlan(): GuidedPlan | null {
  return useContext(GuidedContext)?.plan ?? null;
}

/** The advanced-track cards the plan shows: none before it is known, and none while the track is
 * closed (`advancedTrackOpen`), so its heading never stands over hidden cards. */
export function shownAdvanced<T extends { id: string }>(
  plan: GuidedPlan | null,
  cards: readonly T[],
): T[] {
  return plan ? cards.filter((card) => (plan[card.id] ?? "hidden") !== "hidden") : [];
}

/** Whether the guided task still has a step to do: then the next task waits for it. */
export function useGuidedBusy(): boolean {
  return useContext(GuidedContext)?.busy ?? false;
}

/** Whether the run started with Friday's ETA blocker, as the plan read it. */
export function useGuidedEta(): boolean {
  return useContext(GuidedContext)?.eta ?? false;
}

/** Whether the run started with Friday's ETA blocker as the plan read it, or null where there is
 * no plan to ask, so a caller falls back to the journal (`afterRepair`). */
export function useGuidedEtaKnown(): boolean | null {
  return useContext(GuidedContext)?.etaKnown ?? null;
}

/** Whether the run's confirmed receipt reads RECOVERED. */
export function useGuidedRecovered(): boolean {
  return useContext(GuidedContext)?.recovered ?? false;
}

/** What the guided plan's last change did; no change before the first. */
export function useGuidedChange(): PlanChange {
  return useContext(GuidedContext)?.change ?? NO_PLAN_CHANGE;
}

/** Whether this card's command is still running and the participant can go on: it shows as a live
 * row at once. */
export function useGuidedMovedOn(cardId: string): boolean {
  return useContext(GuidedContext)?.movedOn.has(cardId) ?? false;
}
