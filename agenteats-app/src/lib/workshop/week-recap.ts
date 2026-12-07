import { fastTrackListSchema, fastTrackedRun, hasFastTrack, solutionWrote } from "./fast-track";
import { parseLabReport } from "./lab-reports";
import { parseLiveReceipt, type LiveReceipt } from "./live-receipt";
import type { ParticipantReport } from "./participant-report";
import { personById } from "./people";
import { loadArtifacts, loadJournal } from "./lab-records";
import { loadCases } from "./practice-cases";
import { RECOVERY_READS } from "./recovery-reads";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import { parseRetained, type RetainedComparison } from "./retained-comparisons";
import {
  attemptProgress,
  comparisonDelta,
  parseLiveSkillComparison,
  type SkillComparison,
} from "./skill-comparison";
import { DAY, WEEK, WEEK_IDS, leadCustomerOf, type WeekId } from "./week";
import {
  loadWorkspaceFile,
  receiptRunMessage,
  reportMatchesEvaluator,
  type ReceiptFile,
  type ReportFile,
} from "./workspace-files";

/* Your week: one card that sums up the participant's AgentEats week across the three labs. Each
 * row reads only what the lab already loads: the newest finished comparison the backend kept,
 * the live receipt of the lab's current run (Return to customer's own rule) and the latest
 * `submit` report with the expected result of each of its cases. Nothing here invents a count:
 * a part with nothing behind it says so, and a lab with nothing at all is Not yet done. */

/** Where each lab's lead customer orders, and the incident in one sentence. */
export const WEEK_STORY: Record<WeekId, { place: string; story: string }> = {
  midweek: {
    place: "Lower East Side",
    story: "A release pinned the RDS Proxy's connections, and the checkout service failed.",
  },
  friday: {
    place: "Bed-Stuy",
    story: "The weekly payout job held Red Hook Wings' row, and orders there timed out.",
  },
  superbowl: {
    place: "Chelsea",
    story: "Paid orders reached no kitchen, and an idle export kept VACUUM from cleaning up.",
  },
};

/** The newest comparison the backend kept for the lab, once every planned run was reviewed; or,
 * with none, that the run the receipt names was fast-tracked: the agent ran once, not graded. */
export type ComparisonInput =
  | { state: "report"; report: SkillComparison }
  | { state: "none" }
  | { state: "unread" }
  | { state: "fast-tracked" };
/** A lab's receipt: the receipt route's answer, or the open lab's own confirmed receipt, which
 * Return to customer already holds to the current run. */
export type ReceiptInput =
  | { state: "file"; file: ReceiptFile }
  | { state: "confirmed"; receipt: LiveReceipt | null }
  | { state: "missing" }
  | { state: "unread" };
/** A lab's latest `submit` report: the report route's answer, or the open lab's own loaded
 * report with whether it tested an earlier `evaluator.py`. */
export type ReportInput =
  | { state: "file"; file: ReportFile }
  | { state: "loaded"; report: ParticipantReport | null; earlier: boolean }
  | { state: "missing" }
  | { state: "unread" };
/** Whose recovery check ran on the lab's current run. After a fast track the workshop's solution
 * may have written `evaluator.py` (`solutionWrote`, the rule the Evidence trail uses): then it is
 * the `solution`'s, never the participant's own. `unknown` when the records cannot place it. */
export type CheckOrigin = "own" | "solution" | "unknown";
export type CaseExpectation = { name: string; suite: string; expected: boolean };
export type LabWeekInput = {
  comparison: ComparisonInput;
  receipt: ReceiptInput;
  report: ReportInput;
  /** Each case's expected result, as `inspect` lists them; null when it was not read. */
  cases: readonly CaseExpectation[] | null;
  /** Whose recovery check ran; `own` when omitted, as on a lab done by hand. */
  checkOrigin?: CheckOrigin;
};

export type Lift =
  | { kind: "none" }
  | { kind: "unread" }
  | { kind: "fast-tracked" }
  | { kind: "graded"; without: number; with: number; total: number; pairs: number };
export type ReceiptResult =
  | { kind: "none" }
  | { kind: "unread" }
  | { kind: "recovered" | "not-proven"; passed: number; total: number };
export type SuiteRejections = { rejected: number; incomplete: number };
export type SuiteCases = { passed: number; total: number };
export type CheckResult =
  | { kind: "none" }
  | { kind: "unread" }
  | { kind: "earlier" }
  | {
      kind: "rejected";
      rejected: number;
      incomplete: number;
      practice: SuiteRejections | null;
      regression: SuiteRejections | null;
      example: string | null;
    }
  | { kind: "cases"; practice: SuiteCases | null; regression: SuiteCases | null };

export type WeekRow = {
  lab: WeekId;
  day: string;
  title: string;
  customer: string;
  initials: string;
  portrait: string | null;
  place: string;
  story: string;
  lift: Lift;
  receipt: ReceiptResult;
  check: CheckResult;
  checkOrigin: CheckOrigin;
  /** `started` when anything from the lab counts, `unread` when nothing does and a read failed,
   * `empty` when the lab has nothing yet. */
  state: "started" | "unread" | "empty";
};

/** A loaded report or receipt as the text the file import would read. */
function fileText(value: unknown): string {
  return typeof value === "string" ? value : (JSON.stringify(value) ?? "");
}

/** Checks passing without and with the skill in the comparison, over every run of each arm, as
 * Evaluate's answer counts them; nothing until every planned run was reviewed. */
export function liftOf(input: ComparisonInput, lab: WeekId): Lift {
  if (input.state !== "report") return { kind: input.state };
  const { report } = input;
  const { finished, planned } = attemptProgress(report);
  if (report.scenario !== lab || !planned || finished < planned) return { kind: "none" };
  const rows = comparisonDelta(report, lab).filter((row) => row.id !== "verdict");
  return {
    kind: "graded",
    without: rows.reduce((sum, row) => sum + row.baseline.passes, 0),
    with: rows.reduce((sum, row) => sum + row.skill.passes, 0),
    total: rows.length * report.pairs,
    pairs: report.pairs,
  };
}

function counted(receipt: LiveReceipt): ReceiptResult {
  const checks = receipt.mechanical.checks;
  return {
    kind: receipt.recovered ? "recovered" : "not-proven",
    passed: checks.filter((check) => check.passed).length,
    total: checks.length,
  };
}

/** The receipt of the lab's current run, held to Return to customer's rule: it passes the
 * receipt checks and both the route's label and its own run name the current run. A receipt
 * of any other run, or one that fails the checks, never counts. */
export function receiptOf(input: ReceiptInput, lab: WeekId): ReceiptResult {
  if (input.state === "unread") return { kind: "unread" };
  if (input.state === "missing") return { kind: "none" };
  if (input.state === "confirmed")
    return input.receipt?.scenario === lab ? counted(input.receipt) : { kind: "none" };
  let receipt: LiveReceipt;
  try {
    receipt = parseLiveReceipt(fileText(input.file.receipt), lab);
  } catch {
    return { kind: "none" };
  }
  return receiptRunMessage(input.file, lab, receipt.run_id) === null
    ? counted(receipt)
    : { kind: "none" };
}

/** The latest report as Prove recovery counts it: one that tested an earlier `evaluator.py` is
 * not counted, and one that fails the report checks is not there. */
export function reportOf(
  input: ReportInput,
  lab: WeekId,
): { kind: "none" | "unread" | "earlier" } | { kind: "report"; report: ParticipantReport } {
  if (input.state === "unread" || input.state === "missing")
    return { kind: input.state === "unread" ? "unread" : "none" };
  if (input.state === "loaded") {
    if (!input.report || input.report.scenario !== lab) return { kind: "none" };
    return input.earlier ? { kind: "earlier" } : { kind: "report", report: input.report };
  }
  if (!reportMatchesEvaluator(input.file)) return { kind: "earlier" };
  try {
    const parsed = parseLabReport(fileText(input.file.report), lab);
    if (parsed.kind !== "exercise") return { kind: "none" };
    return parsed.value.artifacts["evaluator.py"] === input.file.current_evaluator_sha256
      ? { kind: "report", report: parsed.value }
      : { kind: "earlier" };
  } catch {
    return { kind: "none" };
  }
}

type Outcome = { case: string; passed: boolean };

function suiteOutcomes(report: ParticipantReport, suite: "practice" | "regression") {
  return report.suites.find((item) => item.suite === suite)?.outcomes ?? null;
}

function rejections(
  outcomes: readonly Outcome[] | null,
  expected: ReadonlyMap<string, boolean>,
): SuiteRejections | null {
  if (!outcomes) return null;
  const incomplete = outcomes.filter((row) => expected.get(row.case) === false);
  return {
    rejected: incomplete.filter((row) => row.passed).length,
    incomplete: incomplete.length,
  };
}

function caseCount(outcomes: readonly Outcome[] | null): SuiteCases | null {
  return outcomes
    ? { passed: outcomes.filter((row) => row.passed).length, total: outcomes.length }
    : null;
}

/** How many incomplete fixes the report's cases show the recovery check rejecting: a case whose
 * expected result is not recovered and which passed, so the check said not recovered. Without
 * the expected result of every case the report names, it gives the report's own case counts. */
export function checkOf(
  input: ReportInput,
  cases: readonly CaseExpectation[] | null,
  lab: WeekId,
): CheckResult {
  const found = reportOf(input, lab);
  if (found.kind !== "report") return { kind: found.kind };
  const { report } = found;
  const practice = suiteOutcomes(report, "practice");
  const regression = suiteOutcomes(report, "regression");
  const expected = new Map((cases ?? []).map((item) => [item.name, item.expected] as const));
  const named = [...(practice ?? []), ...(regression ?? [])];
  if (!cases || named.some((row) => !expected.has(row.case)))
    return { kind: "cases", practice: caseCount(practice), regression: caseCount(regression) };
  const bySuite = {
    practice: rejections(practice, expected),
    regression: rejections(regression, expected),
  };
  const rejectedCases = new Set(
    named.filter((row) => row.passed && expected.get(row.case) === false).map((row) => row.case),
  );
  return {
    kind: "rejected",
    rejected: (bySuite.practice?.rejected ?? 0) + (bySuite.regression?.rejected ?? 0),
    incomplete: (bySuite.practice?.incomplete ?? 0) + (bySuite.regression?.incomplete ?? 0),
    ...bySuite,
    example: RECOVERY_READS[lab].rejects.find((item) => rejectedCases.has(item.case))?.text ?? null,
  };
}

function rowState(lift: Lift, receipt: ReceiptResult, check: CheckResult): WeekRow["state"] {
  const parts = [lift.kind, receipt.kind, check.kind];
  if (parts.some((kind) => kind !== "none" && kind !== "unread")) return "started";
  return parts.includes("unread") ? "unread" : "empty";
}

/** One lab's row of the week. */
export function weekRow(lab: WeekId, input: LabWeekInput): WeekRow {
  const incident = WEEK.find((item) => item.id === lab)!;
  const lead = personById(leadCustomerOf(lab).person_id);
  const lift = liftOf(input.comparison, lab);
  const receipt = receiptOf(input.receipt, lab);
  const check = checkOf(input.report, input.cases, lab);
  return {
    lab,
    day: DAY[lab],
    title: incident.title,
    customer: lead?.name ?? "",
    initials: lead?.initials ?? "",
    portrait: lead?.portrait ?? null,
    ...WEEK_STORY[lab],
    lift,
    receipt,
    check,
    checkOrigin: input.checkOrigin ?? "own",
    state: rowState(lift, receipt, check),
  };
}

export function weekRows(inputs: Record<WeekId, LabWeekInput>): WeekRow[] {
  return WEEK_IDS.map((lab) => weekRow(lab, inputs[lab]));
}

/** Whether any lab has a result, so the hub shows the card. */
export function weekStarted(rows: readonly WeekRow[]): boolean {
  return rows.some((row) => row.state === "started");
}

const REJECTED_LABEL = "incomplete fixes your recovery checks rejected";
const FAST_TRACKED_NOT_COUNTED = "fast-tracked labs not counted";

export type WeekTile = { id: string; value: string; label: string; complete: boolean };

/** The card's three totals: incidents recovered, agent checks passed with and without the
 * skills, and incomplete fixes rejected. A total with nothing behind it is left out. Each is
 * complete, and green, only when every lab meets it in full: every incident recovered, every
 * check passed with the skill, every incomplete fix rejected. */
export function weekTiles(rows: readonly WeekRow[]): WeekTile[] {
  const recovered = rows.filter((row) => row.receipt.kind === "recovered").length;
  const tiles: WeekTile[] = [
    {
      id: "recovered",
      value: `${recovered} of ${rows.length}`,
      label: "incidents recovered on your own runs",
      complete: recovered === rows.length,
    },
  ];
  const graded = rows.flatMap((row) => (row.lift.kind === "graded" ? [row.lift] : []));
  if (graded.length) {
    const sum = (key: "with" | "without" | "total") =>
      graded.reduce((total, lift) => total + lift[key], 0);
    const noun = graded.some((lift) => lift.pairs > 1) ? "agent check results" : "agent checks";
    const most = Math.max(...graded.map((lift) => lift.pairs));
    const scope = rows.some((row) => row.lift.kind === "fast-tracked") ? "graded lab" : "lab";
    const runs = most === 1 ? `one run each per ${scope}` : `up to ${most} runs each per ${scope}`;
    tiles.push({
      id: "checks",
      value: `${sum("with")} of ${sum("total")}`,
      label: `${noun} passed with your skills (without: ${sum("without")}; ${runs})`,
      complete: graded.length === rows.length && sum("with") === sum("total"),
    });
  }
  const withReport = (row: WeekRow) => row.check.kind === "rejected" || row.check.kind === "cases";
  const lent = rows.filter((row) => withReport(row) && row.checkOrigin !== "own");
  const checked = rows.flatMap((row) =>
    row.check.kind === "rejected" && row.checkOrigin === "own" ? [row.check] : [],
  );
  if (checked.length) {
    const rejected = checked.reduce((total, check) => total + check.rejected, 0);
    const incomplete = checked.reduce((total, check) => total + check.incomplete, 0);
    tiles.push({
      id: "rejected",
      value: `${rejected} of ${incomplete}`,
      label: lent.length ? `${REJECTED_LABEL} (${FAST_TRACKED_NOT_COUNTED})` : REJECTED_LABEL,
      complete: checked.length === rows.length && rejected === incomplete,
    });
  } else if (lent.length) {
    tiles.push({
      id: "rejected",
      value: "None yet",
      label: `${REJECTED_LABEL} (${FAST_TRACKED_NOT_COUNTED})`,
      complete: false,
    });
  }
  return tiles;
}

/** How many runs of each arm a lift rests on, said beside its numbers. */
export function runsLabel(pairs: number): string {
  return pairs === 1 ? "one run each" : `${pairs} runs each`;
}

/** Why a lift is not a measured skill effect: one comparison is a handful of agent runs, and
 * answers vary from run to run. Shown under every lift and in both summaries. */
export function liftNote(pairs: number): string {
  return pairs === 1
    ? "One run without and one with the skill. Agent answers vary, so this is not proof of a skill effect."
    : `${pairs} runs without and ${pairs} with the skill. Agent answers vary, so this is a small sample, not a measured skill effect.`;
}

/** The lift's two lines, in Evaluate's words. */
export function liftLines(lift: Extract<Lift, { kind: "graded" }>): [string, string] {
  return [
    `Without skill ${lift.without} of ${lift.total}`,
    `With skill ${lift.with} of ${lift.total}`,
  ];
}

/** What a lab's part says when it has no numbers. */
export const PART_NONE = {
  lift: "No finished comparison yet",
  fastTracked: "Fast-tracked: the agent ran once with the skill, not graded",
  receipt: "No live receipt for your current run yet",
  check: "No recovery check report yet",
  unread: "Could not be read",
  earlier: "Not counted: your latest report tested an earlier evaluator.py",
} as const;

export function receiptLine(receipt: ReceiptResult): string {
  if (receipt.kind === "recovered")
    return `${receipt.passed} of ${receipt.total} checks on your own run`;
  if (receipt.kind === "not-proven")
    return `${receipt.passed} of ${receipt.total} checks passed on your own run`;
  return receipt.kind === "unread" ? PART_NONE.unread : PART_NONE.receipt;
}

function suitePart(name: string, suite: SuiteRejections | null, all: boolean): string {
  if (!suite) return `${name} not run yet`;
  return all ? `${suite.rejected} ${name}` : `${suite.rejected} of ${suite.incomplete} ${name}`;
}

function casePart(name: string, suite: SuiteCases | null): string {
  return suite ? `${name} ${suite.passed} of ${suite.total}` : `${name} not run yet`;
}

/** "15" when every incomplete fix was rejected, else "14 of 15", with the noun. */
function rejectedCount(check: Extract<CheckResult, { kind: "rejected" }>): string {
  const count =
    check.rejected === check.incomplete
      ? `${check.rejected}`
      : `${check.rejected} of ${check.incomplete}`;
  return `${count} incomplete fix${check.incomplete === 1 ? "" : "es"}`;
}

/** The recovery check's headline and its detail line. */
export function checkLines(check: CheckResult): [string, string] {
  if (check.kind === "rejected") {
    const all = check.rejected === check.incomplete;
    const practice = suitePart("practice", check.practice, all);
    const suites = `${practice}, ${suitePart("new cases", check.regression, all)}`;
    return [
      `Rejected ${rejectedCount(check)}`,
      check.example ? `${suites}, for example: ${check.example}` : suites,
    ];
  }
  if (check.kind === "cases") {
    const practice = casePart("Practice", check.practice);
    const fresh = casePart("new cases", check.regression);
    const ran = !`${practice} ${fresh}`.includes("not run yet");
    return [
      `${practice}, ${fresh}${ran ? " passed" : ""}`,
      "The expected result of each case could not be read, so no incomplete fix is counted.",
    ];
  }
  if (check.kind === "earlier")
    return [PART_NONE.earlier, "Select Submit again in Prove recovery."];
  return [check.kind === "unread" ? PART_NONE.unread : PART_NONE.check, ""];
}

/** What a fast-tracked lab's recovery check says in place of counts: the workshop's solution
 * supplied it (or the records cannot say), so no rejection is credited to the participant. The
 * wording follows the Evidence trail's Prove recovery row. Null where the participant's own
 * check, or no report, is behind the row. */
export function fastTrackedCheckLines(row: WeekRow): [string, string] | null {
  if (row.checkOrigin === "own") return null;
  if (row.check.kind !== "rejected" && row.check.kind !== "cases") return null;
  return row.checkOrigin === "solution"
    ? [
        "Fast-tracked: the solution's recovery check was used",
        "This does not show that your own recovery check rejects an incomplete fix.",
      ]
    : ["Fast-tracked: could not tell whose recovery check ran", "It is not counted as yours."];
}

/** The recovery check part as the card and the summaries show it. */
export function rowCheckLines(row: WeekRow): [string, string] {
  return fastTrackedCheckLines(row) ?? checkLines(row.check);
}

export const WEEK_TITLE = "My AgentEats week";
export const KIT_LINE =
  "Testing kit: one ZIP per lab, with your skill, rubric, cases, evidence and the standalone Python harness. Its check runs without AWS.";
export const WEEK_LIMITS =
  "Each lab's agent result comes from its comparison's runs without and with the skill (one run each by default). Agent answers vary from run to run, so these numbers are not proof of a skill effect. The customers are fictional.";

function liftPhrase(lift: Lift): string {
  if (lift.kind === "graded") {
    const noun = lift.pairs > 1 ? "check results" : "checks";
    return `with my skill the agent passed ${lift.with} of ${lift.total} ${noun} (without it, ${lift.without}; ${runsLabel(lift.pairs)})`;
  }
  if (lift.kind === "fast-tracked")
    return "fast-tracked, so the agent ran once with the skill, not graded";
  return lift.kind === "unread" ? "agent comparison not read" : "no finished agent comparison yet";
}

function receiptPhrase(receipt: ReceiptResult): string {
  if (receipt.kind === "recovered")
    return `live recovery RECOVERED, ${receipt.passed} of ${receipt.total} checks`;
  if (receipt.kind === "not-proven")
    return `live recovery NOT PROVEN, ${receipt.passed} of ${receipt.total} checks passed`;
  return receipt.kind === "unread"
    ? "live receipt not read"
    : "no live receipt for the current run yet";
}

function checkPhrase(row: WeekRow): string {
  const { check } = row;
  if (fastTrackedCheckLines(row))
    return row.checkOrigin === "solution"
      ? "fast-tracked, so the solution's recovery check was used, not mine"
      : "fast-tracked, and whose recovery check ran could not be told";
  if (check.kind === "rejected") return `my recovery check rejected ${rejectedCount(check)}`;
  if (check.kind === "cases") return `my recovery check: ${checkLines(check)[0].toLowerCase()}`;
  if (check.kind === "earlier")
    return "my latest recovery check report tested an earlier evaluator.py";
  return check.kind === "unread"
    ? "recovery check report not read"
    : "no recovery check report yet";
}

/** One row as one sentence: the lab, its fictional customer and each part. */
export function rowSentence(row: WeekRow): string {
  const lead = `${row.title}, ${row.customer}`;
  if (row.state === "empty") return `${lead}: not yet done.`;
  if (row.state === "unread") return `${lead}: not read.`;
  return `${lead}: ${liftPhrase(row.lift)}; ${receiptPhrase(row.receipt)}; ${checkPhrase(row)}.`;
}

/** What Copy summary copies: the three rows, the kit line and the card's limits, in plain text.
 * It carries the fictional customers only: no participant name, account ID or run ID. */
export function weekSummary(rows: readonly WeekRow[]): string {
  return [WEEK_TITLE, ...rows.map(rowSentence), KIT_LINE, WEEK_LIMITS].join("\n");
}

const cell = (text: string) => text.replaceAll("|", "\\|");

/** The receipt's result as the card's badge says it, or null when there is no receipt. */
export function receiptBadge(receipt: ReceiptResult): "RECOVERED" | "NOT PROVEN" | null {
  if (receipt.kind === "recovered") return "RECOVERED";
  return receipt.kind === "not-proven" ? "NOT PROVEN" : null;
}

function liftCell(lift: Lift): string {
  if (lift.kind === "graded") return `${liftLines(lift).join(", ")} (${runsLabel(lift.pairs)})`;
  if (lift.kind === "fast-tracked") return PART_NONE.fastTracked;
  return lift.kind === "unread" ? PART_NONE.unread : PART_NONE.lift;
}

function rowCells(row: WeekRow): string[] {
  if (row.state === "empty") return ["Not yet done", "Not yet done", "Not yet done"];
  const badge = receiptBadge(row.receipt);
  const receipt = badge ? `${badge}, ${receiptLine(row.receipt)}` : receiptLine(row.receipt);
  const lent = fastTrackedCheckLines(row);
  const [check, detail] = lent ?? checkLines(row.check);
  return [
    liftCell(row.lift),
    receipt,
    lent ? `${check}. ${detail}` : row.check.kind === "rejected" ? `${check} (${detail})` : check,
  ];
}

/** What Download summary saves: the same week as a Markdown table. */
export function weekMarkdown(rows: readonly WeekRow[]): string {
  const lines = [
    `# ${WEEK_TITLE}`,
    "",
    "| Day | Lab | Customer | Agent checks passed | Live recovery | Recovery check |",
    "| --- | --- | --- | --- | --- | --- |",
    ...rows.map(
      (row) => `| ${[row.day, row.title, row.customer, ...rowCells(row)].map(cell).join(" | ")} |`,
    ),
    "",
    KIT_LINE,
    "",
    WEEK_LIMITS,
    "",
  ];
  return lines.join("\n");
}

/** The newest comparison whose every planned run was reviewed and which finished. */
export function newestFinished(items: readonly RetainedComparison[]): RetainedComparison | null {
  return (
    items.find(
      (item) =>
        item.status === "COMPLETE" &&
        item.runs_planned > 0 &&
        item.runs_reviewed === item.runs_planned,
    ) ?? null
  );
}

/** Whether a retained comparison belongs to the lab's current run. The backend marks it
 * (`current_run`, from the run the lab's folder points at as the list was read); `run`, the run
 * the page's own receipt names, corroborates it. A comparison of another run is history, and so
 * is one that names no run when the backend sent no flag: nothing verifies it, so it earns no
 * grade for this run. */
export function belongsToRun(item: RetainedComparison, run: string | null): boolean {
  if (item.current_run === false) return false;
  if (run && item.lane_run_id && item.lane_run_id !== run) return false;
  if (item.current_run === true) return true;
  return Boolean(run && item.lane_run_id === run);
}

/** The comparison counted for the lab's current run and current SKILL.md, or none. `run` is the
 * lab's current run when the caller knows it. The list is read again after the report and the
 * skill, so an answer that arrives after Start over or a new run attaches nothing. */
export async function readComparison(
  lab: WeekId,
  options: RelayRequestOptions,
  run: string | null = null,
): Promise<ComparisonInput> {
  const read = await readComparisonOf(lab, options, run);
  return read.state === "superseded" ? { state: "none" } : read;
}

/** What `readComparison` read: a comparison that belonged to the run when its report was read
 * and no longer does when the list is read again is `superseded`, so the caller knows the lab's
 * run changed and can discard what it read of the old run. */
async function readComparisonOf(
  lab: WeekId,
  options: RelayRequestOptions,
  run: string | null,
): Promise<ComparisonInput | { state: "superseded" }> {
  const path = `/agenteats/agent/comparisons/lab/${lab}`;
  const list = await requestWorkshopRelay<unknown>(path, undefined, options);
  if (list.state !== "ok") return { state: "unread" };
  const newest = newestFinished(
    parseRetained(list.value).filter((item) => belongsToRun(item, run)),
  );
  if (!newest) return { state: "none" };
  const job = await requestWorkshopRelay<{ report?: unknown }>(
    `/agenteats/agent/comparisons/${newest.id}`,
    undefined,
    options,
  );
  if (job.state !== "ok") return { state: "unread" };
  let report: SkillComparison;
  try {
    report = parseLiveSkillComparison(JSON.stringify(job.value?.report), lab, newest.id);
  } catch {
    return { state: "unread" };
  }
  const ran = report.live?.lane_run_id;
  if (ran !== undefined && (ran !== (newest.lane_run_id ?? ran) || (run && ran !== run)))
    return { state: "none" };
  // A comparison counts only while SKILL.md is the skill it ran with, as Grade the answers and
  // Record my decision hold: after Start over, or an edit, it is not this week's result.
  const files = await loadArtifacts(lab, options);
  if (files.state !== "ok")
    return files.state === "missing" ? { state: "none" } : { state: "unread" };
  if (files.value["SKILL.md"]?.sha256 !== report.skill_sha256) return { state: "none" };
  const again = await requestWorkshopRelay<unknown>(path, undefined, options);
  if (again.state !== "ok") return { state: "unread" };
  const still = parseRetained(again.value).find((item) => item.id === newest.id);
  if (still && belongsToRun(still, run)) return { state: "report", report };
  return still ? { state: "superseded" } : { state: "none" };
}

/** Whether `run`, the lab's current run, was fast-tracked: its agent run ended. `unreadable`
 * when the list could not be read, so nothing is said either way. */
async function fastTracked(
  lab: WeekId,
  run: string,
  options: RelayRequestOptions,
): Promise<"yes" | "no" | "unreadable"> {
  const list = await requestWorkshopRelay<unknown>(
    `/agenteats/agent/fast-track/lab/${lab}`,
    undefined,
    options,
  );
  if (list.state !== "ok") return "unreadable";
  const parsed = fastTrackListSchema.safeParse(list.value);
  if (!parsed.success) return "unreadable";
  return fastTrackedRun(parsed.data, run) !== null ? "yes" : "no";
}

/** Whose recovery check ran on a fast-tracked lab: the Evidence trail's own rule
 * (`solutionWrote` on the journal and the saved `evaluator.py`). Anything the records cannot
 * place is `unknown`, so it is never credited to the participant. */
async function fastTrackedCheckOrigin(
  lab: WeekId,
  options: RelayRequestOptions,
): Promise<CheckOrigin> {
  const [journal, files] = await Promise.all([
    loadJournal(lab, options),
    loadArtifacts(lab, options),
  ]);
  const whole =
    journal.state === "ok" && journal.value.omitted === 0 && journal.value.unreadable === 0;
  const wrote = solutionWrote(
    journal.state === "ok" ? journal.value.records : [],
    files.state === "ok" ? files.value : {},
    "evaluator.py",
    whole,
  );
  if (wrote === null) return "unknown";
  return wrote ? "solution" : "own";
}

async function readReceipt(lab: WeekId, options: RelayRequestOptions): Promise<ReceiptInput> {
  const result = await loadWorkspaceFile(lab, "receipt", options);
  if (result.state === "ok") return { state: "file", file: result.value };
  return { state: result.state === "missing" ? "missing" : "unread" };
}

async function readReport(lab: WeekId, options: RelayRequestOptions): Promise<ReportInput> {
  const result = await loadWorkspaceFile(lab, "report", options);
  if (result.state === "ok") return { state: "file", file: result.value };
  return { state: result.state === "missing" ? "missing" : "unread" };
}

async function readCases(lab: WeekId, options: RelayRequestOptions) {
  const result = await loadCases(lab, options);
  return result.state === "ok" ? result.value.cases : null;
}

/** The open lab's own receipt and report, as its Return to customer already holds them. */
export type OwnLab = {
  lab: WeekId;
  receipt: LiveReceipt | null;
  report: ParticipantReport | null;
  earlier: boolean;
};

const UNREAD_LAB: LabWeekInput = {
  comparison: { state: "unread" },
  receipt: { state: "unread" },
  report: { state: "unread" },
  cases: null,
};

/** The run the lab's receipt route names now, or `undefined` when the route could not be read. */
async function currentRun(
  lab: WeekId,
  options: RelayRequestOptions,
): Promise<string | null | undefined> {
  const result = await loadWorkspaceFile(lab, "receipt", options);
  if (result.state === "ok") return result.value.current_run_id;
  return result.state === "missing" ? null : undefined;
}

/** Whether the lab's current run was fast-tracked. A lab fast track does not cover, or one with
 * no run, was not; a receipt or list that could not be read leaves it `unreadable`. */
async function fastTrackState(
  lab: WeekId,
  run: string | null,
  receiptUnread: boolean,
  options: RelayRequestOptions,
): Promise<"yes" | "no" | "unreadable"> {
  if (!hasFastTrack(lab)) return "no";
  if (run) return fastTracked(lab, run, options);
  return receiptUnread ? "unreadable" : "no";
}

/** Whose recovery check ran: the solution's or unknown after a fast track, unknown where
 * unread records could hide one, and the participant's own only when the records show none. */
async function originOf(
  lab: WeekId,
  fast: "yes" | "no" | "unreadable",
  options: RelayRequestOptions,
): Promise<CheckOrigin> {
  if (fast === "unreadable") return "unknown";
  return fast === "yes" ? fastTrackedCheckOrigin(lab, options) : "own";
}

/** One pass over the lab's part of the week; null when the lab's run changed while it was being
 * read, so nothing of the run it started with, receipt, Fast track or grade, is kept. */
async function readWeekLabOnce(
  lab: WeekId,
  mine: OwnLab | null,
  options: RelayRequestOptions,
): Promise<LabWeekInput | null> {
  const [receipt, report] = await Promise.all([
    mine ? ({ state: "confirmed", receipt: mine.receipt } as const) : readReceipt(lab, options),
    mine
      ? ({ state: "loaded", report: mine.report, earlier: mine.earlier } as const)
      : readReport(lab, options),
  ]);
  const run =
    receipt.state === "file"
      ? receipt.file.current_run_id
      : receipt.state === "confirmed"
        ? (receipt.receipt?.run_id ?? null)
        : null;
  const [comparison, cases] = await Promise.all([
    readComparisonOf(lab, options, run),
    reportOf(report, lab).kind === "report" ? readCases(lab, options) : null,
  ]);
  if (comparison.state === "superseded") return null;
  const fast = await fastTrackState(lab, run, receipt.state === "unread", options);
  const tracked = fast === "yes" && comparison.state === "none";
  const checkOrigin = await originOf(lab, fast, options);
  const now = mine ? undefined : await currentRun(lab, options);
  if (now !== undefined && now !== run) return null;
  return {
    comparison: tracked ? { state: "fast-tracked" } : comparison,
    receipt,
    report,
    cases,
    checkOrigin,
  };
}

/** Reads one lab's part of the week through the loaders the app already has. The open lab's own
 * receipt and report come from its page (`own`), so they are not read again. When the lab's run
 * changes while the row is read, as after Start over, the whole row is read again from the
 * relay, and a run that will not hold still gives an unread row, never the old run's receipt. */
export async function readWeekLab(
  lab: WeekId,
  own: OwnLab | null,
  options: RelayRequestOptions = {},
): Promise<LabWeekInput> {
  const first = await readWeekLabOnce(lab, own?.lab === lab ? own : null, options);
  if (first) return first;
  return (await readWeekLabOnce(lab, null, options)) ?? UNREAD_LAB;
}
