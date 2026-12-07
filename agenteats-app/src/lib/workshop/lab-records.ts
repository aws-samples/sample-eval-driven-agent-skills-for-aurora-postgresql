import { z } from "zod";
import { parseEvalLearning, type EvalLearningRecord } from "./eval-loop";
import { parseCustomerIncident, type CustomerIncident } from "./customer-incident";
import { journalRecordSchema, type CustomerCheckout, type JournalRecord } from "./lab-actions";
import {
  cardForAction,
  commandArgv,
  currentArgv,
  labCards,
  UNLOCK_PHRASE,
  type Unlock,
} from "./lab-cards";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import { WEEK_IDS, type WeekId } from "./week";

/* What the participant's own host records say about one lab, read through the workspace
 * relay: the learning record `loop <lab>` keeps (`eval-loop.json`), the run journal every
 * command writes, the authored files the forms edit, the newest testing kit and, once earned,
 * the solution grader. Nothing here runs a command (`lab-actions.ts` posts actions). Each read
 * answers what it found, that the file is missing with the command that writes it, or that it
 * is unavailable. */

export type Read<T> =
  | { state: "ok"; value: T }
  | { state: "missing"; command: string | null }
  | { state: "unavailable"; reason: string };

const hex = z.string().regex(/^[0-9a-f]{64}$/);
const UNREADABLE = "Your host answered in a shape this page cannot read.";
/** How often a visible page rereads the lab's records, as it rereads the live run. */
export const LAB_WORK_POLL_MS = 15_000;
export const MAX_KIT_BYTES = 5 * 1024 * 1024;

function errorOf(payload: unknown): { error?: unknown; command?: unknown } {
  return payload && typeof payload === "object" ? (payload as { error?: unknown }) : {};
}

export async function read<T>(
  path: string,
  parse: (value: unknown) => T | null,
  options?: RelayRequestOptions,
): Promise<Read<T>> {
  const outcome = await requestWorkshopRelay<unknown>(path, undefined, options);
  if (outcome.state === "ok") {
    const value = parse(outcome.value);
    return value === null ? { state: "unavailable", reason: UNREADABLE } : { state: "ok", value };
  }
  const payload = errorOf(outcome.payload);
  if (outcome.status === 404 && payload.error === "missing")
    return {
      state: "missing",
      command: typeof payload.command === "string" ? payload.command : null,
    };
  return { state: "unavailable", reason: outcome.reason };
}

export function loadLearning(lab: WeekId, options?: RelayRequestOptions) {
  return read(
    `/agenteats/workspace/${lab}/eval-loop`,
    (value) => {
      try {
        return parseEvalLearning(value, lab);
      } catch {
        return null;
      }
    },
    options,
  );
}

const kitStatusSchema = z.object({
  filename: z.string().regex(/^agent-testing-kit-[0-9a-f]{12}\.zip$/),
  created_at: z.iso.datetime({ offset: true }),
  current: z.boolean(),
  run_id: z.string().nullable(),
});
export type KitStatus = z.infer<typeof kitStatusSchema>;

const journalSchema = z.strictObject({
  lab: z.enum(WEEK_IDS),
  records: z.array(journalRecordSchema).max(100),
  unreadable: z.number().int().min(0),
  omitted: z.number().int().min(0),
  kit: kitStatusSchema.optional(),
});
/** The journal as the route answered. `stale` marks an answer kept from an earlier read because
 * this read of the journal failed: it may lack the newest commands. */
export type Journal = z.infer<typeof journalSchema> & { stale?: true };

export function loadJournal(lab: WeekId, options?: RelayRequestOptions) {
  return read(
    `/agenteats/workspace/${lab}/journal`,
    (value) => {
      const parsed = journalSchema.safeParse(value);
      return parsed.success && parsed.data.lab === lab ? parsed.data : null;
    },
    options,
  );
}

/** The customer route's answer: the run's newest test order is `checkout`. */
export function loadCustomer(lab: WeekId, options?: RelayRequestOptions) {
  return read(
    `/agenteats/workspace/${lab}/customer`,
    (value) => parseCustomerIncident(value, lab),
    options,
  );
}

export const ARTIFACT_FILES = [
  "expected-behavior.json",
  "rubric.json",
  "grader.py",
  "calibration-labels.json",
  "response-grades.json",
  "SKILL.md",
  "evaluator.py",
  "worksheet.md",
] as const;
export type ArtifactFile = (typeof ARTIFACT_FILES)[number];
const artifactSchema = z.strictObject({ text: z.string().max(32_000), sha256: hex });
export type ArtifactFiles = Partial<Record<ArtifactFile, z.infer<typeof artifactSchema>>>;
const artifactsSchema = z.strictObject({
  files: z.partialRecord(z.enum(ARTIFACT_FILES), artifactSchema),
});

export function loadArtifacts(lab: WeekId, options?: RelayRequestOptions) {
  return read<ArtifactFiles>(
    `/agenteats/workspace/${lab}/eval-artifacts`,
    (value) => {
      const parsed = artifactsSchema.safeParse(value);
      return parsed.success ? parsed.data.files : null;
    },
    options,
  );
}

export type SaveOutcome =
  | { state: "saved"; sha256: string }
  | { state: "changed" }
  | { state: "busy" }
  | { state: "refused"; reason: string };
const REFUSED_JSON =
  "Your host refused this file: keep it under 32,000 bytes, and keep JSON valid.";
/** Why the host refuses a Python file it will not save: it checks size and, for `evaluator.py`,
 * that nothing outside the marked block changed. */
const REFUSED_SAVE: Partial<Record<ArtifactFile, string>> = {
  "SKILL.md":
    "Your host refused SKILL.md: keep it under 32,000 bytes in UTF-8, where some characters take several bytes.",
  "grader.py": "Your host refused grader.py: keep it under 32,000 bytes.",
  "worksheet.md": "Your host refused worksheet.md: keep it under 32,000 bytes.",
  "evaluator.py":
    "Your host refused evaluator.py. Only the lines between WORKSHOP START and WORKSHOP END can change, and the file must stay under 32,000 bytes. If Code Editor changed the markers, put them back there.",
};
const savedSchema = z.object({ file: z.enum(ARTIFACT_FILES), sha256: hex, saved: z.literal(true) });

function hasError(payload: unknown, error: string): boolean {
  return !!payload && typeof payload === "object" && "error" in payload && payload.error === error;
}

/** Saves one authored file only if the host still holds `expectedSha256` (null: no file yet).
 * The host keeps the previous file beside it and executes nothing. `changed` means the file is
 * no longer the version the save was based on; `busy` means a command holds the lab's lock and
 * the same save may be sent again. The caller keeps its text either way. */
export async function saveArtifact(
  lab: WeekId,
  file: ArtifactFile,
  text: string,
  expectedSha256: string | null,
  options?: RelayRequestOptions,
): Promise<SaveOutcome> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/eval-artifacts`,
    {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ file, text, expected_sha256: expectedSha256 }),
    },
    options,
  );
  if (outcome.state === "ok") {
    const parsed = savedSchema.safeParse(outcome.value);
    return parsed.success
      ? { state: "saved", sha256: parsed.data.sha256 }
      : { state: "refused", reason: UNREADABLE };
  }
  if (outcome.status === 409)
    return hasError(outcome.payload, "busy") ? { state: "busy" } : { state: "changed" };
  if (outcome.status === 400)
    return { state: "refused", reason: REFUSED_SAVE[file] ?? REFUSED_JSON };
  return { state: "refused", reason: outcome.reason };
}

const solutionSchema = z.strictObject({
  lab: z.enum(WEEK_IDS),
  file: z.literal("grader.py"),
  text: z.string().max(32_000),
  sha256: hex,
  calibration: z.string().max(200),
});
export type SolutionGrader = z.infer<typeof solutionSchema>;

/** The solution grader, which the host serves only once the newest check of the current
 * `grader.py` agreed on all four examples (design 4.6); `locked` before that. */
export async function loadSolutionGrader(
  lab: WeekId,
  options?: RelayRequestOptions,
): Promise<Read<SolutionGrader> | { state: "locked" }> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/solution/grader`,
    undefined,
    options,
  );
  if (outcome.state !== "ok")
    return outcome.status === 404 && errorOf(outcome.payload).error === "locked"
      ? { state: "locked" }
      : { state: "unavailable", reason: outcome.reason };
  const parsed = solutionSchema.safeParse(outcome.value);
  return parsed.success && parsed.data.lab === lab
    ? { state: "ok", value: parsed.data }
    : { state: "unavailable", reason: UNREADABLE };
}

const kitSchema = kitStatusSchema
  .partial({ current: true, run_id: true })
  .extend({
    lab: z.enum(WEEK_IDS),
    sha256: hex,
    bytes: z.number().int().min(1).max(MAX_KIT_BYTES),
    zip_base64: z.string().max(Math.ceil(MAX_KIT_BYTES / 3) * 4 + 4),
  })
  .strict();
export type KitBody = z.infer<typeof kitSchema>;

/** The newest testing kit `loop <lab> export` wrote, as base64 with its SHA-256. */
export function loadKit(lab: WeekId, options?: RelayRequestOptions) {
  return read(
    `/agenteats/workspace/${lab}/kit`,
    (value) => {
      const parsed = kitSchema.safeParse(value);
      return parsed.success && parsed.data.lab === lab ? parsed.data : null;
    },
    options,
  );
}

/** The learning record, the journal and the authored files, read together. */
export type WorkView =
  | {
      state: "ok";
      learning: Read<EvalLearningRecord>;
      journal: Read<Journal>;
      files: Read<ArtifactFiles>;
      customer: Read<CustomerIncident>;
    }
  | { state: "unavailable" }
  | { state: "reading" };

/** The last readable answer of each part, kept by the caller across reads of one lab. */
export type HeldWork = {
  learning?: Read<EvalLearningRecord>;
  journal?: Read<Journal>;
  files?: Read<ArtifactFiles>;
  customer?: Read<CustomerIncident>;
};

function keepReadable<T>(fresh: Read<T>, held: Read<T> | undefined): Read<T> {
  return fresh.state === "unavailable" && held ? held : fresh;
}

/** Reads the four parts at once. A part whose read fails keeps the last answer `held` has for
 * it, so one passing failure never empties what the participant sees; a part is unavailable
 * only if it was never read. When every read fails the whole view is `unavailable`, which
 * lets a poller back off, and `held` stays as it was. */
export async function loadWork(
  lab: WeekId,
  options?: RelayRequestOptions,
  held: HeldWork = {},
): Promise<WorkView> {
  const [learning, journal, files, customer] = await Promise.all([
    loadLearning(lab, options),
    loadJournal(lab, options),
    loadArtifacts(lab, options),
    loadCustomer(lab, options),
  ]);
  if ([learning, journal, files, customer].every((part) => part.state === "unavailable"))
    return { state: "unavailable" };
  held.learning = keepReadable(learning, held.learning);
  held.journal = keepReadable(journal, held.journal);
  held.files = keepReadable(files, held.files);
  held.customer = keepReadable(customer, held.customer);
  return {
    state: "ok",
    learning: held.learning,
    journal:
      journal.state === "unavailable" && held.journal.state === "ok"
        ? { state: "ok", value: { ...held.journal.value, kit: undefined, stale: true } }
        : held.journal,
    files: held.files,
    customer: held.customer,
  };
}

export type WorkSnapshot = {
  reading: boolean;
  /** Every read of the lab's records failed, so nothing says whether any is missing. */
  unavailable: boolean;
  learning: EvalLearningRecord | null;
  /** The command that writes the learning record, while it is missing. */
  learningCommand: string | null;
  journal: readonly JournalRecord[];
  /** `journal` is every record of the lab's work as of this read: the journal route answered
   * now (not an answer kept from an earlier read), left no older record out and could read each
   * one. Where it is false, a record's absence from `journal` proves nothing. */
  journalWhole: boolean;
  kit?: KitStatus;
  /** Records the journal route left out as older than its newest 100. */
  journalOmitted: number;
  /** Records the journal route found but could not read. */
  journalUnreadable: number;
  files: ArtifactFiles;
  filesReadable: boolean;
  /** The current run's newest test order, as the customer route records it. */
  checkout: CustomerCheckout | null;
  /** The current run's last test orders (the newest included), oldest first. */
  orders: readonly CustomerCheckout[];
};

/** The customer route's last orders and its newest one, each once, oldest first. */
export function orderList(data: {
  checkout: CustomerCheckout | null;
  attempts: readonly CustomerCheckout[];
}): CustomerCheckout[] {
  const all = data.checkout ? [...data.attempts, data.checkout] : [...data.attempts];
  const seen = new Set<string>();
  return all
    .filter((order) => {
      const key = `${order.order_id ?? ""}|${order.observed_at}`;
      if (seen.has(key)) return false;
      seen.add(key);
      return true;
    })
    .sort((a, b) => Date.parse(a.observed_at) - Date.parse(b.observed_at));
}

/** The journal as read, with the records of commands this page saw settle that the read does not
 * hold yet. A command's own answer carries its journal record before the journal route lists it,
 * so a step that ran stops being offered at once instead of when the next read lands. */
export function withSettled(
  journal: readonly JournalRecord[],
  settled: readonly JournalRecord[],
): readonly JournalRecord[] {
  const held = new Set(journal.map((record) => record.name));
  const missing = settled.filter((record) => !held.has(record.name));
  if (!missing.length) return journal;
  return [...journal, ...missing].sort(
    (a, b) => Date.parse(a.started_at) - Date.parse(b.started_at),
  );
}

/** A copy of the record of a command this page saw settle, and when (page clock). */
export type SettledCopy = { record: JournalRecord; at: number };

/** How long after a command settled a read must have begun before its listing counts as proof
 * that the record is not coming: a record reaches the journal route within moments. */
export const SETTLED_GRACE_MS = 10_000;

/** The copies that outlive the journal they came from. A read of the journal that began
 * `SETTLED_GRACE_MS` after a copy settled, and that is whole (`journalWhole`), lists every record
 * the lab has: a copy it does not list belongs to a journal that was replaced, as when `start-over`
 * typed in the terminal moves the journal to the archive. A copy younger than that, or a read
 * that is not whole, proves nothing and keeps it. Returns `copies` itself when none goes.
 *
 * Args:
 *   copies: What the page holds.
 *   journal: The records the read listed.
 *   whole: The read is every record of the lab's work (`WorkSnapshot.journalWhole`).
 *   readStartedAt: The page clock when that read began.
 */
export function dropGone(
  copies: readonly SettledCopy[],
  journal: readonly JournalRecord[],
  whole: boolean,
  readStartedAt: number,
): readonly SettledCopy[] {
  if (!whole) return copies;
  const listed = new Set(journal.map((record) => record.name));
  const kept = copies.filter(
    (copy) => listed.has(copy.record.name) || copy.at + SETTLED_GRACE_MS >= readStartedAt,
  );
  return kept.length === copies.length ? copies : kept;
}

/** What a read of the lab's work says, each part on its own: one part that cannot be read
 * never hides the others. */
export function snapshot(view: WorkView): WorkSnapshot {
  if (view.state !== "ok")
    return {
      reading: view.state === "reading",
      unavailable: view.state === "unavailable",
      learning: null,
      learningCommand: null,
      journal: [],
      journalWhole: false,
      journalOmitted: 0,
      journalUnreadable: 0,
      files: {},
      filesReadable: false,
      checkout: null,
      orders: [],
    };
  return {
    reading: false,
    unavailable: false,
    learning: view.learning.state === "ok" ? view.learning.value : null,
    learningCommand: view.learning.state === "missing" ? view.learning.command : null,
    journal: view.journal.state === "ok" ? view.journal.value.records : [],
    journalWhole:
      view.journal.state === "ok" &&
      !view.journal.value.stale &&
      view.journal.value.omitted === 0 &&
      view.journal.value.unreadable === 0,
    kit: view.journal.state === "ok" ? view.journal.value.kit : undefined,
    journalOmitted: view.journal.state === "ok" ? view.journal.value.omitted : 0,
    journalUnreadable: view.journal.state === "ok" ? view.journal.value.unreadable : 0,
    files: view.files.state === "ok" ? view.files.value : {},
    filesReadable: view.files.state === "ok",
    checkout: view.customer.state === "ok" ? view.customer.value.checkout : null,
    orders: view.customer.state === "ok" ? orderList(view.customer.value) : [],
  };
}

/** The newest record of `argv`'s command that belongs to the run on screen: a live command's
 * record counts only when its `run_id` is `runId` (with no run, none counts), while an
 * authoring or loop command is not bound to a run. Without it, an old run's `finish` would
 * read as the new run's receipt. */
export function recordForRun(
  records: readonly JournalRecord[],
  argv: readonly string[],
  runId: string | null,
): JournalRecord | null {
  if (argv[0] !== "live") return latestRecord(records, argv);
  return latestRecord(
    records.filter((item) => runId !== null && item.run_id === runId),
    argv,
  );
}

/** Every card's command, as `commandArgv` gives it. */
const COMMANDS = WEEK_IDS.flatMap((lab) => labCards(lab).map(commandArgv)).filter(
  (argv) => argv.length > 0,
);

const begins = (record: JournalRecord, argv: readonly string[]) => {
  const recorded = currentArgv(record.argv);
  return argv.every((word, at) => recorded[at] === word);
};

/** Whether `record` ran `argv`'s command and not a longer card's that begins the same way:
 * `solution <lab> --only grader` is the grader solution's run, not Use the solution now's, and
 * `inject --stop-kitchen` is not the plain Start incident's. */
function ran(record: JournalRecord, argv: readonly string[]): boolean {
  return (
    begins(record, argv) &&
    !COMMANDS.some((other) => other.length > argv.length && begins(record, other))
  );
}

/** The newest record of `argv`'s command (see `ran`); records are oldest first. */
export function latestRecord(
  records: readonly JournalRecord[],
  argv: readonly string[],
): JournalRecord | null {
  if (!argv.length) return null;
  for (let index = records.length - 1; index >= 0; index -= 1)
    if (ran(records[index], argv)) return records[index];
  return null;
}

/** The newest record of a command that began no later than `at`: of two test orders placed by
 * the same command, the earlier order's own record. */
export function recordAt(
  records: readonly JournalRecord[],
  argv: readonly string[],
  at: string,
): JournalRecord | null {
  return latestRecord(
    records.filter((item) => Date.parse(item.started_at) <= Date.parse(at)),
    argv,
  );
}

/** The newest record of relay `action`'s command in this lab. */
export function latestFor(
  lab: WeekId,
  records: readonly JournalRecord[],
  action: string,
): JournalRecord | null {
  const card = cardForAction(lab, action);
  return card ? latestRecord(records, commandArgv(card)) : null;
}

/** Whether a Finish and reconcile of this lab folder, on any run, wrote a RECOVERED receipt: the
 * lab has recovered once. A later NOT PROVEN finish does not undo it; Start over archives the
 * journal, so a lab started over reads false again. */
export function recoveredOnce(lab: WeekId, records: readonly JournalRecord[]): boolean {
  const card = cardForAction(lab, "live-finish");
  if (!card) return false;
  const argv = commandArgv(card);
  return records.some(
    (record) =>
      ran(record, argv) && record.outcome === "done" && record.summary.receipt?.recovered === true,
  );
}

/** Whichever of two records finished last. */
export function newest(
  a: JournalRecord | null | undefined,
  b: JournalRecord | null | undefined,
): JournalRecord | null {
  if (!a || !b) return a ?? b ?? null;
  return Date.parse(b.finished_at) > Date.parse(a.finished_at) ? b : a;
}

const GRADER_FILES = ["grader.py", "calibration-labels.json"] as const;

/** Whether the newest check passed for the grader files the host holds now: exactly
 * `workspace_records.grader_passed` and `eval_loop.EvalLoop.calibrated`. The check's recorded
 * SHA-256s must equal both files' current ones (a missing or unreadable file never matches),
 * it must have passed, and every label must have been filled. */
export function graderPassed(
  check: NonNullable<EvalLearningRecord["records"]["calibrate"]> | undefined,
  files: ArtifactFiles,
  filesReadable: boolean,
): boolean {
  const recorded = check?.artifacts;
  if (!check || !recorded || !filesReadable) return false;
  const current = Object.fromEntries(GRADER_FILES.map((name) => [name, files[name]?.sha256]));
  if (GRADER_FILES.some((name) => !current[name])) return false;
  const names = Object.keys(recorded);
  return (
    names.length === GRADER_FILES.length &&
    GRADER_FILES.every((name) => recorded[name] === current[name]) &&
    check.passed === true &&
    check.labels_complete === true
  );
}

/** What the page says instead of "not passed" when the host's check passed but this page cannot
 * read the grader files to compare them. The host refuses a file over 32,000 bytes here, while
 * the solution route accepts one up to 1 MiB (`MAX_EVALUATOR_BYTES`), so the two can differ. */
export const GRADER_UNREADABLE_NOTE =
  "This page can't read your grader file, so it can't tell whether the check still matches it. " +
  "Keep grader.py under 32,000 bytes, or check it in the terminal.";

/** What the page says when every read of the lab's records failed: the records may well hold
 * a freeze or a pass, so no lock is claimed. */
export const RECORDS_UNREADABLE_NOTE =
  "Your lab records can't be read right now, so this stays closed. Try again in a moment.";

/** What the page says while the first read of the lab's records is under way. */
export const READING_NOTE = "Reading your records\u2026";

/** What the page says on a deployment that offers no workspace routes: nothing will arrive. */
export const NO_RELAY_NOTE = "Your lab records are not available on this host.";

/** What decides a locked item's wording, part by part. */
export type LockState = {
  reading: boolean;
  relay: boolean;
  /** Every read of the lab's records failed. */
  unavailable: boolean;
  /** The learning record, which every unlock reads, answered: found, or missing with the
   * command that writes it. A failed read is neither. */
  learningReadable: boolean;
  graderUnreadable: boolean;
};

/** The state of a card shown where no lab work is provided: no records exist to read, so it
 * says they are not available and never claims a lock. */
export const NO_WORK_LOCK_STATE: LockState = {
  reading: false,
  relay: false,
  unavailable: false,
  learningReadable: true,
  graderUnreadable: false,
};

/** The lock state of a lab's work. */
export function lockStateOf(
  work: Pick<WorkSnapshot, "reading" | "unavailable" | "learning" | "learningCommand"> & {
    relay: boolean;
    graderUnreadable: boolean;
  },
): LockState {
  return {
    reading: work.reading,
    relay: work.relay,
    unavailable: work.unavailable,
    learningReadable: work.learning !== null || work.learningCommand !== null,
    graderUnreadable: work.graderUnreadable,
  };
}

/** What a locked item says in place of its content: that the records are being read, are not
 * available on this host or cannot be read, when the page cannot tell; otherwise when it opens.
 * Every unlock reads the learning record, so a failed read of it never claims a lock; an
 * unreadable grader file replaces only the grader unlock's wording. */
export function lockedNote(unlock: Unlock, state: LockState): string {
  if (state.reading) return READING_NOTE;
  if (!state.relay) return NO_RELAY_NOTE;
  if (state.unavailable || !state.learningReadable) return RECORDS_UNREADABLE_NOTE;
  if (state.graderUnreadable && unlock === "after_grader_passes") return GRADER_UNREADABLE_NOTE;
  return `More opens ${UNLOCK_PHRASE[unlock]}.`;
}

/** The facts that open locked card content, from the participant's own host records. A
 * freeze exists, a check exists, and `graderPassed`: the newest check agreed on all four
 * examples for the grader files the host holds now, so editing `grader.py` or the labels
 * after a pass locks the solution again, as the host's solution route does. `graderUnreadable`
 * is true when the files cannot be read although the newest check passed: the page cannot
 * tell, so it must not say the solution is locked for lack of a pass. */
export function learningProgress(
  learning: EvalLearningRecord | null,
  files: ArtifactFiles,
  filesReadable: boolean,
) {
  const records = learning?.records;
  const check = records?.calibrate;
  return {
    frozen: Boolean(records?.freeze),
    checked: Boolean(check),
    graderPassed: graderPassed(check, files, filesReadable),
    graderUnreadable:
      !filesReadable &&
      Boolean(check?.artifacts) &&
      check?.passed === true &&
      check.labels_complete === true,
  };
}

/** Whether the newest freeze no longer matches what it binds. A record from before
 * `freeze_stale` existed reads its freeze as `stale` says. */
export function freezeStale(learning: EvalLearningRecord): boolean {
  return learning.freeze_stale ?? learning.stale;
}

/** The freeze a comparison may use: the newest one, while nothing it binds has changed. A
 * comparison or decision made under an earlier freeze does not withhold it: a new comparison
 * is what replaces them. */
export function frozenFile(learning: EvalLearningRecord | null): string | null {
  return learning && !freezeStale(learning) ? (learning.records.freeze?.file ?? null) : null;
}

/** Whether the lab holds a capture of the current run, which a freeze may bind. A capture of an
 * earlier run (`capture_current` false: the host compares it with the run it names now) is not
 * one: a freeze pressed on a new run waits for that run's own capture. */
export function captureReady(learning: EvalLearningRecord | null): boolean {
  return Boolean(learning?.records.capture) && learning?.capture_current !== false;
}
