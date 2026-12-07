import { useState, type ReactNode } from "react";
import { CircleAlert, ClipboardCopy } from "lucide-react";
import { useLabReports } from "@/lib/workshop/use-lab-reports";
import type { useLiveReceipt } from "@/lib/workshop/use-live-receipt";
import { REPORT_LIMIT } from "@/lib/workshop/participant-report";
import { labResults, recoveryCheckAnswer, type LabReports } from "@/lib/workshop/lab-reports";
import { failedChecks } from "@/lib/workshop/live-receipt";
import { TONE, toneText } from "@/lib/status-tone";
import { PEOPLE } from "@/lib/workshop/people";
import { cliLab, type WeekId } from "@/lib/workshop/week";
import type { LoaderMessage } from "@/lib/workshop/workspace-files";
import type { SkillState } from "@/lib/workshop/use-loaded-skill";
import { LAB_CLI, LAB_TAKEAWAY } from "@/lib/workshop/lab-flow";
import { ACTION, CARD_SECTION } from "./control-styles";
import { LoaderNote, RichText } from "./workspace-loader";
import { copyToClipboard } from "@/lib/browser-files";

/** Copies `text` and says so politely: "Copied", or how to copy it by hand. `name` is the
 * button's full name when its visible label is short. */
export function CopyButton({
  text,
  label,
  name,
  className = "",
}: {
  text: string;
  label: string;
  name?: string;
  className?: string;
}) {
  const [message, setMessage] = useState("");
  return (
    <span className={`inline-flex flex-wrap items-center gap-x-3 ${className}`}>
      <button
        type="button"
        aria-label={name}
        className={ACTION}
        onClick={async () => {
          setMessage("");
          setMessage(
            (await copyToClipboard(text))
              ? "Copied"
              : "Clipboard access is unavailable. Select and copy the text.",
          );
        }}
      >
        <ClipboardCopy size={15} aria-hidden="true" />
        {label}
      </button>
      <span role="status" className="text-xs text-ink-2">
        {message}
      </span>
    </span>
  );
}

export function LabCommand({ command, label }: { command: string; label: string }) {
  return (
    <div className="mt-4 rounded-card bg-tile p-4 sm:p-5">
      <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-relaxed">
        {command}
      </pre>
      <CopyButton text={command} label={label} className="mt-3" />
    </div>
  );
}

/** A workspace location that stays readable and selectable on narrow screens. */
export function LabFile({ path, label }: { path: string; label: string }) {
  return (
    <div className="mt-3 flex min-w-0 flex-wrap items-center justify-between gap-x-4 gap-y-1 rounded-lg border border-line bg-tile px-4 py-2">
      <div className="min-w-0">
        <p className="text-xs font-semibold text-ink-2">{label}</p>
        <code className="select-all break-all font-mono text-sm leading-relaxed">{path}</code>
      </div>
      <CopyButton text={path} label="Copy path" name={`Copy ${label.toLowerCase()} path`} />
    </div>
  );
}

/** Submit's report, which appears by itself: what the page read from the workspace after
 * Submit (or on arrival), or why there is none. Its polite status stays in the accessibility
 * tree while empty, so a result is announced when it appears, and a file import's notice is
 * announced too. The anchor `#lab-report-import` is where a report link that could not be read
 * lands. */
export function SubmitReportStatus({ state }: { state: ReturnType<typeof useLabReports> }) {
  return (
    <div id="lab-report-import" className="scroll-mt-24">
      <h3 id="lab-report-import-heading" tabIndex={-1} className="sr-only">
        Your recovery check report
      </h3>
      <div role="status" className="text-sm [&:not(:empty)]:mt-3">
        {state.loaded ? <LoaderNote message={state.loaded} /> : null}
      </div>
      {state.notice && (
        <p role="status" className="mt-3 text-sm text-ink-2">
          {state.notice}
        </p>
      )}
      {state.error && (
        <p role="alert" className={`mt-3 text-sm ${TONE.fail.text}`}>
          {state.error} An existing valid result stays unchanged.
        </p>
      )}
    </div>
  );
}

/** The fallback for a report that was downloaded: the file import, with its validation, folded
 * in Prove recovery's Go deeper. */
export function ReportFileImport({ state }: { state: ReturnType<typeof useLabReports> }) {
  return (
    <section aria-label="Working from a downloaded file?" data-report-file-import>
      <h4 className="text-sm font-semibold">Working from a downloaded file?</h4>
      <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
        Submit&apos;s report appears in its card by itself. If you saved a report from an earlier
        visit or another machine, choose it here. It goes through the same checks.
      </p>
      <label className="mt-2 block text-sm font-semibold">
        Import your lab report
        <input
          type="file"
          disabled={!state.ready}
          accept=".json,application/json"
          className="mt-2 block w-full min-w-0 text-sm file:mr-3 file:min-h-11"
          onChange={async (event) => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (!file) return;
            try {
              if (file.size > REPORT_LIMIT)
                throw new Error("Choose a lab report smaller than 32 KB.");
              state.accept(await file.text());
            } catch (cause) {
              state.setError(
                cause instanceof Error ? cause.message : "The report could not be read.",
              );
            }
          }}
        />
      </label>
    </section>
  );
}

/** Commands folded under one disclosure, so a step keeps its own action in view. */
export function CommandList({
  summary,
  open = false,
  collapseWhenInactive = false,
  children,
}: {
  summary: string;
  /** Opens when the commands become the next action. Manual toggles stay in effect until
   * that state changes. */
  open?: boolean;
  /** Fold completed task commands without closing live reference commands during readiness updates. */
  collapseWhenInactive?: boolean;
  children: ReactNode;
}) {
  const [disclosure, setDisclosure] = useState({ requestedOpen: open, shown: open });
  if (disclosure.requestedOpen !== open) {
    setDisclosure({
      requestedOpen: open,
      shown: open || (!collapseWhenInactive && disclosure.shown),
    });
  }
  return (
    <details
      className="mt-4"
      open={disclosure.shown}
      onToggle={(event) => {
        const shown = event.currentTarget.open;
        setDisclosure((current) => ({ ...current, shown }));
      }}
    >
      <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">{summary}</summary>
      {children}
    </details>
  );
}

/** What lint said of the loaded skill: the problems, errors first, and where to fix them; or
 * that it passes. */
export function LintResult({ lab, loaded }: { lab: WeekId; loaded: SkillState }) {
  const source = loaded.skill?.source;
  if (!source) return null;
  if (source.kind === "file")
    return (
      <p className="mt-3 text-sm text-ink-2">
        A chosen file is not linted. Use <strong>Use my SKILL.md</strong> to check the file in your
        workspace.
      </p>
    );
  if (!source.lint)
    return (
      <p className={`mt-3 text-sm ${TONE.warn.text}`}>
        Lint is unavailable for this lab here. Run <code>{`${LAB_CLI} lint ${cliLab(lab)}`}</code> in Code
        Editor.
      </p>
    );
  if (source.lint.passed) return null;
  const order = { error: 0, warning: 1, note: 2 } as const;
  const problems = [...source.lint.problems].sort(
    (a, b) => order[a.level] - order[b.level] || a.line - b.line,
  );
  const errors = problems.filter((item) => item.level === "error").length;
  return (
    <div data-lint-problems className="mt-3 border-t border-line pt-3">
      <p className={`flex items-center gap-2 text-sm font-semibold ${TONE.fail.text}`}>
        <CircleAlert size={16} aria-hidden="true" className="shrink-0" />
        Lint failed: {errors} {errors === 1 ? "error" : "errors"}
      </p>
      <ul className="mt-2 space-y-1 text-sm" aria-label="Lint problems">
        {problems.map((item) => (
          <li key={`${item.line}-${item.message}`} className="break-words">
            <span className={item.level === "error" ? TONE.fail.text : TONE.warn.text}>
              {item.level === "error" ? "Error" : item.level === "warning" ? "Warning" : "Note"}
            </span>{" "}
            <span className="text-ink-2">line {item.line}:</span> {item.message}
          </li>
        ))}
      </ul>
      <p className="mt-2 text-sm text-ink-2">
        Fix them in the Your SKILL.md panel, where the same problems show under each section, then
        select <strong>Check my skill</strong> again.
      </p>
    </div>
  );
}

const ANSWER_TONE: Record<LoaderMessage["tone"], string> = {
  proven: TONE.proven.text,
  warning: TONE.warn.text,
  fail: TONE.fail.text,
  done: "text-ink",
};

/** Task 4's result: the step's question and its one-line answer from the loaded report, apart
 * from the comparison. The loader and the file import announce each report; this section only
 * shows it. */
export function LabResults({
  reports,
  currentEvaluator,
}: {
  reports: LabReports;
  /** The current `evaluator.py` as a report load last named it; undefined until one does. */
  currentEvaluator: string | null | undefined;
}) {
  const result = labResults(reports, currentEvaluator);
  // Before any Submit there is nothing to answer, so the question waits for a report.
  if (!result.exercise) return null;
  const answer = recoveryCheckAnswer(result);
  return (
    <section
      id="exercise-results"
      aria-labelledby="participant-results-heading"
      className={`mt-4 scroll-mt-24 ${CARD_SECTION}`}
    >
      <h3 id="participant-results-heading" tabIndex={-1} className="text-base font-semibold">
        Does my recovery check reject an incomplete fix?
      </h3>
      <p
        data-recovery-check={result.earlierEvaluator ? "earlier-evaluator" : undefined}
        className={`mt-2 break-words text-base font-semibold ${ANSWER_TONE[answer.tone]}`}
      >
        <RichText message={answer} />
      </p>
      {result.outcomes.length > 0 && (
        <details className="mt-2">
          {/* A count in ink, each case in its tone. */}
          <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
            Cases: {result.outcomes.filter((r) => r.passed).length} of {result.outcomes.length}{" "}
            passed
          </summary>
          <p className="mb-3 text-sm text-ink-2">
            A complete fix passes when your recovery check accepts it; an incomplete one passes when
            your check refuses to call it recovered.
          </p>
          <ul className="space-y-2 text-sm">
            {result.outcomes.map((row) => (
              <li key={`${row.suite}-${row.case}`} className="flex justify-between gap-4">
                <span className="min-w-0 break-words">
                  {row.suite}: {row.case.replaceAll("_", " ")}
                </span>
                <strong className={toneText(row.passed ? "PASS" : "FAIL")}>
                  {row.passed ? "PASS" : "FAIL"}
                </strong>
              </li>
            ))}
          </ul>
        </details>
      )}
      {result.exercise && (
        <p className="mt-3 text-xs text-ink-2">
          Your report: {result.exercise.history.results} check{" "}
          {result.exercise.history.results === 1 ? "run" : "runs"}, {result.exercise.history.failed}{" "}
          failed {result.exercise.history.failed === 1 ? "run" : "runs"} kept
        </p>
      )}
    </section>
  );
}

/** Task 6: return to the customer with what the participant's own evidence proves. The
 * customer asks in their own words, about their own symptom; the reply is what the participant
 * may tell them, in the same plain words, and under it, for the participant alone, the receipt
 * that decides it. The loaders and imports announce each result; this section only shows it. */
export function LabReturn({
  receipt,
  unconfirmed,
  customerName,
  answer,
  next = null,
}: {
  /** The receipt confirmed as the current run's. */
  receipt: ReturnType<typeof useLiveReceipt>["confirmed"];
  /** The run of a receipt this page could not confirm as current, if any. */
  unconfirmed: string | null;
  customerName: string;
  /** The lab's exchange, as `CUSTOMER_ANSWER` words it. */
  answer: { ask: string; yes: string; notYet: string };
  /** The way to the evidence still missing, such as a link to 5 Operate, shown before a receipt. */
  next?: ReactNode;
}) {
  const failed =
    receipt && !receipt.recovered
      ? failedChecks(receipt).map((check) =>
          check.label ? `${check.label} (${check.name})` : check.name,
        )
      : [];
  const checks = receipt?.mechanical.checks ?? [];
  const passed = checks.filter((check) => check.passed).length;
  // The receipt's own line, as the guides and the card's expected result quote it.
  const verdict = receipt?.recovered ? "RECOVERED" : "NOT PROVEN";
  const tell = receipt?.recovered ? answer.yes : answer.notYet;
  // Why the participant may say it: the receipt, or what is missing. Never shown to the customer.
  const why = receipt?.recovered
    ? null
    : receipt
      ? `Do not say it is fixed. Still unproven: ${failed.join(", ") || "the receipt's failed checks"}.`
      : unconfirmed
        ? `Your live receipt ${unconfirmed} is not used: this page could not confirm that it is your current run.`
        : "Recovery is not confirmed yet. Finish and reconcile, in 5 Operate, writes the receipt that decides what you can say.";
  const portrait = PEOPLE.find((person) => person.name === customerName)?.portrait;
  // The reply carries the receipt's verdict as one small chip, the only colour in the exchange:
  // green only for RECOVERED, red for NOT PROVEN, and yellow while no receipt answers.
  const state = receipt?.recovered ? "proven" : receipt ? "fail" : "warn";
  const tone = TONE[state];
  const word = receipt ? verdict : "Not confirmed yet";
  return (
    <section aria-labelledby="return-heading" data-tour="answer" className={`mt-4 ${CARD_SECTION}`}>
      <h3 id="return-heading" className="sr-only">
        Back to {customerName}
      </h3>
      {/* The customer asks, as a message beside their photo. */}
      <div className="flex items-end gap-3">
        {portrait ? (
          <img
            src={portrait}
            alt=""
            width={40}
            height={40}
            className="size-10 shrink-0 rounded-full object-cover"
          />
        ) : null}
        <div
          data-customer-question
          className="min-w-0 max-w-[85%] rounded-[20px] rounded-bl-xs bg-raised px-4 py-3 ring-1 ring-line"
        >
          <p className="text-xs font-semibold text-ink-3">{customerName}</p>
          <p className="mt-0.5 text-base leading-snug">{answer.ask}</p>
        </div>
      </div>
      {/* Your reply, in the customer's words, with the receipt's verdict as the one coloured mark. */}
      <div
        data-customer-reply={state}
        className="ml-auto mt-3 max-w-[92%] rounded-[20px] rounded-br-xs bg-raised px-4 py-3.5 ring-1 ring-line"
      >
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5">
          <p className="text-xs font-semibold text-ink-3">Tell {customerName}</p>
          <span
            className={`inline-flex items-center gap-1.5 rounded-pill bg-tile px-2.5 py-0.5 text-xs font-semibold ${tone.text}`}
          >
            <span aria-hidden="true" className={`size-1.5 rounded-full ${tone.mark}`} />
            {word}
          </span>
        </div>
        <p data-tell-customer className="mt-1.5 text-base leading-snug">
          {tell}
        </p>
      </div>
      {/* For the participant only: what lets them say it. */}
      <p data-answer-receipt className="mt-3 text-xs leading-relaxed text-ink-2">
        {receipt ? (
          <>
            From your live receipt for <code className="break-all">{receipt.run_id}</code>:{" "}
            <strong className={toneText(verdict)}>{verdict}</strong>, {passed} of {checks.length}{" "}
            checks passed.{" "}
          </>
        ) : null}
        {why}
      </p>
      {receipt ? null : next}
    </section>
  );
}

/** What the participant takes home from a lab, for Return to customer's Go deeper. */
export function TakeHome() {
  return (
    <div>
      <h4 className="text-sm font-semibold">What you take home</h4>
      <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">{LAB_TAKEAWAY}</p>
      <p className="mt-2 max-w-[65ch] text-sm leading-relaxed text-ink-2">
        Export and download your kit in Return to customer. Keep <strong>SKILL.md</strong>, the
        Python harness and cases, your frozen rubric and <strong>PLAYBOOK.md</strong> together. Save
        the comparison, recovery check report and live receipt as evidence for this incident.
      </p>
    </div>
  );
}
