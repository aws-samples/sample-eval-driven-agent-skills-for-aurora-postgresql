import { rubricLine } from "./eval-forms";
import { EVAL_LESSON, type EvalLearningRecord } from "./eval-loop";
import type { SkillComparison } from "./skill-comparison";
import type { WeekId } from "./week";

/* Both answers side by side (design 4.4): the two answers of the participant's comparison, the
 * participant's own frozen rubric line above them and each reviewer quote marked in place. They
 * exist only after the comparison, which runs after the freeze (design 4.6). */

type Row = SkillComparison["rows"][number];
export type Segment = { text: string; quoted: boolean };

/** The participant's own line: the lab's criterion `pass` text exactly as the newest freeze bound
 * it. The learning record keeps only that freeze, so when the comparison names another one (or
 * none), `note` says the line is as last frozen rather than pinning a rubric it cannot show. */
export function frozenLine(
  learning: EvalLearningRecord | null,
  lab: WeekId,
  report: SkillComparison | null,
): { text: string; note: string | null } | null {
  const freeze = learning?.records.freeze;
  const rubric = freeze?.authored?.["rubric.json"];
  const text = rubric ? rubricLine(rubric, EVAL_LESSON[lab].criterion) : null;
  if (!freeze || text === null) return null;
  const used = report?.eval_package?.file;
  if (used === freeze.file) return { text, note: null };
  return {
    text,
    note: used
      ? "Your rubric line as last frozen. Your comparison used an earlier freeze, so this line may differ from the one it was graded on."
      : "Your rubric line as last frozen.",
  };
}

/** The first pair's two answers, once both were answered. */
export function pairRows(report: SkillComparison | null): { baseline: Row; skill: Row } | null {
  const answered = (arm: Row["arm"]) =>
    report?.rows.find((row) => row.pair === 1 && row.arm === arm && row.status === "COMPLETED");
  const baseline = answered("baseline");
  const skill = answered("skill");
  return baseline && skill ? { baseline, skill } : null;
}

/** The pair to show: none while the comparison still runs, so no half-graded answer appears. */
export function shownPair(
  report: SkillComparison | null,
  comparisonRunning: boolean,
): { baseline: Row; skill: Row } | null {
  return comparisonRunning ? null : pairRows(report);
}

/** Every quote the reviewers gave for one criterion, once each. */
export function criterionQuotes(row: Row, criterion: string): string[] {
  return [
    ...new Set(
      row.reviews.flatMap((review) =>
        review.criteria.filter((item) => item.id === criterion).flatMap((item) => item.quotes),
      ),
    ),
  ];
}

/** Each reviewer's grade for one criterion, in review order. */
export function reviewerGrades(row: Row, criterion: string): string[] {
  return row.reviews.flatMap((review) =>
    review.criteria.filter((item) => item.id === criterion).map((item) => item.grade),
  );
}

/** The answer split so each quoted span is marked where it first appears; overlapping quotes
 * merge. A quote the answer does not hold marks nothing and comes back in `missing`. */
export function highlight(
  answer: string,
  quotes: readonly string[],
): { segments: Segment[]; missing: string[] } {
  const missing = quotes.filter((quote) => quote.length > 0 && !answer.includes(quote));
  const spans = quotes
    .map((quote) => [answer.indexOf(quote), quote.length] as const)
    .filter(([at, length]) => at >= 0 && length > 0)
    .map(([at, length]) => [at, at + length])
    .sort((a, b) => a[0] - b[0]);
  const merged: number[][] = [];
  for (const span of spans) {
    const last = merged.at(-1);
    if (last && span[0] <= last[1]) last[1] = Math.max(last[1], span[1]);
    else merged.push([...span]);
  }
  const segments: Segment[] = [];
  let at = 0;
  for (const [start, end] of merged) {
    if (start > at) segments.push({ text: answer.slice(at, start), quoted: false });
    segments.push({ text: answer.slice(start, end), quoted: true });
    at = end;
  }
  if (at < answer.length) segments.push({ text: answer.slice(at), quoted: false });
  return { segments, missing };
}
