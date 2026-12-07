import { useEffect, useSyncExternalStore } from "react";
import { forgetGuessAfterStartOver, guessCommitted } from "./diagnosis";
import { createGuessStore } from "./guess-store";
import type { JournalRecord } from "./lab-actions";
import type { WeekId } from "./week";

/* The participant's one-sentence diagnosis, kept in this browser per lab: one store, so
 * Evaluate's input and the Do next bar read the same sentence as it is typed. */

const listeners = new Set<() => void>();
const store = createGuessStore(() => {
  try {
    return localStorage;
  } catch {
    return null;
  }
});
const notify = () => {
  for (const listener of listeners) listener();
};

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useDiagnosis(lab: WeekId): [string, (text: string) => void] {
  const text = useSyncExternalStore(
    subscribe,
    () => store.text(lab),
    () => "",
  );
  const save = (next: string) => {
    store.type(lab, next);
    notify();
  };
  return [text, save];
}

/** Whether the participant has committed to a guess, and how to commit one: a picked option, a
 * finished sentence (the box loses focus to the user, or Enter) or Run. Only a sentence of three
 * words or more commits. The guess an earlier visit left counts, decided once at load
 * (`createGuessStore`); typing never does. Read by Evaluate to open the reviewers' quotes. */
export function useGuessCommitted(lab: WeekId): [boolean, (text: string) => void] {
  const text = useSyncExternalStore(
    subscribe,
    () => store.committedText(lab),
    () => null,
  );
  const commit = (next: string) => {
    if (store.commit(lab, next)) notify();
  };
  return [guessCommitted(text), commit];
}

/** Forgets the lab's guess once the journal lists a Start over typed in the terminal, so
 * Evaluate stops saying "Guess saved" for the fresh files. */
export function useForgetGuessAfterStartOver(
  lab: WeekId,
  journal: readonly JournalRecord[],
  whole: boolean,
) {
  useEffect(() => {
    // An empty journal that is not whole is a read still to land, not a lab with no records.
    if (journal.length === 0 && !whole) return;
    try {
      if (!forgetGuessAfterStartOver(lab, journal, localStorage)) return;
    } catch {
      return;
    }
    store.forget(lab);
    notify();
  }, [lab, journal, whole]);
}
