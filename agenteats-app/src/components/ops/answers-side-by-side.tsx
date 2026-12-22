import { useRef } from "react";
import { X } from "lucide-react";
import {
  criterionQuotes,
  frozenLine,
  highlight,
  shownPair,
  reviewerGrades,
} from "@/lib/workshop/answers";
import { answerBlocks, blockSegments, quoteRanges } from "@/lib/workshop/agent-answers";
import { EVAL_LESSON } from "@/lib/workshop/eval-loop";
import { cardById } from "@/lib/workshop/lab-cards";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import {
  armTrace,
  comparisonIdOf,
  gradeParams,
  gradingBlockedReason,
  type SkillComparison,
} from "@/lib/workshop/skill-comparison";
import { FORM_HELD } from "@/lib/workshop/plan-judgement";
import { saveJudgement, useGradesHeld } from "@/lib/workshop/use-plan-judgement";
import { useGradingTarget } from "@/lib/workshop/use-grading-target";
import { useGuessCommitted } from "@/lib/workshop/use-diagnosis";
import { useModal } from "@/lib/workshop/use-modal";
import type { WeekId } from "@/lib/workshop/week";
import { ConsoleLink } from "./console-link";
import { ACTION } from "./control-styles";
import { AnswerBlockText } from "./answer-block-text";
import { GradeAnswersForm } from "./eval-forms";

type Row = SkillComparison["rows"][number];

function Answer({
  title,
  arm,
  row,
  report,
  criterion,
  marked,
  held,
}: {
  title: string;
  arm: string;
  row: Row;
  report: SkillComparison;
  criterion: string;
  /** The guess is committed, so the reviewers' quoted sentences may be marked. */
  marked: boolean;
  /** The participant has not judged the plans in Evaluate, so no grade shows here either. */
  held: boolean;
}) {
  const trace = armTrace(report, row);
  const grades = reviewerGrades(row, criterion);
  const quotes = marked ? criterionQuotes(row, criterion) : [];
  const { missing } = highlight(row.answer, quotes);
  const ranges = quoteRanges(row.answer, quotes);
  return (
    <section aria-label={title} data-answer={arm} className="min-w-0 rounded-card bg-tile p-4">
      <h3 className="text-base font-semibold">{title}</h3>
      <p className="mt-1 text-sm text-ink-2">
        Reviewers on <code>{criterion}</code>:{" "}
        {held
          ? "open once you judge the plans in Evaluate"
          : grades.length
            ? grades.join(", ")
            : "not recorded"}
      </p>
      <div
        tabIndex={0}
        data-answer-text
        className="mt-2 flex max-h-[45vh] flex-col gap-1.5 relative overflow-y-auto leading-relaxed [overflow-wrap:anywhere] focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-focus"
      >
        {answerBlocks(row.answer).map((block, index) => (
          <AnswerBlockText key={index} block={block}>
            {blockSegments(block, ranges).map((segment, at) =>
              segment.quoted ? (
                <mark key={at} className="rounded-xs bg-line px-0.5 text-ink">
                  {segment.text}
                </mark>
              ) : (
                <span key={at}>{segment.text}</span>
              ),
            )}
          </AnswerBlockText>
        ))}
      </div>
      {missing.map((quote, at) => (
        <p key={`${at}-${quote}`} data-quote-missing className="mt-2 text-sm text-ink-2">
          Quote not found in this answer: &ldquo;{quote}&rdquo;
        </p>
      ))}
      {trace.state === "linked" ? (
        <ConsoleLink href={trace.url} id="trace" className="mt-2">
          Open this run&apos;s trace
        </ConsoleLink>
      ) : (
        <p className="mt-2 text-xs text-ink-2">Trace not recorded.</p>
      )}
    </section>
  );
}

/** Both answers of the participant's comparison in two columns (design 4.4), with the
 * participant's own frozen line above them, each reviewer quote marked in place, each answer's
 * trace, and the grade form beside the reviewers' grades. Before the comparison finishes, it
 * says so and shows no answer. */
export function AnswersSideBySide({
  lab,
  report: shownReport,
  comparisonRunning,
}: {
  lab: WeekId;
  report: SkillComparison | null;
  comparisonRunning: boolean;
}) {
  const work = useLabWork();
  const [committed] = useGuessCommitted(lab);
  const dialog = useRef<HTMLDialogElement>(null);
  const open = work.panel === "answers";
  useModal(dialog, open);
  const target = useGradingTarget(lab, shownReport, open && !comparisonRunning);
  const { report, note } = target;
  const pair = shownPair(report, comparisonRunning);
  const held = useGradesHeld(lab, report, comparisonRunning);
  const criterion = EVAL_LESSON[lab].criterion;
  const line = frozenLine(work.learning, lab, report);
  const blocked = target.blocked ?? (pair ? gradingBlockedReason(pair) : null);
  return (
    <dialog
      ref={dialog}
      data-answers
      aria-label="Both answers, side by side"
      onClose={() => work.openPanel(null)}
      className="m-auto w-[min(80rem,calc(100vw-2rem))] rounded-card bg-raised p-5 text-ink backdrop:bg-ink/40"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Both answers, side by side</h2>
        <button
          type="button"
          className={ACTION}
          aria-label="Close both answers"
          onClick={() => work.openPanel(null)}
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      {!pair || !report ? (
        <p className="mt-3 text-sm text-ink-2">
          Both answers appear once your comparison has finished.
        </p>
      ) : (
        <>
          <div data-frozen-line className="mt-3 rounded-card bg-tile p-3">
            <p className="text-xs font-semibold text-ink-2">
              Your frozen line: <code>{criterion}.pass</code>
            </p>
            <p className="mt-1 text-sm">{line?.text ?? "Your frozen line is not recorded."}</p>
            {line?.note ? <p className="mt-1 text-xs text-ink-2">{line.note}</p> : null}
          </div>
          {note ? (
            <p data-grading-note role="status" className="mt-3 rounded-card bg-tile p-3 text-sm">
              {note}
            </p>
          ) : null}
          <div className="mt-3 grid gap-3 md:grid-cols-2">
            <Answer
              title="Without skill"
              arm="baseline"
              row={pair.baseline}
              report={report}
              criterion={criterion}
              marked={committed && !held}
              held={held}
            />
            <Answer
              title="With skill"
              arm="skill"
              row={pair.skill}
              report={report}
              criterion={criterion}
              marked={committed && !held}
              held={held}
            />
          </div>
          {blocked ? (
            <p data-grade-blocked role="status" className="mt-3 rounded-card bg-tile p-3 text-sm">
              {blocked}
              {target.retry ? (
                <button
                  type="button"
                  data-grade-retry
                  className={`${ACTION} ml-3`}
                  onClick={target.retry}
                >
                  Try again
                </button>
              ) : null}
            </p>
          ) : held ? (
            <p data-grade-held role="status" className="mt-3 rounded-card bg-tile p-3 text-sm">
              {FORM_HELD}
              <button
                type="button"
                data-grade-skip
                className={`${ACTION} ml-3`}
                onClick={() => {
                  const id = comparisonIdOf(report, null);
                  if (id) saveJudgement(lab, id, "skipped");
                }}
              >
                Skip to the results
              </button>
            </p>
          ) : (
            <GradeAnswersForm
              lab={lab}
              card={cardById(lab, "grade-answers")}
              answers={{ baseline: pair.baseline.answer, skill: pair.skill.answer }}
              params={gradeParams(report)}
              beforeSave={target.recheck}
            />
          )}
        </>
      )}
    </dialog>
  );
}
