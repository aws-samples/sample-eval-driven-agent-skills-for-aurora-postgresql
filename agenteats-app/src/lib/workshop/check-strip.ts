import type { Tone } from "@/lib/status-tone";
import { checkChanges, shownAnswerPair } from "./agent-answers";
import { checkTitle } from "./check-titles";
import { comparisonDelta, type SkillComparison, type Tally } from "./skill-comparison";
import type { WeekId } from "./week";

/** What one side's result reads as for a single comparison: the grade, not a count. */
const KIND_WORD: Record<string, string> = {
  partial: "Partial",
  disputed: "Reviewers disagree",
  fail: "Fail",
  "not assessed": "Not assessed",
  missing: "Missing review",
  incomplete: "Incomplete",
  "not run": "Not run",
};

/** The check whose quotes show under the table: the selection's, while Scorecards is open and
 * the run the selection names is still in the report. A selection made on an earlier
 * comparison names a run the new report does not hold; its quotes are gone, so no column of
 * the strip stays pressed for it. */
export function quotedCheck(
  report: Pick<SkillComparison, "rows"> | null,
  selection: { row: string; criterion: string } | null,
  open: boolean,
): string | null {
  if (!open || !selection || !report?.rows.some((row) => row.id === selection.row)) return null;
  return selection.criterion;
}

export type TallyGrade = { text: string; tone: Tone };

/** One side's result on one check, as the result table words and tones it: the grade for one
 * comparison, "k of n pass" for several. Proven only when every run passed, failure when any run
 * failed, a warning for a partial or disputed grade, and neutral for a grade that is missing. */
export function tallyGrade(tally: Tally, pairs: number): TallyGrade {
  const passed = tally.passes === tally.total && tally.total > 0;
  const tone: Tone = passed
    ? "proven"
    : tally.nonPass.some(([kind]) => kind === "fail")
      ? "fail"
      : tally.nonPass.some(([kind]) => kind === "partial" || kind === "disputed")
        ? "warn"
        : "neutral";
  const text =
    pairs === 1
      ? passed
        ? "Pass"
        : (KIND_WORD[tally.nonPass[0]?.[0] ?? ""] ?? "Not run")
      : `${tally.passes} of ${tally.total} pass`;
  return { text, tone };
}

/** One check's column in the strip above the result table. */
export type StripColumn = {
  id: string;
  /** The check's short title, as the table shows it. */
  title: string;
  without: TallyGrade;
  with: TallyGrade;
  /** The table's Change word for the check. */
  change: string;
  /** The Trace's and the headline's rule (`flippedToPass`), for one comparison only. */
  flipped: boolean;
};

/** The lab's seven checks in the table's order, each with its grade without and with the skill. The
 * grades and the change come from the table's own rows, so the strip never disagrees with it. */
export function checkStrip(report: SkillComparison, lab: WeekId): StripColumn[] {
  const pair = report.pairs === 1 ? shownAnswerPair(report) : null;
  const flips = new Set(
    (pair ? checkChanges(pair, lab) : []).filter((change) => change.flipped).map(({ id }) => id),
  );
  return comparisonDelta(report, lab)
    .filter((row) => row.id !== "verdict")
    .map((row) => ({
      id: row.id,
      title: row.title ?? checkTitle(row.id, lab),
      without: tallyGrade(row.baseline, report.pairs),
      with: tallyGrade(row.skill, report.pairs),
      change: row.change,
      flipped: flips.has(row.id),
    }));
}
