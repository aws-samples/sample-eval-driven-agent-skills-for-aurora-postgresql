/* Every piece of evidence one lab's workspace holds, assembled into `StepEvidence` (decision
 * 7) and its `states`. Kept out of `WeekNotebook` (M4) so the confirmed-run gate below is
 * unit-tested without React, and so the component that renders the six steps stays short. */

import { useCallback, useEffect, useRef, useState } from "react";
import {
  comparisonDone,
  gateDone,
  impactSeen,
  stepStates,
  type StepEvidence,
  type StepId,
  type StepState,
} from "./steps";
import { useLabReports } from "./use-lab-reports";
import { useLiveReceipt } from "./use-live-receipt";
import { useLoadedSkill } from "./use-loaded-skill";
import { useStepAcknowledgements } from "./use-step-acknowledgements";
import type { LabWork } from "./lab-work-context";
import type { LiveReceipt } from "./live-receipt";
import type { LiveRun } from "./live-run";
import type { SkillComparison as ComparisonReport } from "./skill-comparison";
import type { WeekId } from "./week";

/** The receipt and finished evidence `stepStates` needs (I2). A confirmed receipt counts for
 * Operate only where the workspace also names the current run as a string: the fallback used
 * without the loaders confirms a receipt merely not known to be of an earlier run, and that is
 * not enough for a step to turn done. Return needs the same receipt, through `finished` and
 * `evidence.receipt` together. */
export function receiptEvidence(
  confirmed: LiveReceipt | null,
  currentRun: string | null | undefined,
  finishedRun: string | null,
): Pick<StepEvidence, "receipt" | "finished"> {
  const receipt =
    confirmed && typeof currentRun === "string" ? { recovered: confirmed.recovered } : null;
  return { receipt, finished: confirmed !== null && finishedRun === confirmed.run_id };
}

/** What the page reads beside this hook and the step states need: the live run's state, and
 * the lab's records (`useLabWorkRead`). */
export type PageEvidence = {
  /** The polled run, or null while it cannot be read. */
  live: Pick<LiveRun, "state" | "run_id"> | null;
  work: Pick<LabWork, "reading" | "unavailable" | "freeze" | "relay" | "files" | "filesReadable">;
  /** Whether this run is, or was, fast-tracked, and whether its agent run has ended. */
  fastTrack?: { tracked: boolean; answered: boolean };
};

/** How long after the run reports finished the page waits for its own receipt read. */
export const FINISHED_REREAD_MS = 4000;

/** Whether a current freeze exists, for Write skill: null only where the deployment offers
 * no freeze. An unreadable record cannot complete the step. */
export function frozenEvidence(
  work: Pick<PageEvidence["work"], "reading" | "unavailable" | "freeze" | "relay">,
): boolean | null {
  if (!work.relay) return null;
  return !work.reading && !work.unavailable && work.freeze !== null;
}

/** Every arrival read a lab's workspace makes, `stepStates`'s evidence assembled from them, and
 * `read`: true once every one of those reads has settled, so nothing shows before its own
 * evidence is in. `workspaceFiles` is whether this deployment offers the workspace loaders. */
export function useStepEvidence(
  id: WeekId,
  authoring: boolean,
  workspaceFiles: boolean,
  page: PageEvidence,
) {
  const reportState = useLabReports(id, authoring, workspaceFiles);
  const receiptState = useLiveReceipt(id, workspaceFiles);
  // Finish can run in the terminal or another tab. Give this page's own Finish read time to
  // land, then check what it actually confirmed. A recent 404 does not establish a receipt.
  const finishedRun = page.live?.state === "finished" ? page.live.run_id : null;
  const { confirmed, reread } = receiptState;
  const confirmedRun = useRef<string | null>(null);
  useEffect(() => {
    confirmedRun.current = confirmed?.run_id ?? null;
  }, [confirmed]);
  useEffect(() => {
    if (!workspaceFiles || !finishedRun) return;
    const timer = window.setTimeout(() => {
      if (confirmedRun.current !== finishedRun) void reread();
    }, FINISHED_REREAD_MS);
    return () => window.clearTimeout(timer);
  }, [workspaceFiles, finishedRun, reread]);
  const loaded = useLoadedSkill(
    id,
    workspaceFiles,
    page.work.filesReadable ? (page.work.files["SKILL.md"]?.sha256 ?? null) : undefined,
  );
  const acknowledged = useStepAcknowledgements(id);
  const [live, setLive] = useState<{ report: ComparisonReport; running: boolean } | null>(null);
  const [comparisonRead, setComparisonRead] = useState(false);
  const onComparisonRead = useCallback(() => setComparisonRead(true), []);
  const onComparisonReport = useCallback(
    (report: ComparisonReport | null, running: boolean) =>
      setLive(report ? { report, running } : null),
    [],
  );
  const liveReport = live?.report.scenario === id ? live.report : null;
  const states: Record<StepId, StepState> = stepStates({
    acknowledged: impactSeen(
      acknowledged.impactRun,
      receiptState.currentRun,
      page.live?.state ?? null,
      workspaceFiles,
    ),
    skillLint: loaded.lintPassed,
    frozen: frozenEvidence(page.work),
    fastTracked: page.fastTrack?.tracked ?? false,
    comparison:
      comparisonDone(liveReport, live?.running ?? false, receiptState.currentRun) ||
      (page.fastTrack?.answered ?? false),
    gate: gateDone(reportState.reports, reportState.currentEvaluator),
    ...receiptEvidence(receiptState.confirmed, receiptState.currentRun, acknowledged.finishedRun),
  });
  const read =
    acknowledged.read &&
    !page.work.reading &&
    receiptState.settled &&
    comparisonRead &&
    loaded.settled &&
    (!authoring || (reportState.ready && reportState.evidenceRead));
  return {
    reportState,
    receiptState,
    loaded,
    acknowledged,
    liveReport,
    comparisonRunning: liveReport !== null && (live?.running ?? false),
    onComparisonReport,
    onComparisonRead,
    states,
    read,
  };
}
