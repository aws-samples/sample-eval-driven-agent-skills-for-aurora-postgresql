/* The storefront's workshop steps: which one the participant is on, and whether they hid them.
 *
 * The choice lives in localStorage and every read and write is wrapped, because a private
 * window, blocked site data or a thumbnail capture can make storage throw. `WORKSHOP_STEPS_SCRIPT`
 * runs in <head> before the first paint and marks <html> when the steps were hidden, so a
 * participant who hid them never sees them flash back on a reload.
 */
import { create } from "zustand";

export const WORKSHOP_STEPS_KEY = "agenteats-workshop-steps";
const HIDDEN = "hidden";
const ATTRIBUTE = "data-workshop-steps";

export const WORKSHOP_STEPS_SCRIPT = `(function () {
  try {
    if (window.localStorage.getItem(${JSON.stringify(WORKSHOP_STEPS_KEY)}) === ${JSON.stringify(HIDDEN)})
      document.documentElement.setAttribute(${JSON.stringify(ATTRIBUTE)}, ${JSON.stringify(HIDDEN)});
  } catch (error) {}
})();`;

export type WorkshopStep = 1 | 2 | 3;

/** Step 1 while the bag is empty, step 2 once it has something in it, and 3, both steps done,
 *  once an order exists, whatever the bag holds. */
export function workshopStep({ bagItems, hasOrder }: { bagItems: number; hasOrder: boolean }) {
  if (hasOrder) return 3 as WorkshopStep;
  return (bagItems > 0 ? 2 : 1) as WorkshopStep;
}

export function readStepsHidden(): boolean {
  try {
    return window.localStorage.getItem(WORKSHOP_STEPS_KEY) === HIDDEN;
  } catch {
    return false;
  }
}

/** Remember the choice where storage allows it; the page follows it either way. */
export function writeStepsHidden(hidden: boolean): void {
  try {
    if (hidden) window.localStorage.setItem(WORKSHOP_STEPS_KEY, HIDDEN);
    else window.localStorage.removeItem(WORKSHOP_STEPS_KEY);
  } catch {
    /* Storage is unavailable: the steps stay hidden or shown for this page only. */
  }
  if (typeof document === "undefined") return;
  if (hidden) document.documentElement.setAttribute(ATTRIBUTE, HIDDEN);
  else document.documentElement.removeAttribute(ATTRIBUTE);
}

/** Whether the steps are hidden. Shown until the page has read the stored choice, as the
 *  server renders them, so hydration never disagrees with the server. `expanded` is the phone's
 *  one-line summary opened to its steps; it is this page's, never stored. */
export const useWorkshopSteps = create<{
  hidden: boolean;
  expanded: boolean;
  read: () => void;
  setHidden: (hidden: boolean) => void;
  setExpanded: (expanded: boolean) => void;
}>((set) => ({
  hidden: false,
  expanded: false,
  setExpanded: (expanded) => set({ expanded }),
  read: () => set({ hidden: readStepsHidden() }),
  setHidden: (hidden) => {
    writeStepsHidden(hidden);
    set({ hidden });
  },
}));
