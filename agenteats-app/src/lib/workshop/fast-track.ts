import { z } from "zod";
import { AGENT_RUN_HOLDS_REPAIR, cardState, type LabFacts } from "./do-next";
import type { JournalRecord, LabJob } from "./lab-actions";
import { labJobSchema } from "./lab-actions";
import { cardById } from "./lab-cards";
import { learningProgress } from "./lab-records";
import { LONG_RUN_SECONDS, RUN_USUAL_SECONDS } from "./comparison-clock";
import type { TrackState, TrackTiming } from "./progress-tracker";
import { comparisonRowSchema, type ComparisonRow } from "./skill-comparison";
import type { ArtifactFiles } from "./lab-records";
import type { LiveRun } from "./live-run";
import type { StepId } from "./steps";
import type { WeekId } from "./week";
import document from "../../../../labs/fast-track.json" with { type: "json" };

/* Fast track (docs/superpowers/specs/2026-10-15-fast-track-design.md, and
 * docs/superpowers/specs/2026-11-23-host-driven-fast-track.md): Friday and Sunday run themselves
 * with the workshop's solutions and one ungraded run of the agent on the participant's live
 * incident. The host runs the job (`backend/workshop_backend/fast_track.py`), so this page only
 * starts it, reads it and says what it reports. What lives here is what the page alone can
 * judge: which steps already read done from its own records at the press, and how a job's
 * steps, timings and credits are shown. */

export const FAST_TRACK_LABS = ["friday", "superbowl"] as const;
export type FastTrackLab = (typeof FAST_TRACK_LABS)[number];

export function hasFastTrack(lab: WeekId): lab is FastTrackLab {
  return (FAST_TRACK_LABS as readonly WeekId[]).includes(lab);
}

/** Setup runs on Fast track, up to the agent's answer; finish runs by itself once the agent's run has ended. */
export type FastPhase = "setup" | "finish";
/** Steps on one lane run in order; the lanes run side by side. The live run takes one command
 * at a time, and the participant's files another, as the relay's slots allow. */
type Lane = "live" | "files" | "agent";

export type FastStep = {
  id: string;
  phase: FastPhase;
  lane: Lane;
  /** The registered lab action it runs; null for the agent's run. */
  action: string | null;
  /** The card whose state says it is done, if one does. */
  card: string | null;
  /** The task where its result shows. */
  task: StepId;
  /** What it does, in one sentence. */
  text: string;
  /** Its short name on the sheet. */
  label: string;
  /** Its own command finishing as it should is enough: the card's records arrive later. */
  trustsJob: boolean;
  /** The steps, by ID, it waits for besides the one before it on its lane. */
  after: readonly string[];
};

type StepDocument = {
  id: string;
  phase: FastPhase;
  lane: Lane;
  action: string | null;
  card: string | null;
  task: StepId;
  text: string;
  label: string;
  trusts_job: boolean;
  after: string[];
};

/** The lab's fast-track steps in the order the sheet lists them, from `labs/fast-track.json`:
 * the one list the host's job, this page and the local fake host all read. */
export function fastSteps(lab: FastTrackLab): FastStep[] {
  const entry = document.labs[lab];
  const lead = entry.lead;
  return (entry.steps as StepDocument[]).map((raw) => ({
    id: raw.id,
    phase: raw.phase,
    lane: raw.lane,
    action: raw.action,
    card: raw.card,
    task: raw.task,
    text: raw.text.replaceAll("{lead}", lead),
    label: raw.label.replaceAll("{lead}", lead),
    trustsJob: raw.trusts_job,
    after: raw.after,
  }));
}

/** The lead customer's first name the document gives each lab. */
export const documentLead = (lab: FastTrackLab): string => document.labs[lab].lead;

/** The agent's one run, as the comparison route answers for a fast-track job. */
export const fastTrackJobSchema = z.object({
  id: z.uuid(),
  status: z.enum(["RUNNING", "COMPLETE", "INTERRUPTED", "ERROR"]),
  phase: z.string().max(500),
  report: z.object({
    mode: z.literal("fast_track"),
    scenario: z.enum(FAST_TRACK_LABS),
    live: z.object({
      started_at: z.iso.datetime({ offset: true }),
      lane_run_id: z.string().max(80).nullable().optional(),
    }),
    rows: z.array(comparisonRowSchema).length(1),
  }),
});
export type FastTrackJob = z.infer<typeof fastTrackJobSchema>;

/** The participant's fast-track runs of a lab, as `GET …/fast-track/lab/<lab>` lists them. */
export const fastTrackListSchema = z
  .array(
    z.object({
      id: z.uuid(),
      status: z.enum(["RUNNING", "COMPLETE", "INTERRUPTED", "ERROR"]),
      started_at: z.iso.datetime({ offset: true }),
      lane_run_id: z.string().max(80).nullable(),
    }),
  )
  .max(10);
export type FastTrackSummary = z.infer<typeof fastTrackListSchema>[number];

/** The agent's run as the runner knows it: requested and not yet read, or its job. */
export type AgentRun = { state: "sent" } | { state: "read"; job: FastTrackJob };

export function agentRow(run: AgentRun | null): ComparisonRow | null {
  return run?.state === "read" ? run.job.report.rows[0] : null;
}

/** Whether the agent's run has ended, answered or not: either way setup is over. */
export function agentEnded(run: AgentRun | null): boolean {
  return run?.state === "read" && run.job.status !== "RUNNING";
}

export type StepStatus = "done" | "running" | "ready" | "waiting" | "blocked" | "failed";
export type StepView = { step: FastStep; status: StepStatus; reason: string | null };

/** The top line's dashes: one per step of the whole fast track, setup and finish together, so
 * the count keeps one total from the first press ("step 6 of 14") and never restarts when the
 * repairs begin. Steps on parallel lanes can run together, and the line names one: the agent's
 * while it runs, since that is the step a participant watches for minutes, otherwise the latest
 * running step in plan order. The other running steps read as still to do. */
export function fastTrackMarks(steps: readonly StepView[]): ("done" | "now" | "todo")[] {
  const running = steps.flatMap((view, index) => (view.status === "running" ? [index] : []));
  const agent = running.find((index) => steps[index].step.id === "agent");
  const focus = agent ?? running.at(-1);
  return steps.map((view, index) =>
    view.status === "done" ? "done" : index === focus ? "now" : "todo",
  );
}

/** The host's job for a lab, as `GET /agenteats/workspace/<lab>/fast-track` answers it. */
export const hostJobSchema = z.object({
  id: z.uuid(),
  lab: z.enum(FAST_TRACK_LABS),
  status: z.enum(["running", "stopped", "complete", "ended"]),
  phase: z.enum(["setup", "finish"]),
  run: z.string().max(80).nullable(),
  started_at: z.iso.datetime({ offset: true }),
  finished_at: z.iso.datetime({ offset: true }).nullable(),
  owns: z.boolean(),
  /** The steps the page's records showed done at the press, which the job did not run. */
  before: z.array(z.string().max(40)).max(40),
  /** The agent's run ID once the host accepts the investigation. A reserved request stays private. */
  agent: z.uuid().nullable(),
  problem: z
    .object({
      step: z.string().max(40).nullable(),
      kind: z.enum(["failed", "blocked", "restart", "changed", "manual", "unread"]),
      reason: z.string().max(2000),
    })
    .nullable(),
  /** One plain line while the job waits or runs a failed step again. */
  note: z.string().max(2000).nullable(),
  steps: z.array(
    z.object({
      id: z.string().max(40),
      status: z.enum(["done", "running", "ready", "waiting", "blocked", "failed"]),
      reason: z.string().max(2000).nullable(),
    }),
  ),
  /** Each step's command as the action route answers it, by step ID, and the run's reset. */
  jobs: z.record(z.string().max(40), z.unknown()),
});
export type HostJob = z.infer<typeof hostJobSchema>;
export const hostJobAnswerSchema = z.object({ job: hostJobSchema.nullable() });

/** What the hub says of a lab's Fast track: running, or stopped for the participant to read. It
 * follows `sessionOf`, so the hub and the lab page agree on which jobs are live; a finished or
 * ended job, an unreadable answer or another lab's gives null. */
export type HubFastTrack = "running" | "stopped";

export function hubFastTrack(answer: unknown, lab: WeekId): HubFastTrack | null {
  const parsed = hostJobAnswerSchema.safeParse(answer);
  if (!parsed.success || parsed.data.job?.lab !== lab) return null;
  const session = sessionOf(parsed.data.job);
  return session === null ? null : (parsed.data.job.status as HubFastTrack);
}

/** The fast track a page follows: the host's job while it runs or has stopped at a step. The
 * names are the ones the page's cards read. */
export type FastTrackSession = {
  id: string;
  phase: FastPhase;
  run: string | null;
  started_at: string;
  agent: string | null;
  owns: boolean;
  before: string[];
};

/** The session a job gives the page: only while it runs or has stopped for the participant to
 * read. A finished or ended job is no session. */
export function sessionOf(job: HostJob | null): FastTrackSession | null {
  if (!job || (job.status !== "running" && job.status !== "stopped")) return null;
  return {
    id: job.id,
    phase: job.phase,
    run: job.run,
    started_at: job.started_at,
    agent: job.agent,
    owns: job.owns,
    before: job.before,
  };
}

/** Each step's own command, by step ID, as the job reports them. */
export function jobsOf(job: HostJob | null): Record<string, LabJob> {
  const kept: Record<string, LabJob> = {};
  for (const [step, record] of Object.entries(job?.jobs ?? {})) {
    const parsed = labJobSchema.safeParse(record);
    if (parsed.success) kept[step] = parsed.data;
  }
  return kept;
}

/** Whether the page keeps its own hands off the incident's order: a fast track job is read
 * once before the page can know none runs, and while one runs the host places the order. */
export function holdsIncidentOrder(state: {
  offered: boolean;
  read: boolean;
  status: HostJob["status"] | null;
}): boolean {
  return state.offered && (!state.read || state.status === "running");
}

/** A stop that names no step (a host restart, an error): shown as one row of its own. */
export const HOST_STEP: FastStep = {
  id: "fast-track",
  phase: "setup",
  lane: "live",
  action: null,
  card: null,
  task: "impact",
  text: "Fast track",
  label: "Fast track",
  trustsJob: false,
  after: [],
};

export type FastPlan = {
  steps: StepView[];
  /** The step the job stopped at, with why: a failed command, or a block it cannot clear. */
  problem: StepView | null;
  /** Every setup step is done: the repairs start by themselves. */
  setupDone: boolean;
  /** Every step is done: the receipt is RECOVERED. */
  allDone: boolean;
};

/** The job's steps as the card shows them, in the lab's order. */
export function planOf(lab: FastTrackLab, job: HostJob): FastPlan {
  const reported = new Map(job.steps.map((item) => [item.id, item]));
  const steps: StepView[] = fastSteps(lab).map((step) => {
    const seen = reported.get(step.id);
    return { step, status: seen?.status ?? "waiting", reason: seen?.reason ?? null };
  });
  const stopped = job.status === "stopped" ? job.problem : null;
  const problem: StepView | null =
    steps.find((view) => view.status === "failed" || view.status === "blocked") ??
    (stopped && !stopped.step
      ? { step: HOST_STEP, status: "blocked", reason: stopped.reason }
      : null);
  return {
    steps,
    problem,
    setupDone: steps.every((view) => view.step.phase !== "setup" || view.status === "done"),
    allDone: steps.every((view) => view.status === "done"),
  };
}

/** Whether the saved evaluator.py is a solution's copy that no practice check has run on yet,
 * from the journal: the solution command wrote the file saved now and no passed check finished
 * after it. The editor's view of the file can lag a just-written one, so this never relies on it
 * alone. */
function checkPredatesSolution(facts: LabFacts): boolean {
  const saved = facts.files["evaluator.py"]?.sha256;
  const writes = facts.journal.filter(
    (record) =>
      record.argv[0] === "solution" &&
      record.outcome === "done" &&
      record.files.some((file) => file.path === "evaluator.py" && file.sha256 === saved),
  );
  if (!saved || !writes.length) return false;
  const at = (record: JournalRecord) => Date.parse(record.finished_at);
  const written = Math.max(...writes.map(at));
  const checks = facts.journal.filter(
    (record) => record.argv[0] === "check" && record.summary.practice?.passed === true,
  );
  // Fails closed: a check that is not plainly newer (equal times, or a time that does not parse)
  // does not count, so Check my recovery check runs again.
  return !checks.length || !(Math.max(...checks.map(at)) > written);
}

/** A step a participant already took by hand counts as done, whatever ran it. */
function doneByHand(item: FastStep, facts: LabFacts): boolean {
  const done = (id: string) => cardState(facts, cardById(facts.lab, id)).state === "done";
  if (item.id === "solution-skill") return done("check-skill");
  if (item.id === "solution-grader")
    return (
      learningProgress(facts.learning, facts.files, facts.filesReadable).graderPassed ||
      solutionWrote(facts.journal, facts.files, "grader.py", false) === true
    );
  // A passed check or a Submit counts. An evaluator.py edited since reopens Check my recovery
  // check (`practiceUnchecked`), which runs below for the file as saved, so the shortcut only
  // skips replacing a recovery check the participant already got through.
  if (item.id === "solution-evaluator") return done("check-recovery") || done("submit");
  if (item.id === "agent") return facts.steps.evaluate === "done";
  return false;
}

/** Whether a step already reads done from the page's own records at the press: a card it
 * stands for is done, or the participant did it by hand. The job does not run these again. */
export function doneAtPress(item: FastStep, facts: LabFacts): boolean {
  if (doneByHand(item, facts)) return true;
  const card = item.card ? cardById(facts.lab, item.card) : null;
  const read = card ? cardState(facts, card) : null;
  // A passed practice check on an earlier evaluator.py does not count for the solution's copy.
  if (read?.state === "done" && item.id === "check-recovery" && checkPredatesSolution(facts))
    return false;
  return read?.state === "done";
}

/** The lab's steps as the records read them before anything runs: done, or still to run. */
export function pressPlan(lab: FastTrackLab, facts: LabFacts): Pick<FastPlan, "steps"> {
  return {
    steps: fastSteps(lab).map((step) => ({
      step,
      status: doneAtPress(step, facts) ? "done" : "ready",
      reason: null,
    })),
  };
}

/** The steps the press tells the job are already done: every step it will not run. */
export function beforeOf(plan: Pick<FastPlan, "steps">): string[] {
  const runs = new Set(
    [...stepsToRun(plan, "setup"), ...stepsToRun(plan, "finish")].map((step) => step.id),
  );
  return plan.steps.map((view) => view.step.id).filter((id) => !runs.has(id));
}

/** How long each fast-track step usually takes, in seconds, for the progress tracker. The
 * agent's run takes the comparison's own range (`RUN_USUAL_SECONDS`, the top of "3 to 4" and "4
 * to 5" minutes, and reads long only past `LONG_RUN_SECONDS`), not one run's time: it varies with
 * what the agent finds and how busy the model is (Friday 179 to 187 s and Sunday 214 to 236 s on
 * the 16, 24 and 25 October events, each a single participant). Measured: Sunday's Start traffic
 * (47 s) and Finish (about 21 s). The rest are estimates that fit those runs' totals (Friday 7
 * min 18 s and 8 min 8 s, Sunday 6 min 54 s and 7 min 33 s) until a timed run's journals replace
 * them. The solution grader and Check my recovery check add about 8 s to a lab, which
 * `FAST_TRACK_MINUTES` has room for. */
export const FAST_USUAL: Record<FastTrackLab, Record<string, number>> = {
  friday: {
    "start-traffic": 10,
    "place-order": 5,
    "start-incident": 150,
    "solution-skill": 3,
    "check-skill": 3,
    agent: RUN_USUAL_SECONDS.friday,
    "solution-grader": 3,
    "solution-evaluator": 3,
    "check-recovery": 5,
    submit: 15,
    "try-terminate": 5,
    checkpoint: 15,
    "order-after-repair": 5,
    finish: 60,
  },
  superbowl: {
    "start-traffic": 47,
    "place-order": 10,
    "start-incident": 120,
    "solution-skill": 3,
    "check-skill": 3,
    agent: RUN_USUAL_SECONDS.superbowl,
    "solution-grader": 3,
    "solution-evaluator": 3,
    "check-recovery": 5,
    submit: 15,
    "repair-consumer": 5,
    "release-horizon": 5,
    vacuum: 5,
    "order-after-repair": 10,
    finish: 21,
  },
};

/** A fast-track step's status as the progress tracker marks it. */
export const TRACK_STATE: Record<StepStatus, TrackState> = {
  done: "done",
  running: "running",
  ready: "waiting",
  waiting: "waiting",
  blocked: "stopped",
  failed: "stopped",
};

/** One fast-track step as the tracker reads it: its state, its own command's times (the agent's
 * run's invocation for the agent's step) and its usual time. A step done by hand, before fast
 * track, has no times of its own here. */
export function fastTiming(
  lab: FastTrackLab,
  view: StepView,
  jobs: Readonly<Record<string, LabJob>>,
  agent: AgentRun | null,
): TrackTiming {
  const row = view.step.id === "agent" ? agentRow(agent) : null;
  const job = jobs[view.step.id];
  return {
    state: TRACK_STATE[view.status],
    startedAt: row ? row.invocation?.started_at : job?.started_at,
    finishedAt: row ? row.invocation?.completed_at : job?.finished_at,
    usual: FAST_USUAL[lab][view.step.id] ?? null,
    longAfter: view.step.id === "agent" ? LONG_RUN_SECONDS[lab] : null,
  };
}

/** Preview the next run's live steps even if their results are still on the finished run.
 * File checks carry forward; a previous investigation, order or repair cannot. */
export function stepsToRun(plan: Pick<FastPlan, "steps">, phase: FastPhase): FastStep[] {
  const startsNewRun = plan.steps.some(
    ({ step, status }) => step.id === "start-traffic" && status !== "done",
  );
  return plan.steps
    .filter(
      ({ step, status }) =>
        step.phase === phase &&
        (status !== "done" || (startsNewRun && (step.lane === "agent" || step.lane === "live"))),
    )
    .map((view) => view.step);
}

export type StoppedCardAction =
  "go-to-impact" | "fast-track-new-run" | "read-receipt" | "retry-step";

/** The buttons a stopped fast track card shows, in order. A Finish that returned NOT PROVEN
 * ended the run, so the card itself offers a new fast track beside the way to Customer impact:
 * the title row shows only "Fast track stopped" while the card is open, and the participant
 * should not have to leave the card to find the button again. */
export function stoppedCardActions(state: {
  stoppedReceipt: boolean;
  notProven: boolean;
  failed: boolean;
  /** The host stopped the job for a reason that names no step (a restart): nothing to run
   * again, so a new fast track is the way on. */
  hostStopped?: boolean;
}): StoppedCardAction[] {
  if (state.hostStopped) return ["fast-track-new-run"];
  if (state.stoppedReceipt) return ["go-to-impact", "fast-track-new-run"];
  if (state.notProven) return ["read-receipt"];
  return state.failed ? ["retry-step"] : [];
}

/** Whether the lab's current run was fast-tracked: a fast-track run of the agent on it ended. */
export function fastTrackedRun(
  list: readonly FastTrackSummary[],
  run: string | null | undefined,
): FastTrackSummary | null {
  if (!run) return null;
  return list.find((item) => item.lane_run_id === run && item.status !== "RUNNING") ?? null;
}

/** The participant's fast-track run of the agent on this run that is still investigating. After
 * "Stop fast track and carry on by hand" the host's job is over but this run goes on, reading the
 * incident, so a repair waits for it (`lane.refuse_change_during_comparison`). While the page
 * cannot read the live run (`known` is false) any run still investigating counts: the host holds
 * the lab, and a run the page cannot name must not release that hold. */
export function agentLeftRunning(
  list: readonly FastTrackSummary[],
  run: string | null | undefined,
  known = true,
): FastTrackSummary | null {
  if (!known) return list.find((item) => item.status === "RUNNING") ?? null;
  if (!run) return null;
  return list.find((item) => item.lane_run_id === run && item.status === "RUNNING") ?? null;
}

/** The fast-track run of the agent that is still investigating on an earlier run than the lab's
 * current one. The host holds the lab, not one run of it, so after Reset the run or Start over
 * it still refuses Start traffic, Start incident and a new Fast track until that run ends,
 * though 3 Evaluate no longer shows it. */
export function agentOnEarlierRun(
  list: readonly FastTrackSummary[],
  run: string | null | undefined,
): FastTrackSummary | null {
  return (
    list.find((item) => item.status === "RUNNING" && item.lane_run_id !== (run ?? null)) ?? null
  );
}

/** Why Start traffic, Start incident and a new Fast track wait on an earlier run's agent run
 * (no pointer to 3 Evaluate: it shows the current run's). */
export const EARLIER_RUN_HOLD =
  "The Fast track investigation from your earlier run is still running. You can start again when it ends.";

/** Why a new Fast track waits while the agent's run from Fast track investigates: the host's own
 * 409 (`AGENT_STILL_RUNNING`, one line in the document both read). */
export const AGENT_STILL_RUNNING: string = document.messages.agent_still_running;

/** The line Start traffic and Start incident show while the agent's run from Fast track holds the
 * lab, chosen at the control so 3 Evaluate can still follow a retained investigation. On a live
 * incident (or a run the page cannot read) the investigation is the one beside it and repairs and
 * orders wait for it (`AGENT_RUN_HOLDS_REPAIR`). When the current run is stopped, finished,
 * expired or absent, a participant starting a new run is waiting for an earlier run's
 * investigation (`EARLIER_RUN_HOLD`), though the hold itself still follows it. */
export function commandHoldReason(input: {
  agentHeld: boolean;
  agentEarlier: boolean;
  /** The live run's state as read, or null while it cannot be read. */
  liveState: LiveRun["state"] | null;
}): string | null {
  const { agentHeld, agentEarlier, liveState } = input;
  if (agentEarlier) return EARLIER_RUN_HOLD;
  if (!agentHeld) return null;
  const notLive =
    liveState === "stopped" ||
    liveState === "none" ||
    liveState === "finished" ||
    liveState === "expired";
  return notLive ? EARLIER_RUN_HOLD : AGENT_RUN_HOLDS_REPAIR;
}

/** After this many reads of a held run's detail in a row that return nothing, the page stops
 * holding for it and stops reading it, as the host does for a run the service has lost: about
 * 15 s at the read interval. */
export const AGENT_NULL_READS_MAX = 5;

/** The list after a read: a failed read (null) says nothing, so the last list stays and a hold
 * or an answer does not vanish on one failed refresh. */
export function keepLastList(
  found: FastTrackSummary[] | null,
  last: FastTrackSummary[],
): FastTrackSummary[] {
  return found ?? last;
}

/** The count of reads of a followed run's detail in a row that answered "this run does not
 * exist". A failed read (network, token or relay) says nothing about the run, so it keeps the
 * count and the hold; a read of the run starts the count over. */
export function nextNullReads(count: number, read: AgentRun | null, notFound: boolean): number {
  if (read) return 0;
  return notFound ? count + 1 : count;
}

/** Whether a relay outcome is the service's definite "this run does not exist" (404), as
 * opposed to a network, token or relay failure, which says nothing about the run. */
export function isNotFound(outcome: { state: string; status?: number }): boolean {
  return outcome.state !== "ok" && outcome.status === 404;
}

/** One read of a followed run's detail, as the poll decides on it: the new count of not-founds in
 * a row, and what the poll does next: read again, stop (the run ended) or drop the run (lost). */
export function pollStep(
  count: number,
  read: { view: AgentRun | null; notFound: boolean },
): { count: number; next: "poll" | "stop" | "lost" } {
  const next = nextNullReads(count, read.view, read.notFound);
  if (agentLost(next)) return { count: next, next: "lost" };
  return { count: next, next: read.view && agentEnded(read.view) ? "stop" : "poll" };
}

/** The dropped run after a list read: a run the list still shows RUNNING is held again, so a
 * blip that dropped it does not leave the page and the host disagreeing until a reload. */
export function lostAfterList(
  lost: string | null,
  list: readonly FastTrackSummary[] | null,
): string | null {
  if (lost === null || list === null) return lost;
  return list.some((item) => item.id === lost && item.status === "RUNNING") ? null : lost;
}

/** How long a dropped run waits before the list is read again to look for it. */
export const LOST_LIST_READ_MS = 15_000;

/** The wait before the list chain's first read: none while no run is dropped, and for a dropped
 * run what remains of `LOST_LIST_READ_MS` since it was dropped. Dropping a run restarts the
 * chain, so without this wait the list is read at once and a run the list still shows RUNNING
 * while its detail answers 404 is held again within one round trip, about every 12 s. */
export function listReadDelayMs(droppedAt: number | null, now: number): number {
  if (droppedAt === null) return 0;
  return Math.min(LOST_LIST_READ_MS, Math.max(0, LOST_LIST_READ_MS - (now - droppedAt)));
}

/** Whether the followed run's detail stayed unreadable long enough to stop holding for it. */
export function agentLost(nullReads: number): boolean {
  return nullReads >= AGENT_NULL_READS_MAX;
}

/** The runs the Trace should open for now: the job's own ID and the agent run it holds, each
 * only the first time it is seen. The agent run a job already follows is no new run, so a hold
 * that flickers on and off never takes the participant back to the Trace. Adds what it returns
 * (and the job's agent) to `seen`. */
export function freshTraceRuns(
  seen: Set<string>,
  input: { sessionId: string | null; sessionAgent: string | null; heldAgent: string | null },
): string[] {
  if (input.sessionAgent) seen.add(input.sessionAgent);
  const fresh = [input.sessionId, input.heldAgent].filter(
    (run): run is string => run !== null && !seen.has(run),
  );
  for (const run of fresh) seen.add(run);
  return fresh;
}

/** The investigation to follow. An admitted run can outlive Stop fast track. A completed
 * investigation on the same incident cannot release a newer one that is still running. */
export function followedAgent(input: {
  session: Pick<FastTrackSession, "agent" | "before"> | null;
  ended: FastTrackSummary | null;
  leftRunning: FastTrackSummary | null;
  kept: { id: string; run: string | null } | null;
  run: string | null;
  /** The live run could be read: false keeps the run the job named, whatever run it was on. */
  known?: boolean;
}): string | null {
  const { session, ended, leftRunning, kept, run, known = true } = input;
  if (session?.agent) return session.agent;
  if (session && !session.before.includes("agent")) return leftRunning?.id ?? null;
  const keptHere = kept && (!known || (run !== null && kept.run === run)) ? kept.id : null;
  if (keptHere && keptHere !== ended?.id) return keptHere;
  return leftRunning?.id ?? keptHere ?? ended?.id ?? null;
}

/** The followed investigation's terminal evidence on this incident. Its detail can arrive
 * before the retained list updates; both feed the same answer and stepper credit. */
export function completedAgent(
  id: string | null,
  run: string | null,
  agent: AgentRun | null,
  listed: readonly FastTrackSummary[],
): FastTrackSummary | null {
  if (!id || !run) return null;
  if (agent?.state === "read" && agent.job.id === id && agent.job.report.live.lane_run_id === run) {
    const { status, report } = agent.job;
    if (status !== "RUNNING")
      return { id, status, started_at: report.live.started_at, lane_run_id: run };
  }
  return (
    listed.find((row) => row.id === id && row.lane_run_id === run && row.status !== "RUNNING") ??
    null
  );
}

/** Whether the agent run the page follows is still investigating. Only a read of that run says
 * it ended: an ended read of an earlier run (another tab's, or the one before) says nothing. */
export function agentInvestigating(agentId: string | null, agent: AgentRun | null): boolean {
  if (agentId === null) return false;
  const read = agent?.state === "read" && agent.job.id === agentId ? agent : null;
  return !agentEnded(read);
}

/** Whether the agent's one run holds the incident still for the participant's own commands: it
 * is investigating, and the host's job is not the one placing the repairs. A run the page has
 * not read yet counts unless the list already shows it ended.
 *
 * Args:
 *   hostRunning: The host is running the job, which drives the lab's commands itself.
 *   agentId: The run the page follows (`useFastTrack`), or null when it follows none.
 *   agent: The run as last read; another run's read is ignored.
 *   ended: The fast-track run the list shows ended on the current run, if any.
 */
export function agentHoldsIncident(input: {
  hostRunning: boolean;
  agentId: string | null;
  agent: AgentRun | null;
  ended: FastTrackSummary | null;
  /** Reads of the run's detail kept returning nothing (`AGENT_NULL_READS_MAX`): not held. */
  lost?: boolean;
}): boolean {
  const { hostRunning, agentId, agent, ended, lost = false } = input;
  if (hostRunning || agentId === null || lost) return false;
  const read = agent?.state === "read" && agent.job.id === agentId ? agent : null;
  return read ? !agentEnded(read) : agentId !== ended?.id;
}

/** Whether `file`, as saved now, is what a solution command wrote: the journal holds a
 * `solution` command that ended done and records writing the file with the hash it has now.
 * A file the participant wrote, or edited since, is not. Null when the records cannot say, so
 * nothing is claimed either way: the saved file's hash is not known, or no such record is
 * listed and the journal as read is not the whole journal (`whole` is false: it was not read,
 * the route left older records out of its listing, or some could not be read). */
export function solutionWrote(
  journal: readonly JournalRecord[],
  files: ArtifactFiles,
  file: "SKILL.md" | "evaluator.py" | "grader.py",
  whole: boolean,
): boolean | null {
  const saved = files[file]?.sha256;
  if (!saved) return null;
  const wrote = journal.some(
    (record) =>
      record.argv[0] === "solution" &&
      record.outcome === "done" &&
      record.files.some((written) => written.path === file && written.sha256 === saved),
  );
  return wrote || whole ? wrote : null;
}

/** What the stepper may say of a run fast track is taking, or took, through the lab. */
export type FastTrackCredit = {
  /** Fast track's one run of the agent on the run, once it has ended: whether it answered
   * (as the Trace's own pill says, Answered or Did not answer), or null while its record is
   * unread. Null when no such run has ended. It is never graded. */
  agent: { answered: boolean | null } | null;
  /** Whether each file is fast track's copy of the workshop's solution, still as written
   * (`solutionWrote`). False outside a fast track, where the bar says what the participant's
   * own lint and report say. Fast track skips a step the participant already took by hand
   * (`doneByHand`), so a fast-tracked lab's skill can be the participant's own, and so can its
   * grader, when Check my grader passed for it. */
  solution: { skill: boolean | null; evaluator: boolean | null; grader: boolean | null };
};

/** The credit for the lab's current run, from its records alone.
 *
 * Args:
 *   tracked: The run is being, or was, fast-tracked (`evidence.tracked`).
 *   ended: The fast track's run of the agent on it that has ended (`fastTrackedRun`).
 *   agent: That run's job as last read, if it has been.
 *   journalWhole: `journal` is every record of the lab's work (`solutionWrote`).
 */
export function fastTrackCredit(input: {
  tracked: boolean;
  ended: FastTrackSummary | null;
  agent: AgentRun | null;
  journal: readonly JournalRecord[];
  journalWhole: boolean;
  files: ArtifactFiles;
}): FastTrackCredit {
  const { tracked, ended, agent, journal, journalWhole, files } = input;
  const row =
    ended && agent?.state === "read" && agent.job.id === ended.id ? agentRow(agent) : null;
  return {
    agent: ended ? { answered: row ? row.status === "COMPLETED" : null } : null,
    solution: {
      skill: tracked ? solutionWrote(journal, files, "SKILL.md", journalWhole) : false,
      evaluator: tracked ? solutionWrote(journal, files, "evaluator.py", journalWhole) : false,
      grader: tracked ? solutionWrote(journal, files, "grader.py", journalWhole) : false,
    },
  };
}

/** What Return to customer says of a fast-tracked lab, from the records alone (`FastTrackCredit`):
 * which files were the workshop's solutions and which were the participant's own, and whether
 * the agent's one run answered. A file whose origin the records cannot say is not mentioned. */
export function fastTrackedNote(credit: FastTrackCredit): string {
  const { skill, evaluator, grader } = credit.solution;
  const clauses: string[] = [];
  if (skill === true && evaluator === true) {
    const files = ["the skill step", "the recovery check", ...(grader ? ["the grader"] : [])];
    const head = files.slice(0, -1).join(", ");
    const listed = files.length > 2 ? `${head} and ${files.at(-1)}` : files.join(" and ");
    clauses.push(`${listed} were the workshop's solutions`);
  } else {
    if (skill === false && evaluator === false) {
      clauses.push("the skill and the recovery check were your own");
    } else {
      if (skill !== null)
        clauses.push(
          skill ? "the skill step was the workshop's solution" : "the skill was your own",
        );
      if (evaluator !== null)
        clauses.push(
          evaluator
            ? "the recovery check was the workshop's solution"
            : "the recovery check was your own",
        );
    }
    if (grader) clauses.push("the grader was the workshop's solution");
  }
  clauses.push(
    credit.agent?.answered === false
      ? "the agent ran once and did not answer, not graded"
      : "the agent ran once, not graded",
  );
  const sentence = clauses.join(", and ");
  return `${sentence[0].toUpperCase()}${sentence.slice(1)}.`;
}

/** Said on the sheet and on the card: the host runs fast track, so the page may be hidden. */
export const FAST_TRACK_BACKGROUND_NOTE =
  "It runs on your workshop host, so you can switch tabs, close this page or come back later. This page shows where it is.";

/** Whether a row was done when this fast track began, so the panel says so instead of listing it
 * as something it ran. A step done since then, by the run or by hand, is not. */
export function alreadyDone(view: StepView, session: Pick<FastTrackSession, "before">): boolean {
  return view.status === "done" && session.before.includes(view.step.id);
}

/** Said on the sheet before anything runs: which of the participant's files Fast track replaces,
 * the same rule for each (replaced unless its own check already passed), and where each copy goes
 * first (`workshop.py solution --only`: `<name>.before-solution-<id>.<ext>`). */
export const FAST_TRACK_REPLACES =
  "It writes your skill step, grader and recovery check from the solutions, except a file whose own check you already passed. It saves each file it replaces first, as SKILL.before-solution-<id>.md, grader.before-solution-<id>.py or evaluator.before-solution-<id>.py.";

/** Said on the Evaluate step's Check my grader card after a fast track that supplied the grader:
 * Fast track never runs that check, which needs the participant's own labels. */
export const FAST_TRACK_GRADER_NOTE =
  "Fast track used the solution's grader. Check my grader is still yours to run.";

/** The day a lab's buttons name: Fast track Friday, Fast track Sunday. */
export const FAST_TRACK_DAY: Record<FastTrackLab, string> = {
  friday: "Friday",
  superbowl: "Sunday",
};

/** How long a fast track takes from a lab with no run: about 7 minutes each on the 16 October
 * 2026 event, with room for a slower agent run (Sunday's varies most). */
export const FAST_TRACK_MINUTES: Record<FastTrackLab, number> = { friday: 10, superbowl: 10 };

/** The step's name for the card's line: its text up to the first colon, comma or full stop. */
export function stepLabel(item: FastStep): string {
  return item.text.split(/[:,.]/)[0];
}
