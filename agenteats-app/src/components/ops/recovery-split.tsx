import { useState } from "react";
import { Check, X } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import {
  RECOVERY_READS,
  refusedRecoveries,
  requirementStatus,
  SUBMIT_NOTE,
  submitStatus,
  type RequirementStatus,
} from "@/lib/workshop/recovery-reads";
import { firstFileTour } from "@/lib/workshop/file-tour";
import { useOptionalPyEditors } from "@/lib/workshop/py-editors-context";
import type { FileEditor } from "@/lib/workshop/use-file-editor";
import type { WeekId } from "@/lib/workshop/week";
import { PANEL_TOP } from "./control-styles";
import {
  filledTodos,
  RECOVERY_TODOS,
  openTodoMark,
  todosLeftText,
  todosOpen,
} from "@/lib/workshop/recovery-todos";
import { cn } from "@/lib/utils";
import { useCaseData, type CaseData } from "@/lib/workshop/use-check-results";
import { CaseRecord } from "./py-cases";
import { EvaluatorEditor } from "./py-editor-panels";
import { Segmented } from "./request-waterfall";

const PANEL_TITLE = "text-base font-semibold";

function Mark({ status }: { status: RequirementStatus }) {
  if (status === "right")
    return (
      <Check
        size={20}
        strokeWidth={3}
        aria-hidden="true"
        className={`shrink-0 ${TONE.proven.text}`}
      />
    );
  if (status === "wrong")
    return (
      <X size={20} strokeWidth={3} aria-hidden="true" className={`shrink-0 ${TONE.fail.text}`} />
    );
  // Not demonstrated: the ring of a requirement not yet checked, dashed in the warning colour.
  if (status === "unproven")
    return (
      <span
        aria-hidden="true"
        className={`size-5 shrink-0 rounded-full border-2 border-dashed ${TONE.warn.border}`}
      />
    );
  return (
    <span aria-hidden="true" className="size-5 shrink-0 rounded-full ring-1 ring-line-strong" />
  );
}

const SAYS = {
  right: "Your check got this right on the practice cases.",
  wrong: "Your check got a practice case for this wrong.",
  unproven: "Not demonstrated: your check also refused a recovery that should pass.",
};

/** The top half: what the check must find, the evidence it reads, where in evaluator.py it is
 * written, and, once Check my recovery check has run, whether the participant's check got each
 * requirement right. Each refusal opens the practice case that shows one. */
function RequirementList({
  lab,
  data,
  submitted,
  writing,
}: {
  lab: WeekId;
  data: CaseData | null;
  submitted: readonly { case: string; passed: boolean }[] | null;
  /** The TODO being written in the app's editor ("TODO 1"), whose requirement alone shows what it
   * reads; null once none is open or undefined without the editor, when every requirement shows
   * its line. */
  writing: string | null | undefined;
}) {
  const reads = RECOVERY_READS[lab];
  const outcomes = data?.result && !data.stale ? data.result.outcomes : null;
  const refused = refusedRecoveries(outcomes);
  const [shown, setShown] = useState<string | null>(null);
  return (
    <>
      <p className="text-sm leading-relaxed text-ink-2">
        Your check gets a record of the repair and says yes or no. It must say no to a fix that only
        looks done.
        {data?.result && data.stale
          ? " The marks below wait for a check of this evaluator.py."
          : ""}
      </p>
      {refused.length ? (
        <p
          data-recovery-unproven
          className={`mt-2 max-w-[60ch] text-sm font-semibold ${TONE.warn.text}`}
        >
          Not demonstrated yet: your check also said no to{" "}
          {refused.map((name, index) => (
            <span key={name}>
              {index ? ", " : ""}
              <code className="font-mono text-xs">{name}</code>
            </span>
          ))}
          , a repair that should pass. A check that says no to everything gets every refusal right,
          so no mark counts until it says yes there.
        </p>
      ) : null}
      <ul data-tour="recovery-reads" className="mt-3 space-y-2.5">
        {reads.accepts.map((item) => {
          const status = requirementStatus(item.cases, outcomes);
          return (
            <li
              key={item.text}
              data-recovery-read="accepts"
              data-recovery-status={status ?? "none"}
              className="flex items-start gap-3"
            >
              <Mark status={status} />
              <div className="min-w-0">
                <p className="text-sm font-semibold">
                  {item.text}
                  {status ? <span className="sr-only"> {SAYS[status]}</span> : null}
                </p>
                {typeof writing === "string" && item.todo !== writing ? null : (
                  <p
                    title={`From the runbook's ${item.section ?? "Verify recovery"}: ${item.from}`}
                    className="mt-0.5 flex flex-wrap items-center gap-x-1.5 text-xs text-ink-2"
                  >
                    <span>Reads</span>
                    {item.reads.map((field) => (
                      <code key={field} className="font-mono">
                        {field}
                      </code>
                    ))}
                    <span data-recovery-todo>
                      {item.todo ? `, yours to write: ${item.todo}` : ", already in the starter"}
                    </span>
                  </p>
                )}
              </div>
            </li>
          );
        })}
        {reads.rejects.map((item) => {
          const regression = item.suite === "regression";
          const status = regression
            ? submitStatus(item.case, submitted)
            : requirementStatus([item.case], outcomes);
          const open = shown === item.case;
          return (
            <li
              key={item.text}
              data-recovery-read="rejects"
              data-recovery-status={status ?? "none"}
              className="flex items-start gap-3"
            >
              <Mark status={status} />
              <div className="min-w-0 flex-1">
                <p className="text-sm font-semibold">
                  Rejects: {item.text.charAt(0).toLowerCase() + item.text.slice(1)}
                  {status ? <span className="sr-only"> {SAYS[status]}</span> : null}
                </p>
                {regression && status === null ? (
                  <p data-recovery-submit-note className="mt-0.5 text-xs text-ink-2">
                    {SUBMIT_NOTE}: Check my recovery check runs the practice cases only.
                  </p>
                ) : null}
                {data ? (
                  <button
                    type="button"
                    aria-expanded={open}
                    data-reject-open={item.case}
                    className="min-h-8 text-xs font-semibold text-accent-ink underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
                    onClick={() => {
                      setShown(open ? null : item.case);
                      if (!open) data.open(item.case);
                    }}
                  >
                    {open ? "Hide the case" : "Open the case"}{" "}
                    <code className="font-mono text-xs">{item.case}</code>
                  </button>
                ) : null}
                {open && data ? (
                  <CaseRecord name={item.case} opened={data.cases[item.case]} />
                ) : null}
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}

/** Prove recovery's panel views: the recovery check as it reads (its requirements, its marked
 * block as it is now and the practice cases), or evaluator.py to edit by hand. */
type ProveView = "check" | "code";

const PROVE_VIEWS: readonly (readonly [ProveView, string])[] = [
  ["check", "Your recovery check"],
  ["code", "evaluator.py"],
];

/** The marked block as it is now, as the prototype shows it: each TODO still to write in grey,
 * the one the card asks now ringed in ink, and a condition picked but not yet added in the proven
 * wash. */
function LiveBlock({ lab, editor }: { lab: WeekId; editor: FileEditor }) {
  if (editor.status !== "ready" || editor.saved === null) return null;
  const saved = new Set(editor.saved.split("\n"));
  const filled = filledTodos(lab, editor.saved);
  const todos = RECOVERY_TODOS[lab].todos;
  const left = todos.filter((todo) => filled[todo.n] === undefined);
  const asked = todosOpen(lab, editor.saved) ? left[0] : undefined;
  const askedMark = openTodoMark(lab, editor.saved);
  // The lines of a condition picked on the card but not yet added: the only lines washed green.
  const inDraft = filledTodos(lab, editor.draft);
  const picked = todos
    .filter((todo) => inDraft[todo.n] !== undefined && filled[todo.n] === undefined)
    .flatMap((todo) =>
      todo.options[inDraft[todo.n]!].code
        .split("\n")
        .map((code) => code.trim())
        .filter(Boolean),
    );
  return (
    <section aria-label="Your evaluator.py, as it is now" data-recovery-live className="mt-6">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <h3 className="text-sm font-semibold">evaluator.py</h3>
        <span
          data-recovery-left={asked ? left.length : 0}
          className="rounded-pill bg-raised px-3 py-1 text-xs font-semibold text-ink-2"
        >
          {todosLeftText(asked ? left.length : 0)}
        </span>
      </div>
      <div
        tabIndex={0}
        role="group"
        aria-label="The marked block of evaluator.py"
        className="mt-2 space-y-0.5 relative overflow-x-auto rounded-xl bg-raised px-3 py-2.5 font-mono text-xs leading-relaxed focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <p className="text-ink-3"># WORKSHOP START</p>
        {editor.draft.split("\n").map((line, index) => {
          const todo = /#\s*TODO\b/.test(line);
          const now = askedMark !== null && line.includes(`# ${askedMark}`);
          const added =
            !todo &&
            line.trim() !== "" &&
            !saved.has(line) &&
            picked.some((code) => line.trim().endsWith(code));
          return (
            <p
              key={index}
              data-live-line={now ? "current" : added ? "added" : todo ? "todo" : "text"}
              className={cn(
                "-mx-2 whitespace-pre px-2",
                now
                  ? "rounded-sm bg-tile ring-1 ring-ink/20"
                  : added
                    ? `rounded-sm ${TONE.proven.wash}`
                    : todo
                      ? "text-ink-3"
                      : "",
              )}
            >
              {line || "\u00a0"}
            </p>
          );
        })}
        <p className="text-ink-3"># WORKSHOP END</p>
      </div>
    </section>
  );
}

/** The practice cases as chips: grey until a check of this evaluator.py, then green where the
 * check got the case right and red where it did not. */
function PracticeChips({ data }: { data: CaseData | null }) {
  const practice = (data?.entries ?? []).filter((entry) => entry.suite === "practice");
  if (!practice.length) return null;
  const outcomes = data?.result && !data.stale ? data.result.outcomes : null;
  const right = outcomes ? outcomes.filter((row) => row.passed).length : null;
  return (
    <section
      aria-label="Practice cases"
      data-practice-chips
      data-tour="practice-chips"
      className="mt-6"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <h3 className="text-sm font-semibold">Practice cases</h3>
        <span className="text-xs text-ink-2">
          {right === null ? "Not checked yet" : `${right} of ${outcomes!.length} right`}
        </span>
      </div>
      <ul className="mt-2 flex flex-wrap gap-2">
        {practice.map((entry) => {
          const outcome = outcomes?.find((row) => row.case === entry.name);
          const tone = outcome ? (outcome.passed ? TONE.proven : TONE.fail) : null;
          return (
            <li
              key={entry.name}
              data-practice-chip={entry.name}
              data-chip-result={outcome ? (outcome.passed ? "right" : "wrong") : "unchecked"}
              className="inline-flex min-h-8 items-center gap-2 rounded-pill bg-raised px-3 font-mono text-xs"
            >
              <span
                aria-hidden="true"
                className={`size-2 shrink-0 rounded-full ${tone ? tone.mark : "bg-line-strong"}`}
              />
              {entry.name}
              {outcome ? (
                <span className="sr-only">{outcome.passed ? ": right" : ": wrong"}</span>
              ) : null}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

/**
 * Prove recovery's left panel, as the prototype has it. Your recovery check shows what the check
 * must find (each requirement with the evidence it reads and, once Check my recovery check has
 * run, whether the check got it right), the marked block of evaluator.py as it is now while the
 * card on the right fills its TODOs, and the practice cases. evaluator.py is the editor, with the
 * practice cases' records, the check's verdicts and hints, and Save. The switch is the title row;
 * both views stay mounted, so a draft or an opened case is kept.
 */
export function ProveSplit({
  lab,
  submitted = null,
}: {
  lab: WeekId;
  /** The cases the Submit report tested for the evaluator.py saved now, or null. */
  submitted?: readonly { case: string; passed: boolean }[] | null;
}) {
  const editors = useOptionalPyEditors();
  return editors ? (
    <WithEditor lab={lab} editor={editors.evaluator} submitted={submitted} />
  ) : (
    <Frame lab={lab} editor={null} data={null} submitted={submitted} />
  );
}

/** Holds the one read of the check's result and of the opened cases that both views share. */
function WithEditor({
  lab,
  editor,
  submitted,
}: {
  lab: WeekId;
  editor: FileEditor;
  submitted: readonly { case: string; passed: boolean }[] | null;
}) {
  const data = useCaseData(lab, editor);
  return <Frame lab={lab} editor={editor} data={data} submitted={submitted} />;
}

function Frame({
  lab,
  editor,
  data,
  submitted,
}: {
  lab: WeekId;
  editor: FileEditor | null;
  data: CaseData | null;
  submitted: readonly { case: string; passed: boolean }[] | null;
}) {
  const [view, setView] = useState<ProveView>("code");
  // evaluator.py's short tour opens the first time the file does.
  const choose = (next: ProveView) => {
    setView(next);
    if (next === "code") firstFileTour(lab, "evaluator");
  };
  return (
    <div
      data-task-panel="prove"
      data-prove-split
      data-tour="recovery-panel"
      data-prove-view={view}
      className="flex min-h-0 flex-1 flex-col gap-3"
    >
      <div className={PANEL_TOP}>
        <h2 id="recovery-reads-title" className={editor ? "sr-only" : PANEL_TITLE}>
          Your recovery check
        </h2>
        {editor ? (
          <span data-prove-switch>
            <Segmented label="Show" options={PROVE_VIEWS} value={view} onChange={choose} flush />
          </span>
        ) : null}
      </div>
      <section
        id="recovery-reads-body"
        aria-labelledby="recovery-reads-title"
        hidden={view !== "check"}
        className="min-h-0 flex-1 relative overflow-y-auto rounded-card bg-tile p-5"
      >
        <RequirementList
          lab={lab}
          data={data}
          submitted={submitted}
          writing={editor ? openTodoMark(lab, editor.saved) : undefined}
        />
        {editor ? <LiveBlock lab={lab} editor={editor} /> : null}
        <PracticeChips data={data} />
        {editor ? (
          <button
            type="button"
            data-recovery-edit
            className="mt-4 min-h-9 text-sm font-semibold text-accent-ink underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
            onClick={() => choose("code")}
          >
            Edit text
          </button>
        ) : null}
      </section>
      {editor ? (
        <div
          data-prove-code
          className={`min-h-0 flex-1 flex-col ${view === "code" ? "flex" : "hidden"}`}
        >
          <EvaluatorEditor lab={lab} editor={editor} data={data!} />
        </div>
      ) : null}
    </div>
  );
}
