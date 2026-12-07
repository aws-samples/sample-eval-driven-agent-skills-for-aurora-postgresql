import type { WeekId } from "./week";

/* What this browser keeps for one lab: every key the Incident Lab writes for it ends in `:<lab>`,
 * holds `:<lab>:` (an editor draft per file; Write skill's step picks are
 * `agenteats-skill-fill:<lab>`) or is the learning answers' `agenteats-learning-<lab>`.
 * Starting the lab over (Reset in the title row) clears exactly those, fast track included, so
 * the page opens on the lab's fresh files. */

/** Whether `key` is one this browser keeps for `lab`. */
export function labStorageKey(key: string, lab: WeekId): boolean {
  if (!key.startsWith("agenteats")) return false;
  return key.endsWith(`:${lab}`) || key.includes(`:${lab}:`) || key === `agenteats-learning-${lab}`;
}

/** Removes every key this browser keeps for `lab` from local and session storage; storage that
 * cannot be read is left as it is. */
export function forgetLab(lab: WeekId, stores: Storage[] = [localStorage, sessionStorage]): void {
  for (const store of stores) {
    try {
      const keys = Array.from({ length: store.length }, (_, index) => store.key(index));
      for (const key of keys) if (key !== null && labStorageKey(key, lab)) store.removeItem(key);
    } catch {
      /* Storage is unavailable: there is nothing this browser kept. */
    }
  }
}
