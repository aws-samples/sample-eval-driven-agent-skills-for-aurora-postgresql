import { clockText } from "./customer-incident";

/* The progress tracker the Incident Lab shows wherever a participant waits: fast track's steps,
 * Start incident's stages, the live comparison's two runs and Sunday's backlog. Each step that
 * ended says how long it took; the one running says how long so far against its usual time (or
 * its limit) with a bar that fills toward it, held short of full, and never counts down; past its
 * usual time it says it runs long and still ends on its own; a step still to come says how long it
 * usually takes. A step that counts work, Sunday's orders behind, fills by that count instead, and
 * its estimate is the work left at the rate it is going now. Usual times come from event runs. */

export type TrackState = "done" | "running" | "waiting" | "stopped";

export type TrackTiming = {
  state: TrackState;
  startedAt?: string | null;
  finishedAt?: string | null;
  /** Seconds the step usually takes, measured on events. */
  usual?: number | null;
  /** Seconds the lab's own code waits at most. */
  limit?: number | null;
  /** Seconds past which the step reads as running long, when that is later than its usual time
   * (the task status line's own threshold, so the two never disagree). */
  longAfter?: number | null;
};

export type TrackLine = {
  /** The step's time in words: "0:42", "1:12 of usually 3:03", "usually 0:20". */
  time: string;
  /** The bar's share, 0 to 0.95, for a running step with a usual time or limit; else null. */
  fill: number | null;
  /** Running past its usual time: the bar greys and the line says so. */
  long: boolean;
};

export const LONG_LINE = "Longer than usual. It still ends on its own.";

const seconds = (from: string, to: number) => Math.max(0, (to - Date.parse(from)) / 1000);
const held = (share: number) => Math.min(0.95, Math.max(0, share));

/** One step's time, bar and lateness at `now`. */
export function trackLine(step: TrackTiming, now: number): TrackLine {
  const { state, startedAt, finishedAt, usual, limit, longAfter } = step;
  if (state === "done" || state === "stopped") {
    const took = startedAt && finishedAt ? seconds(startedAt, Date.parse(finishedAt)) : null;
    // A step that ended inside a second reads as such, never as 0:00, which looks like nothing ran.
    const time = took === null ? "" : took < 1 ? "under 1 s" : clockText(took);
    return { time, fill: null, long: false };
  }
  if (state === "waiting")
    return { time: usual ? `usually ${clockText(usual)}` : "", fill: null, long: false };
  const elapsed = startedAt ? seconds(startedAt, now) : null;
  if (elapsed === null) return { time: "", fill: null, long: false };
  if (usual)
    return {
      time: `${clockText(elapsed)} of usually ${clockText(usual)}`,
      fill: held(elapsed / usual),
      long: elapsed > (longAfter ?? usual),
    };
  if (limit)
    return {
      time: `${clockText(elapsed)} of up to ${clockText(limit)}`,
      fill: held(elapsed / limit),
      long: false,
    };
  return { time: `${clockText(elapsed)} so far`, fill: null, long: false };
}

const count = (value: number) => Math.round(value).toLocaleString("en-US");

/** Work counted rather than timed: how much is left, and how long that takes at the rate it is
 * going now (none while the rate is unknown or zero). */
export function countLine(
  done: number,
  total: number,
  perSecond: number | null,
  unit: string,
): { text: string; fill: number } {
  const left = Math.max(0, total - done);
  const fill = total > 0 ? Math.min(1, done / total) : 1;
  if (!left) return { text: `${count(total)} ${unit} caught up`, fill: 1 };
  const pace =
    perSecond && perSecond > 0
      ? `, about ${clockText(left / perSecond)} left at ${count(perSecond)} a second`
      : "";
  return { text: `${count(left)} ${unit} behind${pace}`, fill };
}

/** The tracker's one line: how long since it began and, when every step still to finish has a
 * usual time, about how long is left, as a range when a step allows a margin past its usual time
 * (`longAfter`); null once every step ended. A running step past its time counts as 15 s more,
 * so the estimate never reaches zero while something still runs. */
export function trackSummary(
  steps: readonly TrackTiming[],
  now: number,
  since: string | null,
): string | null {
  const open = steps.filter((step) => step.state === "running" || step.state === "waiting");
  if (!open.length || !since) return null;
  const so = `${clockText(seconds(since, now))} so far`;
  if (open.some((step) => !step.usual)) return so;
  const left = (time: (step: TrackTiming) => number) =>
    open.reduce((sum, step) => {
      if (step.state === "waiting") return sum + time(step);
      const elapsed = step.startedAt ? seconds(step.startedAt, now) : 0;
      return sum + Math.max(time(step) - elapsed, 15);
    }, 0);
  const low = left((step) => step.usual!);
  const high = left((step) => Math.max(step.longAfter ?? 0, step.usual!));
  const minutes = (value: number) => Math.max(1, Math.round(value / 60));
  if (high < 90) return `${so}, about a minute left`;
  if (minutes(low) === minutes(high)) return `${so}, about ${minutes(high)} min left`;
  return `${so}, about ${minutes(low)} to ${minutes(high)} min left`;
}
