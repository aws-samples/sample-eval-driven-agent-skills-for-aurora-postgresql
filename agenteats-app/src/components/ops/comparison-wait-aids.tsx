import { useState } from "react";
import { sourcePointers } from "@/lib/workshop/comparison-pointers";
import { PRACTICE_QUESTIONS, practiceCallout } from "@/lib/workshop/practice-callout";
import type { SkillComparison as Report } from "@/lib/workshop/skill-comparison";
import { FUN_CHIP } from "@/lib/workshop/fun-label";
import { cliLab, type WeekId } from "@/lib/workshop/week";
import { ConsoleLink } from "./console-link";
import { ACTION } from "./control-styles";
import { LabCommand } from "./lab-flow";

const FOLD = "min-h-11 cursor-pointer py-3 text-sm font-semibold";

/** One authored practice case, with its answers revealed only on request. */
function PracticeCallout({ scenario }: { scenario: WeekId }) {
  const [shown, setShown] = useState(false);
  const callout = practiceCallout(scenario);
  const { answers } = callout;
  return (
    <details data-practice-callout className="border-t border-line">
      <summary className={FOLD}>
        Would you call this recovered?{" "}
        <span
          data-practice-fun
          className="ml-1 rounded-pill bg-raised px-2.5 py-0.5 text-xs font-semibold text-ink-2 ring-1 ring-line-strong"
        >
          {FUN_CHIP}
        </span>
      </summary>
      <p className="max-w-[65ch] text-sm leading-relaxed text-ink-2">
        An authored practice case for this lab, not your run. Nothing here is graded or sent
        anywhere, and your SKILL.md is not touched.
      </p>
      <ul className="mt-3 max-w-[65ch] list-disc space-y-1 pl-5 text-sm leading-relaxed">
        {callout.facts.map((fact) => (
          <li key={fact}>{fact}</li>
        ))}
      </ul>
      <ol className="mt-3 max-w-[65ch] list-decimal space-y-1 pl-5 text-sm font-semibold">
        {PRACTICE_QUESTIONS.map((question) => (
          <li key={question}>{question}</li>
        ))}
      </ol>
      <button
        type="button"
        aria-expanded={shown}
        aria-controls="practice-answers"
        onClick={() => setShown((value) => !value)}
        className={`${ACTION} mt-3`}
      >
        {shown ? "Hide the answers" : "Show the answers"}
      </button>
      {shown && (
        <dl id="practice-answers" data-practice-answers className="mt-3 max-w-[65ch] text-sm">
          <dt className="font-semibold">Would you call this recovered?</dt>
          <dd className="mb-2 leading-relaxed">{answers.verdict}</dd>
          <dt className="font-semibold">What evidence is missing?</dt>
          <dd className="mb-2 leading-relaxed">{answers.missing}</dd>
          <dt className="font-semibold">Which check rejects it?</dt>
          <dd className="leading-relaxed">
            In the reference recovery check this clause is false:{" "}
            <code className="break-words">{answers.clause}</code>. Your own check may word it
            differently, but one of its clauses must reject this case. On your real run,{" "}
            <code>live {cliLab(scenario)} finish</code> fails its <code>{answers.finishCheck}</code> check.
          </dd>
        </dl>
      )}
      <p className="mt-3 text-sm text-ink-2">Print the case yourself:</p>
      <LabCommand command={callout.command} label="Copy inspect command" />
    </details>
  );
}

/** Optional pointers to the incident itself and to CloudWatch, for the wait. */
function SourcePointers({ scenario, clusterArn }: { scenario: WeekId; clusterArn?: string }) {
  const { watch, afterComparison, cloudwatch } = sourcePointers(scenario, clusterArn);
  return (
    <details data-source-pointers className="border-t border-line">
      <summary className={FOLD}>Optional: look at the real incident while you wait</summary>
      <p className="max-w-[65ch] text-sm leading-relaxed">
        <span className="font-semibold">In Code Editor&apos;s terminal.</span> {watch.look}
      </p>
      <LabCommand command={watch.command} label="Copy watch command" />
      <p className="mt-3 max-w-[65ch] text-sm leading-relaxed">
        <span className="font-semibold">In CloudWatch.</span> {cloudwatch.signal} {cloudwatch.where}
      </p>
      {cloudwatch.link && (
        <ConsoleLink href={cloudwatch.link.url} id="log-group" className="mt-1">
          Open the PostgreSQL log group
        </ConsoleLink>
      )}
      <p className="mt-3 max-w-[65ch] text-sm leading-relaxed">
        <span className="font-semibold">After the comparison.</span> Database inspection waits until
        it finishes: its session would appear in the sessions the agent reads, so{" "}
        <code>inspect</code> refuses while a comparison runs. Then, in Code Editor, run the
        read-only command below. {afterComparison.look}
      </p>
      <LabCommand command={afterComparison.command} label="Copy inspect command" />
    </details>
  );
}

/** Two optional folds for the minutes a comparison runs, in Evaluate's Go deeper: a practice
 * question and where to look. They never gate anything. */
export function ComparisonWaitAids({ report, scenario }: { report: Report; scenario: WeekId }) {
  return (
    <div className="mt-2">
      <PracticeCallout scenario={scenario} />
      <SourcePointers scenario={scenario} clusterArn={report.live?.cluster_arn} />
    </div>
  );
}
