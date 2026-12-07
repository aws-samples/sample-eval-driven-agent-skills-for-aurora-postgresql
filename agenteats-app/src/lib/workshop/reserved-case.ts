import type { EvalLearningRecord } from "./eval-loop";

/** What Try the reserved case found, in plain words: whether the grader handled the case
 * correctly (it must reject it) and the record's own explanation. Null before the case ran, and
 * while the record belongs to a grader that has since changed. */
export function reservedCaseResult(
  learning: EvalLearningRecord | null,
): { passed: boolean; text: string } | null {
  const record = learning?.records["held-out"];
  if (!record || learning?.grader_stale) return null;
  const verdict = record.passed
    ? "Your grader handled the reserved case correctly: it rejected it."
    : "Your grader did not handle the reserved case correctly: it did not reject it. Withhold approval.";
  return { passed: record.passed, text: `${verdict} ${record.explanation}` };
}
