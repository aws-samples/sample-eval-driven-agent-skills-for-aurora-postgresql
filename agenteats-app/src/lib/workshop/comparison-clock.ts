import { clockText } from "./customer-incident";
import type { LiveClock, LiveLine } from "./live-rows";
import type { TrackTiming } from "./progress-tracker";
import {
  attemptInProgress,
  fullyReviewed,
  type Arm,
  type SkillComparison,
} from "./skill-comparison";
import type { WeekId } from "./week";

/* The elapsed time of the comparison's current phase, like the induction wait. It counts time
 * waited, not progress: a run's length varies with what the agent finds. The timings are the
 * rehearsals' per-run durations (Midweek 2:54 to 3:39, Friday 3:10 to 3:25, Sunday 4:28 to 4:48)
 * and, for the reviews, the 1 to 3 minutes the November walks measured. */

/** How long one run usually takes, in minutes, as the participant reads it. The two runs of a
 * pair investigate at the same time, so this is also the investigating part of a comparison;
 * the whole comparison's time is not measured. */
export const RUN_USUALLY: Record<WeekId, string> = {
  midweek: "3 to 4",
  friday: "3 to 4",
  superbowl: "4 to 5",
};
/** What Run live comparison does, in one line, with the same per-lab time the status line gives
 * while it runs. The two runs investigate at the same time and the first alternates, so the line
 * says neither comes first; the reviews take 1 to 3 minutes more. The
 * whole comparison is not measured, and events have seen far longer, so the line promises no
 * total. */
export function runLead(lab: WeekId): string {
  return `The agent investigates your live incident twice at once, without and with your skill, usually for ${RUN_USUALLY[lab]} minutes. Then two AI reviewers grade both answers, usually 1 to 3 minutes more. Some comparisons take longer; each ends on its own.`;
}

/** Past this a run is called longer than usual; the Runtime's own limit is 12 minutes. */
export const LONG_RUN_SECONDS: Record<WeekId, number> = {
  midweek: 360,
  friday: 360,
  superbowl: 450,
};
const LONG_REVIEW_SECONDS = 240;

export type ComparisonClock = {
  phase: "investigating" | "reviewing";
  /** How long the phase has run, in seconds: the runs' time while they investigate, the reviews'
   * own time once the reviewers begin. */
  seconds: number;
  /** Once the reviewers begin, how long the agent runs took, in seconds; null while they run. */
  runSeconds: number | null;
  /** Longer than a run or the reviews usually take; it still ends on its own. */
  over: boolean;
  /** How many runs are investigating (both of a pair's, at the same time). */
  runs: number;
};

type Row = SkillComparison["rows"][number];

/** The comparison's current phase and when it began: investigating since the longest-running
 * arm's invocation began (a pair's two arms investigate at the same time), reviewing since the
 * pair's newest answer arrived, because the review of an earlier answer runs meanwhile. Both
 * describe the one pair `pair` names. */
export type ComparisonPhase = {
  phase: "investigating" | "reviewing";
  since: string;
  /** How many runs are investigating (both of a pair's, at the same time). */
  runs: number;
  /** The pair the phase belongs to: its first with a run still to finish. */
  pair: number;
};

/** The timestamp each row's phase began, picked by `pick`, or null when there is no row or one is
 * unreadable (picking from nothing would be Infinity, which has no date). */
function began(
  rows: Row[],
  at: (row: Row) => string | undefined,
  pick: (...times: number[]) => number,
) {
  if (!rows.length) return null;
  const times = rows.map((row) => Date.parse(at(row) ?? ""));
  if (times.some(Number.isNaN)) return null;
  return new Date(pick(...times)).toISOString();
}

/** The current phase, from the timestamps the backend reports on each row. Null when nothing is
 * running or a timestamp is unreadable. */
export function comparisonPhase(report: SkillComparison, running: boolean): ComparisonPhase | null {
  if (!running) return null;
  const working = report.rows.filter((row) => attemptInProgress(row, running) === "INVESTIGATING");
  if (working.length) {
    // One pair's runs, so `since`, `runs` and `pair` all describe the same pair.
    const pair = Math.min(...working.map((row) => row.pair));
    const own = working.filter((row) => row.pair === pair);
    const since = began(own, (row) => row.invocation?.started_at, Math.min);
    return since === null ? null : { phase: "investigating", since, runs: own.length, pair };
  }
  const judged = report.rows.filter((row) => attemptInProgress(row, running) === "BEING_JUDGED");
  if (!judged.length) return null;
  // The reviews begin with the newest answer of the pair still being judged, whether or not that
  // answer is itself still being judged: its reviews may finish before an older answer's, and
  // the start must not move back then. A later pair's answers never move this pair's start.
  const pair = Math.min(...judged.map((row) => row.pair));
  const answered = report.rows.filter(
    (row) => row.pair === pair && row.status === "COMPLETED" && row.invocation?.completed_at,
  );
  const since = began(answered, (row) => row.invocation?.completed_at, Math.max);
  return since === null ? null : { phase: "reviewing", since, runs: 0, pair };
}

/** When the pair being worked on began: its earliest run's invocation. Each pair counts from its
 * own start, so a later pair never reads as late the moment its reviews begin. Null when none has
 * started or a timestamp is unreadable. */
function comparisonStart(report: SkillComparison, pair: number): string | null {
  const started = report.rows.filter((row) => row.pair === pair && row.invocation?.started_at);
  return started.length ? began(started, (row) => row.invocation?.started_at, Math.min) : null;
}

/** The seconds between two timestamps, or null when either is unreadable. */
function between(from: string | null, to: string): number | null {
  if (from === null) return null;
  const seconds = (Date.parse(to) - Date.parse(from)) / 1000;
  return Number.isNaN(seconds) ? null : Math.max(0, seconds);
}

/** The current phase and how long it has run (`comparisonPhase`), and whether that is longer than
 * usual. The reviews count from the newest answer, so their time is their own; the agent runs'
 * time, from the pair's first start to that answer, is given beside it and never grows. Null when
 * nothing is running or a timestamp is unreadable. */
export function comparisonClock(
  report: SkillComparison,
  lab: WeekId,
  running: boolean,
  now: number,
): ComparisonClock | null {
  const current = comparisonPhase(report, running);
  if (!current) return null;
  const seconds = Math.max(0, (now - Date.parse(current.since)) / 1000);
  const reviewing = current.phase === "reviewing";
  const long = reviewing ? LONG_REVIEW_SECONDS : LONG_RUN_SECONDS[lab];
  const runSeconds = reviewing
    ? between(comparisonStart(report, current.pair), current.since)
    : null;
  return { phase: current.phase, seconds, runSeconds, over: seconds > long, runs: current.runs };
}

/** How long a run usually investigates, in seconds: the top of `RUN_USUALLY`, never one run's
 * time, because a run's length varies with what the agent finds and how busy the model is. */
export const RUN_USUAL_SECONDS: Record<WeekId, number> = {
  midweek: 240,
  friday: 240,
  superbowl: 300,
};
/** The top of how long the two reviewers usually take over one answer, 1 to 3 minutes. The 12
 * November walk measured about 4 minutes of grading on Midweek and the 15 November Sunday walk
 * close to 3 minutes for the reviewers, so the top of the range is the one to hold a bar to. */
const REVIEW_USUAL_SECONDS = 180;

export type LaneTrack = {
  arm: Arm;
  investigating: TrackTiming;
  /** Null for a run that ended without an answer: it is never reviewed. */
  reviewing: TrackTiming | null;
};

export type ComparisonTrack = { pair: number; pairs: number; lanes: LaneTrack[] };

/** The pair the tracker follows: the first with a run still to finish, else the last. */
function trackedPair(report: SkillComparison, running: boolean): number {
  const open = report.rows.filter(
    (row) => attemptInProgress(row, running) || (running && row.status === "NOT_RUN"),
  );
  return open.length
    ? Math.min(...open.map((row) => row.pair))
    : Math.max(1, ...report.rows.map((row) => row.pair));
}

/** The running comparison as the progress tracker shows it: one pair's two runs, Without skill
 * first, each investigating from its invocation's start to its answer and then reviewed from its
 * answer on. A run reads long only past the task status line's own threshold. The reviews carry no
 * time of their own, so a finished review shows none. */
export function comparisonTrack(
  report: SkillComparison,
  lab: WeekId,
  running: boolean,
): ComparisonTrack {
  const pair = trackedPair(report, running);
  const lanes = (["baseline", "skill"] as const).map((arm): LaneTrack => {
    const row = report.rows.find((item) => item.pair === pair && item.arm === arm);
    const held = attemptInProgress(row, running);
    const unstarted = !row || row.status === "NOT_RUN";
    const failed = Boolean(row) && row!.status === "ERROR" && !held;
    const investigating: TrackTiming = {
      state: unstarted
        ? "waiting"
        : held === "INVESTIGATING"
          ? "running"
          : failed
            ? "stopped"
            : "done",
      startedAt: row?.invocation?.started_at ?? null,
      finishedAt: row?.invocation?.completed_at ?? null,
      usual: RUN_USUAL_SECONDS[lab],
      longAfter: LONG_RUN_SECONDS[lab],
    };
    const reviewing: TrackTiming | null = failed
      ? null
      : {
          state:
            held === "BEING_JUDGED"
              ? "running"
              : investigating.state !== "done"
                ? "waiting"
                : row !== undefined && fullyReviewed(row)
                  ? "done"
                  : "stopped",
          startedAt: held === "BEING_JUDGED" ? (row?.invocation?.completed_at ?? null) : null,
          finishedAt: null,
          usual: REVIEW_USUAL_SECONDS,
          longAfter: LONG_REVIEW_SECONDS,
        };
    return { arm, investigating, reviewing };
  });
  return { pair, pairs: report.pairs, lanes };
}

/** The reviews' clock: their own time from the pair's newest answer, led by "Reviews", so the
 * runs' minutes are never read as review time. */
function reviewsClock(current: ComparisonPhase): LiveClock {
  return {
    since: current.since,
    usual: "usually 1 to 3 min",
    overAfter: LONG_REVIEW_SECONDS,
    lead: "Reviews ",
  };
}

/** The running comparison on its live row: what it is doing and how many answers are graded, and
 * which pair when there are several, after its phase's clock against the time the task status
 * line gives (`RUN_USUALLY`, and 1 to 3 minutes for the reviews, counted from their own start). */
export function comparisonLiveLine(
  report: SkillComparison,
  lab: WeekId,
  running: boolean,
): LiveLine {
  const track = comparisonTrack(report, lab, running);
  const graded = track.lanes.filter((lane) => lane.reviewing?.state === "done").length;
  const pair = track.pairs > 1 ? `, pair ${track.pair} of ${track.pairs}` : "";
  const current = comparisonPhase(report, running);
  const doing =
    (current?.runs ?? 0) > 1 ? "Both runs are investigating" : "The agent is investigating";
  const gradedText = `${graded} of ${track.lanes.length} answers graded${pair}`;
  const took =
    current?.phase === "reviewing"
      ? between(comparisonStart(report, current.pair), current.since)
      : null;
  // While the reviewers grade, the clock's lead says so ("Reviews 2:46 so far"), so the words are
  // the count and how long the runs took, short enough for a narrow row.
  const text =
    current?.phase === "reviewing"
      ? `${gradedText}${took === null ? "" : `; the agent runs took ${clockText(took)}`}`
      : `${doing}, ${gradedText}`;
  const clock: LiveClock | null = !current
    ? null
    : current.phase === "investigating"
      ? {
          since: current.since,
          usual: `usually ${RUN_USUALLY[lab]} min`,
          overAfter: LONG_RUN_SECONDS[lab],
        }
      : reviewsClock(current);
  return { text, clock };
}
