import type { Tone } from "@/lib/status-tone";
import type { LiveRun } from "./live-run";

/* How long the lab's live run has left, from the deadlines its own files record. A run's
 * services stop 4 hours after Start traffic (`expires_at`), a backstop past the event; `deadline_at` is the latest time
 * the lab's last timed command can start and still fit: `finish`, or on Sunday the `checkout`
 * that must come before it and needs more of the lifetime. There is no countdown: the clock says
 * nothing until the last ten minutes, then when that command must start, in the warning tone, so
 * a participant never learns of the deadline from an expired run. */

/** From this many minutes before the deadline the clock reads as a warning. */
export const WARN_MINUTES = 10;

/** The button that runs the lab's deadline command, as the participant presses it. */
const DEADLINE_ACTION: Record<LiveRun["deadline_verb"], string> = {
  finish: "Finish and reconcile",
  checkout: "Try order again in 5 Operate",
};

export type RunClock = { tone: Tone; text: string; announce: string };

/** The time of day the participant reads, such as 2:42 PM. */
export function clockTime(instant: number): string {
  return new Date(instant).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

/** The deadline and what missing it means, in one sentence: a hard limit, not pacing advice. */
function startBy(action: string, at: string, ms: number): string {
  const minutes = Math.floor(ms / 60_000);
  return minutes < 1
    ? `Start ${action} now: after ${at}, this run can't finish.`
    : `Start ${action} by ${at}, ${minutes} min from now. After that, this run can't finish.`;
}

/** What the page knows beyond the run's polled status. */
export type RunClockContext = {
  /** The run a receipt was read for: that run is over, whatever the status last polled says. */
  receiptRun?: string | null;
  /** The run's Start traffic or Start incident failed, so it can only be reset, not finished. */
  cannotGoOn?: boolean;
};

/** The clock for a run in its last ten minutes or past its deadline or lifetime, or null when
 * there is nothing to say: more time left than that, no run, a stopped or finished one (also one
 * whose receipt the page already holds), a run that cannot go on, or a run whose start the files
 * do not record. `time` formats an instant; the page passes `clockTime`. */
export function runClock(
  status: LiveRun,
  now: number,
  time: (instant: number) => string = clockTime,
  context: RunClockContext = {},
): RunClock | null {
  if (status.run_id !== null && status.run_id === context.receiptRun) return null;
  const expires = status.expires_at === null ? Number.NaN : Date.parse(status.expires_at);
  const deadline = status.deadline_at === null ? Number.NaN : Date.parse(status.deadline_at);
  if (Number.isNaN(expires) || Number.isNaN(deadline)) return null;
  const live = status.state === "started" || status.state === "incident";
  if (!live && status.state !== "expired") return null;
  const reset = "Reset the run, then start a new run.";
  if (context.cannotGoOn && status.state !== "expired" && now < expires) return null;
  if (status.state === "expired" || now >= expires) {
    const text = `This run's services stopped at ${time(expires)}. ${reset}`;
    return { tone: "fail", text, announce: text };
  }
  const action = DEADLINE_ACTION[status.deadline_verb];
  if (now >= deadline) {
    const text = `Too late for ${action} on this run: its latest start was ${time(deadline)}. ${reset}`;
    return { tone: "fail", text, announce: text };
  }
  const left = deadline - now;
  if (left > WARN_MINUTES * 60_000) return null;
  return {
    tone: "warn",
    text: startBy(action, time(deadline), left),
    announce: `Start ${action} by ${time(deadline)}, within ${WARN_MINUTES} minutes. After that, this run can't finish.`,
  };
}
