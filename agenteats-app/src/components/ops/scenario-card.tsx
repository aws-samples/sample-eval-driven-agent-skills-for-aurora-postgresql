import { useEffect, type ReactNode } from "react";
import { ChevronDown, X } from "lucide-react";
import { DAY, WEEK, WEEK_IDS, type WeekId } from "@/lib/workshop/week";
import { richSegments } from "@/lib/workshop/workspace-files";

/** Card text with its `code` spans set as code; a span wraps at its own spaces and breaks
 * inside a word only when the word cannot fit a line. */
const Text = ({ text }: { text: string }) => (
  <>
    {richSegments(text).map((part, index) =>
      part.kind === "code" ? (
        <code key={index} className="break-words">
          {part.text}
        </code>
      ) : (
        <span key={index}>{part.text}</span>
      ),
    )}
  </>
);

/** Where this lab sits in the week, short enough to share the title's row at large text
 * sizes; it opens the card, which holds the day and time box. */
export function ScenarioCardToggle({
  id,
  open,
  onToggle,
}: {
  id: WeekId;
  open: boolean;
  onToggle: () => void;
}) {
  const index = WEEK_IDS.indexOf(id);
  return (
    <button
      type="button"
      className="inline-flex min-h-11 shrink-0 items-center gap-2 rounded-pill px-2 text-sm text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      aria-expanded={open}
      aria-controls={`scenario-card-${id}`}
      onClick={onToggle}
      data-scenario-card-toggle={id}
    >
      <span className="font-semibold text-ink">
        Lab {index + 1} of {WEEK_IDS.length}
        <span className="sr-only">,</span>
      </span>
      Scenario card
      <ChevronDown
        size={16}
        aria-hidden="true"
        className={`transition-transform motion-reduce:transition-none ${open ? "rotate-180" : ""}`}
      />
    </button>
  );
}

const HEADING = "text-sm font-semibold text-ink";

/** One titled part of the card; its heading names the list or paragraph beneath it. */
function Part({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={id}>
      <h3 id={id} className={HEADING}>
        {title}
      </h3>
      <div className="mt-1 text-ink-2">{children}</div>
    </section>
  );
}

/** The lab's scenario card from `scenarios.json`: who is hurt and what they see, what is going
 * on, the tempting fix, your path through the six tasks, when it is done, and a meta row for the
 * time box, blast radius and what carries over. It opens over the page, so the map and the step
 * column never move; Escape or Close dismisses it. Two columns from 1024 px, one below. */
export function ScenarioCard({ id, onClose }: { id: WeekId; onClose: () => void }) {
  const incident = WEEK[WEEK_IDS.indexOf(id)];
  const card = incident.scenario_card;
  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [onClose]);
  const key = (part: string) => `scenario-card-${id}-${part}`;
  return (
    <section
      id={`scenario-card-${id}`}
      aria-label={`${incident.title} scenario card`}
      className="absolute inset-x-0 top-full z-30 mt-2 max-h-[min(80vh,44rem)] overflow-y-auto rounded-card bg-raised p-4 shadow-lift ring-1 ring-line sm:left-auto sm:w-[min(80ch,100%)] lg:w-[min(64rem,100%)] lg:p-5"
      data-scenario-card={id}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">Scenario card</h2>
          <p className="mt-1 text-sm font-semibold text-ink">
            <Text text={card.customer} />
          </p>
          <p className="mt-0.5 text-sm leading-relaxed text-ink-2">
            <Text text={card.symptom} />
          </p>
        </div>
        <button
          type="button"
          className="-mt-1 inline-flex size-11 shrink-0 items-center justify-center rounded-pill text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          aria-label="Close the scenario card"
          onClick={onClose}
        >
          <X size={18} aria-hidden="true" />
        </button>
      </div>
      <div className="mt-4 grid gap-4 text-sm leading-relaxed lg:grid-cols-2 lg:gap-x-8">
        <div className="space-y-4">
          <Part id={key("going-on")} title="What's going on">
            <ul className="list-disc space-y-1 pl-5">
              {card.whats_going_on.map((sentence) => (
                <li key={sentence}>
                  <Text text={sentence} />
                </li>
              ))}
            </ul>
          </Part>
          <Part id={key("tempting-fix")} title="The tempting fix">
            <p>
              <Text text={card.tempting_fix} />
            </p>
          </Part>
        </div>
        <div className="space-y-4">
          <Part id={key("path")} title="Your path">
            <ol className="space-y-1">
              {card.path.map((step, index) => (
                <li key={step.task} className="flex gap-2">
                  <span className="tabular w-4 shrink-0 text-ink" aria-hidden="true">
                    {index + 1}
                  </span>
                  <span>
                    <span className="font-medium text-ink">{step.task}.</span>{" "}
                    <Text text={step.action} />
                  </span>
                </li>
              ))}
            </ol>
          </Part>
          <Part id={key("done-when")} title="Done when">
            <ul className="list-disc space-y-1 pl-5">
              {card.done_when.map((condition) => (
                <li key={condition}>
                  <Text text={condition} />
                </li>
              ))}
            </ul>
          </Part>
        </div>
      </div>
      <dl className="mt-4 grid gap-3 border-t border-line pt-3 text-sm leading-relaxed sm:grid-cols-3 sm:gap-x-6">
        <div>
          <dt className={HEADING}>Time box</dt>
          <dd className="tabular mt-0.5 text-ink-2">
            {card.time_box_minutes} minutes, {DAY[id]}
          </dd>
        </div>
        <div>
          <dt className={HEADING}>Blast radius</dt>
          <dd className="mt-0.5 text-ink-2">
            <span className="font-medium text-ink">
              <Text text={card.blast_radius} />
            </span>{" "}
            <Text text={card.blast_radius_detail} />
          </dd>
        </div>
        <div>
          <dt className={HEADING}>Carries over</dt>
          <dd className="mt-0.5 text-ink-2">
            <Text text={card.carries_over} />
          </dd>
        </div>
      </dl>
    </section>
  );
}
