import { diagnosisKey, diagnosisReady, guessCommittedKey } from "./diagnosis";
import type { WeekId } from "./week";

/* The participant's guess and whether they have committed to it, kept per lab in the browser.
 *
 * A guess counts as committed only through an explicit act: a picked option, the box losing focus
 * to the user, Enter, or Run. The one other way is the guess an EARLIER visit left, and that is
 * decided once, from a snapshot of the stored sentence taken before anything is typed in this
 * visit (`snapshot`, called on the first read and again before the first keystroke is written).
 * The live store is never read to decide it: each keystroke is written to storage, so a
 * half-typed sentence in storage must never look like an earlier visit's. The store is a module
 * singleton, so a re-mounted component, a parent key change or a poll re-reads the same state; a
 * new page load builds a new store from storage, which is what "an earlier visit" is. */

type KV = Pick<Storage, "getItem" | "setItem" | "removeItem">;

export type GuessStore = ReturnType<typeof createGuessStore>;

/** `storage` is read when needed, so a server render (no storage) and a browser that refuses it
 * both work: the guess then lasts this visit only. */
export function createGuessStore(storage: () => KV | null) {
  const typed = new Map<WeekId, string>();
  const committed = new Map<WeekId, string>();
  const earlier = new Map<WeekId, string | null>();
  const get = (key: string): string | null => {
    try {
      return storage()?.getItem(key) ?? null;
    } catch {
      return null;
    }
  };
  const put = (key: string, value: string) => {
    try {
      storage()?.setItem(key, value);
    } catch {
      /* Kept for this visit only. */
    }
  };
  /** The sentence an earlier visit left, taken once per lab and never again. */
  const snapshot = (lab: WeekId): string | null => {
    if (!earlier.has(lab)) earlier.set(lab, get(diagnosisKey(lab)));
    return earlier.get(lab) ?? null;
  };
  return {
    /** The sentence in the box. */
    text: (lab: WeekId): string => typed.get(lab) ?? get(diagnosisKey(lab)) ?? "",
    /** A keystroke: the snapshot is taken first, so typing can never become the "earlier" guess. */
    type(lab: WeekId, next: string): void {
      snapshot(lab);
      typed.set(lab, next);
      put(diagnosisKey(lab), next);
    },
    /** An explicit commit; only a finished sentence of three words or more counts. */
    commit(lab: WeekId, next: string): boolean {
      if (!diagnosisReady(next)) return false;
      snapshot(lab);
      committed.set(lab, next);
      put(guessCommittedKey(lab), next);
      return true;
    },
    /** The committed sentence, else the earlier visit's, else null. */
    committedText: (lab: WeekId): string | null =>
      committed.get(lab) ?? get(guessCommittedKey(lab)) ?? snapshot(lab),
    /** A Start over: nothing is committed and no earlier visit's guess remains. */
    forget(lab: WeekId): void {
      typed.delete(lab);
      committed.delete(lab);
      earlier.set(lab, null);
    },
  };
}
