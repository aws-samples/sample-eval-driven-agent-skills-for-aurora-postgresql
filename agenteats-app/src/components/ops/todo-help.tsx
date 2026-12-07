import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { TONE } from "@/lib/status-tone";
import { linkRunbookMentions, requestRunbook } from "@/lib/workshop/runbook-open";
import { requestSkillInsert } from "@/lib/workshop/skill-insert";
import { partView, TODO_PARTS } from "@/lib/workshop/todo-help";
import { TODO_HELP_OPEN_EVENT, type TodoHelpOpen } from "@/lib/workshop/todo-help-open";
import type { WeekId } from "@/lib/workshop/week";
import { ACTION, LINK } from "./control-styles";

type Tab = "hints" | "answers";
type HelpState = {
  part: number;
  tab: Tab;
  shown: number[];
  chosen: (string | null)[];
  inserted: boolean[];
};

const TABS: readonly [Tab, string][] = [
  ["hints", "Something to try"],
  ["answers", "Answers"],
];

const SEGMENT =
  "min-h-10 rounded-[9px] px-3 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

/** A hint's text, where "Open labs/<NN>/runbook.md at <Heading>" becomes a button that opens that
 * heading of the runbook in the panel beside the cards, not a file in Code Editor. */
function HintText({ lab, text }: { lab: WeekId; text: string }) {
  return (
    <>
      {linkRunbookMentions(text).map((part, index) =>
        part.heading ? (
          <button
            key={index}
            type="button"
            data-todo-runbook={part.heading}
            className={LINK}
            onClick={() => requestRunbook({ lab, heading: part.heading! })}
          >
            {part.text}
          </button>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </>
  );
}

/** Help with a TODO (the approved prototype): the lab's TODO parts, then Something to try (three
 * hints, each closer than the last) and Answers (four drafts, one the solution). A wrong draft
 * says why and cites the runbook; the solution's text appears only once it is picked, with Insert,
 * which asks the editor to put the section into its unsaved draft. Using help records nothing:
 * no command runs and no journal entry is written. It stays mounted while closed, so picks and
 * revealed hints are kept. */
export function TodoHelp({
  lab,
  open,
  onOpen,
  onClose,
}: {
  lab: WeekId;
  open: boolean;
  /** Opens the help, for a request from a hint in the editor beside it. */
  onOpen: () => void;
  onClose: () => void;
}) {
  const parts = TODO_PARTS[lab];
  const [state, setState] = useState<HelpState>(() => ({
    part: 0,
    tab: "hints",
    shown: parts.map(() => 1),
    chosen: parts.map(() => null),
    inserted: parts.map(() => false),
  }));
  const heading = useRef<HTMLHeadingElement>(null);
  const tabs = useRef<(HTMLButtonElement | null)[]>([]);
  useEffect(() => {
    if (open) heading.current?.focus();
  }, [open]);
  useEffect(() => {
    const onRequest = (event: Event) => {
      const request = (event as CustomEvent<TodoHelpOpen>).detail;
      const index = TODO_PARTS[lab].findIndex((item) => item.section === request?.section);
      if (!request || request.lab !== lab || index < 0) return;
      setState((now) => ({ ...now, part: index, tab: "hints" }));
      onOpen();
    };
    window.addEventListener(TODO_HELP_OPEN_EVENT, onRequest);
    return () => window.removeEventListener(TODO_HELP_OPEN_EVENT, onRequest);
  }, [lab, onOpen]);

  const part = parts[state.part];
  const view = partView(part, state.shown[state.part], state.chosen[state.part]);
  const set = <K extends keyof HelpState>(key: K, value: HelpState[K]) =>
    setState((now) => ({ ...now, [key]: value }));
  const setAt = <T,>(list: T[], value: T) =>
    list.map((item, index) => (index === state.part ? value : item));
  const moveTab = (event: KeyboardEvent) => {
    if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
    event.preventDefault();
    const next = TABS[state.tab === "hints" ? 1 : 0][0];
    set("tab", next);
    tabs.current[TABS.findIndex(([id]) => id === next)]?.focus();
  };
  const verdict = view.verdict;
  const stepOnly = part.tag !== null;
  const cited =
    verdict?.kind === "wrong"
      ? part.wrong.find((draft) => draft.letter === verdict.letter)?.sources[0]?.section
      : undefined;

  return (
    <section
      id="todo-help"
      data-todo-help
      hidden={!open}
      aria-labelledby="todo-help-title"
      className="mt-3 rounded-card bg-tile p-5"
    >
      <div className="flex min-h-11 flex-wrap items-center justify-between gap-3">
        <h3
          id="todo-help-title"
          ref={heading}
          tabIndex={-1}
          className="text-xl font-semibold tracking-tight"
        >
          Help with a TODO
        </h3>
        <button type="button" className={LINK} onClick={onClose} data-todo-help-close>
          Close help
        </button>
      </div>

      {parts.length > 1 ? (
        <div
          role="group"
          aria-label="Section"
          className="mt-3 grid grid-cols-2 gap-1 rounded-[12px] bg-canvas p-1"
        >
          {parts.map((item, index) => (
            <button
              key={item.section}
              type="button"
              data-todo-section={item.section}
              aria-pressed={index === state.part}
              onClick={() => set("part", index)}
              className={`${SEGMENT} ${
                index === state.part ? "bg-raised text-ink" : "text-ink-2 hover:text-ink"
              }`}
            >
              {item.section}
            </button>
          ))}
        </div>
      ) : (
        <p data-todo-scope className="mt-1 max-w-[60ch] text-sm leading-relaxed text-ink-2">
          Your TODO is one step of {part.section}: the list item that starts with{" "}
          <code>[{part.tag}]</code>.
        </p>
      )}

      <div
        role="tablist"
        aria-label="Kind of help"
        onKeyDown={moveTab}
        className="mt-3 flex gap-5 border-b border-line"
      >
        {TABS.map(([id, label], index) => (
          <button
            key={id}
            ref={(node) => {
              tabs.current[index] = node;
            }}
            type="button"
            role="tab"
            id={`todo-help-tab-${id}`}
            aria-selected={state.tab === id}
            aria-controls="todo-help-panel"
            tabIndex={state.tab === id ? 0 : -1}
            data-todo-tab={id}
            onClick={() => set("tab", id)}
            className={`min-h-11 border-b-2 px-0.5 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${
              state.tab === id ? "border-ink text-ink" : "border-transparent text-ink-3"
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      <div
        role="tabpanel"
        id="todo-help-panel"
        aria-labelledby={`todo-help-tab-${state.tab}`}
        className="mt-3 flex flex-col gap-3"
      >
        {state.tab === "hints" ? (
          <>
            <p className="max-w-[60ch] text-sm leading-relaxed text-ink-2">
              One hint at a time, each closer than the last. The third is close enough to write
              from.
            </p>
            <ol className="flex flex-col gap-3">
              {view.hints.map((hint, index) => (
                <li
                  key={hint.label}
                  data-todo-hint={index + 1}
                  className="rounded-[14px] bg-raised p-4"
                >
                  <p className="text-xs font-semibold text-ink-3">{hint.label}</p>
                  <p className="mt-1 max-w-[60ch] text-sm leading-relaxed">
                    <HintText lab={lab} text={hint.text} />
                  </p>
                </li>
              ))}
            </ol>
            {view.moreHints ? (
              <button
                type="button"
                data-todo-more-hint
                className={`${ACTION} self-start`}
                onClick={() => set("shown", setAt(state.shown, state.shown[state.part] + 1))}
              >
                Show a closer hint
              </button>
            ) : (
              <p className="text-sm text-ink-2">
                Still stuck?{" "}
                <button type="button" className={LINK} onClick={() => set("tab", "answers")}>
                  Choose from the answers
                </button>
              </p>
            )}
          </>
        ) : (
          <>
            <p className="max-w-[60ch] text-sm leading-relaxed text-ink-2">
              {stepOnly
                ? "Four drafts of your step. One is the solution; the others each break a rule in the runbook."
                : "Four drafts of this section. One is the solution; the others each break a rule in the runbook."}{" "}
              Choose one to see it in full and whether it holds up.
            </p>
            <div className="grid gap-2">
              {view.options.map((option) => (
                <button
                  key={option.letter}
                  type="button"
                  data-todo-draft={option.letter}
                  aria-pressed={option.selected}
                  onClick={() => set("chosen", setAt(state.chosen, option.letter))}
                  className={`flex min-h-14 items-start gap-3 rounded-[14px] bg-raised px-3.5 py-3 text-left text-sm ring-1 transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus ${
                    option.selected ? "ring-2 ring-ink" : "ring-line-strong hover:ring-ink-2"
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className="inline-flex size-6.5 shrink-0 items-center justify-center rounded-pill bg-tile text-xs font-bold"
                  >
                    {option.letter}
                  </span>
                  <span className="min-w-0">{option.label}</span>
                </button>
              ))}
            </div>

            {verdict?.kind === "wrong" ? (
              <div
                role="status"
                data-todo-verdict="wrong"
                className={`card-result-in flex flex-col gap-2 rounded-[14px] p-4 ${TONE.fail.panel}`}
              >
                <p className={`font-semibold ${TONE.fail.text}`}>
                  Draft {verdict.letter} does not hold up
                </p>
                <p className="max-w-[60ch] text-sm leading-relaxed">{verdict.why}</p>
                <p className="text-xs text-ink-2">
                  Source: runbook, {verdict.sources}
                  {cited ? (
                    <>
                      {" "}
                      <button
                        type="button"
                        data-todo-source={cited}
                        className={LINK}
                        onClick={() => requestRunbook({ lab, heading: cited })}
                      >
                        Open in the runbook
                      </button>
                    </>
                  ) : null}
                </p>
                <details className="rounded-[10px] bg-raised px-3 py-2">
                  <summary className="min-h-7 cursor-pointer text-sm font-semibold">
                    Read draft {verdict.letter}
                  </summary>
                  <pre
                    data-todo-draft-text
                    className="mt-2 whitespace-pre-wrap break-words font-mono text-xs"
                  >
                    {verdict.text}
                  </pre>
                </details>
              </div>
            ) : null}

            {verdict?.kind === "solution" ? (
              <div
                role="status"
                data-todo-verdict="solution"
                className={`card-result-in flex flex-col gap-3 rounded-[14px] p-4 ${TONE.proven.panel}`}
              >
                <p className={`font-semibold ${TONE.proven.text}`}>
                  Draft {verdict.letter} is the solution
                </p>
                <p className="max-w-[60ch] text-sm leading-relaxed">{verdict.why}</p>
                <pre
                  data-todo-solution-text
                  className="whitespace-pre-wrap break-words rounded-[10px] bg-raised px-3 py-2.5 font-mono text-xs"
                >
                  {verdict.text}
                </pre>
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    data-todo-insert
                    className={ACTION}
                    disabled={state.inserted[state.part]}
                    onClick={() => {
                      requestSkillInsert({ lab, section: part.section, text: verdict.insertText });
                      set("inserted", setAt(state.inserted, true));
                    }}
                  >
                    {state.inserted[state.part] ? "Inserted" : `Insert into ${part.section}`}
                  </button>
                  <span data-todo-insert-note className="max-w-[48ch] text-xs text-ink-2">
                    {state.inserted[state.part]
                      ? "Saved to your draft in Your SKILL.md. Save to keep it."
                      : stepOnly
                        ? `Replaces the whole ${part.section} section in the editor, with the solution's other steps. Nothing is saved until you press Save.`
                        : "Replaces this section in the editor. Nothing is saved until you press Save."}
                  </span>
                </div>
                <p className="text-xs text-ink-2">
                  If you use it, Evaluate compares the solution&apos;s steps, not your own.
                </p>
              </div>
            ) : null}
          </>
        )}
      </div>
    </section>
  );
}
