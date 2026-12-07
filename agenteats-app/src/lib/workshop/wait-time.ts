import type { WeekId } from "./week";

/** How long a command usually takes: `usually` is measured on a Workshop Studio event (the run
 * journals' durations), `up-to` is the limit the lab's own code waits for. */
export type TypicalWait = {
  seconds: number;
  kind: "usually" | "up-to";
  /** The range the lab's own cards and bar say, in the words that follow "usually": "3 to 4 min".
   * A command that has one reads as it, so one screen never gives two usual times. */
  range?: string;
  /** When a command with a range counts as late: the top of that range, not its typical time. */
  lateAfter?: number;
};

const USUALLY = (seconds: number, range?: string, lateAfter?: number): TypicalWait =>
  range && lateAfter
    ? { seconds, kind: "usually", range, lateAfter }
    : { seconds, kind: "usually" };

/** Seconds after which a command reads as taking longer than usual. */
export const lateAfter = (typical: TypicalWait): number => typical.lateAfter ?? typical.seconds;
const UP_TO = (seconds: number): TypicalWait => ({ seconds, kind: "up-to" });

/** The lab commands a participant waits on. Commands that take a few seconds are left out: their
 * card's Running line is enough. Midweek's were measured on 20 October 2026 (finish 66 to 74 s,
 * inject 160 to 205 s), Friday's and Sunday's Start incident on the 25 and 26 October events
 * (Friday 137 s to 4 min, Sunday 62 to 100 s); the others are the lane code's own windows (`friday_runtime.py`
 * WINDOW_SECONDS and CHECKPOINT_SECONDS, `superbowl_runtime.py` DRAIN_DEADLINE_SECONDS,
 * RECLAIM_DEADLINE_SECONDS, RELEASE_DEADLINE_SECONDS and APP_TICKET_WAIT_SECONDS: a Sunday order
 * keeps waiting while the backlog ahead of it moves, so only that limit makes it late) and Start
 * incident's stated times (Friday's: the healthy window, up to 75 s and one fresh 60 s when that
 * minute fails, and up to 240 s for the lock queue). Start traffic takes seconds on Midweek and
 * Friday (the rehearsal's Midweek `start` took 5 s; the 60 s healthy window is measured by Start
 * incident on the traffic already logged after a 15 s warm-up, `measure_logged_window`), so it has
 * no line; Sunday launches its services, then measures a
 * 30 s window (`HEALTHY_WINDOW_SECONDS`), each after up to `STARTUP_SECONDS` (90) of launching. */
const WAITS: Record<WeekId, Record<string, TypicalWait>> = {
  midweek: { "live-inject": USUALLY(190, "3 to 4 min", 240), "live-finish": USUALLY(70) },
  friday: {
    "live-inject": USUALLY(180, "2 to 4 min", 240),
    "live-inject-eta": UP_TO(375),
    "live-checkout": UP_TO(30),
    "live-checkpoint": UP_TO(30),
    "live-finish": UP_TO(90),
  },
  superbowl: {
    "live-start": UP_TO(120),
    "live-inject": USUALLY(90, "1 to 2 min", 120),
    "live-inject-stop-kitchen": UP_TO(300),
    "live-checkout": UP_TO(480),
    "live-release-horizon": UP_TO(15),
    "live-vacuum": UP_TO(30),
    "live-finish": UP_TO(150),
  },
};

export function typicalWait(lab: WeekId, action: string): TypicalWait | null {
  return WAITS[lab][action] ?? null;
}

/** Seconds as a reader says them: "45 s", "2 min 30 s", "3 min". */
export function duration(seconds: number): string {
  const whole = Math.max(0, Math.round(seconds));
  if (whole < 60) return `${whole} s`;
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  return rest ? `${minutes} min ${rest} s` : `${minutes} min`;
}

/** The usual time as a person says it: seconds under two minutes, and a measured longer time
 * rounded to the minute ("about 3 min"); a limit keeps its exact value. */
function usualTime({ seconds, kind }: TypicalWait): string {
  if (seconds < 120) return `${seconds} s`;
  return kind === "usually" ? `${Math.round(seconds / 60)} min` : duration(seconds);
}

/** The usual time in the words that follow an elapsed time: "usually about 3 min", "up to 30 s". */
export function usualWords(typical: TypicalWait): string {
  const usual = usualTime(typical);
  if (typical.kind !== "usually") return `up to ${usual}`;
  return `usually ${typical.range ?? `about ${usual}`}`;
}

/** The line beside the breathing dot: the seconds so far against the usual time, and plainly
 * when it is taking longer, never a promise that it is nearly done. */
export function waitLine(elapsed: number, typical: TypicalWait): string {
  const so = duration(elapsed);
  const usual = usualTime(typical);
  if (elapsed <= lateAfter(typical)) return `${so}, ${usualWords(typical)}`;
  return typical.kind === "usually"
    ? `${so}, taking longer than usual (${usualWords(typical)})`
    : `${so}, taking longer than its ${usual} limit`;
}

/** The line for a command's wait shown beside one of its stages, named so its clock reads as the
 * whole command's and not the stage's: "Start incident: 50 s, usually about 3 min". */
export function namedWaitLine(name: string, elapsed: number, typical: TypicalWait): string {
  return `${name}: ${waitLine(elapsed, typical)}`;
}

/** The bar's share: elapsed over the usual time, held short of full until the command ends. */
export function waitFill(elapsed: number, seconds: number): number {
  return Math.min(0.95, Math.max(0, elapsed / seconds));
}
