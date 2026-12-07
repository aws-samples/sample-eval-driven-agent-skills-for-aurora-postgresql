import { createContext, useContext } from "react";
import { clockText } from "./customer-incident";
import { RUN_USUALLY, type ComparisonClock } from "./comparison-clock";
import type { DoNext } from "./do-next";
import type { SkillComparison } from "./skill-comparison";
import { stepById, type StepId } from "./steps";
import type { WeekId } from "./week";

/* The task status line: one compact sentence under a task's heading that says what is happening
 * and what to do now, for the moments a participant could lose track of: a comparison running
 * while they work elsewhere, and a file open for editing in the left panel. It reads state the
 * page already holds (the comparison's phase clock, the Do next bar's offer, the grader.py view)
 * and polls nothing. */

/** What the page holds about the running comparison, for the status line. */
export type StatusComparison = { report: SkillComparison | null; running: boolean };

export const TaskStatusContext = createContext<StatusComparison>({ report: null, running: false });
export const useTaskStatus = () => useContext(TaskStatusContext);

export type TaskStatusLine = { happening: string | null; now: string | null };

/** The sentence for the comparison: its phase, how long that phase has run, and what is usual. It
 * is the one place the page says how long the comparison has taken. */
function happeningText(clock: ComparisonClock | null, lab: WeekId): string {
  if (!clock) return "Comparison running.";
  const so = `${clockText(clock.seconds)} so far`;
  if (clock.phase === "reviewing") {
    const took =
      clock.runSeconds === null ? "" : `; the agent runs took ${clockText(clock.runSeconds)}`;
    const how = clock.over
      ? `longer than usual; they still finish on their own`
      : "usually 1 to 3 min";
    return `Comparison running: the reviewers are grading, reviews ${so} (${how})${took}.`;
  }
  const who = clock.runs > 1 ? "both runs are investigating" : "the agent is investigating";
  return clock.over
    ? `Comparison running: ${who}, ${so}, longer than usual; it still ends on its own.`
    : `Comparison running: ${who}, ${so} (a run usually takes ${RUN_USUALLY[lab]} minutes).`;
}

/** What to do now: the file being edited on the left comes first; otherwise, while the comparison
 * runs, the task the Do next bar offers, so the wait is not spent watching. Operate is the
 * exception: its repairs wait for the comparison, and the Do next bar says when they open, so
 * the line says nothing rather than repeat it. */
function nowText(editingGrader: boolean, running: boolean, next: DoNext | null): string | null {
  if (editingGrader) return "Now: fix grader.py.";
  if (!running || next?.kind !== "next-task") return null;
  if (next.to === "operate") return null;
  return `Now: go on to ${stepById(next.to).name}; the comparison keeps running.`;
}

/** The status line, or null when there is nothing to say. */
export function taskStatus(input: {
  lab: WeekId;
  /** The open task. Evaluate shows the running comparison in its own tracker, so its status line
   * does not say it again. */
  step?: StepId;
  running: boolean;
  clock: ComparisonClock | null;
  editingGrader: boolean;
  next: DoNext | null;
}): TaskStatusLine | null {
  const happening =
    input.running && input.step !== "evaluate" ? happeningText(input.clock, input.lab) : null;
  const now = nowText(input.editingGrader, input.running, input.next);
  return happening || now ? { happening, now } : null;
}
