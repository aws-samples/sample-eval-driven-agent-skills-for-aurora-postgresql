import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { taskLine } from "@/lib/workshop/guide-copy";
import { taskCards } from "@/lib/workshop/lab-cards";
import { STEPS, type StepId } from "@/lib/workshop/steps";
import type { WeekId } from "@/lib/workshop/week";
import { ACTION, PRIMARY } from "./control-styles";

/** What a task asks of you, the first time you open it: its place among the six, one plain line,
 * its first three steps, and a choice between a short spotlight tour and getting straight in. */
export function TaskIntro({
  lab,
  step,
  onClose,
  onTour,
}: {
  lab: WeekId;
  step: StepId | null;
  onClose: () => void;
  onTour: (step: StepId) => void;
}) {
  const info = STEPS.find((item) => item.id === step);
  const todo = step
    ? taskCards(lab, step)
        .filter((card) => !card.optional)
        .slice(0, 3)
        .map((card) => card.title)
    : [];
  return (
    <Dialog.Root open={Boolean(info)} onOpenChange={(open) => (open ? null : onClose())}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[90] bg-inverse/50" />
        {info && step ? (
          <Dialog.Content
            data-guide-modal="task-intro"
            data-task-intro={step}
            aria-describedby="task-intro-line"
            className="fixed left-1/2 top-1/2 z-[91] flex max-h-[90vh] w-[min(30rem,calc(100vw-2rem))] -translate-x-1/2 -translate-y-1/2 flex-col gap-4 overflow-y-auto rounded-card bg-raised p-5 text-ink shadow-lift ring-1 ring-line sm:p-6"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <p className="text-sm text-ink-2">Task {info.number} of 6</p>
                <Dialog.Title className="mt-1 text-2xl font-semibold tracking-tight">
                  {info.name}
                </Dialog.Title>
              </div>
              <Dialog.Close
                aria-label={`Close ${info.name}'s introduction`}
                className="-mr-2 -mt-1 inline-flex size-11 shrink-0 items-center justify-center rounded-pill text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              >
                <X size={20} aria-hidden="true" />
              </Dialog.Close>
            </div>
            <p id="task-intro-line" className="text-base leading-relaxed text-ink-2">
              {taskLine(lab, step)}
            </p>
            {todo.length ? (
              <ol className="space-y-2">
                {todo.map((title, index) => (
                  <li
                    key={title}
                    className="flex items-center gap-3 rounded-md bg-tile px-3 py-2.5"
                  >
                    <span
                      aria-hidden="true"
                      className="grid size-6 shrink-0 place-items-center rounded-full ring-1 ring-line-strong text-xs font-semibold"
                    >
                      {index + 1}
                    </span>
                    <span className="text-sm">{title}</span>
                  </li>
                ))}
              </ol>
            ) : null}
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                className={PRIMARY}
                onClick={() => onTour(step)}
                data-task-intro-tour
              >
                Show me around
              </button>
              <Dialog.Close asChild>
                <button type="button" className={ACTION} data-task-intro-skip>
                  Skip, get started
                </button>
              </Dialog.Close>
            </div>
          </Dialog.Content>
        ) : null}
      </Dialog.Portal>
    </Dialog.Root>
  );
}
