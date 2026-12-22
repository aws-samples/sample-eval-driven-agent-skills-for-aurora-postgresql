import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  agentEnded,
  agentHoldsIncident,
  agentInvestigating,
  isNotFound,
  pollStep,
  keepLastList,
  listReadDelayMs,
  lostAfterList,
  agentLeftRunning,
  agentOnEarlierRun,
  AGENT_STILL_RUNNING,
  commandHoldReason,
  completedAgent,
  fastTrackedRun,
  fastTrackJobSchema,
  followedAgent,
  fastTrackListSchema,
  hasFastTrack,
  holdsIncidentOrder,
  hostJobAnswerSchema,
  jobsOf,
  sessionOf,
  type AgentRun,
  type FastTrackSummary,
  type HostJob,
} from "./fast-track";
import type { LabJob } from "./lab-actions";
import type { LiveRun } from "./live-run";
import { createPoller } from "./live-run-poller";
import { requestWorkshopRelay } from "./relay-client";
import type { WeekId } from "./week";

/** The commands whose latest request Customer impact reads (`lab_actions.CUSTOMER_ACTIONS`). */
const CUSTOMER_ACTIONS = new Set(["live-start", "live-inject", "live-checkout", "live-stop"]);
/** How often the host's job is read while it runs, and while there is none to follow. A page
 * that is hidden reads nothing and reads once when it is shown. */
export const JOB_RUNNING_POLL_MS = 1_000;
export const JOB_IDLE_POLL_MS = 15_000;
/** How often the agent's run is read while it investigates, as Evaluate reads a comparison. */
const AGENT_POLL_MS = 3_000;

const jobPath = (lab: WeekId) => `/agenteats/workspace/${lab}/fast-track`;

/** The participant's fast-track runs, or null when the read failed: a failed read says nothing,
 * so the page keeps the last list it read and a hold or an answer stays. */
async function loadFastTracks(lab: WeekId): Promise<FastTrackSummary[] | null> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/agent/fast-track/lab/${lab}`,
    undefined,
  );
  if (outcome.state !== "ok") return null;
  const parsed = fastTrackListSchema.safeParse(outcome.value);
  return parsed.success ? parsed.data : null;
}

type RunListRead = { state: "ok"; runs: FastTrackSummary[] } | { state: "unavailable" };

/** The run's detail, or null; `notFound` only for the service's definite 404, never for a
 * failed read, which `nextNullReads` treats as a blip. */
async function readAgent(
  lab: WeekId,
  id: string,
): Promise<{ view: AgentRun | null; notFound: boolean }> {
  const outcome = await requestWorkshopRelay<unknown>(
    `/agenteats/agent/comparisons/${id}`,
    undefined,
  );
  if (outcome.state !== "ok") return { view: null, notFound: isNotFound(outcome) };
  const parsed = fastTrackJobSchema.safeParse(outcome.value);
  const view: AgentRun | null =
    parsed.success && parsed.data.id === id && parsed.data.report.scenario === lab
      ? { state: "read", job: parsed.data }
      : null;
  return { view, notFound: false };
}

type JobOutcome = { job: HostJob | null } | { error: string; unreadable?: true };

const UNREADABLE =
  "The fast track on your workshop host could not be read by this page. Reload the page, or carry on by hand.";

/** One call on the host's job: a read, or a press that changes it. */
async function callJob(lab: WeekId, path: string, body?: unknown): Promise<JobOutcome> {
  const response = await requestWorkshopRelay<unknown>(
    path,
    body === undefined
      ? undefined
      : {
          method: "POST",
          headers: { "content-type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  if (response.state !== "ok") return { error: response.reason };
  const parsed = hostJobAnswerSchema.safeParse(response.value);
  if (!parsed.success || (parsed.data.job && parsed.data.job.lab !== lab))
    return { error: UNREADABLE, unreadable: true };
  return { job: parsed.data.job };
}

/** Friday's and Sunday's fast track for one lab: the job the host runs, read and never driven
 * from here (`use-fast-track-runner.ts` says what it reports), the agent's one run and the
 * participant's fast-tracked runs. The page may be hidden, closed or reloaded: the host's job
 * carries on, and the next read shows where it is. */
export function useFastTrack(lab: WeekId, relay: boolean, live: LiveRun | null) {
  const offered = relay && hasFastTrack(lab);
  const [job, setJob] = useState<HostJob | null>(null);
  const [lastAgent, setAgent] = useState<AgentRun | null>(null);
  const [list, setList] = useState<FastTrackSummary[]>([]);
  const [listRefresh, setListRefresh] = useState(0);
  const refreshList = useCallback(() => setListRefresh((count) => count + 1), []);
  /** A run whose detail stayed unreadable (`AGENT_NULL_READS_MAX`): neither held nor read again. */
  const [lost, setLost] = useState<string | null>(null);
  /** When `lost` was set, for the wait before the list is read again (`listReadDelayMs`). */
  const lostAt = useRef<number | null>(null);
  const [note, setNote] = useState<string | null>(null);
  /** The host's job has been read at least once: before that the page cannot know none runs. */
  const [jobRead, setJobRead] = useState(false);
  const [unreadable, setUnreadable] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  /** The steps this page watched the job stop at: only a stop the page saw happen may move the
   * participant to another task. Cleared when a job starts or ends. */
  const startedHere = useRef(new Set<string>());
  const latest = useRef<HostJob | null>(null);
  /** The agent run the job last named, kept across Stop fast track (`followedAgent`). */
  const [kept, setKept] = useState<{ id: string; run: string | null } | null>(null);
  const apply = useCallback((next: HostJob | null) => {
    const before = latest.current;
    if (next?.agent) setKept({ id: next.agent, run: next.run });
    if (before?.id === next?.id && before?.status === "running" && next?.status === "stopped") {
      if (next.problem?.step) startedHere.current.add(next.problem.step);
    }
    latest.current = next;
    setJob(next);
  }, []);
  // The job, read on arrival and again while it runs.
  const read = useCallback(async () => {
    const outcome = await callJob(lab, jobPath(lab));
    if ("job" in outcome) {
      apply(outcome.job);
      setJobRead(true);
      setUnreadable(null);
      return true;
    }
    if (outcome.unreadable) setUnreadable(outcome.error);
    return false;
  }, [lab, apply]);
  useEffect(() => {
    latest.current = null;
    setJob(null);
    setAgent(null);
    setKept(null);
    setLost(null);
    setNote(null);
    setJobRead(false);
    setUnreadable(null);
    startedHere.current.clear();
    setList([]);
  }, [lab, offered]);
  // The job is read while it runs and now and then otherwise. A press that starts it or runs a
  // stopped step again changes `running`, which reads it at once instead of at the slow cadence.
  const running = job?.status === "running";
  useEffect(() => {
    if (!offered) return;
    const chain = createPoller<{ state: "ok" | "unavailable" }>(
      {
        load: async () => ({ state: (await read()) ? "ok" : "unavailable" }),
        onView: () => {},
        visible: () => !document.hidden,
        schedule: (run, ms) => window.setTimeout(run, ms),
        cancel: (handle) => window.clearTimeout(handle as number | undefined),
      },
      () => (latest.current?.status === "running" ? JOB_RUNNING_POLL_MS : JOB_IDLE_POLL_MS),
    );
    document.addEventListener("visibilitychange", chain.wake);
    chain.start();
    return () => {
      chain.stop();
      document.removeEventListener("visibilitychange", chain.wake);
    };
  }, [lab, offered, read, running]);
  const session = useMemo(() => sessionOf(job), [job]);
  const jobs: Record<string, LabJob> = useMemo(() => jobsOf(job), [job]);
  // The agent's run, read while it investigates.
  const currentRun = live?.run_id ?? null;
  /** The live run could be read: while it cannot, a run the list shows investigating still holds. */
  const runKnown = live !== null;
  // After a fast track, its run of the agent on this run stays readable in Evaluate.
  // After "Stop fast track", its run of the agent goes on, and the list still shows it RUNNING.
  const agentId = followedAgent({
    session: session?.run && currentRun && session.run !== currentRun ? null : session,
    ended: fastTrackedRun(list, currentRun),
    leftRunning: agentLeftRunning(list, currentRun, runKnown),
    kept,
    run: currentRun,
    known: runKnown,
  });
  // The run of an earlier incident holds the lab too: the host refuses Start traffic, Start
  // incident and a new Fast track until it ends, though Evaluate shows only the current run.
  const earlier = runKnown ? agentOnEarlierRun(list, currentRun) : null;
  const watchedId = agentId ?? earlier?.id ?? null;
  const watched = lastAgent?.state === "read" && lastAgent.job.id === watchedId ? lastAgent : null;
  const agent = lastAgent?.state === "read" && lastAgent.job.id === agentId ? lastAgent : null;
  const watching = agentInvestigating(watchedId, watched) && lost !== watchedId;
  // A terminal detail can show the answer before the list catches up. Only the followed
  // investigation can speak for the participant's current incident.
  const endedAgentId = agentEnded(watched) ? watchedId : null;
  const fastTracked = useMemo(
    () => completedAgent(agentId, currentRun, agent, list),
    [agentId, currentRun, agent, list],
  );
  // A successful list read normally ends the chain. On reload a stopped job can name no agent,
  // so retry a failed first read even when there is no known run to follow yet. If a detail was
  // dropped after repeated 404s, only a fresh list can tell us to follow it again.
  const jobStatus = job?.status ?? null;
  useEffect(() => {
    if (!offered) return;
    const chain = createPoller<RunListRead>(
      {
        load: async () => {
          const runs = await loadFastTracks(lab);
          return runs === null ? { state: "unavailable" } : { state: "ok", runs };
        },
        onView: (view) => {
          const found = view.state === "ok" ? view.runs : null;
          setList((last) => keepLastList(found, last));
          if (found === null) return;
          if (lost === null) chain.stop();
          else setLost((last) => lostAfterList(last, found));
        },
        visible: () => !document.hidden,
        schedule: (run, ms) => window.setTimeout(run, ms),
        cancel: (handle) => window.clearTimeout(handle as number | undefined),
      },
      lost === null ? AGENT_POLL_MS : JOB_IDLE_POLL_MS,
    );
    // A dropped run waits out `LOST_LIST_READ_MS` before the first read; a page shown again reads now.
    const wait = listReadDelayMs(lost === null ? null : lostAt.current, Date.now());
    const first = wait > 0 ? window.setTimeout(chain.start, wait) : undefined;
    if (first === undefined) chain.start();
    const shown = () => {
      window.clearTimeout(first);
      chain.wake();
    };
    document.addEventListener("visibilitychange", shown);
    return () => {
      window.clearTimeout(first);
      chain.stop();
      document.removeEventListener("visibilitychange", shown);
    };
  }, [lab, offered, jobStatus, endedAgentId, lost, listRefresh]);
  useEffect(() => {
    if (!watchedId || !watching) return;
    let timer: number | undefined;
    let active = true;
    let nothing = 0;
    const poll = async () => {
      const { view, notFound } = await readAgent(lab, watchedId);
      if (!active) return;
      if (view) setAgent(view);
      const step = pollStep(nothing, { view, notFound });
      nothing = step.count;
      if (step.next === "lost") {
        lostAt.current = Date.now();
        setLost(watchedId);
      } else if (step.next === "poll") timer = window.setTimeout(poll, AGENT_POLL_MS);
    };
    void poll();
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [lab, watchedId, watching]);
  // Customer impact reads the run again as soon as the host's commands change it.
  const impactKey = Object.values(jobs)
    .filter((item) => CUSTOMER_ACTIONS.has(item.action))
    .map((item) => `${item.request_id}:${item.status}`)
    .join(",");
  const [impactSent, setImpactSent] = useState(0);
  useEffect(() => setImpactSent((count) => count + 1), [impactKey]);

  const press = useCallback(
    async (path: string, body: unknown) => {
      const outcome = await callJob(lab, path, body);
      if ("error" in outcome) {
        setNote(outcome.error);
        return false;
      }
      apply(outcome.job);
      setNote(null);
      return true;
    },
    [lab, apply],
  );
  /** Starts the host's job. `before` names the steps the page's own records show done. */
  const start = useCallback(
    async (before: string[]) => {
      setAgent(null);
      setKept(null);
      startedHere.current.clear();
      const accepted = await press(jobPath(lab), { before });
      if (accepted) setConfirming(false);
      return accepted;
    },
    [lab, press],
  );
  /** Ends the job: no step starts after this; a command already sent and the agent go on. */
  const stop = useCallback(
    async (why: string | null = null): Promise<boolean> => {
      startedHere.current.clear();
      const active = latest.current && ["running", "stopped"].includes(latest.current.status);
      const stopped = active ? await press(`${jobPath(lab)}/stop`, {}) : true;
      if (stopped) setNote(why);
      return stopped;
    },
    [lab, press],
  );
  /** Runs the step the job stopped at once more, with its three attempts again. */
  const retryStep = useCallback(
    (step: string) => press(`${jobPath(lab)}/retry`, { step }),
    [lab, press],
  );

  const evidence = useMemo(
    () => ({
      /** This run is being, or was, fast-tracked: Write skill needs no freeze. */
      tracked:
        Boolean(session && (session.run === null || session.run === currentRun)) ||
        fastTracked !== null,
      /** The agent's one run on this run ended: Evaluate is done. */
      answered: fastTracked !== null,
    }),
    [session, currentRun, fastTracked],
  );
  const agentHeld = agentHoldsIncident({
    hostRunning: job?.status === "running",
    agentId,
    agent,
    ended: fastTracked,
    lost: lost === agentId,
  });
  const agentEarlier =
    !agentHeld && earlier !== null && watching && job?.status !== "running" ? earlier : null;
  return {
    lab,
    offered,
    job,
    session,
    jobs,
    agent,
    agentId,
    /** The agent's run holds the incident still for the participant's own commands, as after
     * stopping fast track while it investigates (`agentHoldsIncident`). */
    agentHeld,
    /** An earlier run's agent run holds the lab (`agentOnEarlierRun`): Start traffic, Start
     * incident and a new Fast track wait for it. Null when it does not. */
    agentEarlier,
    /** Why Start traffic and Start incident wait on a run of the agent from Fast track, or null:
     * the current run's reason for any command, an earlier run's for starting a new one. */
    commandHold: commandHoldReason({
      agentHeld,
      agentEarlier: agentEarlier !== null,
      liveState: live?.state ?? null,
    }),
    /** Why a new Fast track waits (the host's own 409), or null. */
    startBlock: agentHeld || agentEarlier ? AGENT_STILL_RUNNING : null,
    list,
    fastTracked,
    evidence,
    note: note ?? unreadable,
    /** The job stopped at a step or for a reason the card says. */
    halted: job?.status === "stopped",
    /** The host is running the job: nothing on the page places the incident's order too. */
    hostRunning: job?.status === "running",
    /** The page holds its own incident order (`holdsIncidentOrder`). */
    holdsOrder: holdsIncidentOrder({ offered, read: jobRead, status: job?.status ?? null }),
    startedHere,
    confirming,
    setConfirming,
    impactSent,
    start,
    stop,
    retryStep,
    refreshList,
  };
}

export type FastTrack = ReturnType<typeof useFastTrack>;
