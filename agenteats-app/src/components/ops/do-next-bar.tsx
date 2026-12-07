import { stepById, type StepId } from "@/lib/workshop/steps";
import type { DoNext } from "@/lib/workshop/do-next";
import { cn } from "@/lib/utils";
import { LINK, PRIMARY } from "./control-styles";

/** Clicks the card's own control, so the bar and the card run one handler; a form, an edit or
 * a card that cannot run now is only scrolled to and its title focused. */
function runOrShow(step: StepId, next: DoNext) {
  if (next.kind !== "card" && next.kind !== "reset") return;
  const panel = document.querySelector(`[data-step-panel="${step}"]`);
  const control = panel?.querySelector<HTMLElement>(
    next.kind === "reset" ? "[data-reset-run]" : `[data-card-run="${next.card.id}"]`,
  );
  const card =
    next.kind === "card" ? document.getElementById(`card-${next.card.id}`) : control?.parentElement;
  card?.scrollIntoView({ block: "start" });
  const runnable = next.kind === "reset" || next.filled;
  if (runnable && control && !control.hasAttribute("disabled")) control.click();
  else card?.querySelector<HTMLElement>("h3")?.focus();
}

/** What each task is for, said when the bar offers it next, so a participant knows where they are
 * going before they press. */
const TASK_PURPOSE: Record<StepId, string> = {
  impact: "See the customer's failure for yourself.",
  skill: "Next, write the steps the agent will follow, from the runbook.",
  evaluate: "Next, run the agent without and with your skill on the live incident.",
  prove: "Next, write the check that refuses an incomplete recovery.",
  operate: "Next, make the repair yourself, then Finish and reconcile.",
  return: "Next, tell the customer what your receipt proves.",
};

/** The open task's one next action (design 4.2): its title, why, and a button that runs the
 * card's own handler. It is the view's one filled action when it runs an action now; a form, an
 * edit or a blocked card gets a quiet "Go to …"; a task the stepper marks done offers the next
 * task. */
export function DoNextBar({
  step,
  next,
  onNextTask,
  quiet = false,
}: {
  step: StepId;
  next: DoNext;
  onNextTask: (to: StepId) => void;
  /** While the finished task's completion plays, the action waits as a quiet link. */
  quiet?: boolean;
}) {
  const held = next.kind === "next-task" && next.held === true;
  const filled = !quiet && !held && (next.kind === "card" ? next.filled : next.kind !== "none");
  const label =
    next.kind === "card"
      ? next.filled
        ? (next.card.button ?? next.card.title)
        : `Go to ${next.card.title}`
      : next.kind === "reset"
        ? "Reset the run"
        : next.kind === "next-task"
          ? `Next: ${stepById(next.to).name}`
          : null;
  const title =
    next.kind === "card"
      ? next.card.title
      : next.kind === "reset"
        ? "Reset the run"
        : next.kind === "next-task"
          ? stepById(next.to).name
          : "Every task in this lab is done";
  const why =
    next.kind === "card"
      ? (next.reason ?? next.card.why)
      : next.kind === "reset"
        ? next.reason
        : next.kind === "next-task"
          ? (next.reason ?? TASK_PURPOSE[next.to])
          : null;
  if (next.kind === "next-task")
    return (
      <div
        role="region"
        aria-label="Do next"
        data-do-next={next.kind}
        className="rounded-card bg-tile p-4"
      >
        <button
          type="button"
          data-do-next-run
          className={cn(filled ? PRIMARY : LINK, "w-full")}
          onClick={() => onNextTask(next.to)}
        >
          {label}
        </button>
        {why ? <p className="mt-2 text-sm text-ink-2">{why}</p> : null}
      </div>
    );
  return (
    <div
      role="region"
      aria-label="Do next"
      data-do-next={next.kind}
      className="rounded-card bg-tile px-4 py-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <p className="min-w-0 text-sm">
          <span className="font-semibold">Do next: </span>
          {title}
        </p>
        {label ? (
          <button
            type="button"
            data-do-next-run
            className={filled ? PRIMARY : LINK}
            onClick={() => runOrShow(step, next)}
          >
            {label}
          </button>
        ) : null}
      </div>
      {why ? (
        <p title={why} className="mt-1 line-clamp-2 text-sm text-ink-2">
          {why}
        </p>
      ) : null}
    </div>
  );
}
