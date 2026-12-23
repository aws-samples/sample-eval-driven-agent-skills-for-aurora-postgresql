import { useCallback, type ReactNode } from "react";
import { shownAdvanced, useGuidedPlan } from "@/lib/workshop/guided-context";
import { TONE } from "@/lib/status-tone";
import { captured } from "@/lib/workshop/do-next";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { retryRow, rowRunId } from "@/lib/workshop/action-results";
import { useRelayRun } from "@/lib/workshop/use-relay-run";
import {
  IMPACT_CARD_IDS,
  impactDoneLine,
  incidentStage,
  participantOrder,
  type CustomerIncident,
} from "@/lib/workshop/customer-incident";
import { ADVANCED_CONFIRM } from "@/lib/workshop/lab-confirmations";
import { runBlock } from "@/lib/workshop/lab-action-job";
import type { JournalRecord } from "@/lib/workshop/lab-actions";
import { cardById, commandArgv, taskCards } from "@/lib/workshop/lab-cards";
import { latestRecord } from "@/lib/workshop/lab-records";
import { personById } from "@/lib/workshop/people";
import { IMPACT_HELP } from "@/lib/workshop/step-help";
import { leadCustomerOf, WEEK, type WeekId } from "@/lib/workshop/week";
import type { LiveReceipt } from "@/lib/workshop/live-receipt";
import type { LiveRunView } from "@/lib/workshop/live-run";
import { observedHeadline, symptomSeen } from "@/lib/workshop/map-observed";
import { ActionCard, CardResult } from "./action-card";
import { ACTION } from "./control-styles";
import { CustomerIncidentControls, type CommandRunning } from "./customer-incident";
import { EngineeringReading } from "./incident-reading";
import { LiveSay } from "./live-say";
import { RelayAction } from "./relay-action";
import { StepHelp } from "./step-help";
import { StepPanel } from "./step-panel";
import { WhatChangedCard } from "./what-changed-card";

type CaptureRun = ReturnType<typeof useRelayRun>;
type CaptureStanding = {
  state: "running" | "saved" | "unfinished";
  /** Why an unfinished capture did not finish. */
  why: string;
};

/** Where the automatic capture stands for this run's failed order: running, saved, or not
 * finished (refused, lost, failed, or a record of it that did not complete). `attempt` is the
 * journal's newest capture record made after that order, so an earlier run's never counts. */
function captureStanding(
  run: CaptureRun,
  saved: boolean,
  attempt: JournalRecord | null,
): CaptureStanding | null {
  if (run.action.running) return { state: "running", why: "" };
  if (saved) return { state: "saved", why: "" };
  const job = run.job;
  const stopped = job && job.status !== "completed" && job.status !== "running" ? job : null;
  if (
    !run.action.error &&
    !run.action.canRetry &&
    !stopped &&
    !(attempt && attempt.outcome !== "done")
  )
    return null;
  const why =
    run.action.error ??
    stopped?.reason ??
    stopped?.message ??
    attempt?.stop ??
    "Nothing was saved.";
  return { state: "unfinished", why };
}

/** The capture, under Start incident's row: that it runs for the participant, or why it did not
 * finish. A saved capture (its file is in the run journal) shows nothing. */
function CaptureStatus({ standing }: { standing: CaptureStanding | null }) {
  // A saved capture needs nothing from the participant, so it says nothing. A running one says so
  // on Start incident's own row (`LiveSay`), which keeps that row one line high, so the bar below
  // it holds still when the capture ends.
  if (!standing || standing.state !== "unfinished") return null;
  return (
    <div className="mt-2 px-1" data-capture-status={standing.state}>
      <p className="text-sm font-semibold">The capture did not finish.</p>
      <p className={`mt-1 text-sm ${TONE.warn.text}`}>
        {standing.why} Select Capture this incident below to run it again.
      </p>
    </div>
  );
}

/** The fallback row: Capture this incident, to run again when the automatic capture did not
 * finish. */
function CaptureAgain({ run }: { run: CaptureRun }) {
  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <button
          type="button"
          data-card-run="capture"
          className={ACTION}
          disabled={run.disabled}
          aria-busy={run.action.running || undefined}
          onClick={run.go}
        >
          {run.action.running ? "Running…" : "Capture this incident"}
        </button>
        {run.reason ? (
          <p data-card-reason className="text-xs text-ink-3">
            {run.reason}
          </p>
        ) : null}
      </div>
      <CardResult result={run.result} />
      {run.action.error ? (
        <p role="alert" className={`mt-2 text-sm ${TONE.fail.text}`}>
          {run.action.error}
        </p>
      ) : null}
      {run.action.canRetry ? (
        <button type="button" className={`${ACTION} mt-2`} onClick={run.action.retry}>
          Retry same request
        </button>
      ) : null}
    </div>
  );
}

/** Step 1: Customer impact, one step at a time: the three controls each in its card (Start
 * traffic, Place order, Start incident, which then tries the order again and captures it by
 * itself), then the advanced track as optional rows. Capture this incident is a row of its own
 * only when the automatic capture did not finish. Go deeper holds the incident in engineering
 * terms. The heading names the lead customer and what this run has observed of them, as the
 * map's Your run does; the scenario's own headline stays in the Scenario card. */
export function ImpactStep({
  id,
  open,
  enabled,
  observed,
  liveRun,
  receipt,
  onRunning,
  onObserved,
}: {
  id: WeekId;
  open: boolean;
  enabled: boolean;
  /** The run and its test orders, as Customer impact last read them. */
  observed: CustomerIncident | null;
  liveRun: LiveRunView;
  /** The receipt confirmed as the current run's, if any. */
  receipt: LiveReceipt | null;
  onRunning: (command: CommandRunning | null) => void;
  onObserved: (data: CustomerIncident | null) => void;
}) {
  const leadId = leadCustomerOf(id).person_id;
  const lead = personById(leadId)!;
  const scene = WEEK.find((item) => item.id === id)!.map_scene;
  const now = observedHeadline(scene, id, { live: liveRun, incident: observed, receipt }, leadId);
  const live = observed?.live ?? null;
  const work = useLabWork();
  // The run the finished cards' rows read their records of: the incident's own once it is
  // read, and until then the one Operate's rows use, so a slow read blanks neither task's rows.
  const rowRun = observed ? (live?.run_id ?? null) : rowRunId(liveRun, work.journal);
  const capture = cardById(id, "capture");
  const failedOrder = observed ? participantOrder(observed, id, "during") : undefined;
  const stage = observed ? incidentStage(observed, id) : null;
  const saved = captured(work.learning, live?.started_at ?? null);
  // The capture runs by itself once the order tried again confirms the symptom. It lives here,
  // not in a card, so a card folding never loses a capture that is running.
  const run = useRelayRun({
    lab: id,
    card: capture,
    expectedRun: null,
    blocked:
      runBlock("loop-capture", live) ??
      (work.reading
        ? "Reading your records…"
        : saved
          ? "This run is already captured."
          : failedOrder
            ? null
            : "Start incident first: the capture needs the failed order that follows it."),
    auto: saved ? null : (failedOrder?.order_id ?? null),
    autoAllowed: !saved,
  });
  const attempt =
    failedOrder === undefined
      ? null
      : latestRecord(
          work.journal.filter(
            (item) => Date.parse(item.started_at) >= Date.parse(failedOrder.observed_at),
          ),
          commandArgv(capture),
        );
  const standing = captureStanding(run, saved, attempt);
  const frame = useCallback(
    (index: number, content: ReactNode) => (
      <ActionCard
        card={cardById(id, IMPACT_CARD_IDS[index])}
        after={
          index === 2 ? (
            <>
              <LiveSay
                card="start-incident"
                source="capture"
                text={
                  standing?.state === "running"
                    ? "Capturing this incident for your evaluation"
                    : null
                }
              />
              <CaptureStatus standing={standing} />
            </>
          ) : undefined
        }
        doneLine={
          IMPACT_CARD_IDS[index] === "try-order-again"
            ? retryRow(id, failedOrder)
            : impactDoneLine(id, IMPACT_CARD_IDS[index], stage)
        }
      >
        {content}
      </ActionCard>
    ),
    [id, standing, stage, failedOrder],
  );
  const plan = useGuidedPlan();
  const advanced = shownAdvanced(plan, taskCards(id, "impact", "advanced"));
  return (
    <StepPanel
      id="impact"
      open={open}
      heading={
        <>
          <span className="sr-only">Customer impact: </span>
          {lead.name}: <span data-impact-observed>{now}</span>
        </>
      }
      deeper={<EngineeringReading id={id} />}
      // It explains the mechanism, so it waits for the participant's own order to show the symptom,
      // after Predict first. It follows the bar, so appearing moves nothing.
      after={
        symptomSeen(id, { live: liveRun, incident: observed, receipt }) ? (
          <StepHelp topics={IMPACT_HELP[id]} />
        ) : undefined
      }
    >
      <WhatChangedCard lab={id} />
      <CustomerIncidentControls
        lab={id}
        enabled={enabled}
        active={open}
        frame={frame}
        afterSteps={
          <ActionCard
            card={capture}
            runId={rowRun}
            view={standing?.state === "unfinished" ? "optional" : "hidden"}
          >
            <CaptureAgain run={run} />
          </ActionCard>
        }
        onRunning={onRunning}
        onObserved={onObserved}
      />
      {advanced.length ? (
        <div className="mt-6" data-advanced-track="impact">
          <p className="text-xs font-semibold text-ink-2">Advanced track</p>
          {advanced.map((card) => (
            <ActionCard key={card.id} card={card} runId={rowRun}>
              <RelayAction
                lab={id}
                card={card}
                expectedRun={live?.run_id ?? null}
                blocked={runBlock(card.action!, live)}
                confirm={ADVANCED_CONFIRM[card.id]}
              />
            </ActionCard>
          ))}
        </div>
      ) : null}
    </StepPanel>
  );
}
