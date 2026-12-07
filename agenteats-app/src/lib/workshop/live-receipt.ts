import { z } from "zod";
import freeText from "../../../../workshop/live/receipt-free-text.json" with { type: "json" };
import { receiptCheckLabel } from "./receipt-checks";
import { groupCounts } from "./receipt-drawing";
import { OUTCOMES, RECEIPT_OUTCOME_CHECKS, WEEK, WEEK_IDS, cliLab, type WeekId } from "./week";

/* The participant's own live recovery receipt, written by `live <lab> finish`.
 *
 * Contract live-receipt-v1. The parser is strict: unknown keys, another lab's
 * receipt, an inconsistent `recovered` flag and anything that looks like an account ID,
 * endpoint or file path are refused. A participant-supplied receipt is shown as the
 * participant's evidence and never fills the archived reference panel. */

export const LIVE_RECEIPT_LIMIT = 65_536;
/** The mechanical check every lane's finish adds: the evaluator that ran is the one the
 * participant froze, and it passed regression under that freeze. */
export const FREEZE_CHECK = "evaluator_matches_freeze";
/** Each lane's Gateway controls and the owners its CLI records them for. The pairs are
 * workshop/live/executor_policies.py's TOOL_OWNERS, plus Friday's refused
 * `terminate --owner settlement`. Midweek has no Gateway control. */
export const RECEIPT_CONTROLS: Record<WeekId, Record<string, readonly string[]>> = {
  midweek: {},
  friday: { request_checkpoint: ["settlement"], terminate_backend: ["settlement", "eta"] },
  superbowl: {
    resume_consumer: ["orders_cdc"],
    resume_kitchen: ["kitchen"],
    release_horizon: ["reporting"],
  },
};
export const AUTHORIZATION_DECISIONS = [
  "ALLOW",
  "DENIED",
  "UNAVAILABLE",
  "MALFORMED",
  "EXPIRED",
  "REPLAYED",
  "BINDING_CHANGED",
  "MISSING",
  "UNVERIFIABLE",
] as const;

const identifier = z.string().regex(/^[a-z][a-z0-9_]{2,60}$/);
const utc = z.iso.datetime();
const schema = z.strictObject({
  schema_version: z.literal("live-receipt-v1"),
  evidence_kind: z.literal("participant_live_aurora"),
  scenario: z.enum(WEEK_IDS),
  run_id: z.string().regex(/^(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}$/),
  source_revision: z.string().regex(/^[0-9a-f]{40}$/),
  started_at: utc,
  finished_at: utc,
  mechanical: z.strictObject({
    passed: z.boolean(),
    checks: z
      .array(
        z.strictObject({
          id: identifier,
          passed: z.boolean(),
          detail: z.string().max(200),
          /** The whole counts a check decided on, by name, for the receipt's drawing. */
          measures: z
            .record(z.string().regex(/^[a-z][a-z0-9_]{1,30}$/), z.number().int().min(0).max(1e12))
            .refine((counts) => {
              const names = Object.keys(counts).length;
              return names >= 1 && names <= 6;
            })
            .optional(),
        }),
      )
      .max(64),
  }),
  participant_gate: z.strictObject({
    sha256: z.string().regex(/^[0-9a-f]{64}$/),
    passed: z.boolean(),
    unchanged: z.boolean(),
    error: z.string().max(300).nullable(),
  }),
  authorizations: z
    .array(
      z.strictObject({
        tool: identifier,
        owner: identifier,
        // The executor issues URL-safe tokens; a refused request has no record at all.
        authorization_id: z
          .string()
          .regex(/^[A-Za-z0-9_-]{16,64}$/)
          .nullable(),
        decision: z.enum(AUTHORIZATION_DECISIONS),
        consumed: z.boolean(),
        // Which layer denied (Cedar `policy` or the `executor`) and why; receipts written
        // before 25 October 2026 do not have them.
        refused_by: z.enum(["policy", "executor"]).nullable().optional(),
        reason: z.string().min(1).max(200).nullable().optional(),
      }),
    )
    .max(64),
  recovered: z.boolean(),
  scope: z.string().min(1).max(500),
});
export type LiveReceipt = z.infer<typeof schema>;

export function liveReceiptKey(lab: WeekId): string {
  return `agenteats-live-receipt:${lab}`;
}

/* What never appears in free text (clarified C1). The classes live in
 * workshop/live/receipt-free-text.json with the sample corpus the lane's tests also run, so
 * the receipt writer can test against exactly these rules. They are ordered most specific
 * first, and each names its class so a refusal tells the writer what to remove. */
export const FREE_TEXT_CLASSES: [string, RegExp][] = freeText.classes.map(
  (rule: { label: string; pattern: string; flags: string }) => [
    rule.label,
    new RegExp(rule.pattern, rule.flags),
  ],
);

function leakError(field: string, text: string): string | null {
  const leak = FREE_TEXT_CLASSES.find(([, pattern]) => pattern.test(text));
  return leak
    ? `The receipt's ${field} carries ${leak[0]}. Receipts never include paths, account IDs, ARNs, hostnames, endpoints or credentials.`
    : null;
}

function freeTextError(receipt: LiveReceipt): string | null {
  const fields: [string, string][] = receipt.mechanical.checks.map((check) => [
    `check ${check.id} detail`,
    check.detail,
  ]);
  if (receipt.participant_gate.error)
    fields.push(["recovery check error", receipt.participant_gate.error]);
  for (const [index, row] of receipt.authorizations.entries())
    if (row.reason) fields.push([`authorization ${index} reason`, row.reason]);
  fields.push(["scope", receipt.scope]);
  for (const [field, text] of fields) {
    const problem = leakError(field, text);
    if (problem) return problem;
  }
  return null;
}

function recordError(receipt: LiveReceipt): string | null {
  const { mechanical } = receipt;
  if (!receipt.run_id.startsWith(`${receipt.scenario}-`))
    return "The receipt's run ID names a different lab.";
  if (Date.parse(receipt.finished_at) < Date.parse(receipt.started_at))
    return "The receipt's run finished before it started.";
  if (new Set(mechanical.checks.map((check) => check.id)).size !== mechanical.checks.length)
    return "The receipt repeats a check.";
  const allPassed =
    mechanical.checks.length > 0 && mechanical.checks.every((check) => check.passed);
  if (mechanical.passed !== allPassed)
    return "The receipt's mechanical result disagrees with its checks.";
  return freeTextError(receipt);
}

function verdictError(receipt: LiveReceipt): string | null {
  const { participant_gate: gate, authorizations } = receipt;
  if (gate.error !== null && gate.passed) return "The recovery check reports an error but passed.";
  if (authorizations.some((row) => row.consumed && row.decision !== "ALLOW"))
    return "An authorization was consumed without an ALLOW decision.";
  if (authorizations.some((row) => row.decision === "ALLOW" && !row.authorization_id))
    return "An ALLOW decision needs its authorization ID.";
  if (receipt.scenario === "midweek" && authorizations.length)
    return "Midweek uses no policy-authorized controls, so its receipt lists none.";
  const controls = RECEIPT_CONTROLS[receipt.scenario];
  const unknown = authorizations.find((row) => !controls[row.tool]?.includes(row.owner));
  if (unknown)
    return `This lab's lane never records ${unknown.tool} for the ${unknown.owner} owner.`;
  if (receipt.recovered !== (receipt.mechanical.passed && gate.passed && gate.unchanged))
    return "The receipt's recovered flag disagrees with its checks and your recovery check.";
  return missingProof(receipt);
}

/** A recovered receipt carries every check its lab's lane proves recovery with. */
function missingProof(receipt: LiveReceipt): string | null {
  if (!receipt.recovered) return null;
  const required = [...Object.values(RECEIPT_OUTCOME_CHECKS[receipt.scenario] ?? {}), FREEZE_CHECK];
  const present = new Set(receipt.mechanical.checks.map((check) => check.id));
  const missing = required.filter((id) => !present.has(id));
  return missing.length
    ? `A recovered receipt must include this lab's checks; missing: ${missing.join(", ")}.`
    : null;
}

/** Parses a live receipt for `lab`, or throws an actionable message. */
export function parseLiveReceipt(text: string, lab: WeekId): LiveReceipt {
  if (new TextEncoder().encode(text).length > LIVE_RECEIPT_LIMIT)
    throw new Error("Choose a live receipt smaller than 64 KB.");
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new Error(`Choose the live-receipt.json that live ${cliLab(lab)} finish wrote.`);
  }
  const parsed = schema.safeParse(raw);
  if (!parsed.success) {
    const issue = parsed.error.issues[0];
    const where = issue.path.length ? `${issue.path.join(".")}: ` : "";
    throw new Error(`This is not a live-receipt-v1 receipt (${where}${issue.message}).`);
  }
  const receipt = parsed.data;
  if (receipt.scenario !== lab) {
    const title = WEEK.find((item) => item.id === receipt.scenario)?.title ?? receipt.scenario;
    throw new Error(`This receipt belongs to ${title}. Open that incident to import it.`);
  }
  const problem = recordError(receipt) ?? verdictError(receipt);
  if (problem) throw new Error(problem);
  return receipt;
}

/** Why `next` may not replace the displayed receipt, or null when it may. */
export function replacementError(shown: LiveReceipt | null, next: LiveReceipt): string | null {
  if (!shown || shown.run_id === next.run_id) return null;
  if (Date.parse(next.finished_at) >= Date.parse(shown.finished_at)) return null;
  return `A newer live receipt (${shown.run_id}) is already displayed. Import the receipt from your latest Finish and reconcile, or select Remove this receipt first.`;
}

/** Whether the receipt says the gate that judged the run is the one the participant froze. */
export function freezeStatus(receipt: LiveReceipt): "PASS" | "FAIL" | "NOT_IN_RECEIPT" {
  const check = receipt.mechanical.checks.find((item) => item.id === FREEZE_CHECK);
  if (!check) return "NOT_IN_RECEIPT";
  return check.passed ? "PASS" : "FAIL";
}

export type ReceiptOutcome = {
  id: string;
  label: string;
  check: string;
  status: "PASS" | "FAIL" | "NOT_IN_RECEIPT";
  /** What the check observed, as the receipt words it; empty when it records nothing. */
  detail: string;
};

/** The customer outcomes this receipt's own checks prove or refute, in the lab's order. */
export function receiptOutcomes(receipt: LiveReceipt): ReceiptOutcome[] {
  const mapping = RECEIPT_OUTCOME_CHECKS[receipt.scenario] ?? {};
  return OUTCOMES[receipt.scenario].flatMap(([id, , label]) => {
    const check = mapping[id];
    if (!check) return [];
    const found = receipt.mechanical.checks.find((item) => item.id === check);
    const status = !found ? "NOT_IN_RECEIPT" : found.passed ? "PASS" : "FAIL";
    return [{ id, label, check, status, detail: groupCounts(found?.detail ?? "") }];
  });
}

export type ExecutedRecovery = {
  state: "RECOVERED" | "NOT_PROVEN" | "NOT_YET_PROVEN";
  result: "RECOVERED" | "NOT PROVEN" | "Not yet proven";
  /** The receipt's run when it is the one shown. */
  run_id: string | null;
  /** Why an imported receipt was not used, or null. */
  note: string | null;
};

/** Row 5b of the comparison: the participant's own executed recovery, kept apart from both
 * arms. It reads only a validated receipt for `lab` whose run is the comparison's
 * `laneRunId`, and nothing here feeds any arm's grade or verdict. */
export function executedRecovery(
  receipt: LiveReceipt | null,
  lab: WeekId,
  laneRunId: string | null | undefined,
): ExecutedRecovery {
  const unproven = (note: string | null): ExecutedRecovery => ({
    state: "NOT_YET_PROVEN",
    result: "Not yet proven",
    run_id: null,
    note,
  });
  if (!receipt) return unproven(null);
  if (receipt.scenario !== lab)
    return unproven(`Your receipt ${receipt.run_id} belongs to another lab, so it is not used.`);
  if (!laneRunId)
    return unproven(
      `This comparison records no live run, so your receipt ${receipt.run_id} is not used.`,
    );
  if (receipt.run_id !== laneRunId)
    return unproven(
      `Your receipt ${receipt.run_id} is for another run than this comparison's ` +
        `${laneRunId}, so it is not used.`,
    );
  return receipt.recovered
    ? { state: "RECOVERED", result: "RECOVERED", run_id: receipt.run_id, note: null }
    : { state: "NOT_PROVEN", result: "NOT PROVEN", run_id: receipt.run_id, note: null };
}

/** Row 5b as one line of text: the result, its run and any reason a receipt was not used. */
export function executedRecoveryText(recovery: ExecutedRecovery): string {
  const run = recovery.run_id ? `, ${recovery.run_id}` : "";
  return `${recovery.result}${run}${recovery.note ? `. ${recovery.note}` : ""}`;
}

export type FailedCheck = {
  /** The check ID, or the name of the participant gate's finding. */
  name: string;
  /** The check's plain label; null for the participant gate's findings and unlabelled checks. */
  label: string | null;
  message: string;
};

/** Every reason a receipt is NOT PROVEN, each by name with the receipt's own message: the
 * failed mechanical checks in order, then the participant gate and its unchanged flag,
 * which also decide `recovered`. Empty for a recovered receipt. */
export function failedChecks(receipt: LiveReceipt): FailedCheck[] {
  const failed = receipt.mechanical.checks
    .filter((check) => !check.passed)
    .map((check) => ({
      name: check.id,
      label: receiptCheckLabel(receipt.scenario, check.id),
      message: check.detail.trim() || "The receipt records no message for this check.",
    }));
  const gate = receipt.participant_gate;
  if (!gate.passed)
    failed.push({
      name: "Your recovery check",
      label: null,
      message: gate.error ?? "Your recovery check returned not recovered.",
    });
  if (!gate.unchanged)
    failed.push({
      name: "evaluator.py unchanged while it ran",
      label: null,
      message: "evaluator.py changed while your recovery check ran.",
    });
  return failed;
}

/** Whether the shown receipt may drive the map and Your executed recovery. `currentRun` is
 * the lab's current run as the workspace last reported it: undefined while unknown (no
 * loaders, or no read answered), null when the lab has none. While the page's first read of
 * it is `pending`, no receipt counts, so a stored receipt of an earlier run never flashes as
 * the current one. Once the run is known, a receipt of any other run is `earlier`. */
export type ReceiptStanding = "none" | "pending" | "current" | "earlier";
export function receiptStanding(
  receipt: LiveReceipt | null,
  currentRun: string | null | undefined,
  pending = false,
): ReceiptStanding {
  if (!receipt) return "none";
  if (pending) return "pending";
  if (currentRun === undefined || receipt.run_id === currentRun) return "current";
  return "earlier";
}

/** The receipt the map, Return to customer and the receipt panel may treat as the current
 * run's. Where the page reads the current run (`readRun`), only a receipt of the run a read or
 * a load named counts: a read that got no answer confirms nothing, so a stored receipt of an
 * earlier run never passes for the current one. Without the loaders the page can never read
 * the run, so a receipt not known to be earlier counts, as the file import's rule; no step
 * turns done on it, because `stepStates` needs a named run. */
export function confirmedReceipt(
  receipt: LiveReceipt | null,
  currentRun: string | null | undefined,
  { readRun, pending = false }: { readRun: boolean; pending?: boolean },
): LiveReceipt | null {
  if (!receipt || receiptStanding(receipt, currentRun, pending) !== "current") return null;
  if (!readRun) return receipt;
  return typeof currentRun === "string" && receipt.run_id === currentRun ? receipt : null;
}

/** What the receipt panel says about a receipt that is not the current run's. */
export function earlierRunNote(receipt: LiveReceipt): string {
  return `From an earlier run, ${receipt.run_id}; not used.`;
}
