import type { WeekId } from "./week";

/* The participant's own comparisons the backend kept for a lab, so a closed tab, a new browser
 * or a lost download never costs a result. Reopening one reads the backend's report, never a
 * file, so it needs no verification. */

export const RETAINED_PATH = (lab: WeekId) =>
  `/api/workshop/agenteats/agent/comparisons/lab/${lab}`;

/** The list with `id` always in it, however old: past the list limit it is added, so the page can
 * find the comparison it shows (the backend also adds the one `grade` takes). */
export const retainedPathFor = (lab: WeekId, id: string) => `${RETAINED_PATH(lab)}?include=${id}`;

/** The list's own limit; a comparison past it is asked for by ID (`retainedPathFor`). */
const LIST_LIMIT = 10;
const COMPARISON_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const STATUSES = ["RUNNING", "COMPLETE", "INTERRUPTED", "ERROR"] as const;

export type RetainedComparison = {
  id: string;
  status: (typeof STATUSES)[number];
  started_at: string;
  pairs: number;
  runs_reviewed: number;
  runs_planned: number;
  /** The live run the comparison ran against, when the backend says. */
  lane_run_id?: string | null;
  /** Whether that run is the participant's current run as the list was read; a backend that
   * does not say leaves it out, and the page then opens nothing by itself. */
  current_run?: boolean;
  /** Whether `loop <lab> grade` takes this comparison, by the backend's one rule; absent when
   * the lab has no current freeze, which leaves grade nothing to choose. */
  grade_target?: boolean;
  /** Why `grade` leaves this comparison out, such as `missing_review` or `another_skill`. */
  grade_skip?: string | null;
};

const count = (value: unknown): value is number =>
  Number.isInteger(value) && (value as number) >= 0;

function wellFormed(value: unknown): value is RetainedComparison {
  if (!value || typeof value !== "object") return false;
  const item = value as Record<string, unknown>;
  return (
    typeof item.id === "string" &&
    COMPARISON_ID.test(item.id) &&
    STATUSES.includes(item.status as RetainedComparison["status"]) &&
    typeof item.started_at === "string" &&
    !Number.isNaN(Date.parse(item.started_at)) &&
    count(item.pairs) &&
    item.pairs >= 1 &&
    item.pairs <= 5 &&
    count(item.runs_reviewed) &&
    count(item.runs_planned) &&
    (item.lane_run_id === undefined ||
      item.lane_run_id === null ||
      typeof item.lane_run_id === "string") &&
    (item.current_run === undefined || typeof item.current_run === "boolean") &&
    (item.grade_target === undefined || typeof item.grade_target === "boolean") &&
    (item.grade_skip === undefined ||
      item.grade_skip === null ||
      typeof item.grade_skip === "string")
  );
}

/** A destructive control needs every entry accounted for before treating the lab as idle. */
export function comparisonActivity(value: unknown): "running" | "idle" | "unknown" {
  if (!Array.isArray(value)) return "unknown";
  if (value.some((item) => wellFormed(item) && item.status === "RUNNING")) return "running";
  return value.every(wellFormed) ? "idle" : "unknown";
}

/** The well-formed items of a list answer, at most ten, in the order sent (newest first). */
export function parseRetained(value: unknown): RetainedComparison[] {
  return Array.isArray(value) ? value.filter(wellFormed).slice(0, LIST_LIMIT) : [];
}

/** The comparison a page opens on: one still running in this lab, wherever it was started,
 * before the ID this browser saved, and with neither the newest finished one of the run the lab
 * folder points at, live or ended (`current_run`, which the backend sets from the folder's
 * `live/current.txt`). A lab runs one comparison at a time and the running one is the newest,
 * so a second browser or a cleared one watches it too, and once it has finished that browser
 * finds the result instead of "No live comparison yet", on a finished lab as well. A saved ID
 * the list marks as another run's (`current_run: false`) is never opened by itself, so a Start
 * over typed in the terminal does not bring back the earlier files' result; it stays under
 * Reopen. A saved ID the list does not mention, or does not say about, is still tried, and so is
 * the saved ID when the list could not be read (`null`): the backend decides whether it opens.
 * A backend that does not say opens no finished comparison by itself, and a stopped or
 * interrupted one is left to Reopen unless it is the saved ID of the current run. */
export function comparisonToOpen(
  saved: string | null,
  list: RetainedComparison[] | null,
): string | null {
  if (list === null) return saved;
  const running = list.find((item) => item.status === "RUNNING");
  if (running) return running.id;
  const listed = saved ? list.find((item) => item.id === saved) : undefined;
  if (saved && listed?.current_run !== false) return saved;
  const finished = list
    .filter((item) => item.status === "COMPLETE" && item.current_run === true)
    .sort((a, b) => Date.parse(b.started_at) - Date.parse(a.started_at));
  return finished[0]?.id ?? null;
}

const ENDED: Record<RetainedComparison["status"], string> = {
  COMPLETE: "finished",
  ERROR: "stopped",
  INTERRUPTED: "interrupted",
  RUNNING: "still running",
};

function startedAt(item: RetainedComparison): string {
  return new Date(item.started_at).toLocaleString([], {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

/** One item as a line: when it started, how many runs were reviewed, how it ended. */
export function retainedLabel(item: RetainedComparison): string {
  const started = startedAt(item);
  return `${started}, ${item.runs_reviewed} of ${item.runs_planned} runs reviewed, ${ENDED[item.status]}`;
}

/** Why `grade` leaves a comparison out, as the end of "cannot be graded: it ...". */
const SKIP_PHRASE: Record<string, string> = {
  missing_review: "it has a missing review",
  another_skill: "it used a different SKILL.md",
  another_rubric: "it used a different rubric",
  another_freeze: "it used an earlier freeze",
  stale_freeze: "your freeze no longer matches your files",
  another_run: "it belongs to an earlier run",
  not_verified: "it is not one finished, verified pair",
};

/** What to do about a comparison the rule rejects, when no other one can be graded. */
const SKIP_BLOCK: Record<string, string> = {
  another_skill:
    "This comparison used a different SKILL.md than your saved one, so grades cannot be saved on it. Run the comparison again with the saved skill.",
  another_rubric:
    "This comparison used a different rubric than your frozen one, so grades cannot be saved on it. Freeze again, then run a new comparison.",
  another_freeze:
    "This comparison used an earlier freeze, so grades cannot be saved on it. Freeze again, then run a new comparison.",
  stale_freeze:
    "Your freeze no longer matches your files, so grades cannot be saved. Freeze again, then run a new comparison.",
  another_run:
    "This comparison belongs to an earlier run, so grades cannot be saved on it. Run the comparison again on this run.",
  not_verified:
    "This comparison is not one finished, verified pair, so grades cannot be saved on it. Run the comparison again.",
};
const SKIP_BLOCK_OTHER = "Grades cannot be saved on this comparison. Run the comparison again.";

export type GradingChoice =
  | { kind: "shown" }
  | { kind: "switch"; target: RetainedComparison; shown: RetainedComparison; reason: string }
  | { kind: "blocked"; reason: string }
  | { kind: "absent"; reason: string }
  | { kind: "unread" };

const ABSENT_REASON =
  "This comparison is not in your saved list, so grades cannot be saved on it. Run the comparison again.";
const UNKNOWN_REASON =
  "The workshop could not say whether this comparison can be graded, so grades cannot be saved on it. Reload the page, or run the comparison again.";

/** What Save my grades may grade, following the backend's `grade_skip` and `grade_target`, which
 * hold the rule `loop <lab> grade` follows. It fails closed: nothing is graded until the list is
 * read (`unread`), when the list does not hold the comparison on screen (`absent`), or when the
 * backend says nothing about it (`blocked`). Otherwise the comparison on screen when the backend
 * has nothing against it; else the one the backend names, with why; else none, with a plain
 * reason. A missing review with nothing else to grade keeps the page's own message. Never a
 * comparison the rule rejects. */
export function gradingChoice(
  list: RetainedComparison[] | null,
  shownId: string | null,
): GradingChoice {
  if (!list) return { kind: "unread" };
  const shown = list.find((item) => item.id === shownId);
  if (!shown) return { kind: "absent", reason: ABSENT_REASON };
  const skip = shown.grade_skip;
  if (skip === undefined) return { kind: "blocked", reason: UNKNOWN_REASON };
  if (skip === null) return { kind: "shown" };
  const target = list.find((item) => item.grade_target === true);
  if (target && target.id !== shown.id) return { kind: "switch", target, shown, reason: skip };
  if (skip === "missing_review") return { kind: "shown" };
  return { kind: "blocked", reason: SKIP_BLOCK[skip] ?? SKIP_BLOCK_OTHER };
}

/** The line that says which comparison is graded and why the one on screen cannot be. */
export function gradingNote(
  graded: RetainedComparison,
  incomplete: RetainedComparison,
  reason: string,
): string {
  const why = SKIP_PHRASE[reason] ?? "it cannot be graded";
  return `Grading the comparison from ${startedAt(graded)}. The comparison from ${startedAt(incomplete)} cannot be graded: ${why}.`;
}
