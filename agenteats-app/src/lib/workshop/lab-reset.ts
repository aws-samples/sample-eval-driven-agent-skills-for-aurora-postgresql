import { bindsRun, loadJob, sentJob } from "./lab-action-job";
import type { CustomerAction } from "./customer-incident";
import { postLabAction } from "./lab-actions";
import type { LiveRun } from "./live-run";
import type { WeekId } from "./week";

/* Reset in the lab's title row: one button, Reset Friday, with two choices. Reset the run stops
 * the lab's live services (`live <lab> stop`) and keeps every file; Start Friday over resets the
 * run too, then moves the lab's files to `my-work/.archive/` and creates fresh ones
 * (`start-over <lab>`), which refuses while a run still has workers. */

/** How the button names each lab: Reset Midweek, Reset Friday, Reset Sunday. */
export const RESET_NAME: Record<WeekId, string> = {
  midweek: "Midweek",
  friday: "Friday",
  superbowl: "Sunday",
};

export type ResetChoice = "run" | "lab";

/** The run states that still record workers: `live <lab> stop` resets them, and `start-over`
 * refuses while one holds them. */
const WORKERS: ReadonlySet<LiveRun["state"]> = new Set(["started", "incident", "expired"]);

export function hasWorkers(live: LiveRun | null): boolean {
  return Boolean(live && WORKERS.has(live.state));
}

/** Each customer command by its button's name, for a control that waits on it. */
export const COMMAND_NAME: Record<CustomerAction, string> = {
  start: "Start traffic",
  checkout: "the order",
  inject: "Start incident",
  stop: "Reset the run",
};

/** Why a reset waits while a customer command runs on the lab, or null when none does. The host
 * refuses a reset while a command holds the lab, so the sheet says so before it is pressed. */
export function commandResetBlock(running: CustomerAction | null): string | null {
  return running ? `Waits for ${COMMAND_NAME[running]} to finish.` : null;
}

/** Why Reset the run cannot be chosen now, or null when it can. */
export function runResetBlock(live: LiveRun | null): string | null {
  if (!live) return "Reading your live run…";
  return hasWorkers(live) ? null : "No live run to reset: Start traffic begins one.";
}

/** The choice the sheet opens on: the run while one is live, which keeps every file; otherwise
 * none, so starting over, which moves the lab's receipt, report and kits too, is always chosen. */
export function defaultChoice(live: LiveRun | null): ResetChoice | null {
  return hasWorkers(live) ? "run" : null;
}

/** The sheet's one filled button, which says what it does, or asks for a choice first. */
export function resetButton(lab: WeekId, choice: ResetChoice | null): string {
  if (choice === null) return "Choose one above";
  return choice === "run" ? "Reset the run" : `Start ${RESET_NAME[lab]} over`;
}

export type ResetOutcome = { ok: true } | { ok: false; reason: string };

export type ResetDeps = {
  post: typeof postLabAction;
  read: typeof loadJob;
  wait: (ms: number) => Promise<void>;
  now: () => number;
  /** Ends a fast track before anything is reset; false when it could not be ended. */
  stopFastTrack?: () => Promise<boolean>;
};

const POLL_MS = 1_000;
/** A run's workers each get up to 40 seconds to stop, and the archive is quick. */
const WAIT_MS = 300_000;

export const RESET_DEPS: ResetDeps = {
  post: postLabAction,
  read: loadJob,
  wait: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  now: () => Date.now(),
};

async function runAction(
  lab: WeekId,
  action: string,
  run: string | null,
  deps: ResetDeps,
): Promise<ResetOutcome> {
  const request = crypto.randomUUID();
  const sent = sentJob(
    await deps.post(lab, action, bindsRun(action) ? run : null, request),
    request,
    action,
  );
  let job = sent.job;
  const deadline = deps.now() + WAIT_MS;
  while (job?.status === "running" && deps.now() < deadline) {
    await deps.wait(POLL_MS);
    const view = await deps.read(lab, request);
    if (view.state === "ok") job = view.job;
  }
  if (job?.status === "completed") return { ok: true };
  if (job) return { ok: false, reason: job.reason ?? job.message };
  return {
    ok: false,
    reason: sent.error ?? "Your host did not answer. Nothing changed; try again.",
  };
}

/** Resets the run when it has workers, then, for Start over, archives the lab's files. Stops at
 * the first command that does not finish, with its reason. */
export async function resetLab(
  lab: WeekId,
  choice: ResetChoice,
  live: LiveRun | null,
  deps: ResetDeps = RESET_DEPS,
): Promise<ResetOutcome> {
  // A fast track the reset would run through is ended first, and nothing is reset when it
  // cannot be: the host's job would carry on over the reset.
  if (deps.stopFastTrack && !(await deps.stopFastTrack()))
    return {
      ok: false,
      reason:
        "Fast track could not be stopped, so nothing was reset. Try again, or stop fast track first.",
    };
  if (hasWorkers(live)) {
    const stopped = await runAction(lab, "live-stop", live?.run_id ?? null, deps);
    if (!stopped.ok) return stopped;
  } else if (choice === "run") {
    return { ok: false, reason: runResetBlock(live) ?? "No live run to reset." };
  }
  return choice === "run" ? { ok: true } : runAction(lab, "start-over", null, deps);
}
