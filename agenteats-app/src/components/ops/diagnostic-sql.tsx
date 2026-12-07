import { ExternalLink } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { TERMINAL } from "@/lib/status-tone";
import { DIAGNOSTICS, matchingTopic, type ShownTopic } from "@/lib/workshop/diagnostic-sql";
import { diagnosticTopics } from "@/lib/workshop/diagnostic-bundle";
import { CLI_PREFIX } from "@/lib/workshop/reference";
import { LAB_FOLDER, cliLab, type WeekId } from "@/lib/workshop/week";
import { Coded } from "./coded";
import { LINK } from "./control-styles";
import { CopyButton, LabCommand } from "./lab-flow";

/** One button per query; the arrow keys move between them, as a tab list does. */
function QueryTabs({
  id,
  shown,
  chosen,
  onChoose,
}: {
  id: string;
  shown: readonly ShownTopic[];
  chosen: number;
  onChoose: (index: number) => void;
}) {
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  return (
    <div
      role="tablist"
      aria-label="Queries"
      className="mt-2 flex flex-wrap gap-x-5 border-b border-line"
      onKeyDown={(event) => {
        const step = { ArrowRight: 1, ArrowLeft: -1 }[event.key];
        if (!step) return;
        event.preventDefault();
        const next = (chosen + step + shown.length) % shown.length;
        onChoose(next);
        tabs.current[next]?.focus();
      }}
    >
      {shown.map(({ topic }, index) => (
        <button
          key={topic.name}
          ref={(node) => {
            tabs.current[index] = node;
          }}
          type="button"
          role="tab"
          id={`${id}-tab-${index}`}
          aria-selected={index === chosen}
          aria-controls={`${id}-panel`}
          tabIndex={index === chosen ? 0 : -1}
          data-diagnostic-tab={topic.name}
          onClick={() => onChoose(index)}
          className={`-mb-px min-h-11 border-b-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${index === chosen ? "border-ink text-ink" : "border-transparent text-ink-2 hover:text-ink"}`}
        >
          {topic.name}
        </button>
      ))}
    </div>
  );
}

/** Lab reference's diagnostic SQL: the incident's question, one tab per query with its SQL as
 * `inspect.sql` has it, what to compare in the result and where to read more, then the two
 * read-only ways to run them. A find-box query that a query matches opens its tab. */
export function DiagnosticSql({ lab, query }: { lab: WeekId; query: string }) {
  const id = useId();
  const shown = diagnosticTopics(lab);
  const match = matchingTopic(shown, query);
  // Keyed by lab, so a lab change starts again here: on the query the find box names, else the first.
  const [chosen, setChosen] = useState(() => Math.max(match, 0));
  useEffect(() => {
    if (match >= 0) setChosen(match);
  }, [match]);
  const current = shown[Math.min(chosen, shown.length - 1)];
  const lead = cliLab(lab);
  return (
    <div data-diagnostic-sql={lab}>
      <h3 className="text-base font-semibold">{DIAGNOSTICS[lab].question}</h3>
      {current ? (
        <>
          <QueryTabs id={id} shown={shown} chosen={chosen} onChoose={setChosen} />
          <div
            role="tabpanel"
            id={`${id}-panel`}
            aria-labelledby={`${id}-tab-${chosen}`}
            data-diagnostic-topic={current.topic.name}
            className="mt-3 grid gap-4 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]"
          >
            <div className="min-w-0">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p data-diagnostic-source className="font-mono text-xs text-ink-2">
                  labs/{LAB_FOLDER[lab]}/inspect.sql, line {current.statement.line}
                </p>
                <CopyButton
                  text={current.statement.sql}
                  label="Copy SQL"
                  name={`Copy the ${current.topic.name} query`}
                />
              </div>
              {/* A long line scrolls sideways on a phone, so the block takes keyboard focus. */}
              <pre
                data-diagnostic-statement
                tabIndex={0}
                role="region"
                aria-label={`${current.topic.name} query`}
                className={`mt-2 relative overflow-x-auto whitespace-pre rounded-card p-4 font-mono text-xs leading-relaxed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${TERMINAL.surface}`}
              >
                {current.statement.sql}
              </pre>
            </div>
            <div className="min-w-0">
              <h4 className="text-sm font-semibold">Read the result</h4>
              <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
                <Coded text={current.topic.reading} />
              </p>
              {current.topic.shortcut ? (
                <p data-diagnostic-shortcut className="mt-2 text-sm text-ink-2">
                  To run it again, type <code>:{current.topic.shortcut}</code> in{" "}
                  <code>psql {lead}</code>.
                </p>
              ) : null}
              <a
                href={current.topic.doc.url}
                target="_blank"
                rel="noreferrer"
                className={`${LINK} mt-1`}
              >
                {current.topic.doc.title} <ExternalLink size={16} aria-hidden />
              </a>
            </div>
          </div>
        </>
      ) : (
        <p role="status" className="mt-2 text-sm text-ink-2">
          This lab&apos;s queries could not be read. Open{" "}
          <code>labs/{LAB_FOLDER[lab]}/inspect.sql</code> in Code Editor.
        </p>
      )}
      <h3 className="mt-6 text-base font-semibold">Run them in Code Editor</h3>
      <p className="mt-1 max-w-[75ch] text-sm text-ink-2">
        Open a terminal in Code Editor; it starts in <code>/workshop</code>. These queries only
        read. Both commands refuse to start while a comparison runs. A read-only session you
        opened earlier stays connected, so type <code>\q</code> in it before you start a
        comparison, or the agent reads your session too.
      </p>
      <p className="mt-3 text-sm text-ink-2">
        Run every query in <code>inspect.sql</code> once, for your current run:
      </p>
      <LabCommand
        command={`${CLI_PREFIX} psql ${lead} --inspect`}
        label="Copy the inspect command"
      />
      <p className="mt-4 text-sm text-ink-2">
        Or open the lab&apos;s read-only session: type <code>:help</code> to list its queries, paste
        a copied one, or add <code>\watch 5</code> after one to repeat it every 5 seconds.
      </p>
      <LabCommand command={`${CLI_PREFIX} psql ${lead}`} label="Copy the psql command" />
    </div>
  );
}
