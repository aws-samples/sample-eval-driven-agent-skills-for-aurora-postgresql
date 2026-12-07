import { z } from "zod";
import { parseLiveReceipt } from "./live-receipt";
import {
  requestWorkshopRelay,
  type RelayClientOutcome,
  type RelayRequestOptions,
} from "./relay-client";
import { MAX_REQUEST_BYTES, workspaceCommand, type WorkspaceFile } from "./relay-contract";
import { WEEK_IDS, type WeekId } from "./week";

/* The participant's own workspace files, read through the workshop relay (slice 1's
 * Contract API). The backend only reads, confines and labels: the app validates a loaded
 * report or receipt exactly as it validates the same file chosen by hand. Every message a
 * loader shows is defined here, in the words the plan and the Studio guides use. Text
 * between ** is a control's name and text between backticks is a file or a command. */

/** The relayed path of one loader route. The app names these routes only here. */
export function workspaceRoute(lab: WeekId, kind: WorkspaceFile): string {
  return `/agenteats/workspace/${lab}/${kind}`;
}

export const LOAD_BUTTON: Record<WorkspaceFile, string> = {
  skill: "Use my SKILL.md",
  report: "Submit",
  receipt: "Finish and reconcile",
};
/** The file import each loader sits beside, kept as the fallback. */
export const IMPORT_LABEL: Record<WorkspaceFile, string> = {
  skill: "Your SKILL.md",
  report: "Import your lab report",
  receipt: "Import your live recovery receipt",
};
const FILE_NAME: Record<WorkspaceFile, string> = {
  skill: "SKILL.md",
  report: "lab report",
  receipt: "live-receipt.json",
};

/** The comparison's skill limit, in characters as the backend counts them (Python's `len`:
 * one per code point). The request that carries the skill must also fit the relay's byte
 * limit (`skillTooLargeToSend`), so a skill the relay would refuse is never sent. */
export const SKILL_LIMIT = 32_000;
const SKILL_EMPTY = "The skill file is empty.";
export const SKILL_TOO_LONG =
  "Your `SKILL.md` is longer than the 32,000 characters the comparison accepts. Shorten it in Code Editor, then try again.";
export const SKILL_FILE_TOO_LONG =
  "This skill is longer than the 32,000 characters the comparison accepts. Shorten it, then choose it again.";
const SEND_LIMIT = MAX_REQUEST_BYTES.toLocaleString("en-US");
export const SKILL_TOO_LARGE_TO_SEND = `Your \`SKILL.md\` is too large to send (over ${SEND_LIMIT} bytes). Shorten it in Code Editor, then try again.`;
export const SKILL_FILE_TOO_LARGE_TO_SEND = `This skill is too large to send (over ${SEND_LIMIT} bytes). Shorten it, then choose it again.`;

export function skillTooLong(text: string): boolean {
  return [...text].length > SKILL_LIMIT;
}

/** The body that starts a comparison, exactly as the page sends it through the relay. */
export function comparisonRequestBody(
  requestId: string,
  labId: WeekId,
  skill: string,
  pairs: number,
  evalFreeze?: string | null,
): string {
  return JSON.stringify({
    request_id: requestId,
    scenario: labId,
    skill,
    pairs,
    ...(evalFreeze ? { eval_freeze: evalFreeze } : {}),
  });
}

/* Every comparison starts with a `crypto.randomUUID()` request ID and a one-digit pair count,
 * so a request of this shape has the size the page will send. */
const SIZING_REQUEST_ID = "00000000-0000-4000-8000-000000000000";
const SIZING_PAIRS = 5;

/** Whether the comparison request carrying this skill would exceed the relay's limit, counted
 * in the UTF-8 bytes the page sends: escapes and multi-byte characters included. */
export function skillTooLargeToSend(text: string, labId: WeekId): boolean {
  const body = comparisonRequestBody(SIZING_REQUEST_ID, labId, text, SIZING_PAIRS);
  return new TextEncoder().encode(body).length > MAX_REQUEST_BYTES;
}

/** Why a skill chosen from a file cannot be compared, or null. */
export function skillFileError(text: string, labId: WeekId): string | null {
  if (skillTooLong(text)) return SKILL_FILE_TOO_LONG;
  if (skillTooLargeToSend(text, labId)) return SKILL_FILE_TOO_LARGE_TO_SEND;
  return text.trim() ? null : SKILL_EMPTY;
}

const sha256 = z.string().regex(/^[0-9a-f]{64}$/);
const timestamp = z.iso.datetime({ offset: true });
const lab = z.enum(WEEK_IDS);
const runId = z.string().regex(/^(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}$/);

/** What `workshop.py lint` says of the loaded skill, computed by the loader's backend: pass
 * means no error. Null when the backend could not read the lab's manifest, and when the app
 * cannot read the lint, such as one past these limits: the skill still loads, unlinted. */
const lintBody = z.object({
  passed: z.boolean(),
  problems: z
    .array(
      z.object({
        level: z.enum(["error", "warning", "note"]),
        line: z.number().int().min(1),
        message: z.string().min(1).max(500),
      }),
    )
    .max(100),
});
const lint = lintBody.nullable().catch(null);

const BODY = {
  skill: z.object({
    lab,
    file: z.literal("SKILL.md"),
    sha256,
    modified_at: timestamp,
    text: z.string(),
    lint,
  }),
  report: z.object({
    lab,
    file: z.string().min(1).max(200),
    exported_at: timestamp,
    report: z.unknown(),
    report_evaluator_sha256: sha256.nullable(),
    current_evaluator_sha256: sha256.nullable(),
    matches_current_evaluator: z.boolean(),
  }),
  receipt: z.object({
    lab,
    current_run_id: runId.nullable(),
    receipt_run_id: z.string().max(80).nullable(),
    matches_current_run: z.boolean(),
    receipt: z.unknown(),
  }),
};
export type SkillFile = z.infer<typeof BODY.skill>;
export type SkillLint = z.infer<typeof lint>;
export type LintProblem = z.infer<typeof lintBody>["problems"][number];
export type ReportFile = z.infer<typeof BODY.report>;
export type ReceiptFile = z.infer<typeof BODY.receipt>;
type Body = { skill: SkillFile; report: ReportFile; receipt: ReceiptFile };
export type WorkspaceBody<K extends WorkspaceFile> = Body[K];

/** A loader's answer: the file, or why there is none. */
export type WorkspaceResult<K extends WorkspaceFile> =
  | { state: "ok"; value: Body[K] }
  | { state: "missing"; currentRun?: string | null }
  | { state: "refused" }
  | { state: "signed-out" }
  | { state: "unavailable" };
export type WorkspaceFailure = Exclude<WorkspaceResult<WorkspaceFile>, { state: "ok" }>;

/** Reads a relay outcome as the Contract API defines it. The relay passes a loader's 404
 * through only as exactly `{error: "missing", command}` or `{error: "refused"}`; any other
 * 404 arrives sanitized and is not a statement about the file. A body that is not this
 * lab's file in the contract's shape is refused like an unreadable file. */
export function interpretWorkspaceOutcome<K extends WorkspaceFile>(
  kind: K,
  labId: WeekId,
  outcome: RelayClientOutcome<unknown>,
): WorkspaceResult<K> {
  if (outcome.state === "ok") {
    const parsed = BODY[kind].safeParse(outcome.value);
    if (!parsed.success || parsed.data.lab !== labId) return { state: "refused" };
    const run = "current_run_id" in parsed.data ? parsed.data.current_run_id : null;
    if (run !== null && !run.startsWith(`${labId}-`)) return { state: "refused" };
    return { state: "ok", value: parsed.data as Body[K] };
  }
  if (outcome.status === 404 && outcome.reason === "refused") return { state: "refused" };
  if (outcome.status === 404 && outcome.reason === "missing") {
    const payload = outcome.payload;
    const run =
      kind === "receipt" && payload && typeof payload === "object" && "current_run_id" in payload
        ? payload.current_run_id
        : undefined;
    // A missing receipt may still name the lab's current run, before `finish` writes one.
    if (
      run === null ||
      (typeof run === "string" && runId.safeParse(run).success && run.startsWith(`${labId}-`))
    )
      return { state: "missing", currentRun: run };
    return { state: "missing" };
  }
  if (outcome.status === 401 || outcome.status === 403) return { state: "signed-out" };
  return { state: "unavailable" };
}

/** Reads one workspace file through the relay. */
export async function loadWorkspaceFile<K extends WorkspaceFile>(
  labId: WeekId,
  kind: K,
  options: RelayRequestOptions = {},
): Promise<WorkspaceResult<K>> {
  const outcome = await requestWorkshopRelay<unknown>(
    workspaceRoute(labId, kind),
    undefined,
    options,
  );
  return interpretWorkspaceOutcome(kind, labId, outcome);
}

const draftSchema = z.object({ lab, sha256, lint: lintBody });

/** What the host's `lint` says of a draft that is not saved: the problems of exactly this text.
 * `too-large` means the request would exceed the relay's limit, so nothing was sent;
 * `unavailable` means the host could not lint it (the editor's own checks still work). The
 * answer is guidance; `lint` on the saved file still decides. */
export type DraftLint =
  { state: "ok"; problems: LintProblem[] } | { state: "too-large" } | { state: "unavailable" };

export async function lintDraft(
  labId: WeekId,
  text: string,
  options: RelayRequestOptions = {},
): Promise<DraftLint> {
  const body = JSON.stringify({ text });
  if (new TextEncoder().encode(body).length > MAX_REQUEST_BYTES) return { state: "too-large" };
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${labId}/lint`,
    { method: "POST", headers: { "content-type": "application/json" }, body },
    options,
  );
  if (outcome.state !== "ok") return { state: "unavailable" };
  const parsed = draftSchema.safeParse(outcome.value);
  return parsed.success && parsed.data.lab === labId
    ? { state: "ok", problems: parsed.data.lint.problems }
    : { state: "unavailable" };
}

/** What a loader says. `rich` text marks names with ** and files or commands with
 * backticks; plain text, such as a validation error, is shown as it is. `done` finished a
 * load and claims nothing more; `proven` and `fail` state a receipt's recovery. */
export type LoaderMessage = {
  tone: "done" | "proven" | "warning" | "fail";
  text: string;
  rich: boolean;
};
const done = (text: string): LoaderMessage => ({ tone: "done", text, rich: true });
const warning = (text: string): LoaderMessage => ({ tone: "warning", text, rich: true });

/** A validation error from the file import's own checks, shown as it is. */
export function validationMessage(text: string): LoaderMessage {
  return { tone: "warning", text, rich: false };
}

export const SIGNED_OUT = "Sign in to load your files.";

/** The message for a loader that returned no file. */
export function failureMessage(
  kind: WorkspaceFile,
  labId: WeekId,
  result: WorkspaceFailure,
): LoaderMessage {
  if (result.state === "signed-out") return warning(SIGNED_OUT);
  if (result.state === "missing")
    return warning(
      kind === "skill"
        ? `Your ${FILE_NAME[kind]} is not there yet. In Code Editor, run \`${workspaceCommand(labId, kind)}\`.`
        : `Your ${FILE_NAME[kind]} is not there yet. Select **${LOAD_BUTTON[kind]}** to write it.`,
    );
  if (result.state === "refused")
    return warning(
      kind === "skill"
        ? `AgentEats could not read that file safely. Use **${IMPORT_LABEL[kind]}** to choose it instead.`
        : `AgentEats could not read that file safely. Use **${IMPORT_LABEL[kind]}** in Help, under Go deeper, to choose it instead.`,
    );
  return warning(
    kind === "skill"
      ? `AgentEats could not reach your workspace. Select **${LOAD_BUTTON[kind]}** again, or use **${IMPORT_LABEL[kind]}** to choose the file.`
      : `AgentEats could not reach your workspace. Reload this page, or use **${IMPORT_LABEL[kind]}** in Help, under Go deeper, to choose the file.`,
  );
}

export function skillLoadedMessage(savedAt: string): LoaderMessage {
  return done(`Using your \`SKILL.md\`, saved ${savedAt}.`);
}

/** `SKILL.md` as saved now, read when Run live comparison is pressed, so an edit made in Code
 * Editor is never left behind; otherwise what stops the comparison. */
export async function skillForRun(
  labId: WeekId,
  options: RelayRequestOptions = {},
): Promise<{ file: SkillFile } | { problem: LoaderMessage }> {
  const result = await loadWorkspaceFile(labId, "skill", options);
  return result.state === "ok"
    ? { file: result.value }
    : { problem: failureMessage("skill", labId, result) };
}

export function reportLoadedMessage(exportedAt: string): LoaderMessage {
  return done(`Loaded your latest lab report, exported ${exportedAt}.`);
}

export const REPORT_EARLIER_EVALUATOR =
  "This report tested an earlier `evaluator.py`. Select **Submit** again to freeze and test the one you have now.";

/** Whether a loaded report tested the evaluator that is in the workspace now. */
export function reportMatchesEvaluator(file: ReportFile): boolean {
  return (
    file.matches_current_evaluator &&
    file.current_evaluator_sha256 !== null &&
    file.report_evaluator_sha256 === file.current_evaluator_sha256
  );
}

/** Why a validated receipt may not count for the current run, or null when it may. The
 * backend's label and the receipt's own run must both name the current run. */
export function receiptRunMessage(
  file: ReceiptFile,
  labId: WeekId,
  receiptRun: string,
): LoaderMessage | null {
  const current = file.current_run_id;
  if (
    file.matches_current_run &&
    current !== null &&
    file.receipt_run_id === receiptRun &&
    receiptRun === current
  )
    return null;
  if (current === null)
    return warning(
      `This receipt is from run ${receiptRun}, and AgentEats found no current run for this lab. Select **Start incident** in Customer impact to begin one.`,
    );
  return warning(
    `This receipt is from an earlier run (${receiptRun}). Your current run is ${current}. Select **Finish and reconcile** in Operate for the current run.`,
  );
}

export function receiptLoadedMessage(run: string, recovered: boolean): LoaderMessage {
  return recovered
    ? { tone: "proven", text: `Loaded your live receipt for ${run}: RECOVERED.`, rich: true }
    : {
        tone: "fail",
        text: `Loaded your live receipt for ${run}: NOT PROVEN. Read **Recovery not proven** below.`,
        rich: true,
      };
}

/** The one next action after a NOT PROVEN receipt for the current run. */
export function notProvenNextAction(): string {
  return `Read the failed checks above. Finish already stopped this run's services, so select **Start traffic** in 1 Customer impact to start a new run and try again.`;
}

/** A live comparison control's problem, with its meaning: a warning when the agent or the
 * connection is unavailable, busy or wants a new sign-in, which clears with a retry; a failure
 * when a request or a skill file is refused or unreadable. */
export type ControlProblem = { tone: "warn" | "fail"; text: string };

/** A problem from a caught error, or the fallback text when the error carries none. */
export function controlProblem(
  tone: ControlProblem["tone"],
  cause: unknown,
  fallback: string,
): ControlProblem {
  return { tone, text: cause instanceof Error && cause.message ? cause.message : fallback };
}

/** Why a comparison did not start, from the backend's status. Sign-in, a busy service and a
 * server error are warnings to retry; any other refusal is a failure. */
export function comparisonStartProblem(status: number): ControlProblem {
  if (status === 401) return { tone: "warn", text: "Sign in again to authorize the agent." };
  if (status === 429)
    return {
      tone: "warn",
      text: "An investigation is already running or the service is busy. Retry shortly.",
    };
  return {
    tone: status >= 500 ? "warn" : "fail",
    text: "The comparison could not start. Retry uses the same request ID.",
  };
}

/** A loaded report or receipt as the text the file import would read. */
function fileText(value: unknown): string {
  return typeof value === "string" ? value : (JSON.stringify(value) ?? "");
}

function withStorage(message: LoaderMessage, stored: boolean): LoaderMessage {
  return stored
    ? message
    : { ...message, text: `${message.text} Browser storage is unavailable; keep your file.` };
}

function problemText(cause: unknown, fallback: string): string {
  return cause instanceof Error ? cause.message : fallback;
}

/** Uses a loaded `SKILL.md` unless the comparison's limits, or the relay's, refuse it. */
export function takeSkill(
  file: SkillFile,
  formatTime: (iso: string) => string,
  apply: (text: string, file: SkillFile) => void,
): LoaderMessage {
  if (skillTooLong(file.text)) return warning(SKILL_TOO_LONG);
  if (skillTooLargeToSend(file.text, file.lab)) return warning(SKILL_TOO_LARGE_TO_SEND);
  if (!file.text.trim()) return validationMessage(SKILL_EMPTY);
  apply(file.text, file);
  return skillLoadedMessage(formatTime(file.modified_at));
}

function recordedEvaluator(text: string): unknown {
  try {
    return JSON.parse(text)?.artifacts?.["evaluator.py"];
  } catch {
    return undefined;
  }
}

/** Uses a loaded report through `accept`, the file import's own validation, unless it
 * tested an earlier evaluator than the one in the workspace now. The loader always reports
 * the current evaluator to `learnEvaluator`, so a report of an earlier one, however it
 * arrived, stops counting as passed. */
export function takeReport(
  file: ReportFile,
  accept: (text: string) => { stored: boolean },
  formatTime: (iso: string) => string,
  learnEvaluator: (sha256: string | null) => void,
): LoaderMessage {
  learnEvaluator(file.current_evaluator_sha256);
  const text = fileText(file.report);
  const evaluator = recordedEvaluator(text);
  if (
    !reportMatchesEvaluator(file) ||
    (evaluator !== undefined && evaluator !== file.current_evaluator_sha256)
  )
    return warning(REPORT_EARLIER_EVALUATOR);
  try {
    const { stored } = accept(text);
    return withStorage(reportLoadedMessage(formatTime(file.exported_at)), stored);
  } catch (cause) {
    return validationMessage(problemText(cause, "The report could not be read."));
  }
}

/** Uses a loaded receipt through `accept` only when it passes the import's validation and
 * is the current run's. The loader always reports the lab's current run to `learnRun`, so
 * a receipt of another run, however it arrived, stops counting. */
export function takeReceipt(
  file: ReceiptFile,
  labId: WeekId,
  accept: (text: string) => { stored: boolean },
  learnRun: (run: string | null) => void,
): LoaderMessage {
  learnRun(file.current_run_id);
  const text = fileText(file.receipt);
  let run: string;
  let recovered: boolean;
  try {
    ({ run_id: run, recovered } = parseLiveReceipt(text, labId));
  } catch (cause) {
    return validationMessage(problemText(cause, "The receipt could not be read."));
  }
  const refusal = receiptRunMessage(file, labId, run);
  if (refusal) return refusal;
  try {
    const { stored } = accept(text);
    return withStorage(receiptLoadedMessage(run, recovered), stored);
  } catch (cause) {
    return validationMessage(problemText(cause, "The receipt could not be read."));
  }
}

export type RichSegment = { text: string; kind: "text" | "name" | "code" };

/** Splits rich text into plain text, control names and code. */
export function richSegments(text: string): RichSegment[] {
  return text
    .split(/(\*\*[^*]+\*\*|`[^`]+`)/)
    .filter(Boolean)
    .map((part) =>
      part.startsWith("**")
        ? { text: part.slice(2, -2), kind: "name" }
        : part.startsWith("`")
          ? { text: part.slice(1, -1), kind: "code" }
          : { text: part, kind: "text" },
    );
}

/** A message as a participant reads it, without the markers. */
export function messageText(message: LoaderMessage): string {
  return message.rich
    ? richSegments(message.text)
        .map((part) => part.text)
        .join("")
    : message.text;
}
