import { commandArgv, findCard } from "@/lib/workshop/lab-cards";
import { useGuidedEta, useGuidedView } from "@/lib/workshop/guided-context";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { recordForRun } from "@/lib/workshop/lab-records";
import { countLine, trackLine } from "@/lib/workshop/progress-tracker";
import { repairMark, repairSteps, repairUsual, type RepairMark } from "@/lib/workshop/repair-order";
import type { Backlog } from "@/lib/workshop/use-backlog";
import type { WeekId } from "@/lib/workshop/week";
import { TONE } from "@/lib/status-tone";
import { cn } from "@/lib/utils";

const MARKS: Record<RepairMark, { word: string; dot: string }> = {
  done: { word: "Done", dot: TONE.proven.mark },
  next: { word: "Next", dot: "bg-ink motion-safe:animate-pulse" },
  later: { word: "Not yet", dot: "bg-line-strong" },
};

/** The repair card that lets Sunday's orders through to the kitchen again. */
const DRAINS = "repair-consumer";

/** How many of Sunday's orders still have no kitchen ticket, and how soon the kitchen catches up
 * at the rate it is going now, with a bar of the tickets against the orders. */
function BacklogLine({ backlog }: { backlog: Backlog }) {
  const line = countLine(backlog.ticketed, backlog.committed, backlog.perSecond, "orders");
  return (
    <span data-repair-backlog className="mt-1 block text-xs text-ink-2">
      <span className="tabular block">{line.text}</span>
      {line.fill < 1 ? (
        <span
          aria-hidden="true"
          className="mt-1 block h-0.5 max-w-sm overflow-hidden rounded-pill bg-line"
        >
          <span
            className="live-fill block h-full rounded-pill transition-[width] duration-1000 ease-linear motion-reduce:transition-none"
            style={{ width: `${line.fill * 100}%` }}
          />
        </span>
      ) : null}
    </span>
  );
}

function Row({
  lab,
  index,
  cardId,
  tags,
  runId,
  backlog,
}: {
  lab: WeekId;
  index: number;
  cardId: string;
  tags: readonly string[];
  runId: string | null;
  backlog: Backlog | null;
}) {
  const mark = repairMark(useGuidedView(cardId));
  const { journal } = useLabWork();
  const { word, dot } = MARKS[mark];
  const card = findCard(lab, cardId);
  const title = card?.title ?? cardId;
  const record = card ? recordForRun(journal, commandArgv(card), runId) : null;
  // How long its command took on this run, or how long it usually takes before it runs; neither
  // reads the clock.
  const time = trackLine(
    record && mark === "done"
      ? { state: "done", startedAt: record.started_at, finishedAt: record.finished_at }
      : { state: "waiting", usual: repairUsual(lab, cardId) },
    0,
  ).time;
  return (
    <li
      data-repair-step={cardId}
      data-repair-mark={mark}
      aria-current={mark === "next" ? "step" : undefined}
      className="flex items-start gap-3 py-2"
    >
      <span aria-hidden className={cn("mt-1.5 size-2.5 shrink-0 rounded-full", dot)} />
      <span className="min-w-0 flex-1">
        <span className="block text-sm font-semibold text-ink">
          {index + 1}. {title}
        </span>
        {tags.length > 0 ? (
          <span className="block break-words font-mono text-xs text-ink-2">
            {tags.map((tag) => `[${tag}]`).join(" ")}
          </span>
        ) : null}
        {cardId === DRAINS && backlog && backlog.committed > 0 ? (
          <BacklogLine backlog={backlog} />
        ) : null}
      </span>
      <span className="flex shrink-0 flex-col items-end text-xs text-ink-2">
        <span>{word}</span>
        {time ? (
          <span data-repair-time className="tabular">
            {time}
          </span>
        ) : null}
      </span>
    </li>
  );
}

/** The repair order as numbered steps. Each names the card to press and the Execution sequence
 * tag it carries out, with a dot that follows the card's own state in the guided plan, and how
 * long its command took on this run (or usually takes). Sunday's consumer repair also counts the
 * orders still without a kitchen ticket, which Try order again and Finish wait behind. */
export function RepairOrder({
  lab,
  runId,
  backlog,
}: {
  lab: WeekId;
  runId: string | null;
  backlog: Backlog | null;
}) {
  const eta = useGuidedEta();
  return (
    <section
      aria-labelledby="repair-order-heading"
      data-tour="repair-order"
      className="mt-6 rounded-card bg-tile p-4"
    >
      <h3 id="repair-order-heading" className="text-sm font-semibold">
        Your repair order
      </h3>
      <p className="mt-1 text-xs text-ink-2">
        {eta
          ? "This run's blocker is the ETA recompute, so the permitted termination replaces the owner's checkpoint. The other steps are your skill's Execution sequence, now for real."
          : "The steps of your skill's Execution sequence, now for real, in this order."}
      </p>
      <ol className="mt-2 divide-y divide-line" aria-label="Repair order">
        {repairSteps(lab, eta).map((step, index) => (
          <Row
            key={step.card}
            lab={lab}
            index={index}
            cardId={step.card}
            tags={step.tags}
            runId={runId}
            backlog={backlog}
          />
        ))}
      </ol>
    </section>
  );
}
