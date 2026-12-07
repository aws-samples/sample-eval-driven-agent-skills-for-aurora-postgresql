import { useContext, useMemo, useState, type ReactNode } from "react";
import { StepNotice } from "@/lib/workshop/step-notice";
import type { StepId } from "@/lib/workshop/steps";
import { LabPanels, useLabPanels, type HeaderPanel } from "@/lib/workshop/lab-panels";
import { useDoNext } from "@/lib/workshop/do-next-context";
import type { WeekId } from "@/lib/workshop/week";
import { useGuidedBusy } from "@/lib/workshop/guided-context";
import { taskCards, type Unlocked } from "@/lib/workshop/lab-cards";
import { STUCK } from "@/lib/workshop/stuck-lines";
import { useOptionalLabWork } from "@/lib/workshop/lab-work-context";
import { GuidedAppear } from "./action-card";
import { DoNextBar } from "./do-next-bar";
import { TaskHelp } from "./task-help";
import { TaskStatus } from "./task-status";

export const STEP_HEADING = "mt-1 text-2xl font-semibold leading-tight tracking-tight";

/** Holds which panel is open. Its children are created by the notebook, so opening or closing a
 * panel re-renders only the header and the step headings that read it, never the map or steps. */
export function LabPanelsProvider({ lab, children }: { lab: WeekId; children: ReactNode }) {
  const [panel, setPanel] = useState<HeaderPanel>(null);
  const value = useMemo(() => ({ lab, panel, setPanel }), [lab, panel]);
  return <LabPanels.Provider value={value}>{children}</LabPanels.Provider>;
}

/** One step's view: its heading with the task's Help (`TaskHelp`: Stuck?, the commands, Go
 * deeper with `deeper` added, and the lab's troubleshooting, in a sheet), its steps one at a
 * time, then what the task offers once no step is left (the next task, or Reset when the run
 * cannot go on), then `after` (Return to customer's Your week so far). The progress bar's
 * `aria-current` carries the step's place, and below 1024 px its progress row says "Step n of 6".
 * Every step stays mounted, so a comparison keeps polling and a loader keeps its answer while
 * another step is open; only the open one is shown, and it fades in. */
export function StepPanel({
  id,
  open,
  heading,
  deeper,
  stuckExtra,
  after,
  children,
}: {
  id: StepId;
  open: boolean;
  heading: ReactNode;
  deeper?: ReactNode;
  /** Shown after the task's steps and its Do next bar; it holds no step. */
  after?: ReactNode;
  /** Added at the end of the task's Stuck? answer: a way into help the task offers. */
  stuckExtra?: ReactNode;
  children: ReactNode;
}) {
  const { lab } = useLabPanels();
  const doNext = useDoNext();
  const work = useOptionalLabWork();
  const busy = useGuidedBusy();
  // The current card carries the filled action, so the bar offers only what follows the last
  // step: the next task, Reset, or that every task is done.
  const offered =
    open && doNext.step === id && doNext.next && doNext.next.kind !== "card" && !busy
      ? doNext.next
      : null;
  const cards = lab ? [...taskCards(lab, id), ...taskCards(lab, id, "advanced")] : [];
  const notice = useContext(StepNotice);
  return (
    <section
      id={`step-${id}`}
      data-step-panel={id}
      hidden={!open}
      aria-labelledby={`step-${id}-heading`}
      className="step-panel-in"
    >
      {/* From 1024 px the column scrolls on its own: the heading row stays pinned at its top over
          a fade, which takes no clicks but its Help button's, so content under it stays usable. */}
      <div
        data-step-head
        className="flex items-start justify-between gap-3 lg:pointer-events-none lg:sticky lg:top-0 lg:z-10 lg:bg-linear-to-b lg:from-canvas lg:from-85% lg:to-transparent lg:pb-4"
      >
        <h2 id={`step-${id}-heading`} tabIndex={-1} className={STEP_HEADING}>
          {heading}
        </h2>
        {/* Only the open task's Help is mounted: one dialog layer, so Escape reaches it. */}
        {lab && open ? (
          <TaskHelp
            step={id}
            line={STUCK[lab][id]}
            stuckExtra={stuckExtra}
            cards={cards}
            unlocked={work?.unlocked ?? NOTHING_UNLOCKED}
            deeper={deeper}
          />
        ) : null}
      </div>
      {open && lab ? <TaskStatus lab={lab} step={id} /> : null}
      {open && notice ? <div data-step-notice>{notice}</div> : null}
      {children}
      {offered ? (
        <GuidedAppear>
          <DoNextBar step={id} next={offered} onNextTask={doNext.onNextTask} quiet={doNext.quiet} />
        </GuidedAppear>
      ) : null}
      {after ? <div className="mt-8">{after}</div> : null}
    </section>
  );
}

const NOTHING_UNLOCKED: Unlocked = new Set();

/** What a task is for, in one or two sentences, at the top of its Go deeper. */
export function AboutTask({ text }: { text: string }) {
  return (
    <section aria-label="About this task" data-about-task>
      <h4 className="text-sm font-semibold">About this task</h4>
      <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">{text}</p>
    </section>
  );
}
