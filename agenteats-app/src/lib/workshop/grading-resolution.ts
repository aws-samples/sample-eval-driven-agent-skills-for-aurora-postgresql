import {
  gradingChoice,
  gradingNote,
  parseRetained,
  retainedPathFor,
  type RetainedComparison,
} from "./retained-comparisons";
import { parseLiveSkillComparison, type SkillComparison } from "./skill-comparison";
import type { WeekId } from "./week";

const COMPARISONS = "/api/workshop/agenteats/agent/comparisons";

/** What Save my grades may grade, read from the backend just now. `ready` names the comparison
 * graded (`report` is its report when it is not the one on screen, with the line saying so);
 * `blocked` says in plain words why none can be; `failed` is a read that did not finish. */
export type Resolution =
  | { phase: "ready"; gradedId: string; report: SkillComparison | null; note: string | null }
  | { phase: "blocked"; reason: string }
  | { phase: "failed" };

type Reader = { fetchImpl?: typeof fetch; signal: AbortSignal };

async function readJson(url: string, { fetchImpl = fetch, signal }: Reader): Promise<unknown> {
  const response = await fetchImpl(url, { signal });
  if (!response.ok) throw new Error("The comparison could not be read.");
  return response.json();
}

/** Reads the list (with the comparison on screen always in it) and decides what may be graded,
 * by `gradingChoice`. A read that fails is `failed`, never permission. */
export async function resolveGrading(
  lab: WeekId,
  shownId: string,
  reader: Reader,
): Promise<Resolution> {
  try {
    const list: RetainedComparison[] = parseRetained(
      await readJson(retainedPathFor(lab, shownId), reader),
    );
    const choice = gradingChoice(list, shownId);
    if (choice.kind === "shown")
      return { phase: "ready", gradedId: shownId, report: null, note: null };
    if (choice.kind === "blocked" || choice.kind === "absent")
      return { phase: "blocked", reason: choice.reason };
    if (choice.kind === "unread") return { phase: "failed" };
    const job = (await readJson(`${COMPARISONS}/${choice.target.id}`, reader)) as {
      report: unknown;
    };
    const report = parseLiveSkillComparison(JSON.stringify(job.report), lab, choice.target.id);
    const note = gradingNote(choice.target, choice.shown, choice.reason);
    return { phase: "ready", gradedId: choice.target.id, report, note };
  } catch {
    return { phase: "failed" };
  }
}
