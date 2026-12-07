import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { RUBRIC_PROMPT } from "@/lib/workshop/eval-forms";
import { GLOSSARY } from "@/lib/workshop/glossary";
import { PRIMER_NOTE, PRIMER_PARTS, PRIMERS, type PrimerGrade } from "@/lib/workshop/primer";
import { RUBRIC_CRITERIA } from "@/lib/workshop/skill-comparison";
import { WEEK, WEEK_IDS, type WeekId } from "@/lib/workshop/week";
import { Coded } from "./card-steps";
import { ACTION } from "./control-styles";

const PART_HEAD = "text-sm font-semibold text-ink";
const ANSWER = "mt-2 rounded-sm bg-tile p-3 text-sm leading-relaxed";

function Grade({ grade }: { grade: PrimerGrade }) {
  const tone = grade === "PASS" ? TONE.proven : TONE.fail;
  return <span className={`font-semibold ${tone.text}`}>{grade === "PASS" ? "Pass" : "Fail"}</span>;
}

/** How this lab works, on the lab's own incident (`primer.ts`), one part at a time: the agent
 * without any skill, the scaffold the lab gives you, the agent with it, then what you write and
 * why. It opens over the page like the scenario card, so nothing under it moves; Escape or
 * Close dismisses it. Every glossary term is listed at its foot. */
export function LabPrimer({ id, onClose }: { id: WeekId; onClose: () => void }) {
  const incident = WEEK[WEEK_IDS.indexOf(id)];
  const primer = PRIMERS[id];
  const [shown, setShown] = useState(1);
  const latest = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", close);
    return () => document.removeEventListener("keydown", close);
  }, [onClose]);
  useEffect(() => {
    if (shown > 1) latest.current?.focus();
  }, [shown]);
  const label = (check: string) =>
    RUBRIC_CRITERIA[id].find((criterion) => criterion.id === check)?.title ?? check;
  const head = (index: number) => (
    <h3
      ref={index === shown - 1 ? latest : undefined}
      tabIndex={-1}
      className={PART_HEAD}
      data-primer-part={index + 1}
    >
      {index + 1}. {PRIMER_PARTS[index]}
    </h3>
  );
  return (
    <section
      id={`lab-primer-${id}`}
      aria-label={`How ${incident.title} works`}
      className="absolute inset-x-0 top-full z-30 mt-2 max-h-[min(80vh,46rem)] overflow-y-auto rounded-card bg-raised p-4 shadow-lift ring-1 ring-line sm:left-auto sm:w-[min(80ch,100%)] lg:p-5"
      data-lab-primer={id}
    >
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold">How this lab works, on its own incident</h2>
          <p className="mt-1 text-sm leading-relaxed text-ink-2">
            <span className="font-semibold text-ink">{incident.scenario_card.customer}</span>{" "}
            {incident.scenario_card.symptom} What should we do?
          </p>
        </div>
        <button
          type="button"
          className="-mt-1 inline-flex size-11 shrink-0 items-center justify-center rounded-pill text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          aria-label="Close How it works"
          onClick={onClose}
        >
          <X size={18} aria-hidden="true" />
        </button>
      </div>
      <div className="mt-4 space-y-5 text-sm leading-relaxed">
        <section>
          {head(0)}
          <p className="mt-1 text-ink-2">
            The agent investigates the live incident with no SKILL.md.
          </p>
          <blockquote className={ANSWER}>{primer.baseline}</blockquote>
          <ul className="mt-2 space-y-1">
            {primer.checks.map((check) => (
              <li key={check.id}>
                <Grade grade={check.without.grade} /> {label(check.id)}: “{check.without.quote}”
              </li>
            ))}
          </ul>
        </section>
        {shown >= 2 ? (
          <section>
            {head(1)}
            <p className="mt-1 text-ink-2">
              Already written in your SKILL.md, from the runbook. These lines, quoted exactly:
            </p>
            {primer.scaffold.map((part) => (
              <div key={part.section} className="mt-2">
                <p className="font-semibold">{part.section}</p>
                <ul className="mt-1 list-disc space-y-1 pl-5 font-mono text-xs leading-relaxed">
                  {part.lines.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
            ))}
          </section>
        ) : null}
        {shown >= 3 ? (
          <section>
            {head(2)}
            <p className="mt-1 text-ink-2">The same agent, reading the scaffold first.</p>
            <blockquote className={ANSWER}>{primer.withScaffold}</blockquote>
            <ul className="mt-2 space-y-1">
              {primer.checks.map((check) => (
                <li key={check.id}>
                  <Grade grade={check.without.grade} /> → <Grade grade={check.scaffold.grade} />{" "}
                  {label(check.id)}: “{check.scaffold.quote}”
                </li>
              ))}
            </ul>
          </section>
        ) : null}
        {shown >= 4 ? (
          <section>
            {head(3)}
            <p className="mt-1">
              <span className="font-semibold">You write {primer.yours.part}.</span>{" "}
              {primer.yours.why}
            </p>
            <p className="mt-2">
              The facts are in the runbook's {primer.yours.runbook.join(" and ")}: select Runbook,
              one of the editor's views, to read them. Then you write one rubric line, answering:{" "}
              <span className="font-semibold">{RUBRIC_PROMPT[id]}</span>
            </p>
            <p className="mt-2">
              In 3 Evaluate you run it for real: the agent without any skill against your finished
              SKILL.md, on your live incident, graded on all seven checks by two reviewers.
            </p>
          </section>
        ) : null}
        <div className="flex flex-wrap items-center gap-3">
          {shown < PRIMER_PARTS.length ? (
            <button type="button" className={ACTION} onClick={() => setShown(shown + 1)}>
              Next: {PRIMER_PARTS[shown]}
            </button>
          ) : (
            <button type="button" className={ACTION} onClick={onClose}>
              Close and start
            </button>
          )}
        </div>
        <p className="text-xs text-ink-2">{PRIMER_NOTE}</p>
        <details className="border-t border-line pt-2">
          <summary className="min-h-11 cursor-pointer py-2 font-semibold">
            Words this lab uses
          </summary>
          <dl className="mt-1 grid gap-x-6 gap-y-2 sm:grid-cols-2">
            {GLOSSARY.map((entry) => (
              <div key={entry.term}>
                <dt className="font-semibold">{entry.term}</dt>
                <dd className="text-ink-2">
                  <Coded text={entry.text} />
                </dd>
              </div>
            ))}
          </dl>
        </details>
      </div>
    </section>
  );
}
