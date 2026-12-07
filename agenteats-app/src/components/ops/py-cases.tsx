import { useEffect, useState } from "react";
import { Check, X } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import {
  constantAnswerHint,
  evidenceText,
  type CaseEntry,
  type CaseOutcome,
  type CheckResults,
  outcomesByCase,
  submitRanOnOtherFile,
} from "@/lib/workshop/practice-cases";
import { useOpenCases, type CaseData } from "@/lib/workshop/use-check-results";

const word = (value: boolean) => (value ? "recovered" : "not recovered");

/** One case: its verdict once `check` ran, the hint when the participant's check got it wrong,
 * and the record the check was given, opened on request. */
function CaseRow({
  entry,
  outcome,
  opened,
  onOpen,
  earlier = false,
}: {
  entry: CaseEntry;
  outcome: CaseOutcome | null;
  /** The verdict is from Submit's run on another evaluator.py than the one saved now. */
  earlier?: boolean;
  opened: ReturnType<typeof useOpenCases>["cases"][string] | undefined;
  onOpen: (name: string) => void;
}) {
  const [shown, setShown] = useState(false);
  const wrong = outcome !== null && !outcome.passed;
  return (
    <li
      data-case={entry.name}
      data-case-result={outcome ? (outcome.passed ? "passed" : "failed") : "unchecked"}
      className="rounded-sm bg-raised p-3"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
        <p className="flex items-center gap-2 text-sm font-semibold">
          {outcome ? (
            outcome.passed ? (
              <Check size={16} strokeWidth={3} aria-hidden="true" className={TONE.proven.text} />
            ) : (
              <X size={16} strokeWidth={3} aria-hidden="true" className={TONE.fail.text} />
            )
          ) : null}
          <code className="font-mono text-xs">{entry.name}</code>
        </p>
        <button
          type="button"
          aria-expanded={shown}
          data-case-open={entry.name}
          className="min-h-9 rounded-pill px-3 text-sm font-semibold text-accent-ink underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
          onClick={() => {
            setShown(!shown);
            if (!shown) onOpen(entry.name);
          }}
        >
          {shown ? "Hide the record" : "Open the record"}
        </button>
      </div>
      <p className="text-sm text-ink-2">
        Must be {word(entry.expected)}.
        {outcome?.error
          ? ` Your check raised: ${outcome.error}`
          : outcome?.actual
            ? ` Your check returned ${outcome.actual}.`
            : ""}
      </p>
      {earlier && outcome ? (
        <p data-case-earlier className="text-sm text-ink-2">
          This verdict is from an earlier evaluator.py.
        </p>
      ) : null}
      {wrong && outcome.hint ? (
        <p data-case-hint className="mt-1 max-w-[65ch] text-sm leading-relaxed">
          {outcome.hint}
        </p>
      ) : null}
      {shown ? <CaseRecord name={entry.name} opened={opened} /> : null}
    </li>
  );
}

/** One case's record, as `inspect --case` prints it, once read. Its box grows with the window
 * (70% of its height, from 18 rem to 48 rem), so a laptop screen shows a Midweek record's 24
 * lines whole instead of a 14-line scroll box; a longer one scrolls inside it. */
export function CaseRecord({
  name,
  opened,
}: {
  name: string;
  opened: ReturnType<typeof useOpenCases>["cases"][string] | undefined;
}) {
  return (
    <div data-case-record className="mt-2">
      {opened === "reading" || opened === undefined ? (
        <p className="text-sm text-ink-2">Reading the record…</p>
      ) : opened.state === "ok" ? (
        <pre
          tabIndex={0}
          aria-label={`The record for ${name}`}
          className="max-h-[clamp(18rem,70dvh,48rem)] relative overflow-auto rounded-xl bg-tile p-3 font-mono text-xs leading-relaxed focus-visible:outline-2 focus-visible:outline-focus"
        >
          {evidenceText(opened.value)}
        </pre>
      ) : (
        <p role="status" className="text-sm text-ink-2">
          This case could not be read. Run inspect in Code Editor&apos;s terminal instead.
        </p>
      )}
    </div>
  );
}

function Summary({ result, stale }: { result: CheckResults; stale: boolean }) {
  const passing = result.outcomes.filter((item) => item.passed).length;
  const hint = constantAnswerHint(result.outcomes);
  return (
    <div className="space-y-1">
      <h3 data-check-summary={result.passed ? "pass" : "fail"} className="text-sm font-semibold">
        {result.passed ? "PASS" : "FAIL"} {passing}/{result.outcomes.length} practice cases
      </h3>
      {stale ? (
        <p
          data-check-earlier
          className={`flex items-start gap-2.5 rounded-xl px-3 py-2 text-sm ${TONE.warn.panel}`}
        >
          <WarnMark />
          This result is for an earlier evaluator.py. Check my recovery check runs the saved one.
        </p>
      ) : null}
      {hint ? (
        <p data-check-constant className="max-w-[65ch] text-sm leading-relaxed">
          {hint}
        </p>
      ) : null}
      <SubmitSummary submit={result.submit} />
      <p className="text-xs text-ink-3">
        These cases test your recovery check only, not the skill, the agent or a live recovery.
      </p>
    </div>
  );
}

/** What Submit's new cases found, once it has run: a failing one is listed under New cases below. */
function SubmitSummary({ submit }: { submit: CheckResults["submit"] }) {
  if (!submit) return null;
  const passing = submit.outcomes.filter((item) => item.passed).length;
  return (
    <>
      <h3 data-submit-summary={submit.passed ? "pass" : "fail"} className="text-sm font-semibold">
        {submit.passed ? "PASS" : "FAIL"} {passing}/{submit.outcomes.length} new cases (Submit)
      </h3>
      {submit.matches_current_evaluator ? null : (
        <p data-submit-earlier className="text-sm text-ink-2">
          Submit ran on an earlier evaluator.py.
        </p>
      )}
    </>
  );
}

/** The first case that must be recovered and that the check said no to, right under the code:
 * its hint and its record, opened by itself once per check, since a check that refuses a real
 * recovery is the one mistake every other mark depends on. */
function MustPass({ data }: { data: CaseData }) {
  const { result, stale, cases, open } = data;
  const refused =
    result && !stale ? result.outcomes.find((item) => item.expected && !item.passed) : undefined;
  const name = refused?.case ?? null;
  useEffect(() => {
    if (name) open(name);
  }, [name, result?.file, open]);
  if (!refused || !name) return null;
  return (
    <div data-must-pass={name} className={`rounded-card p-3 ${TONE.warn.panel}`}>
      <p className="flex items-start gap-2.5 text-sm font-semibold">
        <WarnMark />
        <span>
          Your check said no to <code className="font-mono text-xs">{name}</code>, which must be
          recovered.
        </span>
      </p>
      {refused.hint ? (
        <p className="mt-1 max-w-[65ch] text-sm leading-relaxed">{refused.hint}</p>
      ) : null}
      <CaseRecord name={name} opened={cases[name]} />
    </div>
  );
}

/** What Check my recovery check found, and the practice cases to open, next to the evaluator
 * editor. The cases are what `inspect` prints; opening one runs nothing. */
export function EvaluatorCases({ data }: { data: CaseData }) {
  const { result, stale, list, entries, cases, open } = data;
  const byName = outcomesByCase(result);
  const practice = entries.filter((item) => item.suite === "practice");
  const regression = entries.filter((item) => item.suite === "regression");
  const submitEarlier = submitRanOnOtherFile(result);
  const row = (entry: CaseEntry) => (
    <CaseRow
      key={entry.name}
      earlier={submitEarlier && entry.suite === "regression"}
      entry={entry}
      outcome={byName.get(entry.name) ?? null}
      opened={cases[entry.name]}
      onOpen={open}
    />
  );
  return (
    <section aria-label="Practice cases" data-practice-cases className="space-y-3">
      {result ? (
        <Summary result={result} stale={stale} />
      ) : (
        <p data-check-summary="none" className="text-sm text-ink-2">
          Not checked yet. Check my recovery check runs your saved evaluator.py on the practice
          cases and says which ones it gets wrong.
        </p>
      )}
      <MustPass data={data} />
      {entries.length ? (
        <>
          <h3 className="text-sm font-semibold">Practice cases</h3>
          <ul data-tour="practice-cases" className="space-y-2">
            {practice.map(row)}
          </ul>
          {regression.length ? (
            <details
              key={result?.submit?.passed === false ? "failed" : "kept"}
              open={result?.submit?.passed === false}
              data-regression-cases
              className="rounded-card bg-raised px-4 py-3"
            >
              <summary className="min-h-8 cursor-pointer text-sm text-ink-2">
                <span className="font-semibold text-ink">New cases</span> (Submit runs these) after
                the practice cases pass
              </summary>
              <ul className="mt-2 space-y-2">{regression.map(row)}</ul>
            </details>
          ) : null}
        </>
      ) : list?.state === "unavailable" ? (
        <p role="status" className="text-sm text-ink-2">
          The practice cases could not be read here. Run inspect in Code Editor&apos;s terminal.
        </p>
      ) : null}
    </section>
  );
}
