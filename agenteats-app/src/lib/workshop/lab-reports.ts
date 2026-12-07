import {
  parseParticipantReport,
  exercisePassed,
  type ParticipantReport,
} from "./participant-report";
import { parseSkillComparison, type SkillComparison } from "./skill-comparison";
import type { WeekId } from "./week";
import type { LoaderMessage } from "./workspace-files";

const LAB_REPORT_LIMIT = 3_000_000;

export type LabReport =
  | { kind: "comparison"; text: string; value: SkillComparison }
  | { kind: "exercise"; text: string; value: ParticipantReport };
export type LabReports = Partial<Record<LabReport["kind"], LabReport>>;

export function parseLabReport(text: string, lab: WeekId): LabReport {
  if (new TextEncoder().encode(text).length > LAB_REPORT_LIMIT)
    throw new Error("Choose a lab report smaller than 3 MB.");
  let raw;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new Error("Choose a JSON report from Code Editor.");
  }
  if (
    raw?.schema_version === "skill-comparison-v1" ||
    raw?.schema_version === "skill-comparison-v2"
  )
    return { kind: "comparison", text, value: parseSkillComparison(text, lab) };
  if (raw?.schema_version === 1 && raw?.evidence_kind === "authored_practice")
    return { kind: "exercise", text, value: parseParticipantReport(text, lab) };
  throw new Error("Choose the report that workshop.py submit wrote.");
}

function identity(report: LabReport) {
  if (report.kind === "exercise")
    return {
      skill: report.value.artifacts["SKILL.md"],
      gate: report.value.artifacts["evaluator.py"],
    };
  return { skill: report.value.skill_sha256, gate: null };
}

export function mergeLabReport(current: LabReports, next: LabReport): LabReports {
  const nextTime = Date.parse(next.value.exported_at);
  // Reject stale imports across report types.
  if (Object.values(current).some((old) => Date.parse(old.value.exported_at) > nextTime))
    throw new Error("A newer report is already displayed. Export your current work instead.");
  const nextId = identity(next);
  const compatible = Object.entries(current).filter(([, old]) => {
    const oldId = identity(old);
    return (
      oldId.skill === nextId.skill && (!oldId.gate || !nextId.gate || oldId.gate === nextId.gate)
    );
  });
  return { ...Object.fromEntries(compatible), [next.kind]: next };
}

export function restoreLabReports(texts: unknown, lab: WeekId): LabReports {
  if (!Array.isArray(texts) || texts.length > 3 || texts.some((text) => typeof text !== "string"))
    throw new Error("The saved reports could not be read. Import your current report again.");
  return texts
    .map((text: string) => parseLabReport(text, lab))
    .sort((a, b) => Date.parse(a.value.exported_at) - Date.parse(b.value.exported_at))
    .reduce<LabReports>(mergeLabReport, {});
}

/** What the imported reports show. `currentEvaluator` is the SHA-256 of `evaluator.py` as a
 * report load last named it (undefined until one does, null when it is absent): an exercise
 * report that tested another evaluator is marked and no longer counts as passed. */
export function labResults(reports: LabReports, currentEvaluator?: string | null) {
  const exercise = reports.exercise?.kind === "exercise" ? reports.exercise.value : null;
  const comparison = reports.comparison?.kind === "comparison" ? reports.comparison.value : null;
  const outcomes =
    exercise?.suites.flatMap((suite) =>
      suite.outcomes.map((row) => ({ ...row, suite: suite.suite })),
    ) ?? [];
  const earlierEvaluator =
    exercise !== null &&
    currentEvaluator !== undefined &&
    exercise.artifacts["evaluator.py"] !== currentEvaluator;
  const gatePassed = !earlierEvaluator && exercisePassed(exercise);
  const reviewIdentity = JSON.stringify(
    Object.values(reports).map((r) => [r.kind, r.value.exported_at, identity(r)]),
  );
  return { exercise, comparison, gatePassed, earlierEvaluator, outcomes, reviewIdentity };
}

/** The cases the Submit report tested, when it tested the evaluator.py saved now; null before
 * Submit has run or once evaluator.py changed after it. */
export function submittedOutcomes(
  reports: LabReports,
  currentEvaluator: string | null | undefined,
): { case: string; passed: boolean }[] | null {
  const result = labResults(reports, currentEvaluator);
  if (!result.exercise || result.earlierEvaluator) return null;
  return result.outcomes.map(({ case: name, passed }) => ({ case: name, passed }));
}

/** One suite's passing cases and its total. */
function suiteCount(result: ReturnType<typeof labResults>, suite: "practice" | "regression") {
  const rows = result.outcomes.filter((row) => row.suite === suite);
  return { passed: rows.filter((row) => row.passed).length, total: rows.length };
}

/** Prove recovery's answer to "Does my recovery check reject an incomplete fix?", from the
 * loaded report: Yes only when both suites pass for the current `evaluator.py`. A failing case
 * may be a complete fix the check wrongly rejects, so the answer never says which kind failed. */
export function recoveryCheckAnswer(result: ReturnType<typeof labResults>): LoaderMessage {
  const say = (tone: LoaderMessage["tone"], text: string): LoaderMessage => ({
    tone,
    text,
    rich: true,
  });
  if (result.earlierEvaluator)
    return say("warning", "Not counted. These results tested an earlier `evaluator.py`.");
  if (!result.exercise) return say("done", "No report loaded yet.");
  const practice = suiteCount(result, "practice");
  const regression = suiteCount(result, "regression");
  if (result.gatePassed)
    return say(
      "proven",
      `Yes. Practice ${practice.passed} of ${practice.total} and new cases ${regression.passed} of ${regression.total} passed, so your check refused every incomplete fix in them.`,
    );
  if (!regression.total)
    return say(
      "done",
      `Not yet. Practice ${practice.passed} of ${practice.total} cases pass; the new cases have not run.`,
    );
  if (!practice.total)
    return say(
      "done",
      `Not yet. New cases ${regression.passed} of ${regression.total} pass; practice has not run.`,
    );
  return say(
    "done",
    `Not yet. ${practice.passed + regression.passed} of ${practice.total + regression.total} cases pass. Open the cases to see which ones your check gets wrong.`,
  );
}
