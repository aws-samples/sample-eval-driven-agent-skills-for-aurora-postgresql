import { labJobSchema, type LabJob } from "./lab-actions";
import type { LiveRun } from "./live-run";
import {
  requestWorkshopRelay,
  type RelayClientOutcome,
  type RelayRequestOptions,
} from "./relay-client";
import type { WeekId } from "./week";

/* One relay action's request and answer (phase 2): the job the relay keeps, the run binding
 * and the live states each action may start from. The relay stays the authority; these rules
 * only let a button say why it cannot run before the participant tries. */

export const JOB_POLL_MS = 2_000;
/** A command's first seconds are read faster: most commands end within them. */
export const JOB_POLL_FAST_MS = 500;
export const JOB_POLL_FAST_WINDOW_MS = 10_000;

/** How long to wait before the next read of a running command's job, from how long it has run:
 * every `JOB_POLL_FAST_MS` for its first `JOB_POLL_FAST_WINDOW_MS`, then every `JOB_POLL_MS`. */
export function jobPollMs(elapsedMs: number): number {
  return elapsedMs < JOB_POLL_FAST_WINDOW_MS ? JOB_POLL_FAST_MS : JOB_POLL_MS;
}
export type JobView =
  { state: "ok"; job: LabJob } | { state: "unavailable" } | { state: "reading" };
export type Sent = { job: LabJob | null; error: string | null; rejected: boolean };

const UNVERIFIED =
  "The command's answer could not be verified. Select Retry same request; it never runs twice.";

/** Consecutive unreadable job views, while a job runs, before the card says it cannot tell. */
export const STALL_LIMIT = 5;
export const STALLED =
  "Can't read this command's status; it may still be running. Reload the page to check, or select Retry same request; it never runs twice.";

/** The count of consecutive unreadable views after `view`: an answer resets it, an unreadable
 * view adds one and a view still being read changes nothing. */
export function nextStall(count: number, view: JobView): number {
  if (view.state === "ok") return 0;
  return view.state === "unavailable" ? count + 1 : count;
}

/** Whether a press may start a new request: not while one is sending or running, and not while
 * a request whose answer was lost waits for Retry, which sends that same request ID. A new press
 * would mint a second ID and could run the command twice. */
export function mayStart(state: { running: boolean; retryPending: boolean }): boolean {
  return !state.running && !state.retryPending;
}

/** Why the reserved case waits: it needs a passing check of the participant's current grader. */
export const RESERVED_WAITS =
  "Check your grader first: the reserved case needs a passing check of your current grader.py with every label filled.";

/** Why a card's run button is disabled while a lost answer waits for Retry. */
export const RETRY_REASON =
  "The answer to your last request was lost. Select Retry same request below; it never runs twice.";

/** Whether a card's run button is disabled: it is blocked, a request is sending or running, or
 * one whose answer was lost waits for Retry (a new press would be a second request). */
export function runDisabled(state: {
  reason: string | null;
  running: boolean;
  retryPending: boolean;
}): boolean {
  return Boolean(state.reason) || !mayStart(state);
}

/** Live actions bind `--expected-run`; the relay refuses an expected run on any other. */
export function bindsRun(action: string): boolean {
  return action.startsWith("live-");
}

/** Each action's starting states, from phase 2's Action reference table: those listed here,
 * every other live action from an established incident, any other action from any state. */
const STATES: Record<string, readonly LiveRun["state"][]> = {
  "live-start": ["none", "stopped", "finished"],
  "live-inject": ["started"],
  "live-inject-eta": ["started"],
  "live-inject-stop-kitchen": ["started"],
  "live-checkout": ["started", "incident"],
  "live-inspect": ["started", "incident"],
  "live-stop": ["started", "incident", "expired"],
  "loop-capture": ["incident"],
};
const INCIDENT: readonly LiveRun["state"][] = ["incident"];

export function startStates(action: string): readonly LiveRun["state"][] | null {
  if (action in STATES) return STATES[action];
  return bindsRun(action) ? INCIDENT : null;
}

/** Why `action` cannot start from the run as read, or null when it may. */
export function runBlock(action: string, live: LiveRun | null): string | null {
  const states = startStates(action);
  if (!states) return null;
  if (!live) return "Reading your live run…";
  if (states.includes(live.state)) return null;
  if (live.state === "unknown") return "Your live run cannot be read. In Code Editor, run status.";
  if (live.state === "expired") return "This run's services expired. Reset the run first.";
  // A finished or stopped run is over; nothing on it is still to start.
  if (live.state === "finished" || live.state === "stopped")
    return action === "live-stop"
      ? "This run's services have already stopped."
      : `This run is ${live.state}. Start traffic in 1 Customer impact for a new run.`;
  if (action === "live-stop") return "No live run to reset.";
  if (states.includes("started"))
    return live.state === "incident"
      ? "This run's incident has started."
      : "Start traffic in 1 Customer impact first.";
  if (states.includes("incident"))
    return live.state === "started"
      ? live.start && live.start.outcome === null
        ? "The incident is still starting: this opens once Start incident verifies it."
        : "Start the incident in 1 Customer impact first."
      : "Start traffic, then the incident, in 1 Customer impact first.";
  return "Reset the run before a new run.";
}

/** The relay's answer to a post: the job when it is this request's, else why not. A refused
 * request (a 4xx) is forgotten, so the next press is a new request; a lost or unverifiable
 * answer keeps the request, so Retry sends the same ID and nothing runs twice. */
export function sentJob(
  response: RelayClientOutcome<unknown>,
  requestId: string,
  action: string,
): Sent {
  if (response.state !== "ok")
    return {
      job: null,
      error: response.reason,
      rejected: Boolean(response.status && response.status >= 400 && response.status < 500),
    };
  const parsed = labJobSchema.safeParse(response.value);
  return parsed.success && parsed.data.request_id === requestId && parsed.data.action === action
    ? { job: parsed.data, error: null, rejected: false }
    : { job: null, error: UNVERIFIED, rejected: false };
}

/** Reads one job by its request ID. */
export async function loadJob(
  lab: WeekId,
  requestId: string,
  options?: RelayRequestOptions,
): Promise<JobView> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/actions/${requestId}`,
    undefined,
    options,
  );
  if (outcome.state !== "ok") return { state: "unavailable" };
  const parsed = labJobSchema.safeParse(outcome.value);
  return parsed.success && parsed.data.request_id === requestId
    ? { state: "ok", job: parsed.data }
    : { state: "unavailable" };
}

/** The job a live card may show: one the relay bound to another run than the participant now
 * sees (the card stays mounted across Reset the run) says nothing about this run. */
export function jobForRun<T extends { expected_run_id: string | null }>(
  action: string,
  job: T | null,
  expectedRun: string | null,
): T | null {
  return job && bindsRun(action) && job.expected_run_id !== expectedRun ? null : job;
}

/** A request a card sent, as the browser keeps it while its command runs. */
export type KeptRequest = { id: string; run: string | null; params: Record<string, string> };
type KeptStorage = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** Where a lab's running request for one action is kept, so a reload finds it again. */
export function requestKey(lab: WeekId, action: string): string {
  return `agenteats-lab-job:${lab}:${action}`;
}

/** Keeps a running request; storage that cannot be written keeps nothing. */
export function rememberRequest(
  storage: KeptStorage,
  lab: WeekId,
  action: string,
  request: KeptRequest,
): void {
  try {
    storage.setItem(requestKey(lab, action), JSON.stringify(request));
  } catch {
    /* Without storage a reload loses the request, as it did before. */
  }
}

/** The running request a page left behind for this lab and action, or null. */
export function recallRequest(
  storage: KeptStorage,
  lab: WeekId,
  action: string,
): KeptRequest | null {
  try {
    const kept: unknown = JSON.parse(storage.getItem(requestKey(lab, action)) ?? "null");
    if (
      kept &&
      typeof kept === "object" &&
      typeof (kept as KeptRequest).id === "string" &&
      ((kept as KeptRequest).run === null || typeof (kept as KeptRequest).run === "string")
    )
      return {
        id: (kept as KeptRequest).id,
        run: (kept as KeptRequest).run,
        params: (kept as KeptRequest).params ?? {},
      };
  } catch {
    /* Unreadable or malformed: nothing to resume. */
  }
  return null;
}

export function forgetRequest(storage: KeptStorage, lab: WeekId, action: string): void {
  try {
    storage.removeItem(requestKey(lab, action));
  } catch {
    /* Nothing was kept. */
  }
}
