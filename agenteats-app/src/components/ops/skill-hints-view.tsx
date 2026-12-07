import { useEffect, useRef, useState, type RefObject } from "react";
import { TERMINAL, TONE } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import { requestRunbook } from "@/lib/workshop/runbook-open";
import type { Hint } from "@/lib/workshop/skill-hints";
import { requestTodoHelp } from "@/lib/workshop/todo-help-open";
import type { WeekId } from "@/lib/workshop/week";

/** A hint's links sit on the editor's dark surface, so they take its own text colour and an
 * underline rather than the page's link colour. */
const HINT_LINK =
  "min-h-7 text-xs font-semibold text-inverse-ink underline underline-offset-4 hover:no-underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

/** One hint: what is missing, a link that opens the runbook at the heading that covers it and,
 * for a section the help covers, a button that opens the help with a TODO at that section. */
export function HintLine({
  lab,
  section,
  hint,
  help,
}: {
  lab: WeekId;
  section: string | null;
  hint: Hint;
  help: boolean;
}) {
  const fix = hint.kind === "fix";
  return (
    <li
      data-skill-hint={hint.id}
      data-hint-kind={hint.kind}
      className="flex flex-col gap-1 rounded-xl bg-inverse-ink/10 px-3 py-2"
    >
      <p className={`text-xs ${fix ? TERMINAL.fail : TERMINAL.policy}`}>
        <span className="font-semibold">{fix ? "Fix: " : "Tip: "}</span>
        {hint.text}
      </p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
        {hint.runbook ? (
          <button
            type="button"
            data-hint-runbook={hint.runbook}
            className={HINT_LINK}
            onClick={() => requestRunbook({ lab, heading: hint.runbook! })}
          >
            Runbook: {hint.runbook}
          </button>
        ) : null}
        {help && section ? (
          <button
            type="button"
            data-hint-help
            className={HINT_LINK}
            onClick={() => requestTodoHelp({ lab, section })}
          >
            Show me a hint
          </button>
        ) : null}
      </div>
    </li>
  );
}

/** A section's hints: the fixes listed, the tips folded under their count. */
export function HintList({
  lab,
  section,
  hints,
  help,
}: {
  lab: WeekId;
  section: string | null;
  hints: readonly Hint[];
  help: boolean;
}) {
  if (!hints.length) return null;
  const fixes = hints.filter((item) => item.kind === "fix");
  const tips = hints.filter((item) => item.kind === "tip");
  const line = (hint: Hint) => (
    <HintLine key={hint.id} lab={lab} section={section} hint={hint} help={help} />
  );
  return (
    <div data-skill-hints className="flex flex-col gap-2">
      {fixes.length ? (
        <ul aria-label="Fixes" className="flex flex-col gap-2">
          {fixes.map(line)}
        </ul>
      ) : null}
      {tips.length ? (
        <details data-skill-tips className={`text-xs ${TERMINAL.muted}`}>
          <summary className="min-h-8 cursor-pointer font-semibold">
            {tips.length} {tips.length === 1 ? "tip" : "tips"} to make it stronger
          </summary>
          <ul aria-label="Tips" className="mt-2 flex flex-col gap-2">
            {tips.map(line)}
          </ul>
        </details>
      ) : null}
    </div>
  );
}

export type DraftState = "fix" | "checking" | "ready";

/** How recently the participant must have typed for a changed result to be announced: the live
 * lint answers about 800 ms after typing stops, plus the host's reply. */
const TYPED_WINDOW_MS = 5_000;

/** The line above the sections: how many things to fix, still checking, or Ready to check. The
 * line itself is not a live region: a hidden status announces a settled result only when it
 * changes within a few seconds of the participant typing, never "Checking your draft…" and never
 * the result a loaded, inserted or taken file brings, so a load is announced once, by its loader. */
export function DraftStatus({
  state,
  fixes,
  unavailable,
  typedAt,
}: {
  state: DraftState;
  fixes: number;
  unavailable: boolean;
  typedAt: RefObject<number>;
}) {
  const text =
    state === "fix"
      ? `${fixes} ${fixes === 1 ? "thing" : "things"} to fix first`
      : state === "checking"
        ? "Checking your draft…"
        : "Ready to check";
  const note =
    state === "ready"
      ? [
          unavailable ? "Live lint is unavailable; only the editor's own checks ran." : null,
          "Check my skill runs the real lint.",
        ]
          .filter(Boolean)
          .join(" ")
      : state === "fix"
        ? "Hints while you type; Check my skill decides."
        : null;
  const settled = state === "checking" ? null : note ? `${text} ${note}` : text;
  const shown = useRef<string | null>(null);
  const [spoken, setSpoken] = useState("");
  useEffect(() => {
    if (settled === null || settled === shown.current) return;
    const typed = Date.now() - (typedAt.current ?? 0) < TYPED_WINDOW_MS;
    shown.current = settled;
    if (typed) setSpoken(settled);
  }, [settled, typedAt]);
  return (
    <div
      data-skill-ready={state}
      className={`flex items-start gap-2.5 rounded-xl px-4 py-2 text-sm ${state === "fix" ? `${TONE.warn.panel} text-ink` : "bg-raised text-ink"}`}
    >
      {state === "fix" ? <WarnMark /> : null}
      <p>
        <span className="font-semibold">{text}</span>
        {note ? <span className="text-ink-2"> {note}</span> : null}
      </p>
      <span role="status" data-skill-ready-spoken className="sr-only">
        {spoken}
      </span>
    </div>
  );
}
