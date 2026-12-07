import { fastTrackListSchema, hasFastTrack, hostJobAnswerSchema } from "./fast-track";
import { RESET_DEPS, RESET_NAME, resetLab } from "./lab-reset";
import { loadLiveRun, type LiveRun } from "./live-run";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import { comparisonActivity } from "./retained-comparisons";
import { WEEK_IDS, type WeekId } from "./week";

type Activity = "idle" | "comparison" | "fast-track" | "unknown";
export type OtherRun = { lab: WeekId; live: LiveRun | null; activity: Activity };
export type OtherRunBlock = OtherRun & { text: string; reason: string };

const UNFINISHED: ReadonlySet<LiveRun["state"]> = new Set(["started", "incident"]);

function unfinished(live: LiveRun | null): boolean {
  return Boolean(live?.run_id && UNFINISHED.has(live.state));
}

/** A host job can hold the lane before its live run exists and after its agent has answered. */
export function otherRunBlock(lab: WeekId, others: readonly OtherRun[]): OtherRunBlock | null {
  const siblings = others.filter((other) => other.lab !== lab);
  const held =
    siblings.find((other) => other.activity === "fast-track" || other.activity === "comparison") ??
    siblings.find((other) => unfinished(other.live));
  if (!held) return null;
  const name = RESET_NAME[held.lab];
  if (held.activity === "fast-track")
    return {
      ...held,
      text: `Fast track is still working on ${name}. Return to ${name} to see its progress.`,
      reason: `Waits for ${name} Fast track to finish.`,
    };
  if (held.activity === "comparison")
    return {
      ...held,
      text: `Your ${name} comparison is still running. Return to ${name} to follow its progress.`,
      reason: `Waits for your ${name} comparison to finish.`,
    };
  if (held.activity === "unknown")
    return {
      ...held,
      text: `Your ${name} run is still live. The host hasn't confirmed whether work is running. Check again or return to ${name}.`,
      reason: `Waits for ${name}'s activity to be confirmed.`,
    };
  return {
    ...held,
    text: `Your ${name} run is still live and not finished. Ending it keeps your ${name} files. To finish ${name} later, you start its incident again.`,
    reason: `Waits for your ${name} run to end.`,
  };
}

/** A running job also holds starting or retrying Fast track when traffic already exists. */
export function activeJobBlock(block: OtherRunBlock | null): OtherRunBlock | null {
  return block?.activity === "fast-track" || block?.activity === "comparison" ? block : null;
}

async function readOtherRun(lab: WeekId, options: RelayRequestOptions): Promise<OtherRun> {
  const get = (path: string) => requestWorkshopRelay<unknown>(path, undefined, options);
  const fast = hasFastTrack(lab);
  const [view, comparisons, host, agents] = await Promise.all([
    loadLiveRun(lab, options),
    get(`/agenteats/agent/comparisons/lab/${lab}`),
    fast ? get(`/agenteats/workspace/${lab}/fast-track`) : null,
    fast ? get(`/agenteats/agent/fast-track/lab/${lab}`) : null,
  ]);
  const live = view.state === "ok" ? view.status : null;
  const job =
    host?.state === "ok" ? hostJobAnswerSchema.safeParse(host.value).data?.job : undefined;
  const runs =
    agents?.state === "ok" ? fastTrackListSchema.safeParse(agents.value).data : undefined;
  const comparison = comparisons.state === "ok" ? comparisonActivity(comparisons.value) : "unknown";
  let activity: Activity = "idle";
  if (
    (job?.lab === lab && job.status === "running") ||
    runs?.some((run) => run.status === "RUNNING")
  )
    activity = "fast-track";
  else if (comparison === "running") activity = "comparison";
  else if (
    comparison === "unknown" ||
    (fast && (job === undefined || (job && job.lab !== lab) || !runs))
  )
    activity = "unknown";
  return { lab, live, activity };
}

export function readOtherRuns(lab: WeekId, options: RelayRequestOptions = {}): Promise<OtherRun[]> {
  return Promise.all(
    WEEK_IDS.filter((other) => other !== lab).map((other) => readOtherRun(other, options)),
  );
}

/** A click may use an old poll. Bind the stop to the same unfinished run and ask the host to
 * refuse if a Fast track or comparison takes the lab between this read and submission. */
export async function endOtherRun(block: OtherRunBlock, options: RelayRequestOptions = {}) {
  const fresh = await readOtherRun(block.lab, options);
  if (
    block.activity !== "idle" ||
    fresh.activity !== "idle" ||
    !unfinished(fresh.live) ||
    fresh.live?.run_id !== block.live?.run_id
  )
    return {
      ok: false,
      reason: `The host couldn't confirm that the same ${RESET_NAME[block.lab]} run is idle. Check its current status before ending it.`,
    };
  return resetLab(block.lab, "run", fresh.live, {
    ...RESET_DEPS,
    read: (lab, id) => RESET_DEPS.read(lab, id, options),
    post: (lab, action, run, id) =>
      RESET_DEPS.post(lab, action, run, id, {}, { ...options, requireIdle: true }),
  });
}
