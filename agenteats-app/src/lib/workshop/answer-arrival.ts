import { useEffect, useState } from "react";
import type { WeekId } from "./week";

/* Return to customer's Answer card counts as done once a receipt answers it, so it used to arrive
 * folded and participants never read the reply to their customer. It now arrives open the first
 * time Return is visited after each run's receipt, and folded on later visits (the maintainer's
 * decision of 1 November 2026). This browser remembers which answer it has shown, by the run and
 * the receipt's result (a NOT PROVEN receipt and a later RECOVERED one on the same run answer
 * differently), under a key Start over clears with the rest of the lab (`lab-storage.ts`);
 * storage that cannot be read or written only means the answer opens again. */

const PREFIX = "agenteats-answer-shown:";

/** The key that remembers this browser showed the answer for `run` (a run ID, with its result)
 * in `lab`. */
export function answerShownKey(lab: WeekId, run: string): string {
  return `${PREFIX}${lab}:${run}`;
}

/** Whether this browser already showed the answer for `run` in `lab`; storage that cannot be read
 * reads as not shown, so the answer opens. */
export function answerShown(store: Storage | null, lab: WeekId, run: string): boolean {
  try {
    return store?.getItem(answerShownKey(lab, run)) === "1";
  } catch {
    return false;
  }
}

/** Records that a visit showed the answer for `run`; storage that cannot be written is skipped. */
export function markAnswerShown(store: Storage | null, lab: WeekId, run: string): void {
  try {
    store?.setItem(answerShownKey(lab, run), "1");
  } catch {
    /* Storage is unavailable: the answer opens on every arrival. */
  }
}

function browserStore(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** The answer a receipt gives, as `useAnswerArrival` remembers it: its run and its result. */
export function answeredBy(receipt: { run_id: string; recovered: boolean } | null): string | null {
  return receipt ? `${receipt.run_id}:${receipt.recovered ? "recovered" : "not-proven"}` : null;
}

/** Whether the Answer card opens on this visit: `open` is whether Return is the open task, and
 * `run` the answer the current run's receipt gives (`answeredBy`; null before one). The decision
 * is taken once per arrival and held for the whole visit, so the card never folds while it is
 * being read. The visit is recorded when it ends (the participant leaves Return, or a new answer
 * replaces it), not when it starts, so a reload, or Lab 101 or a takeaways dialog over the first
 * visit, does not spend the open arrival unseen. */
export function useAnswerArrival(lab: WeekId, run: string | null, open: boolean): boolean {
  const [arrival, setArrival] = useState<{ key: string; first: boolean } | null>(null);
  const key = open && run ? answerShownKey(lab, run) : null;
  useEffect(() => {
    if (!key || !run) {
      setArrival(null);
      return;
    }
    const store = browserStore();
    setArrival({ key, first: !answerShown(store, lab, run) });
    return () => markAnswerShown(store, lab, run);
  }, [key, lab, run]);
  return arrival !== null && arrival.key === key && arrival.first;
}
