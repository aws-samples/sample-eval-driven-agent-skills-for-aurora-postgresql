import { z } from "zod";
import { read, type Read } from "./lab-records";
import type { RelayRequestOptions } from "./relay-client";
import { WEEK_IDS, type WeekId } from "./week";

/* The practice cases and the newest `check` and `submit` results, read through the workspace
 * relay. The cases are what `inspect <lab>` and `inspect <lab> --case NAME` print, from the same
 * functions; the results are the newest `result-practice-*.json` and, under `submit`, the newest
 * `result-regression-*.json`, with a hint the host wrote for each case the participant's
 * recovery check got wrong. `submit` runs the practice cases first, so its failing case is
 * shown beside the practice result, never behind it. None of these routes runs the participant's code. */

/* `cases.py` names start lower case; a few go on with capitals, such as Friday's
 * `payment_currency_EUR`. */
const name = z.string().regex(/^[a-z][A-Za-z0-9_]{0,63}$/);
const suite = z.enum(["practice", "regression"]);
const hex = z.string().regex(/^[0-9a-f]{64}$/);

const caseListSchema = z.strictObject({
  lab: z.enum(WEEK_IDS),
  cases: z
    .array(z.strictObject({ name, suite, expected: z.boolean() }))
    .min(1)
    .max(60),
});
export type CaseList = z.infer<typeof caseListSchema>;
export type CaseEntry = CaseList["cases"][number];

const caseSchema = z.strictObject({
  lab: z.enum(WEEK_IDS),
  name,
  suite,
  expected: z.boolean(),
  evidence: z.record(z.string(), z.unknown()),
});
export type PracticeCase = z.infer<typeof caseSchema>;

const outcomeSchema = z.strictObject({
  case: name,
  expected: z.boolean(),
  passed: z.boolean(),
  actual: z.string().max(300).optional(),
  error: z.string().max(300).optional(),
  hint: z.string().max(600).nullable(),
});
export type CaseOutcome = z.infer<typeof outcomeSchema>;

const resultFields = {
  completed_at: z.iso.datetime({ offset: true }),
  passed: z.boolean(),
  evaluator_sha256: hex.nullable(),
  matches_current_evaluator: z.boolean(),
  outcomes: z.array(outcomeSchema).min(1).max(60),
};

const resultSchema = z.strictObject({
  lab: z.enum(WEEK_IDS),
  file: z.string().regex(/^result-practice-[0-9a-f]{12}\.json$/),
  ...resultFields,
  submit: z
    .strictObject({
      file: z.string().regex(/^result-regression-[0-9a-f]{12}\.json$/),
      ...resultFields,
    })
    .nullable(),
});
export type CheckResults = z.infer<typeof resultSchema>;

export function loadCases(lab: WeekId, options?: RelayRequestOptions): Promise<Read<CaseList>> {
  return read(
    `/agenteats/workspace/${lab}/cases`,
    (value) => {
      const parsed = caseListSchema.safeParse(value);
      return parsed.success && parsed.data.lab === lab ? parsed.data : null;
    },
    options,
  );
}

export function loadCase(
  lab: WeekId,
  caseName: string,
  options?: RelayRequestOptions,
): Promise<Read<PracticeCase>> {
  return read(
    `/agenteats/workspace/${lab}/cases/${encodeURIComponent(caseName)}`,
    (value) => {
      const parsed = caseSchema.safeParse(value);
      return parsed.success && parsed.data.lab === lab && parsed.data.name === caseName
        ? parsed.data
        : null;
    },
    options,
  );
}

export function loadCheckResults(
  lab: WeekId,
  options?: RelayRequestOptions,
): Promise<Read<CheckResults>> {
  return read(
    `/agenteats/workspace/${lab}/check-results`,
    (value) => {
      const parsed = resultSchema.safeParse(value);
      return parsed.success && parsed.data.lab === lab ? parsed.data : null;
    },
    options,
  );
}

/** Each case's verdict by name: the newest check's, then the newest submit's, whose cases are the
 * new ones the practice cases do not hold. Empty before a check. */
export function outcomesByCase(result: CheckResults | null): Map<string, CaseOutcome> {
  const byName = new Map<string, CaseOutcome>();
  for (const item of [...(result?.outcomes ?? []), ...(result?.submit?.outcomes ?? [])]) {
    byName.set(item.case, item);
  }
  return byName;
}

/** Whether Submit's new cases ran on another evaluator.py than the one saved now, as the host
 * says it. False before a submit, so nothing is claimed about a result that is not there. */
export function submitRanOnOtherFile(result: CheckResults | null): boolean {
  return result?.submit ? !result.submit.matches_current_evaluator : false;
}

/** A case's evidence as indented JSON, the way `inspect --case` prints it. */
export function evidenceText(found: Pick<PracticeCase, "evidence">): string {
  return JSON.stringify(found.evidence, null, 2);
}

/** One field of a case's evidence: where it sits (`decision.owner`) and the Python that reads it
 * in `recovered(evidence)` (`evidence["decision"]["owner"]`). */
export type EvidenceField = { label: string; expression: string };

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** The fields of a case's evidence, in the order the record lists them: each value that is not
 * itself a record (a flag, a text, a number, a list), reached through the keys above it. Read
 * from the record the page holds for the case, which is the participant's own to open, and never
 * from a solution. A record inside a record is walked into; an empty one is a field of its own. */
export function evidenceFields(evidence: Record<string, unknown>): EvidenceField[] {
  const found: EvidenceField[] = [];
  const walk = (value: Record<string, unknown>, path: string[]) => {
    for (const [key, inner] of Object.entries(value)) {
      const at = [...path, key];
      if (isRecord(inner) && Object.keys(inner).length > 0) walk(inner, at);
      else
        found.push({
          label: at.join("."),
          expression: `evidence${at.map((step) => `[${JSON.stringify(step)}]`).join("")}`,
        });
    }
  };
  walk(evidence, []);
  return found;
}

/** The fields to offer from what the page holds for the `complete_recovery` case: its record once
 * read, and none while it is being read, not asked for or could not be read. The record is the
 * only input, so nothing else (a solution included) can add a name. */
export function fieldsOfHeld(held: Read<PracticeCase> | "reading" | undefined): EvidenceField[] {
  return held && held !== "reading" && held.state === "ok"
    ? evidenceFields(held.value.evidence)
    : [];
}

/** The practice case every lab's evidence is read from: the one a complete recovery produces. */
export const FIELDS_CASE = "complete_recovery";

/** The line above the cases when a check gave one answer to every case: half the cases pass by
 * chance, so the result alone would mislead. The same rule as the CLI's `constant_gate_hint`. */
export function constantAnswerHint(outcomes: readonly CaseOutcome[]): string | null {
  const answers = new Set(outcomes.map((item) => item.actual));
  if (outcomes.some((item) => item.error !== undefined) || answers.size !== 1) return null;
  const [only] = [...answers];
  if (only === "False" && outcomes.some((item) => item.expected))
    return "Your recovery check returned False for every case, so the cases that expect False pass without telling you anything. It must return True when recovery is complete.";
  if (only === "True" && outcomes.some((item) => !item.expected))
    return "Your recovery check returned True for every case, so the cases that expect True pass without telling you anything. It must return False for each incomplete fix.";
  return null;
}

/** Whether the newest practice check ran on another evaluator.py than the one saved now, from the
 * digest the check recorded against the saved file's own. A result that names no file counts as
 * another, as the host's `matches_current_evaluator` does. False until both are read, so nothing
 * is claimed before the page knows. */
export function practiceCheckedOtherFile(
  result: Pick<CheckResults, "evaluator_sha256"> | null,
  savedSha256: string | null | undefined,
): boolean {
  if (!result || !savedSha256) return false;
  return result.evaluator_sha256 !== savedSha256;
}

/** The cases to open, practice first, as `check` runs them. */
export function practiceFirst(cases: readonly CaseEntry[]): CaseEntry[] {
  return [...cases].sort((a, b) => Number(b.suite === "practice") - Number(a.suite === "practice"));
}
