import { useMemo, useSyncExternalStore } from "react";
import { shownAnswerPair } from "./agent-answers";
import {
  gradesHeld,
  judgementKey,
  readJudgements,
  withJudgement,
  type Judgement,
  type Judgements,
} from "./plan-judgement";
import { comparisonIdOf, type SkillComparison } from "./skill-comparison";
import type { WeekId } from "./week";

/* One store, so the question, the results, the progress bar and both answers open together. What
 * this visit judged is kept here too, because a browser can refuse to store it; a judgement
 * belongs to one comparison, so one left over from before a Start over opens nothing. */
const listeners = new Set<() => void>();
const visit = new Map<WeekId, string>();

function stored(lab: WeekId): string {
  try {
    return localStorage.getItem(judgementKey(lab)) ?? "";
  } catch {
    return "";
  }
}

const read = (lab: WeekId): Judgements => ({
  ...readJudgements(stored(lab)),
  ...readJudgements(visit.get(lab) ?? null),
});

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function saveJudgement(lab: WeekId, comparison: string, judgement: Judgement) {
  const next = JSON.stringify(withJudgement(read(lab), comparison, judgement));
  visit.set(lab, next);
  try {
    localStorage.setItem(judgementKey(lab), next);
  } catch {
    /* Kept for this visit only. */
  }
  for (const listener of listeners) listener();
}

export function useJudgements(lab: WeekId): Judgements {
  const text = useSyncExternalStore(
    subscribe,
    () => `${stored(lab)}\n${visit.get(lab) ?? ""}`,
    () => "",
  );
  // `text` names both sources, so it changes whenever either does.
  return useMemo(() => (text.trim() ? read(lab) : {}), [text, lab]);
}

/** Whether `report`'s grades wait for the participant's own judgement of its two plans. */
export function useGradesHeld(
  lab: WeekId,
  report: SkillComparison | null,
  running: boolean,
  jobId: string | null = null,
): boolean {
  const judgements = useJudgements(lab);
  if (!report) return false;
  const answered = shownAnswerPair(report) !== null;
  return gradesHeld(comparisonIdOf(report, jobId), { running, answered }, judgements);
}
