import { STEP_IDS, type StepId } from "./steps";
import { isWeekId, type WeekId } from "./week";

/** The lab the participant opened last, kept in this browser so Skills can open on it. */
export const LAST_LAB_KEY = "agenteats-last-lab";

type Store = Pick<Storage, "getItem" | "setItem">;

/** The stored last lab, or null when there is none or the browser refuses storage. */
export function readLastLab(store: Store | undefined): WeekId | null {
  try {
    const value = store?.getItem(LAST_LAB_KEY) ?? null;
    return value && isWeekId(value) ? value : null;
  } catch {
    return null;
  }
}

/** Remembers the lab just opened; a browser that refuses storage keeps nothing. */
export function rememberLab(store: Store | undefined, lab: WeekId): void {
  try {
    store?.setItem(LAST_LAB_KEY, lab);
  } catch {
    /* Skills then opens on its default. */
  }
}

/** What Skills opens on: a lab the address names, "all", else the last lab opened, else
 * Midweek Munch. */
export type SkillsFilter = WeekId | "all";
export function skillsFilter(requested: unknown, last: WeekId | null): SkillsFilter {
  if (requested === "all" || (typeof requested === "string" && isWeekId(requested)))
    return requested as SkillsFilter;
  return last ?? "midweek";
}

/** The lab a page is about: one the address names, else the last lab opened, else Midweek. */
export function currentLab(requested: unknown, last: WeekId | null): WeekId {
  return typeof requested === "string" && isWeekId(requested) ? requested : (last ?? "midweek");
}

/** The step the participant last had open in a lab's step view. */
export const lastStepKey = (lab: WeekId) => `agenteats-last-step:${lab}`;

/** The step last open in `lab`, or null when unknown or storage is refused. */
export function readLastStep(store: Store | undefined, lab: WeekId): StepId | null {
  try {
    const value = store?.getItem(lastStepKey(lab)) ?? null;
    return value && (STEP_IDS as readonly string[]).includes(value) ? (value as StepId) : null;
  } catch {
    return null;
  }
}

/** Remembers the step open in `lab`; a browser that refuses storage keeps nothing. */
export function rememberStep(store: Store | undefined, lab: WeekId, step: StepId): void {
  try {
    store?.setItem(lastStepKey(lab), step);
  } catch {
    /* The reference then marks no step. */
  }
}
