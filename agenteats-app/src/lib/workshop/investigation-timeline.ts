import { clock } from "./agent-calls";
import type { Arm } from "./skill-comparison";
import type { TraceCall, TraceLane } from "./trace";

/* Both runs of a pair on one clock: what each one read, area by area, and how long it then wrote.
 * Everything is a count or a time from the runs themselves. Nothing here says what an agent
 * understood, because no record holds that. */

export type AreaId = "proxy" | "database" | "logs" | "load" | "other";
export const AREAS: readonly { id: AreaId; name: string; about: string }[] = [
  { id: "proxy", name: "RDS Proxy", about: "Settings and connections" },
  { id: "database", name: "Database", about: "Sessions and statements" },
  { id: "logs", name: "Logs", about: "PostgreSQL logs" },
  { id: "load", name: "Load and CPU", about: "CloudWatch and Database Insights" },
  { id: "other", name: "Other tools", about: "Any other call" },
];

const AREA_OF: Readonly<Record<string, AreaId>> = {
  describe_db_proxy: "proxy",
  extract_proxy_metric: "proxy",
  list_databases: "database",
  execute_read_only_db_query: "database",
  extract_sql_stats: "database",
  execute_read_only_cwli_query: "logs",
  extract_cw_metric: "load",
  extract_pi_metric: "load",
  extract_db_load_with_dimensions: "load",
};
export const areaOf = (tool: string): AreaId =>
  Object.hasOwn(AREA_OF, tool) ? AREA_OF[tool] : "other";

/** Calls closer together than this share of the whole share a dot, so no dot hides another. */
export const DOT_SHARE = 0.06;

export type Dot = {
  /** When its first call returned, in seconds from the run's start. */
  at: number;
  calls: number;
  /** How many of them the tool refused or could not run. */
  errors: number;
};
export type RunTimeline = {
  arm: Arm;
  /** Seconds from the start to the answer. */
  end: number;
  /** When the last call returned: from here the run only wrote. */
  writingFrom: number;
  calls: readonly { at: number; area: AreaId; error: boolean }[];
  dots: Readonly<Record<AreaId, readonly Dot[]>>;
};
export type Timeline = {
  /** The later of the two answers, which both runs are drawn against. */
  end: number;
  runs: readonly RunTimeline[];
  /** The areas either run read, in their fixed order. */
  areas: typeof AREAS;
};

function dotsOf(calls: RunTimeline["calls"], gap: number): Dot[] {
  const dots: Dot[] = [];
  for (const { at, error } of calls) {
    const last = dots.at(-1);
    if (last && at - last.at <= gap) {
      last.calls += 1;
      last.errors += error ? 1 : 0;
    } else dots.push({ at, calls: 1, errors: error ? 1 : 0 });
  }
  return dots;
}

const runEnd = (lane: TraceLane): number =>
  (Date.parse(lane.row?.invocation?.completed_at ?? "") -
    Date.parse(lane.row?.invocation?.started_at ?? "")) /
  1000;

function runTimeline(lane: TraceLane, gap: number): RunTimeline | null {
  const end = runEnd(lane);
  if (!Number.isFinite(end) || end <= 0) return null;
  const timed = lane.calls.filter((call): call is TraceCall & { at: number } => call.at !== null);
  if (timed.length !== lane.calls.length) return null;
  const calls = timed
    .map((call) => ({
      at: Math.min(call.at, end),
      area: areaOf(call.tool),
      error: call.status === "error",
    }))
    .sort((a, b) => a.at - b.at);
  const dots = Object.fromEntries(
    AREAS.map(({ id }) => [
      id,
      dotsOf(
        calls.filter((call) => call.area === id),
        gap,
      ),
    ]),
  ) as Record<AreaId, Dot[]>;
  return { arm: lane.arm, end, writingFrom: calls.at(-1)?.at ?? 0, calls, dots };
}

/** Both runs on one clock, or null when a run has no readable start, answer or call time: then
 * the page shows no timeline rather than one with calls left out. */
export function timeline(lanes: readonly TraceLane[]): Timeline | null {
  const gap = Math.max(...lanes.map(runEnd)) * DOT_SHARE;
  const runs = lanes.map((lane) => runTimeline(lane, gap));
  if (runs.length !== 2 || runs.some((run) => run === null)) return null;
  const both = runs as RunTimeline[];
  return {
    end: Math.max(...both.map((run) => run.end)),
    runs: both,
    areas: AREAS.filter(({ id }) => both.some((run) => run.dots[id].length > 0)),
  };
}

const ARM_TITLE: Record<Arm, string> = { baseline: "Without skill", skill: "With skill" };
const plural = (count: number, word: string) => `${count} ${word}${count === 1 ? "" : "s"}`;

/** One run at one moment: its calls so far and whether it reads, writes or has answered. */
export function runAt(run: RunTimeline, seconds: number): string {
  const made = run.calls.filter((call) => call.at <= seconds).length;
  const calls = plural(made, "call");
  if (seconds >= run.end) return `${ARM_TITLE[run.arm]}: ${calls}, answered at ${clock(run.end)}`;
  if (made === run.calls.length) return `${ARM_TITLE[run.arm]}: ${calls}, writing its answer`;
  return `${ARM_TITLE[run.arm]}: ${calls}, still reading`;
}

/** Both runs at one moment, for the line under the timeline and the slider's spoken value. */
export function momentLine(view: Timeline, seconds: number): string {
  return view.runs.map((run) => runAt(run, seconds)).join(". ") + ".";
}

/** What a reader who cannot see the dots needs from one row: each run's calls in the area. */
export function areaSummary(view: Timeline, area: AreaId): string {
  return view.runs
    .map((run) => {
      const own = run.calls.filter((call) => call.area === area);
      const errors = own.filter((call) => call.error).length;
      return `${ARM_TITLE[run.arm]}: ${plural(own.length, "call")}${errors ? `, ${errors} refused or failed` : ""}`;
    })
    .join(". ");
}
