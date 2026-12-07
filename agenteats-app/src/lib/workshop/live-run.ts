import { z } from "zod";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import type { LoaderMessage } from "./workspace-files";
import { diagnosisReady } from "./diagnosis";
import { WARN_MINUTES } from "./run-clock";
import { startProgressSchema } from "./start-progress";
import { WEEK_IDS, cliLab, type WeekId } from "./week";

/* The lab's current live run as the participant's own files record it: the backend's
 * `/agenteats/workspace/<lab>/live` answer, which `workshop.py status <lab> --json` prints too.
 * It is the run's recorded worker state, not a database health check. A page uses it to start
 * a comparison only on a verified incident, and to say when `finish` must start. */

export const LIVE_STATES = [
  "none",
  "unknown",
  "started",
  "incident",
  "stopped",
  "expired",
  "finished",
] as const;

const instant = z.iso.datetime({ offset: true });

export const liveRunSchema = z.strictObject({
  lab: z.enum(WEEK_IDS),
  run_id: z
    .string()
    .regex(/^(midweek|friday|superbowl)-\d{8}T\d{6}Z-[0-9a-f]{8}$/)
    .nullable(),
  state: z.enum(LIVE_STATES),
  started_at: instant.nullable(),
  expires_at: instant.nullable(),
  /** The lab's last verb that needs part of the worker lifetime: `finish`, or Sunday's
   * `checkout`, which comes before `finish` and needs more of it. */
  deadline_verb: z.enum(["finish", "checkout"]),
  deadline_at: instant.nullable(),
  incident_established: z.boolean(),
  recovered: z.boolean().nullable(),
  observed_at: instant,
  /** What the run's Start incident has done and observed so far, when it recorded any; a
   * backend from before the record omits it. */
  start: startProgressSchema.nullable().optional(),
  /** Friday's blocker the run's `inject` started with, `settlement` or `eta`, once the incident
   * is established; null before then and in the other labs, and omitted by an older backend. */
  blocker: z.enum(["settlement", "eta"]).nullable().optional(),
});

export type LiveRun = z.infer<typeof liveRunSchema>;

/** What a page knows of the run: its status, that none can be read (signed out, outside a
 * single-participant deployment, or unreachable), or that the first read has not answered. */
export type LiveRunView =
  { state: "ok"; status: LiveRun } | { state: "unavailable" } | { state: "reading" };

/** The backend's answer when it is this lab's, in the contract's shape; otherwise null. */
export function parseLiveRun(value: unknown, lab: WeekId): LiveRun | null {
  const parsed = liveRunSchema.safeParse(value);
  if (!parsed.success || parsed.data.lab !== lab) return null;
  const run = parsed.data.run_id;
  return run === null || run.startsWith(`${lab}-`) ? parsed.data : null;
}

/** Reads the lab's live run through the workshop relay. */
export async function loadLiveRun(
  lab: WeekId,
  options: RelayRequestOptions = {},
): Promise<LiveRunView> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/workspace/${lab}/live`,
    undefined,
    options,
  );
  const status = outcome.state === "ok" ? parseLiveRun(outcome.value, lab) : null;
  return status ? { state: "ok", status } : { state: "unavailable" };
}

/** Whole minutes from the server's observation to the deadline, never negative. */
export function minutesLeft(status: LiveRun): number | null {
  if (!status.deadline_at) return null;
  const left = Date.parse(status.deadline_at) - Date.parse(status.observed_at);
  return Math.max(0, Math.floor(left / 60_000));
}

/** Whether the run's incident is verified, so a comparison may start on it. Before the first
 * read answers, or when no status can be read, it is not. */
export function comparisonReady(view: LiveRunView): boolean {
  return view.state === "ok" && view.status.state === "incident";
}

/** The reason Evaluate gives while no freeze matches the current run; it links to Write skill. */
export const FREEZE_BLOCK = "Freeze your rubric in 2 Write skill first.";

/** Why **Run live comparison** cannot start yet, in the order the participant meets them: the
 * one-sentence diagnosis, then a verified incident on a live run. Null once it may start. */
export function comparisonBlock(view: LiveRunView, diagnosis: string, lab: WeekId): string | null {
  if (!diagnosisReady(diagnosis)) return "Write your one-sentence diagnosis first.";
  if (view.state === "reading") return "Reading your live run…";
  if (view.state === "unavailable")
    return `Your live run cannot be read. In Code Editor, run status ${cliLab(lab)}.`;
  if (view.status.state === "incident") return null;
  if (view.status.state === "started")
    return "Starts once 1 Customer impact verifies the incident.";
  return "Needs a live run with a verified incident.";
}

/** The task that clears what holds Run live comparison back, for a link beside its reason:
 * Customer impact for the live run, Write skill for the rubric. None for the diagnosis, asked on
 * the card above Run, for a run still being read, or for one only Code Editor can read; `frozen`
 * is null where the page offers no freeze. */
export function comparisonFix(
  view: LiveRunView,
  diagnosis: string,
  frozen: boolean | null,
): "impact" | "skill" | null {
  if (!diagnosisReady(diagnosis) || view.state !== "ok") return null;
  if (view.status.state !== "incident") return "impact";
  return frozen === false ? "skill" : null;
}

const shortRun = (run: string) => `…${run.slice(-8)}`;

const localClock = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

/** The subject of a line, a noun phrase every state's verb can follow: the run named by when it
 * started, in the app's local 12-hour clock, since an ID says nothing to a participant ("The live
 * run from 12:35 PM"). The ID is only the fallback for a run with no start time, and stays in the
 * line's title (`LiveRunNote`). */
function runName(status: LiveRun, clock: (iso: string) => string): string {
  if (status.started_at) return `The live run from ${clock(status.started_at)}`;
  return `The live run ${status.run_id ? shortRun(status.run_id) : ""}`.trim();
}

/** The status as one line: the run, whether its incident holds, and what to do next. */
export function liveRunLine(status: LiveRun, clock = localClock): LoaderMessage {
  const lab = status.lab;
  const begin = "in 1 Customer impact, select Start traffic, then Start incident";
  const reset = "In 1 Customer impact, select Reset the run, then start a new run";
  const say = (tone: LoaderMessage["tone"], text: string): LoaderMessage => ({
    tone,
    text,
    rich: true,
  });
  const run = runName(status, clock);
  if (status.state === "none" || !status.run_id)
    return say("warning", `No live run yet. To start one, ${begin}.`);
  if (status.state === "unknown")
    return say(
      "warning",
      `${run}: its state cannot be read. In Code Editor, run \`live ${cliLab(lab)} inspect\`.`,
    );
  if (status.state === "finished")
    return status.recovered
      ? say("proven", `${run} finished: RECOVERED.`)
      : say("fail", `${run} finished: NOT PROVEN.`);
  if (status.state === "stopped")
    return say(
      "warning",
      `${run} is stopped. A comparison started now records no live run. For a new run, ${begin}.`,
    );
  if (status.state === "expired")
    return say(
      "warning",
      `${run} has expired. A comparison started now records no live run. ${reset}.`,
    );
  const verb = `\`${status.deadline_verb}\``;
  const by = status.deadline_at ? clock(status.deadline_at) : null;
  const passed =
    status.deadline_at !== null && Date.parse(status.deadline_at) <= Date.parse(status.observed_at);
  if (passed)
    return say("warning", `${run}: the latest start for ${verb}, ${by}, has passed. ${reset}.`);
  // No countdown: the deadline is named only in its last ten minutes, as the header's clock is.
  const near =
    status.deadline_at !== null &&
    Date.parse(status.deadline_at) - Date.parse(status.observed_at) <= WARN_MINUTES * 60_000;
  const left = by && near ? `run ${verb} before ${by} (${minutesLeft(status)} min left)` : "";
  if (status.state === "started") {
    const then = left ? ` Then ${left}.` : "";
    return say("warning", `${run} is waiting for Start incident to observe the incident.${then}`);
  }
  return say("done", `${run}: incident verified${left ? `, ${left}` : ""}.`);
}

/** What a screen reader hears when the run's state changes: the state alone, never the
 * countdown, so a changing minute is not announced. */
export function liveRunAnnouncement(status: LiveRun, clock = localClock): string {
  const run = status.run_id ? runName(status, clock) : "No live run";
  if (status.state === "finished")
    return `${run} finished: ${status.recovered ? "RECOVERED" : "NOT PROVEN"}.`;
  const phrase: Record<Exclude<LiveRun["state"], "finished">, string> = {
    none: "",
    unknown: ": its state cannot be read",
    started: ": waiting for the incident to start",
    incident: ": incident verified",
    stopped: " is stopped",
    expired: " has expired",
  };
  return `${run}${phrase[status.state]}.`;
}

/** The state of fast track's commands as one string: it changes when a command is sent or
 * settles, so a Finish that has stopped the run makes the page reread it at once. */
export function jobsWake(jobs: Readonly<Record<string, { status: string }>>): string {
  return (
    Object.entries(jobs)
      .map(([step, job]) => `${step}:${job.status}`)
      .sort()
      .join(",") || "none"
  );
}

/** What should make the page reread the live run: a customer command starting or ending, a
 * fast track command settling (`jobsWake`), or
 * the recorded customer results naming a different run, state or incident than the last read.
 * The results and the live run are separate reads, so without this the map's run view lags
 * the panel's by a full polling interval whenever the run changes outside a command (a
 * participant running the CLI, or the panel's own refresh). */
export function liveRunWake(
  command: { action: string; since: string } | null,
  observed: { live: Pick<LiveRun, "run_id" | "state" | "incident_established"> } | null,
  fastJobs = "none",
): string {
  const live = observed?.live;
  return [
    command ? `${command.action}@${command.since}` : "idle",
    fastJobs,
    live ? `${live.run_id}/${live.state}/${live.incident_established}` : "unread",
  ].join("|");
}
