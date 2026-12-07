/* The lab's first-visit guides: Lab 101, each task's introduction and the spotlight tours.
 *
 * Each guide opens by itself once, then only when the participant asks for it. What has been
 * seen lives in localStorage, wrapped like every other read and write, because a private window,
 * blocked site data or a thumbnail capture can make storage throw; without storage a guide simply
 * opens again on the next visit. Browser automation (`navigator.webdriver`) gets no guide by itself,
 * so the browser suites and agent-driven rehearsals see the lab as before; setting
 * `agenteats-guides` to `on` brings them back there, and `off` hides them for anyone.
 */
import type { StepId } from "./steps";
import type { WeekId } from "./week";

export const GUIDES_KEY = "agenteats-guides";
const PREFIX = "agenteats-guide-seen:";

/* The six task introductions are keyed by task only, so each opens once for the whole workshop,
 * not once per lab. The rubric and the grader and evaluator introductions never open by
 * themselves: their cards have replay controls. */
export type GuideId =
  | "lab101"
  | "store-tour"
  | "file:grader"
  | "file:evaluator"
  | `intro:${StepId}`
  | `tour:${WeekId}:${StepId}`;

function read(key: string): string | null {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function write(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    /* The guide opens again next visit; nothing else depends on it. */
  }
}

/** Whether guides may open by themselves: the participant's switch first, then automation off. */
export function guidesAuto(setting: string | null, automated: boolean): boolean {
  if (setting === "on") return true;
  if (setting === "off") return false;
  return !automated;
}

export function guidesAutoHere(): boolean {
  if (typeof window === "undefined") return false;
  return guidesAuto(read(GUIDES_KEY), Boolean(window.navigator.webdriver));
}

export function guideSeen(id: GuideId): boolean {
  return read(PREFIX + id) !== null;
}

export function markGuideSeen(id: GuideId): void {
  write(PREFIX + id, new Date().toISOString());
}

/** A guide that should open by itself now: allowed here and not seen before. */
export function guideDue(id: GuideId): boolean {
  return guidesAutoHere() && !guideSeen(id);
}
