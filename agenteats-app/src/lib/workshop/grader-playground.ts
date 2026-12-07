import type { CalibrationRow, LearningExample } from "./eval-loop";
import type { SolutionGrader } from "./lab-records";

/* The Midweek grader playground (design 4.4): the participant's own calibration rows as
 * order-ID chips and terminal lines. It opens after the first Check my grader, so the reference
 * labels and reasons it shows are already in the participant's own record. */

export type ChipState = "match" | "missing" | "unexpected" | "duplicate";
export type Chip = { id: string; state: ChipState };

function ids(value: unknown): string[] | null {
  return Array.isArray(value) && value.every((item) => typeof item === "string") ? value : null;
}

/** Each accepted order, missing when no committed row holds it; each committed order,
 * unexpected when nobody accepted it and a duplicate when it appears again. Null when the
 * example holds no checkout lists. */
export function idChips(
  evidence: Record<string, unknown> | undefined,
): { accepted: Chip[]; committed: Chip[] } | null {
  const checkout = evidence?.checkout;
  if (!checkout || typeof checkout !== "object") return null;
  const lists = checkout as Record<string, unknown>;
  const accepted = ids(lists.accepted_order_ids);
  const committed = ids(lists.committed_order_ids);
  if (!accepted || !committed) return null;
  const seen = new Set<string>();
  return {
    accepted: accepted.map((id) => ({ id, state: committed.includes(id) ? "match" : "missing" })),
    committed: committed.map((id) => {
      const state: ChipState = !accepted.includes(id)
        ? "unexpected"
        : seen.has(id)
          ? "duplicate"
          : "match";
      seen.add(id);
      return { id, state };
    }),
  };
}

/** How one example judged the grader. */
export function rowVerdict(row: CalibrationRow): "agrees" | "FALSE PASS" | "FALSE FAIL" | "ERROR" {
  if (row.grader === null) return "ERROR";
  if (row.agrees) return "agrees";
  return row.grader ? "FALSE PASS" : "FALSE FAIL";
}

const word = (value: boolean | null) => (value === null ? "error" : value ? "True" : "False");

/** The calibration as the terminal printed it: one line per example. */
export function calibrationLines(rows: readonly CalibrationRow[]) {
  return rows.map((row) => ({
    text: `${row.id.padEnd(18)}grader ${word(row.grader).padEnd(6)}reference ${word(row.reviewed_reference).padEnd(6)}${rowVerdict(row)}`,
    failed: rowVerdict(row) !== "agrees",
  }));
}

export function calibrationSummary(counts: {
  examples: number;
  agreed: number;
  false_passes: number;
  false_failures: number;
  grader_errors: number;
}): string {
  return `Agreement ${counts.agreed}/${counts.examples}, false passes ${counts.false_passes}, false failures ${counts.false_failures}, errors ${counts.grader_errors}`;
}

/** Whether the playground shows Compare with the solution: only once the participant's own
 * grader passed (`lab-records.graderPassed`, the host's own condition). When the page cannot
 * read the grader files it says so instead of calling the solution locked. */
export function compareOffer(state: {
  passed: boolean;
  graderUnreadable: boolean;
}): "offer" | "locked" | "unreadable" {
  if (state.passed) return "offer";
  return state.graderUnreadable ? "unreadable" : "locked";
}

/** A row's neutral name: its place among the participant's four examples, never its key. */
export function exampleName(
  examples: readonly LearningExample[] | null | undefined,
  key: string,
): string {
  const index = examples?.findIndex((example) => example.key === key) ?? -1;
  return index < 0 ? "Another example" : `Example ${index + 1}`;
}

/** Whether the host's `grader.py` is no longer the file the shown check read: both digests are
 * known and differ. An unread file or a check that recorded no digest says nothing. */
export function graderEdited(
  currentSha: string | undefined,
  artifacts: Record<string, string | null> | undefined,
): boolean {
  const checked = artifacts?.["grader.py"];
  return Boolean(currentSha && checked && currentSha !== checked);
}

/** What the solution disclosure holds. A closed disclosure may carry the note its last attempt
 * left, and is retried the next time it opens. */
export type Solution =
  { state: "closed"; note?: string } | { state: "reading" } | { state: "shown"; text: string };

type SolutionRead =
  | { state: "ok"; value: Pick<SolutionGrader, "text"> }
  | { state: "locked" }
  | { state: "missing"; command: string | null }
  | { state: "unavailable"; reason: string };

/** The disclosure after the host answered: the solution, or, for a locked or unavailable
 * answer, a note on a closed disclosure so that reopening asks again. */
export function solutionAfter(read: SolutionRead, lockedNote: string): Solution {
  if (read.state === "ok") return { state: "shown", text: read.value.text };
  return {
    state: "closed",
    note:
      read.state === "locked"
        ? lockedNote
        : read.state === "unavailable" && read.reason
          ? read.reason
          : "The solution is unavailable.",
  };
}
