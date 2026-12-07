import { useEffect, useMemo, useRef } from "react";
import type { LabFacts } from "./do-next";
import {
  fastSteps,
  hasFastTrack,
  planOf,
  type FastPlan,
  type FastStep,
  type StepView,
} from "./fast-track";
import type { LabJob } from "./lab-actions";
import type { StepId } from "./steps";
import type { FastTrack } from "./use-fast-track";

export type RunnerHooks = {
  /** Reads what a settled command changed: the journal, the report, the receipt, the skill. */
  settled: (step: FastStep, job: LabJob) => void;
  /** Opens a task. */
  open: (step: StepId) => void;
};

/** A job that finished this long ago or less is still news when the page next sees it. */
export const COMPLETE_NEWS_MS = 10 * 60_000;
const SEEN_KEY = (lab: string) => `agenteats-fast-track-seen:${lab}`;

function alreadySeen(lab: string, id: string): boolean {
  try {
    return localStorage.getItem(SEEN_KEY(lab)) === id;
  } catch {
    return false;
  }
}

function markSeen(lab: string, id: string) {
  try {
    localStorage.setItem(SEEN_KEY(lab), id);
  } catch {
    /* Without browser storage the Return page may open once more on a reload. */
  }
}

/** What the page says of the host's fast-track job: the job's steps as the card shows them, why
 * it stopped, and the page's own follow-up (re-reading what each settled command changed, and
 * opening Return to customer once). It starts nothing and decides nothing. */
export function useFastTrackRunner(fast: FastTrack, facts: LabFacts | null, hooks: RunnerHooks) {
  const lab = facts?.lab ?? null;
  const { job } = fast;
  const plan: FastPlan | null = useMemo(
    () => (job && lab && hasFastTrack(lab) ? planOf(lab, job) : null),
    [job, lab],
  );
  const hooksRef = useRef(hooks);
  hooksRef.current = hooks;
  // Each command that settles is read once, so the cards and the stepper see what it changed.
  const handled = useRef(new Set<string>());
  useEffect(() => {
    if (!lab || !hasFastTrack(lab)) return;
    const steps = fastSteps(lab);
    for (const [id, settled] of Object.entries(fast.jobs)) {
      if (settled.status === "running" || handled.current.has(settled.request_id)) continue;
      handled.current.add(settled.request_id);
      const step = steps.find((item) => item.id === id);
      if (step) hooksRef.current.settled(step, settled);
    }
  }, [lab, fast.jobs]);
  // The job finished with a RECOVERED receipt: Return to customer says so, once.
  const finishedId = job?.status === "complete" ? job.id : null;
  const finishedAt = job?.finished_at ?? null;
  useEffect(() => {
    if (!lab || !finishedId || alreadySeen(lab, finishedId)) return;
    markSeen(lab, finishedId);
    fast.refreshList();
    const fresh = finishedAt !== null && Date.now() - Date.parse(finishedAt) < COMPLETE_NEWS_MS;
    if (fresh) hooksRef.current.open("return");
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once for each finished job
  }, [lab, finishedId]);
  const stopped = job?.status === "stopped";
  const problem: StepView | null = stopped ? (plan?.problem ?? null) : null;
  return {
    plan,
    problem,
    skillProblem: null as string | null,
    /** Why a failed step is about to run again, while the host does it. */
    retryLine: job?.status === "running" ? job.note : null,
    retryNow: (view: StepView) => fast.retryStep(view.step.id),
  };
}

export type FastTrackRun = ReturnType<typeof useFastTrackRunner>;
