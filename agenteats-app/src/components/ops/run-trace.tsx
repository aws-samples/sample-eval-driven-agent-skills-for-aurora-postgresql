import { TERMINAL } from "@/lib/status-tone";
import { sourcePointers } from "@/lib/workshop/comparison-pointers";
import { journalEntries, TRACE_LENGTH, type TermLine } from "@/lib/workshop/journal-view";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import type { WeekId } from "@/lib/workshop/week";
import { ACTION } from "./control-styles";
import { CopyButton } from "./lab-flow";

/** Terminal lines in the palette, each part in its kind's colour. */
export function TermLines({ lines }: { lines: TermLine[] }) {
  return (
    <>
      {lines.map((line, index) => (
        <p key={index} className="whitespace-pre-wrap break-words">
          {line.map((part, at) => (
            <span key={at} className={TERMINAL[part.kind]}>
              {part.text}
            </span>
          ))}
        </p>
      ))}
    </>
  );
}

/** The newest commands of this lab as the terminal printed them, with the ways out: the run
 * journal, the grader playground once the first check opened it (Midweek), both answers once a
 * comparison is in, and `watch` for Code Editor's terminal. It sits at the foot of the task
 * column, so the map keeps its height. */
export function RunTrace({ lab, answers }: { lab: WeekId; answers: boolean }) {
  const work = useLabWork();
  const recent = journalEntries(lab, work.journal.slice(-TRACE_LENGTH), "commands", work.orders);
  const playground = lab === "midweek" && work.unlocked.has("after_first_calibration");
  return (
    <section aria-label="What you ran" data-run-trace className="mt-3">
      <div className={`rounded-card p-4 font-mono text-xs leading-relaxed ${TERMINAL.surface}`}>
        <p className={TERMINAL.section}>What you ran</p>
        {recent.length ? (
          recent.map(({ record, lines }) => (
            <div key={record.name} data-record={record.name} tabIndex={-1} className="rounded-sm">
              <TermLines lines={lines.slice(1)} />
            </div>
          ))
        ) : (
          <p className={TERMINAL.muted}>
            Every button you press appears here with the command it ran.
          </p>
        )}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
        <button
          type="button"
          data-open="journal"
          className={ACTION}
          onClick={() => work.openPanel("journal")}
        >
          Open run journal
        </button>
        {playground ? (
          <button
            type="button"
            data-open="grader"
            className={ACTION}
            onClick={() => work.openPanel("grader")}
          >
            Open the grader playground
          </button>
        ) : null}
        {answers ? (
          <button
            type="button"
            data-open="answers"
            className={ACTION}
            onClick={() => work.openPanel("answers")}
          >
            Read both answers side by side
          </button>
        ) : null}
        <CopyButton
          text={sourcePointers(lab).watch.command}
          label="Copy watch command"
          name="Copy the watch command for Code Editor's terminal"
        />
      </div>
    </section>
  );
}
