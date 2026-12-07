import { useRef, useState } from "react";
import { Download, X } from "lucide-react";
import { downloadJson } from "@/lib/browser-files";
import { TERMINAL } from "@/lib/status-tone";
import {
  JOURNAL_FILTERS,
  journalEntries,
  journalNotes,
  POLICY_LOCAL,
  type JournalFilter,
} from "@/lib/workshop/journal-view";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { useModal } from "@/lib/workshop/use-modal";
import type { WeekId } from "@/lib/workshop/week";
import { ACTION } from "./control-styles";
import { Segmented } from "./request-waterfall";
import { TermLines } from "./run-trace";

/** The run journal (design 4.4): every command of this lab, oldest first, in the terminal
 * palette, filtered by All, Commands, Files or Policy, and saved as `journal.json`. It opens
 * over the page from the trace; Escape or Close returns focus to the page. */
export function RunJournal({ lab }: { lab: WeekId }) {
  const work = useLabWork();
  const dialog = useRef<HTMLDialogElement>(null);
  const [filter, setFilter] = useState<JournalFilter>("all");
  useModal(dialog, work.panel === "journal");
  const notes = journalNotes(work.journal.length, work.journalOmitted, work.journalUnreadable);
  const entries = journalEntries(lab, work.journal, filter, work.orders);
  return (
    <dialog
      ref={dialog}
      data-run-journal
      aria-label="Run journal"
      onClose={() => work.openPanel(null)}
      className="m-auto w-[min(72rem,calc(100vw-2rem))] rounded-card bg-raised p-5 text-ink backdrop:bg-ink/40"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Run journal</h2>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            className={ACTION}
            onClick={() =>
              downloadJson("journal.json", {
                lab,
                records: work.journal,
                omitted: work.journalOmitted,
                unreadable: work.journalUnreadable,
              })
            }
          >
            <Download size={16} aria-hidden="true" /> Download journal
          </button>
          <button
            type="button"
            className={ACTION}
            aria-label="Close the run journal"
            onClick={() => work.openPanel(null)}
          >
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      </div>
      <p className="mt-2 max-w-[72ch] text-sm text-ink-2">
        Every button and terminal command of this lab: what it returned, the files it wrote and any
        Policy decision. Times are UTC. The journal reads the records; it never reruns anything.
      </p>
      {notes.map((note) => (
        <p key={note} data-journal-note className="mt-2 max-w-[72ch] text-sm text-ink-2">
          {note}
        </p>
      ))}
      <div className="mt-3">
        <Segmented label="Show" options={JOURNAL_FILTERS} value={filter} onChange={setFilter} />
      </div>
      {filter === "policy" && lab === "midweek" ? (
        <p data-policy-local className="mt-3 max-w-[72ch] text-sm text-ink-2">
          {POLICY_LOCAL}
        </p>
      ) : null}
      <div
        role="log"
        aria-label="Run journal entries"
        tabIndex={0}
        className={`mt-3 max-h-[60vh] relative overflow-y-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus rounded-card p-4 font-mono text-xs leading-relaxed ${TERMINAL.surface}`}
      >
        {entries.length ? (
          entries.map(({ record, lines }) => (
            <div key={record.name} className="mb-2">
              <TermLines lines={lines} />
            </div>
          ))
        ) : (
          <p className={TERMINAL.muted}>Nothing recorded for this filter yet.</p>
        )}
      </div>
    </dialog>
  );
}
