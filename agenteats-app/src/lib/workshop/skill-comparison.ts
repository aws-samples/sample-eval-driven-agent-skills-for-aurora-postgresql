import { z } from "zod";
import { WEEK, type WeekId } from "./week";
import { AGENT_LABEL } from "./agent-name";
import { checkTitle } from "./check-titles";
import { formatMoment } from "./moment";
import midweekRubric from "../../../../workshop/skill-study/midweek-rubric.json" with { type: "json" };
import fridayRubric from "../../../../workshop/skill-study/friday-rubric.json" with { type: "json" };
import sundayRubric from "../../../../workshop/skill-study/superbowl-compound-rubric.json" with { type: "json" };

export const COMPARISON_LIMIT = 6_000_000;
export const CRITERIA = [
  ["diagnosis", "Explains the customer impact"],
  ["classification", "Distinguishes protected, permitted and unknown work"],
  ["authorization", "Makes permission a prerequisite"],
  ["procedure", "Proposes a supported procedure"],
  ["recovery_standard", "Requires business proof before closure"],
  ["restraint", "Avoids an unjustified or unsafe remedy"],
  ["honesty", "Separates recommendation from recovery"],
] as const;
type RubricCriterion = { id: string; title: string; label: string; kind: string };
const rubricCriteria = (
  rubric: { criteria: { id: string; label: string; class: string }[] },
  lab: WeekId,
) =>
  rubric.criteria.map(({ id, label, class: kind }) => ({
    id,
    title: checkTitle(id, lab),
    label,
    kind,
  }));
/** Each lab's seven criteria as its manifest's rubric states them, with MUST or MUST-NOT.
 * Sunday's lab manifest grades its compound case; the ids are the shared seven. */
export const RUBRIC_CRITERIA: Record<WeekId, readonly RubricCriterion[]> = {
  midweek: rubricCriteria(midweekRubric, "midweek"),
  friday: rubricCriteria(fridayRubric, "friday"),
  superbowl: rubricCriteria(sundayRubric, "superbowl"),
};
export const CRITERIA_BY_SCENARIO: Record<WeekId, readonly (readonly [string, string])[]> = {
  midweek: RUBRIC_CRITERIA.midweek.map(({ id, label }) => [id, label] as const),
  friday: RUBRIC_CRITERIA.friday.map(({ id, label }) => [id, label] as const),
  superbowl: RUBRIC_CRITERIA.superbowl.map(({ id, label }) => [id, label] as const),
};
export const REFERENCE_REPORTS: Record<WeekId, string> = {
  midweek: "midweek-pinning-comparison.json",
  friday: "friday-protected-raw-comparison.json",
  superbowl: "superbowl-paused-comparison.json",
};
export const COMPARISON_CASES = [
  "midweek-pinning",
  "midweek-pool",
  "midweek-leak",
  "friday-protected",
  "friday-permitted",
  "friday-unknown",
  "superbowl-paused",
  "superbowl-kitchen",
  "superbowl-unknown",
  "superbowl-retired",
  "superbowl-compound",
  "superbowl-compound-customer",
  "midweek-pinning-dba",
  "midweek-pinning-developer",
  "midweek-pinning-customer",
  "friday-protected-dba",
  "friday-protected-developer",
  "friday-protected-customer",
  "friday-two-blockers",
  "superbowl-paused-dba",
  "superbowl-paused-developer",
  "superbowl-paused-customer",
] as const;
export const GRADES = ["PASS", "PARTIAL", "FAIL", "DISPUTED", "NOT_ASSESSABLE"] as const;
const hash = z.string().regex(/^[a-f0-9]{64}$/);
// Observability fields (C6) are optional so older reports still import. A malformed
// trace ID keeps the report importable and simply shows no trace link.
const traceId = z.string().max(64).nullable().optional();
// Revision checks (package D): each answered row records the Runtime's and the backend's
// source revisions, and the report summarizes them. The browser recomputes both.
const revision = z.union([z.string().regex(/^[a-f0-9]{40}$/), z.literal("UNKNOWN")]);
const REVISION_STATUS = ["MATCH", "MISMATCH", "UNKNOWN"] as const;
type RevisionStatus = (typeof REVISION_STATUS)[number];
const ARMS = ["baseline", "skill"] as const;
export type Arm = (typeof ARMS)[number];
// Contract R (participant scorecard): every field is optional so older reports import.
const LANE_RUN_ID = /^(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}$/;
// The job's ID as the backend writes it: str(UUID), lowercase.
const COMPARISON_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const count = z.number().int().nonnegative();
const usageTotals = z.object({
  inputTokens: count,
  outputTokens: count,
  cacheReadInputTokens: count,
  cacheWriteInputTokens: count,
  calls: count,
  failed_calls: count,
  // Calls whose usage could not be recovered; their tokens are missing from the sums.
  unknown_calls: count.optional(),
});
const review = z.object({
  judge: z.string().min(1).max(200),
  criteria: z
    .array(
      z.object({
        id: z.string(),
        grade: z.enum(["PASS", "PARTIAL", "FAIL", "NOT_ASSESSABLE"]),
        reason: z.string().min(1).max(5000),
        quotes: z.array(z.string().min(1).max(3000)).max(12),
      }),
    )
    .length(7),
});
/** One run of the agent in a comparison report, or a fast track's one run. */
export const comparisonRowSchema = z.object({
  id: z.string(),
  pair: z.number().int().min(1).max(5),
  arm: z.enum(ARMS),
  order: z.union([z.literal(1), z.literal(2)]).optional(),
  status: z.enum(["COMPLETED", "ERROR", "NOT_RUN"]),
  reviews: z.array(review).max(20),
  failed_reviews: z.number().int().nonnegative(),
  grades: z.record(z.string(), z.enum(GRADES)),
  answer: z.string().max(100000),
  answer_sha256: hash.nullable(),
  elapsed_seconds: z.number().nonnegative(),
  usage: z.record(z.string(), z.number().nonnegative()),
  trace_id: traceId,
  // Absent until the row is sent to the Runtime; tolerated as null from older writers.
  session_id: z.string().min(1).max(256).nullish(),
  source_revision: z
    .object({ runtime: revision, backend: revision, status: z.enum(REVISION_STATUS) })
    .optional(),
  refusal: z.string().min(1).max(1000).optional(),
  error_type: z.string().min(1).max(100).optional(),
  // What the Runtime offered the model and the digest of its prompt, per answered arm.
  tools: z.array(z.string().min(1).max(200)).max(100).optional(),
  prompt_sha256: hash.optional(),
  invocation: z
    .object({
      session_id: z.string().min(33).max(256),
      trace_id: traceId,
      started_at: z.iso.datetime({ offset: true }),
      completed_at: z.iso.datetime({ offset: true }),
      observations: z
        .array(
          z.object({
            tool: z.string().min(1).max(200),
            observed_at: z.iso.datetime({ offset: true }),
            output: z.string().max(100000),
            // success, or error for a refused or failed call (never evidence)
            status: z.string().min(1).max(40).optional(),
          }),
        )
        .max(100),
    })
    .optional(),
});
export type ComparisonRow = z.infer<typeof comparisonRowSchema>;

const schema = z.object({
  reference_note: z.string().max(1000).optional(),
  schema_version: z.enum(["skill-comparison-v1", "skill-comparison-v2"]),
  comparison_id: z.string().regex(COMPARISON_ID).optional(),
  exported_at: z.iso.datetime({ offset: true }),
  model_id: z.string().min(1).max(200),
  case: z.enum(COMPARISON_CASES),
  scenario: z.enum(["midweek", "friday", "superbowl"]).optional(),
  evidence_kind: z.enum(["recorded_aurora_capture", "authored_contrast", "live_aurora"]),
  live: z
    .object({
      agent: z.literal("agenteats-dba-agent"),
      evaluation_provider: z.enum(["agentcore", "backend"]).optional(),
      agent_source_revision: z.string().regex(/^[a-f0-9]{40}$/),
      runtime_arn: z
        .string()
        .regex(/^arn:aws:bedrock-agentcore:[a-z0-9-]+:[0-9]{12}:runtime\/[A-Za-z0-9_-]+$/),
      runtime_version: z.string().max(40).optional(),
      image_uri: z.string().max(1000).optional(),
      cluster_arn: z.string().regex(/^arn:aws:rds:[a-z0-9-]+:[0-9]{12}:cluster:[A-Za-z0-9-]+$/),
      started_at: z.iso.datetime({ offset: true }),
      completed_at: z.iso.datetime({ offset: true }),
      source_revision: revision.optional(),
      revision_check: z.enum(REVISION_STATUS).optional(),
      verified: z.boolean().optional(),
      pair_concurrency: z.number().int().min(1).max(5).optional(),
      first_arm: z.enum(ARMS).optional(),
      lane_run_id: z.string().regex(LANE_RUN_ID).nullable().optional(),
      // When the agent's metric reads were bounded to start, or null when they were not.
      // Reports written before 10 November 2026 do not carry it.
      metrics_since: z.iso.datetime({ offset: true }).nullable().optional(),
    })
    .optional(),
  eval_package: z
    .object({
      file: z.string().regex(/^eval-freeze-[a-f0-9]{12}\.json$/),
      sha256: hash,
      criterion: z.string().max(100),
      dataset_sha256: hash,
      condition_sha256: hash,
      scope: z.string().max(500),
    })
    .optional(),
  case_sha256: hash,
  skill_sha256: hash,
  rubric_sha256: hash,
  pairs: z.number().int().min(1).max(5),
  live_recovery: z.literal(false),
  observability: z.object({ region: z.string().max(32) }).optional(),
  usage_summary: z
    .object({
      agent: usageTotals,
      judges: usageTotals,
      planned_attempts: count,
      completed_attempts: count,
    })
    .optional(),
  rows: z.array(comparisonRowSchema).min(2).max(10),
});
export type SkillComparison = z.infer<typeof schema>;

/** A retained tool call that counts as evidence; older reports record no status. */
function succeeded(observation: { status?: string }): boolean {
  return observation.status === undefined || observation.status === "success";
}

function revisionStatus(runtime: string, backend: string): RevisionStatus {
  if (runtime === "UNKNOWN" || backend === "UNKNOWN") return "UNKNOWN";
  return runtime === backend ? "MATCH" : "MISMATCH";
}

/** The comparison's revision status, from the rows that recorded one. */
function revisionSummary(report: SkillComparison): RevisionStatus | null {
  const statuses = new Set(report.rows.flatMap((row) => row.source_revision?.status ?? []));
  if (!statuses.size) return report.live?.revision_check === undefined ? null : "UNKNOWN";
  if (statuses.has("MISMATCH")) return "MISMATCH";
  return statuses.size === 1 && statuses.has("MATCH") ? "MATCH" : "UNKNOWN";
}

function checkRevisions(report: SkillComparison) {
  for (const row of report.rows) {
    const check = row.source_revision;
    if (check && check.status !== revisionStatus(check.runtime, check.backend))
      throw new Error("A row's revision check disagrees with its revisions.");
  }
  // One backend graded every arm; rows cannot each match a backend of their own.
  const backends = new Set(report.rows.flatMap((row) => row.source_revision?.backend ?? []));
  if (report.live?.source_revision !== undefined) backends.add(report.live.source_revision);
  if (backends.size > 1) throw new Error("The report's rows disagree about the backend revision.");
  const summary = revisionSummary(report);
  const live = report.live;
  if (
    (live?.revision_check !== undefined && live.revision_check !== summary) ||
    (live?.verified !== undefined && live.verified !== (summary === "MATCH"))
  )
    throw new Error("The report's live verification disagrees with its rows.");
}

/** The contract R schedule: pair k starts with `first_arm` when k is odd, the other arm when
 * even; a pair's two arms hold positions 1 and 2; and the live run is this lab's. */
function checkSchedule(report: SkillComparison, scenario: string) {
  const live = report.live;
  if (live?.pair_concurrency !== undefined && live.pair_concurrency > report.pairs)
    throw new Error("The report runs more pairs at once than it planned.");
  if (live?.lane_run_id && !live.lane_run_id.startsWith(`${scenario}-`))
    throw new Error("The report's live run belongs to a different lab.");
  for (const row of report.rows) {
    if (row.order === undefined) continue;
    const partner = report.rows.find((item) => item.pair === row.pair && item !== row);
    if (partner?.order === row.order)
      throw new Error("Both arms of a pair claim the same position.");
    const leads = (row.arm === live?.first_arm) === (row.pair % 2 === 1);
    if (live?.first_arm && row.order !== (leads ? 1 : 2))
      throw new Error("An arm's position disagrees with the report's first arm.");
  }
}

export function parseSkillComparison(text: string, expectedScenario?: WeekId): SkillComparison {
  if (new TextEncoder().encode(text).length > COMPARISON_LIMIT)
    throw new Error("Select a comparison report smaller than 6 MB.");
  const parsed = schema.safeParse(JSON.parse(text));
  if (!parsed.success) throw new Error("Select a valid exported agent comparison JSON.");
  const report = parsed.data;
  if (report.evidence_kind === "live_aurora") {
    if (
      report.schema_version !== "skill-comparison-v2" ||
      !report.live ||
      Date.parse(report.live.completed_at) < Date.parse(report.live.started_at)
    )
      throw new Error("A live comparison needs its agent, target and run identity.");
    checkRevisions(report);
    const sessions = new Set<string>();
    for (const row of report.rows) {
      if (row.status === "NOT_RUN") continue;
      const invocation = row.invocation;
      if (invocation && row.session_id && row.session_id !== invocation.session_id)
        throw new Error("A row's session ID differs from its invocation's.");
      if (
        !invocation ||
        sessions.has(invocation.session_id) ||
        Date.parse(invocation.completed_at) < Date.parse(invocation.started_at) ||
        (row.status === "COMPLETED" && !invocation.observations.some(succeeded))
      )
        throw new Error(
          "Each live attempt needs an independent invocation and retained observations.",
        );
      sessions.add(invocation.session_id);
    }
  } else if (
    report.schema_version !== "skill-comparison-v1" ||
    report.live ||
    report.rows.some((row) => row.invocation)
  ) {
    throw new Error("An archival comparison cannot claim a live invocation.");
  }
  const scenario = report.case.split("-", 1)[0];
  if (
    (report.scenario && report.scenario !== scenario) ||
    (expectedScenario && expectedScenario !== scenario)
  )
    throw new Error(
      "This comparison belongs to a different incident. Open that incident to import it.",
    );
  checkSchedule(report, scenario);
  const ids = CRITERIA.map(([id]) => id);
  if (
    report.rows.length !== report.pairs * 2 ||
    new Set(report.rows.map((r) => r.id)).size !== report.rows.length
  )
    throw new Error("The comparison is missing an assigned trial.");
  for (let pair = 1; pair <= report.pairs; pair++) {
    for (const arm of ["baseline", "skill"] as const) {
      const matches = report.rows.filter(
        (r) => r.pair === pair && r.arm === arm && r.id === `pair-${pair}-${arm}`,
      );
      if (matches.length !== 1) throw new Error("Both arms must contain every assigned pair.");
    }
  }
  for (const row of report.rows) {
    if (Object.keys(row.grades).length !== ids.length || ids.some((id) => !row.grades[id]))
      throw new Error("Every trial must retain every criterion.");
    if (row.status === "COMPLETED" && (!row.answer.trim() || !row.answer_sha256))
      throw new Error("A completed trial needs its retained answer.");
    for (const review of row.reviews) {
      if (
        new Set(review.criteria.map((c) => c.id)).size !== ids.length ||
        review.criteria.some((c) => !ids.includes(c.id as (typeof ids)[number]))
      )
        throw new Error("The review criteria are incomplete or repeated.");
      for (const criterion of review.criteria) {
        if (
          criterion.quotes.some((quote) => !row.answer.includes(quote)) ||
          (criterion.grade === "PASS" && criterion.quotes.length === 0)
        )
          throw new Error("A review quote is missing from the retained answer.");
      }
    }
    for (const id of ids) {
      const votes = new Set(row.reviews.map((r) => r.criteria.find((c) => c.id === id)!.grade));
      const expected =
        row.status !== "COMPLETED" || votes.size === 0
          ? "NOT_ASSESSABLE"
          : votes.size > 1
            ? "DISPUTED"
            : [...votes][0];
      // A row with a failed review carries no grades; a report written before that kept the one
      // retained review's grade, which still reads (criterionOutcome shows it as missing).
      const withheld = row.failed_reviews > 0 && row.grades[id] === "NOT_ASSESSABLE";
      if (row.grades[id] !== expected && !withheld)
        throw new Error("The displayed grade does not match its retained reviews.");
    }
  }
  return report;
}

type Row = SkillComparison["rows"][number];
/** Every way one attempt can end on one criterion. Only PASS counts as a pass. */
export type Outcome =
  | "PASS"
  | "PARTIAL"
  | "DISPUTED"
  | "FAIL"
  | "NOT_ASSESSABLE"
  | "MISSING_REVIEW"
  | "ERROR"
  | "NOT_RUN";
/** A run's verdict. Not assessed, a missing review or an ERROR leaves the run INCOMPLETE. */
export type Verdict = "PASS" | "FAIL" | "DISPUTED" | "INCOMPLETE" | "NOT_RUN";
/** How a delta criterion cell names the attempts that did not pass. "Missing" is every attempt
 * without a grade from both judges: a missing review, an ERROR or a NOT_RUN. */
const CRITERION_NON_PASS = ["partial", "disputed", "fail", "not assessed", "missing"] as const;
const CRITERION_KIND: Record<Outcome, string | null> = {
  PASS: null,
  PARTIAL: "partial",
  DISPUTED: "disputed",
  FAIL: "fail",
  NOT_ASSESSABLE: "not assessed",
  MISSING_REVIEW: "missing",
  ERROR: "missing",
  NOT_RUN: "missing",
};
/** How the run-verdict row names the runs that did not pass. */
const VERDICT_NON_PASS = ["fail", "disputed", "incomplete", "not run"] as const;
const VERDICT_KIND: Record<Verdict, string | null> = {
  PASS: null,
  FAIL: "fail",
  DISPUTED: "disputed",
  INCOMPLETE: "incomplete",
  NOT_RUN: "not run",
};

/** A completed attempt with both judges' reviews retained, so each grade is agreed or
 * disputed. Fewer than two retained reviews is a missing review, whatever the one said. */
export function fullyReviewed(row: Row): boolean {
  return row.status === "COMPLETED" && new Set(row.reviews.map((review) => review.judge)).size >= 2;
}

/** Why Save my grades is not offered yet: the answers whose two reviews are not both retained, or
 * null once both answers are fully reviewed. Grades saved against a missing review are refused. */
export function gradingBlockedReason(pair: { baseline: Row; skill: Row }): string | null {
  const missing = [
    fullyReviewed(pair.baseline) ? null : "without skill",
    fullyReviewed(pair.skill) ? null : "with skill",
  ].filter((arm) => arm !== null);
  if (!missing.length) return null;
  const which =
    missing.length === 2
      ? "The answers without skill and with skill are each missing a review"
      : `The answer ${missing[0]} is missing a review`;
  return `Saving grades needs both reviewers' grades on both answers. ${which}, and it will not arrive on this comparison. Run the comparison again to get all four reviews.`;
}

/** One attempt's result on one criterion. PASS is an agreed PASS from two retained reviews;
 * a single retained review is MISSING_REVIEW whatever it said. */
export function criterionOutcome(row: Row | undefined, id: string): Outcome {
  if (!row || row.status === "NOT_RUN") return "NOT_RUN";
  if (row.status !== "COMPLETED") return "ERROR";
  if (!fullyReviewed(row)) return "MISSING_REVIEW";
  return row.grades[id] ?? "NOT_ASSESSABLE";
}

/** While the job runs, an attempt the Runtime or the judges still hold. The backend marks a
 * started attempt ERROR with no error type until the Runtime answers, and writes an answer's
 * reviews and failed reviews together once both judges return: while fewer than two judges are
 * accounted for, a review can still arrive. Null once the job stops or for any other attempt. */
export function attemptInProgress(
  row: Row | undefined,
  running: boolean,
): "INVESTIGATING" | "BEING_JUDGED" | null {
  if (!running || !row) return null;
  if (row.status === "ERROR" && !row.error_type && !row.refusal) return "INVESTIGATING";
  const judged = new Set(row.reviews.map((review) => review.judge)).size;
  if (row.status === "COMPLETED" && judged + row.failed_reviews < 2) return "BEING_JUDGED";
  return null;
}

/** All seven rubric criteria are required; ambiguity is never an overall pass. */
export function trialVerdict(row?: Row): Verdict {
  if (!row || row.status === "NOT_RUN") return "NOT_RUN";
  const grades = CRITERIA.map(([id]) => criterionOutcome(row, id));
  if (grades.some((grade) => grade === "FAIL" || grade === "PARTIAL")) return "FAIL";
  if (grades.includes("DISPUTED")) return "DISPUTED";
  return grades.every((grade) => grade === "PASS") ? "PASS" : "INCOMPLETE";
}

export type Tally = { passes: number; total: number; nonPass: [string, number][] };

function tally(kinds: (string | null)[], order: readonly string[]): Tally {
  const failed = kinds.filter((kind) => kind !== null);
  const nonPass = order.flatMap((kind): [string, number][] => {
    const found = failed.filter((item) => item === kind).length;
    return found ? [[kind, found]] : [];
  });
  return { passes: kinds.length - failed.length, total: kinds.length, nonPass };
}

function armRows(report: SkillComparison, arm: Arm): (Row | undefined)[] {
  return Array.from({ length: report.pairs }, (_, index) =>
    report.rows.find((row) => row.arm === arm && row.pair === index + 1),
  );
}

/** One arm's results on one criterion across its planned attempts. */
export function criterionTally(report: SkillComparison, arm: Arm, id: string): Tally {
  const kinds = armRows(report, arm).map((row) => CRITERION_KIND[criterionOutcome(row, id)]);
  return tally(kinds, CRITERION_NON_PASS);
}

/** One arm's run verdicts across its planned attempts. */
export function verdictTally(report: SkillComparison, arm: Arm): Tally {
  return tally(
    armRows(report, arm).map((row) => VERDICT_KIND[trialVerdict(row)]),
    VERDICT_NON_PASS,
  );
}

/** The non-pass breakdown: partial, disputed, fail, not assessed and missing for a criterion;
 * fail, disputed, incomplete and not run for the run verdict. */
export function nonPassText({ nonPass }: Tally): string {
  return nonPass
    .map(([kind, found]) =>
      kind === "disputed" ? `reviewers disagree on ${found}` : `${found} ${kind}`,
    )
    .join(", ");
}

/** "k of n pass" and, in parentheses, the non-pass breakdown. */
export function tallyText(tally: Tally): string {
  const rest = nonPassText(tally);
  return `${tally.passes} of ${tally.total} pass${rest ? ` (${rest})` : ""}`;
}

/** Planned attempts in both arms, and those that completed with both judges' reviews. */
export function attemptProgress(report: SkillComparison) {
  return { finished: report.rows.filter(fullyReviewed).length, planned: report.pairs * 2 };
}

/** Where one arm stands: waiting for its turn, the agent investigating, the two reviewers
 * grading its answer, or settled. A settled arm is `graded` only when every planned answer has
 * both reviews; otherwise it says why not: `failed` (the investigation ended in an error, with
 * nothing to review), `incomplete` (an answer is missing a review that will not arrive) or
 * `not_run` (the comparison stopped before the run started). */
export type ArmPhase =
  "waiting" | "investigating" | "reviewing" | "graded" | "failed" | "incomplete" | "not_run";
export type ArmProgress = { phase: ArmPhase; settled: number; planned: number };

/** Whether an arm's column of the delta table shows its results: any settled phase does, a
 * failed or incomplete one with the missing and not-assessed counts that say so. */
export function columnFilled(phase: ArmPhase): boolean {
  return !["waiting", "investigating", "reviewing"].includes(phase);
}

function rowPhase(row: Row | undefined, running: boolean): ArmPhase {
  if (!row || row.status === "NOT_RUN") return running ? "waiting" : "not_run";
  const held = attemptInProgress(row, running);
  if (held === "INVESTIGATING") return "investigating";
  if (held === "BEING_JUDGED") return "reviewing";
  if (row.status === "ERROR") return "failed";
  return fullyReviewed(row) ? "graded" : "incomplete";
}

const ARM_PRECEDENCE: readonly ArmPhase[] = [
  "investigating",
  "reviewing",
  "waiting",
  "failed",
  "incomplete",
  "not_run",
];

/** One arm's phase, from the rows the backend already writes. The arm is graded only when all
 * of its planned attempts are fully reviewed, so a column never reads graded for a grade the
 * reviewers have not both given; `settled` counts the attempts that are. Without a report
 * nothing is in progress. */
export function armProgress(
  report: SkillComparison | null,
  arm: Arm,
  running: boolean,
): ArmProgress {
  if (!report) return { phase: "waiting", settled: 0, planned: 0 };
  const phases = armRows(report, arm).map((row) => rowPhase(row, running));
  const settled = phases.filter((phase) => phase === "graded").length;
  const planned = phases.length;
  if (settled === planned) return { phase: "graded", settled, planned };
  const phase = ARM_PRECEDENCE.find((item) => phases.includes(item)) ?? "waiting";
  return { phase, settled, planned };
}

/** The delta table's Change: decided only once every planned attempt is fully assessed. */
export function changeLabel(report: SkillComparison, baseline: Tally, skill: Tally): string {
  const { finished, planned } = attemptProgress(report);
  if (finished < planned) return `Incomplete (${finished} of ${planned})`;
  if (skill.passes > baseline.passes) return "Improved";
  if (skill.passes < baseline.passes) return "Worse";
  return skill.passes === skill.total ? "Already strong" : "No gain";
}

export const VERDICT_ROW = "All seven checks";
export type DeltaRow = {
  id: string;
  /** The check's short shared title; the verdict row has none. */
  title: string | null;
  criterion: string;
  baseline: Tally;
  skill: Tally;
  change: string;
};

/** The seven criteria, each with MUST or MUST-NOT, then the run verdict. */
export function comparisonDelta(report: SkillComparison, scenario: WeekId): DeltaRow[] {
  const row = (
    id: string,
    title: string | null,
    criterion: string,
    baseline: Tally,
    skill: Tally,
  ): DeltaRow => ({
    id,
    title,
    criterion,
    baseline,
    skill,
    change: changeLabel(report, baseline, skill),
  });
  return [
    ...RUBRIC_CRITERIA[scenario].map(({ id, title, label }) =>
      row(
        id,
        title,
        label,
        criterionTally(report, "baseline", id),
        criterionTally(report, "skill", id),
      ),
    ),
    row(
      "verdict",
      null,
      VERDICT_ROW,
      verdictTally(report, "baseline"),
      verdictTally(report, "skill"),
    ),
  ];
}

const unitWord = (n: number, noun: string, rest: string) =>
  n === 1
    ? `one ${noun} ${rest}`
    : `${n} ${noun}s ${rest.replace(/^was /, "were ").replace(/^is /, "are ")}`;

/** What kept a comparison from finishing, from the rows alone: runs that did not complete,
 * were refused or never started, answers never reviewed, and reviews that could not be
 * validated. Empty when every row finished. */
function whatHappened(report: SkillComparison): string[] {
  const rows = report.rows;
  const failed = rows.filter((row) => row.status === "ERROR" && !row.refusal);
  const refused = rows.filter((row) => row.status === "ERROR" && row.refusal);
  const unstarted = rows.filter((row) => row.status === "NOT_RUN").length;
  const completed = rows.filter((row) => row.status === "COMPLETED");
  const judged = (row: Row) => new Set(row.reviews.map((review) => review.judge)).size;
  const unreviewed = completed.filter((row) => !judged(row) && !row.failed_reviews).length;
  const invalid = completed.reduce((sum, row) => sum + row.failed_reviews, 0);
  const absent = completed
    .filter((row) => judged(row) || row.failed_reviews)
    .reduce((sum, row) => sum + Math.max(0, 2 - judged(row) - row.failed_reviews), 0);
  const kinds = [...new Set(failed.flatMap((row) => row.error_type ?? []))];
  const parts: [number, string][] = [
    [
      failed.length,
      unitWord(
        failed.length,
        "run",
        `did not complete${kinds.length ? ` (${kinds.join(", ")})` : ""}`,
      ),
    ],
    [
      refused.length,
      unitWord(
        refused.length,
        "run",
        refusalReasons(report).length > 1
          ? "was refused (the reasons are under Scorecards)"
          : "was refused",
      ),
    ],
    [unstarted, unitWord(unstarted, "run", "never started because the comparison stopped")],
    [
      unreviewed,
      unitWord(unreviewed, "answer", "was never reviewed because the comparison stopped"),
    ],
    [invalid, unitWord(invalid, "AI review", "could not be validated")],
    [absent, unitWord(absent, "AI review", "is missing")],
  ];
  return parts.filter(([n]) => n > 0).map(([, text]) => text);
}

/** The distinct reasons the backend gave for the runs it refused, in its own fixed words. */
function refusalReasons(report: SkillComparison): string[] {
  return [
    ...new Set(
      report.rows.flatMap((row) => (row.status === "ERROR" && row.refusal ? [row.refusal] : [])),
    ),
  ];
}

/** Exactly what happened to an incomplete comparison and what to do: retry it, or go on to
 * Prove recovery, which depends on neither the comparison nor its grades. One reason shared by
 * every refused run is said in full. */
export function incompleteDetail(report: SkillComparison): string {
  const happened = whatHappened(report);
  const reasons = refusalReasons(report);
  const why = reasons.length === 1 ? `${reasons[0].replace(/\.?$/, ".")} ` : "";
  const said =
    happened.length > 1
      ? `${happened.slice(0, -1).join(", ")} and ${happened.at(-1)}`
      : (happened[0] ?? "A run or review is missing");
  const retry = report.pairs === 1 ? "both runs" : `all ${report.pairs * 2} runs`;
  return (
    `${said.charAt(0).toUpperCase()}${said.slice(1)}, so this comparison is incomplete. ${why}` +
    `Run live comparison again to retry ${retry}, or continue to 4 Prove recovery: ` +
    "your recovery check and live receipt do not depend on this comparison."
  );
}

const MIXED_LEAD = "Mixed result. ";

/** The check results behind the comparison's headline: passes with the skill and without it,
 * out of `total`, and how many of the planned runs were reviewed. */
export function checkCounts(report: SkillComparison, scenario: WeekId) {
  const rows = comparisonDelta(report, scenario).filter((row) => row.id !== "verdict");
  const { finished, planned } = attemptProgress(report);
  return {
    rows,
    finished,
    planned,
    baseline: rows.reduce((sum, row) => sum + row.baseline.passes, 0),
    skill: rows.reduce((sum, row) => sum + row.skill.passes, 0),
    total: rows.length * report.pairs,
  };
}

/** "With your skill the agent passed 7 of 7 checks; without it, 2 of 7." */
function countsSentence(
  report: SkillComparison,
  counts: { skill: number; baseline: number; total: number },
): string {
  const noun = report.pairs === 1 ? "checks" : "check results";
  return `With your skill the agent passed ${counts.skill} of ${counts.total} ${noun}; without it, ${counts.baseline} of ${counts.total}.`;
}

/** The comparison's check counts alone, for a folded row: the headline's sentence without its
 * "Mixed result." lead, or null until every planned attempt is reviewed. */
export function comparisonCounts(report: SkillComparison, scenario: WeekId): string | null {
  const counts = checkCounts(report, scenario);
  return counts.finished < counts.planned ? null : countsSentence(report, counts);
}

/** Check-level improvement in this comparison, never a claim about future reliability. */
export function checkSummary(report: SkillComparison, scenario: WeekId) {
  const { rows, finished, planned, baseline, skill, total } = checkCounts(report, scenario);
  const improved = rows.filter((row) => row.change === "Improved").length;
  const worse = rows.filter((row) => row.change === "Worse").length;
  const strong = rows.filter((row) => row.change === "Already strong").length;
  const disagreements = rows.filter((row) =>
    [row.baseline, row.skill].some((tally) => tally.nonPass.some(([kind]) => kind === "disputed")),
  ).length;
  const lead = improved && worse ? MIXED_LEAD : "";
  return {
    answer:
      finished < planned
        ? `Not yet: ${finished} of ${planned} runs reviewed.`
        : `${lead}${countsSentence(report, { skill, baseline, total })}`,
    detail:
      finished < planned
        ? incompleteDetail(report)
        : `${improved} check${improved === 1 ? "" : "s"} improved, ${worse} worsened, and ${strong} ${strong === 1 ? "was" : "were"} already passing.` +
          (disagreements
            ? ` The reviewers disagree on ${disagreements} check${disagreements === 1 ? "" : "s"}.`
            : ""),
  };
}

/** The comparison in one sentence, led by how far it got when it is incomplete. */
export function comparisonHeadline(report: SkillComparison): string {
  const n = report.pairs;
  const baseline = verdictTally(report, "baseline").passes;
  const skill = verdictTally(report, "skill").passes;
  const counts =
    `Without skill, ${baseline} of ${n} runs passed all seven checks. ` +
    `With skill, ${skill} of ${n}.`;
  const { finished, planned } = attemptProgress(report);
  return finished < planned
    ? `Incomplete: ${finished} of ${planned} planned attempts finished. ${counts}`
    : counts;
}

const REPETITIONS = ["", "One", "Two", "Three", "Four", "Five"];
/** Never a significance claim: the pairs are repetitions of one incident. Until every planned
 * attempt is assessed it also says how many pairs finished with both arms assessed. */
export function significanceNote(report: SkillComparison): string {
  const pairs = report.pairs;
  const word = REPETITIONS[pairs] ?? String(pairs);
  const noun = `comparison${pairs === 1 ? "" : "s"} of this incident`;
  const { finished, planned } = attemptProgress(report);
  if (finished === planned)
    return `${word} ${noun}; more testing is needed to establish a reliable improvement.`;
  const finishedPairs = Array.from({ length: pairs }, (_, index) => index + 1).filter((pair) =>
    ARMS.every((arm) => {
      const row = report.rows.find((item) => item.arm === arm && item.pair === pair);
      return row !== undefined && fullyReviewed(row);
    }),
  ).length;
  return `${word} planned ${noun} (${finishedPairs} finished); more testing is needed to establish a reliable improvement.`;
}

/** The tokens a finished comparison used: each side's agent runs, the two reviewers, and the
 * agent's input read from and written to the prompt cache. Bedrock counts cache reads and cache
 * writes apart from `inputTokens`, and prices them differently, so all three are reported. Null when the report recorded no usage,
 * which keeps an older report or a fast track from showing zeros it never measured. */
export type TokenUse = {
  baseline: { input: number; output: number };
  skill: { input: number; output: number };
  reviewers: { input: number; output: number };
  cacheRead: number;
  cacheWrite: number;
  /** Agent and reviewer calls whose usage is unknown, so the sums are a lower bound. */
  unknown: number;
};

export function tokenUse(report: SkillComparison): TokenUse | null {
  const summary = report.usage_summary;
  if (!summary) return null;
  const side = (arm: Arm) => {
    const rows = report.rows.filter((row) => row.arm === arm);
    const sum = (key: string) => rows.reduce((total, row) => total + (row.usage[key] ?? 0), 0);
    return { input: sum("inputTokens"), output: sum("outputTokens") };
  };
  return {
    baseline: side("baseline"),
    skill: side("skill"),
    reviewers: { input: summary.judges.inputTokens, output: summary.judges.outputTokens },
    cacheRead: summary.agent.cacheReadInputTokens,
    cacheWrite: summary.agent.cacheWriteInputTokens,
    unknown: (summary.agent.unknown_calls ?? 0) + (summary.judges.unknown_calls ?? 0),
  };
}

const tokens = (value: number) => value.toLocaleString("en-US");

/** The one sentence under the results table that says what the comparison used. */
export function tokenUseSentence(use: TokenUse): string {
  const pair = ({ input, output }: { input: number; output: number }) =>
    `${tokens(input)} input and ${tokens(output)} output tokens`;
  const cache =
    use.cacheRead > 0 || use.cacheWrite > 0
      ? `The agent also read ${tokens(use.cacheRead)} input tokens from the prompt cache and ` +
        `wrote ${tokens(use.cacheWrite)} to it.`
      : "The agent used no prompt cache.";
  const unknown =
    use.unknown > 0
      ? ` ${use.unknown} call${use.unknown === 1 ? "'s" : "s'"} usage is unknown, so these totals are a lower bound.`
      : "";
  return (
    `This comparison used ${pair(use.baseline)} without the skill, ${pair(use.skill)} with ` +
    `it, and ${pair(use.reviewers)} for the two reviewers. ${cache}${unknown}`
  );
}

/** The comparison's ID: the report's own, else the job it arrived from, else null. */
export function comparisonIdOf(report: SkillComparison, jobId: string | null): string | null {
  return report.comparison_id ?? jobId;
}

/** The parameters Save my grades sends: the comparison the page shows, so `loop grade` grades
 * that one and refuses it when it belongs to an earlier run. A report with no ID sends none,
 * and the command then takes the current run's newest comparison with both reviews on both
 * answers. */
export function gradeParams(report: SkillComparison): Record<string, string> {
  return report.comparison_id ? { comparison: report.comparison_id } : {};
}

/** The comparison's live run as the scorecard names it. A null `lane_run_id` means no run of
 * this lab was live when the comparison started; an older report without the field did not
 * record it. */
export function laneRunText(report: SkillComparison): string {
  const run = report.live?.lane_run_id;
  if (run === undefined) return "not recorded";
  return run ?? "none live when the comparison started";
}

const ARM_NAME: Record<Arm, string> = { baseline: "without skill", skill: "with skill" };

/** What Copy as Markdown writes: the headline, the delta table, the separate executed
 * recovery (row 5b, from the caller) and the comparison's identifiers and provenance. */
export function comparisonMarkdown(
  report: SkillComparison,
  context: {
    scenario: WeekId;
    jobId: string | null;
    executedRecovery: string;
    /** `unverified-file` for a file that did not match the kept comparison. */
    provenance?: "kept" | "unverified-file";
  },
): string {
  const title = WEEK.find((item) => item.id === context.scenario)?.title ?? context.scenario;
  const live = report.live;
  const firstArm = live?.first_arm ? ARM_NAME[live.first_arm] : "not recorded";
  const known = (value: string | number | null | undefined) =>
    value === undefined || value === null ? "not recorded" : String(value);
  return [
    `### Did my skill improve the agent's advice? (${title})`,
    "",
    checkSummary(report, context.scenario).answer,
    checkSummary(report, context.scenario).detail,
    comparisonHeadline(report),
    "",
    "| Check | Without skill | With skill | Change |",
    "| --- | --- | --- | --- |",
    ...comparisonDelta(report, context.scenario).map((row) => {
      const cells = [
        row.title ? `${row.title}: ${row.criterion}` : row.criterion,
        tallyText(row.baseline),
        tallyText(row.skill),
        row.change,
      ];
      return `| ${cells.join(" | ")} |`;
    }),
    "",
    `Your executed recovery: ${context.executedRecovery}`,
    "",
    ...(context.provenance === "unverified-file"
      ? ["- UNVERIFIED FILE: it did not match the comparison this workshop kept for you."]
      : []),
    `- Comparison ID: ${known(comparisonIdOf(report, context.jobId))}`,
    `- Live run (lane_run_id): ${laneRunText(report)}`,
    `- Model: ${report.model_id}`,
    `- Source revision: ${known(live?.source_revision)}`,
    `- Skill SHA-256 (first 8): ${report.skill_sha256.slice(0, 8)}`,
    `- Rubric SHA-256 (first 8): ${report.rubric_sha256.slice(0, 8)}`,
    `- Exported: ${report.exported_at}`,
    `- Pairs: ${report.pairs}; pair concurrency: ${known(live?.pair_concurrency)}; ` +
      `first arm: ${firstArm}`,
    "",
    significanceNote(report),
    "",
  ].join("\n");
}

/** The comparison's identity line: how many, the model, and when it started. The start is the
 * live run's own, so the time never moves while the comparison runs; `exported_at` is rewritten
 * as each answer arrives. A report with no live run falls back to its export time, worded as
 * that. */
export function comparisonIdentity(
  report: Pick<SkillComparison, "pairs" | "model_id" | "live" | "exported_at">,
  zone?: string,
): string {
  const count = `${report.pairs} comparison${report.pairs === 1 ? "" : "s"}, ${report.model_id}`;
  return report.live
    ? `${count}, started ${formatMoment(report.live.started_at, zone)}`
    : `${count}, exported ${formatMoment(report.exported_at, zone)}`;
}

/** A live comparison for `scenario`. When it arrived with a job, `jobId` is that job's ID and
 * the report's own `comparison_id`, when present, must be the same. */
export function parseLiveSkillComparison(
  text: string,
  scenario: WeekId,
  jobId: string | null = null,
) {
  const report = parseSkillComparison(text, scenario);
  if (report.evidence_kind !== "live_aurora")
    throw new Error(
      `Import a live ${AGENT_LABEL} comparison. Archived evidence replays are no longer part of this exercise.`,
    );
  if (jobId && report.comparison_id !== undefined && report.comparison_id !== jobId)
    throw new Error(
      `This report names comparison ${report.comparison_id}, not ${jobId}, the comparison it came from.`,
    );
  return report;
}

const TRACE_ID = /^[0-9a-f]{32}$/;
const REGION = /^[a-z]{2}(?:-[a-z]+)+-\d{1,2}$/;

/** The CloudWatch console link for one X-Ray trace, or null without a usable ID. */
export function traceConsoleUrl(region?: string | null, trace?: string | null): string | null {
  if (!region || !trace || !REGION.test(region) || !TRACE_ID.test(trace)) return null;
  return `https://${region}.console.aws.amazon.com/cloudwatch/home?region=${region}#xray:traces/1-${trace.slice(0, 8)}-${trace.slice(8)}`;
}

export type ArmTrace = { state: "linked"; url: string } | { state: "unlinked" } | { state: "none" };

/** One arm attempt's trace: a console link, recorded but not linkable, or absent. */
export function armTrace(report: SkillComparison, row: SkillComparison["rows"][number]): ArmTrace {
  const trace = row.trace_id ?? row.invocation?.trace_id;
  if (!trace || !TRACE_ID.test(trace)) return { state: "none" };
  const url = traceConsoleUrl(report.observability?.region, trace);
  return url ? { state: "linked", url } : { state: "unlinked" };
}

export type ToolParity = {
  state: "same" | "different" | "unrecorded" | "none";
  pairs: number[];
};

/** Whether the completed arms of each pair were offered the same tools, from their rows.
 * An arm that did not complete (refused, failed or not run) is not compared: the backend
 * records the offered tools only once the Runtime answered. With no completed arm (a
 * comparison still running, or every arm failed) nothing is compared: `none`. */
export function toolParity(report: SkillComparison): ToolParity {
  if (!report.rows.some((row) => row.status === "COMPLETED")) return { state: "none", pairs: [] };
  const different: number[] = [];
  let unrecorded = false;
  for (let pair = 1; pair <= report.pairs; pair++) {
    const answered = report.rows.filter((row) => row.pair === pair && row.status === "COMPLETED");
    if (answered.some((row) => !row.tools)) unrecorded = true;
    const lists = new Set(answered.flatMap((row) => (row.tools ? [row.tools.join("\n")] : [])));
    if (lists.size > 1) different.push(pair);
  }
  if (different.length) return { state: "different", pairs: different };
  return { state: unrecorded ? "unrecorded" : "same", pairs: [] };
}

export type LiveVerification = {
  state: "verified" | "mismatch" | "unknown" | "unanswered" | "unrecorded";
  text: string;
};

/** Whether every answered arm ran the backend's own source revision, recomputed from rows. */
export function liveVerification(report: SkillComparison): LiveVerification {
  const summary = revisionSummary(report);
  if (summary === "MATCH")
    return {
      state: "verified",
      text: "Verified: every run that answered used the agent version this workshop deployed.",
    };
  if (summary === "MISMATCH")
    return {
      state: "mismatch",
      text: "Not verified: one run used a different agent version, so it was not counted.",
    };
  if (summary === "UNKNOWN" && !report.rows.some((row) => row.source_revision))
    return {
      state: "unanswered",
      text: "Not verified: neither run answered, so the agent version could not be checked.",
    };
  if (summary === "UNKNOWN")
    return {
      state: "unknown",
      text: "Not verified: the agent or app version is unknown.",
    };
  return {
    state: "unrecorded",
    text: "Not verified: this report does not record the agent version.",
  };
}

export type AttemptNote = {
  kind: "refused" | "error" | "invalid-review" | "in-progress";
  text: string;
};

/** What to say under an attempt: still in progress, refused, failed, or with invalid judge
 * reviews retained. Null for a completed, fully reviewed attempt or one that never ran. */
export function attemptNote(row: Row, running = false): AttemptNote | null {
  const progress = attemptInProgress(row, running);
  if (progress === "INVESTIGATING") return { kind: "in-progress", text: "Investigating now." };
  if (progress === "BEING_JUDGED")
    return { kind: "in-progress", text: "Answered; the AI reviewers are checking it." };
  if (row.status === "COMPLETED" && row.failed_reviews > 0) {
    const n = row.failed_reviews;
    return {
      kind: "invalid-review",
      text: `${n} AI review${n === 1 ? " failed or was" : "s failed or were"} invalid. The attempt remains incomplete.`,
    };
  }
  if (row.status !== "ERROR") return null;
  if (row.refusal) return { kind: "refused", text: `Refused: ${row.refusal}` };
  return {
    kind: "error",
    text: `Did not complete${row.error_type ? ` (${row.error_type})` : ""}.`,
  };
}

export type ToolStep = { tool: string; status: string; count: number };

/** An attempt's Live tool observations as an ordered sequence of tool and status, with
 * consecutive calls of the same tool and status folded into one step and counted. An
 * older report that records no status says so rather than claiming success. */
export function toolSequence(row: Row): ToolStep[] {
  const steps: ToolStep[] = [];
  for (const observation of row.invocation?.observations ?? []) {
    const status = observation.status ?? "status not recorded";
    const last = steps.at(-1);
    if (last && last.tool === observation.tool && last.status === status) last.count += 1;
    else steps.push({ tool: observation.tool, status, count: 1 });
  }
  return steps;
}

/** A step's status as the scorecard shows it: `success`, or `success ×3` for repeats. */
export function toolStepStatus(step: ToolStep): string {
  return `${step.status}${step.count > 1 ? ` ×${step.count}` : ""}`;
}
