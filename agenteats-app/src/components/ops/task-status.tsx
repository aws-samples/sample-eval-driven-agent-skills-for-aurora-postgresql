import { comparisonClock } from "@/lib/workshop/comparison-clock";
import { useDoNext } from "@/lib/workshop/do-next-context";
import { useGuidedView } from "@/lib/workshop/guided-context";
import { useOptionalPyEditors } from "@/lib/workshop/py-editors-context";
import type { StepId } from "@/lib/workshop/steps";
import { taskStatus, useTaskStatus } from "@/lib/workshop/task-status";
import { useNow } from "@/lib/workshop/use-now";
import type { WeekId } from "@/lib/workshop/week";

/** One line under the open task's heading that says what is happening and what to do now. It is
 * text only, so the view's one filled action stays the Do next bar's or the open card's. Its clock
 * ticks only while a comparison runs, and it is not a live region: nothing here speaks. */
export function TaskStatus({ lab, step }: { lab: WeekId; step: StepId }) {
  const { report, running } = useTaskStatus();
  const next = useDoNext();
  const editors = useOptionalPyEditors();
  const now = useNow(running);
  // Once Check my grader agrees, grader.py open on the left is no longer the thing to do.
  const graderChecked = useGuidedView("check-grader") === "done";
  const status = taskStatus({
    lab,
    step,
    running,
    clock: report && running ? comparisonClock(report, lab, true, now) : null,
    editingGrader: editors?.view.evaluate === "file" && step === "evaluate" && !graderChecked,
    next: next.step === step ? next.next : null,
  });
  if (!status) return null;
  return (
    <p data-task-status className="mt-2 max-w-[65ch] text-sm leading-relaxed text-ink-2">
      {status.happening ? <span className="font-semibold">{status.happening} </span> : null}
      {status.now}
    </p>
  );
}
