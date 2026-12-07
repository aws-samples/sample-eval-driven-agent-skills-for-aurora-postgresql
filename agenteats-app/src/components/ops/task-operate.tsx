import { useState } from "react";
import { shownAdvanced, useGuidedEta, useGuidedPlan } from "@/lib/workshop/guided-context";
import { finishNote, submitFirstNote } from "@/lib/workshop/finish-freeze";
import { useOpenStep } from "@/lib/workshop/use-open-step";
import { loadCustomerIncident } from "@/lib/workshop/customer-incident";
import { rowRunId } from "@/lib/workshop/action-results";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { comparisonHold, type RunHold } from "@/lib/workshop/do-next";
import type { CustomerCheckout, LabJob } from "@/lib/workshop/lab-actions";
import { runBlock } from "@/lib/workshop/lab-action-job";
import { OPERATE_CONFIRM } from "@/lib/workshop/lab-confirmations";
import { taskCards, type LabCard } from "@/lib/workshop/lab-cards";
import { LAB_CLI, type LabFlow } from "@/lib/workshop/lab-flow";
import type { CustomerIncident } from "@/lib/workshop/customer-incident";
import type { LiveRunView } from "@/lib/workshop/live-run";
import type { useLiveReceipt } from "@/lib/workshop/use-live-receipt";
import { cliLab, type WeekId } from "@/lib/workshop/week";
import { ActionCard } from "./action-card";
import { CommandList, LabFile } from "./lab-flow";
import {
  LiveReceiptPanel,
  ReceiptFileImport,
  ReceiptStatus,
  RecoveryNotProven,
} from "./live-receipt-panel";
import { LiveRunNote } from "./live-run-note";
import { PolicyDenials } from "./policy-denials";
import { ACTION } from "./control-styles";
import { RelayAction } from "./relay-action";
import { RepairOrder } from "./repair-order";
import type { MechanismView } from "@/lib/workshop/mechanism";
import { useBacklog } from "@/lib/workshop/use-backlog";
import { AboutTask, StepPanel } from "./step-panel";

/** Under Finish: the way out of a freeze refusal, or, before it is pressed, why it will refuse.
 * Both end at Prove recovery, where Submit freezes the evaluator.py that is saved now. */
function FinishWayOut({ lab, note }: { lab: WeekId; note: string | null }) {
  const openStep = useOpenStep(lab);
  if (!note) return null;
  return (
    <div data-finish-submit-again className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
      <p className="max-w-[60ch] text-sm text-ink-2">{note}</p>
      <a
        href={`/lab/${lab}?step=prove`}
        className={ACTION}
        onClick={(event) => openStep("prove", event)}
      >
        Go to Submit in 4 Prove recovery
      </a>
    </div>
  );
}

/** The actions whose result line reads the run's newest test order. */
const ORDERS = new Set(["live-checkout", "live-restart"]);

/** The live-lane reference: the operation guide and every verb, folded. */
function OperateReference({ flow }: { flow: LabFlow }) {
  const ops = flow.operations;
  if (!ops) return null;
  return (
    <>
      <div data-operate-file>
        <LabFile path={ops.doc} label="Follow the live operation guide" />
      </div>
      {ops.verbs.length > 0 && (
        <CommandList summary="Full live-lane reference">
          <p className="mb-2 max-w-[72ch] text-sm leading-relaxed text-ink-2">
            These controls operate your isolated experiment on the event&apos;s Aurora. The
            storefront order remains separate from this live run.
          </p>
          <p data-operate-verbs className="break-words text-sm text-ink-2">
            Commands, prefixed with <code>{LAB_CLI}</code>:{" "}
            {ops.verbs.map((verb, index) => (
              <span key={verb}>
                {index > 0 && ", "}
                <code className="whitespace-nowrap">
                  live {cliLab(flow.lab)} {verb}
                </code>
              </span>
            ))}
          </p>
        </CommandList>
      )}
    </>
  );
}

/** Step 5: Operate as its cards. Each repair runs the lab's own live control on the run the
 * participant compared, and waits with the reason while that comparison runs; Finish and
 * reconcile writes the receipt, which appears by itself. */
export function OperateStep({
  id,
  open,
  flow,
  receiptState,
  live,
  observed,
  comparisonRunning,
  agentHeld,
  submitted,
  canConfirm,
  reading,
  mechanism,
  onObserved,
}: {
  id: WeekId;
  open: boolean;
  flow: LabFlow | undefined;
  receiptState: ReturnType<typeof useLiveReceipt>;
  live: LiveRunView;
  observed: CustomerIncident | null;
  comparisonRunning: boolean;
  /** Fast track's one run of the agent is still investigating (`FastTrack.agentHeld`). */
  agentHeld: boolean;
  /** The saved evaluator.py has a passing Submit (the Prove recovery step is done). */
  submitted: boolean;
  /** The host reads the participant's files, so `submitted` is evidence rather than unknown. */
  canConfirm: boolean;
  reading: boolean;
  /** How it breaks as last read, which Operate's left panel shows; Sunday's backlog is in it. */
  mechanism: MechanismView;
  /** Hands a fresh read of the run's orders to the lab, so the cards judge the order this task
   * just placed (Sunday's needs its kitchen tickets), not the one Customer impact last read. */
  onObserved: (data: CustomerIncident | null) => void;
}) {
  const [held, setHeld] = useState<{ runId: string | null; order: CustomerCheckout | null }>({
    runId: null,
    order: null,
  });
  const work = useLabWork();
  const backlog = useBacklog(mechanism);
  const run = live.state === "ok" ? live.status : null;
  const hold: RunHold | null = comparisonRunning
    ? "comparison"
    : agentHeld
      ? "fast-track-agent"
      : null;
  const rowRun = rowRunId(live, work.journal);
  const order = held.runId !== null && held.runId === run?.run_id ? held.order : null;
  const settled = (card: LabCard) => (job: LabJob) => {
    if (card.action === "live-finish" && job.status === "completed") void receiptState.refresh();
    if (card.action && ORDERS.has(card.action)) {
      const runId = run?.run_id ?? null;
      void loadCustomerIncident(id).then((data) => {
        setHeld({ runId, order: data?.checkout ?? null });
        if (data) onObserved(data);
      });
    }
  };
  // Finish's own result: the receipt it writes, which appears here by itself, and what it says.
  const receipt = (
    <>
      <ReceiptStatus state={receiptState} />
      {receiptState.confirmed && !receiptState.confirmed.recovered && (
        <RecoveryNotProven receipt={receiptState.confirmed} />
      )}
      <LiveReceiptPanel
        receipt={receiptState.receipt}
        earlierRun={receiptState.earlier}
        unconfirmed={receiptState.unconfirmed !== null}
        onRemove={receiptState.remove}
      />
    </>
  );
  const cardFor = (card: LabCard) => (
    <ActionCard key={card.id} card={card} runId={rowRun}>
      {card.action ? (
        <>
          <RelayAction
            lab={id}
            card={card}
            expectedRun={run?.run_id ?? null}
            blocked={runBlock(card.action, run) ?? comparisonHold(card.action, hold)}
            checkout={order ?? observed?.checkout ?? null}
            confirm={OPERATE_CONFIRM[card.id]}
            onSettled={settled(card)}
            afterResult={
              card.action === "live-finish"
                ? (result) => (
                    <FinishWayOut
                      lab={id}
                      note={finishNote(
                        result?.text,
                        submitFirstNote({ canConfirm, reading, submitted }),
                      )}
                    />
                  )
                : undefined
            }
          />
          <LiveRunNote view={live} className="mt-3" />
          {card.action === "live-finish" ? receipt : null}
        </>
      ) : null}
    </ActionCard>
  );
  const plan = useGuidedPlan();
  const advanced = shownAdvanced(plan, taskCards(id, "operate", "advanced"));
  const eta = useGuidedEta();
  const advancedCards = advanced.length ? (
    <div className="mt-6" data-advanced-track="operate">
      <p className="text-xs font-semibold text-ink-2">Advanced track</p>
      {advanced.map(cardFor)}
    </div>
  ) : null;
  return (
    <StepPanel
      id="operate"
      open={open}
      heading="Operate"
      deeper={
        flow ? (
          <>
            <AboutTask text="Apply the repair to the same live run the agent investigated, once its comparison or Fast track investigation has finished and your frozen recovery check has passed its new cases. Finish and reconcile writes the receipt that says whether the repair worked." />
            <OperateReference flow={flow} />
            {id === "friday" ? <PolicyDenials /> : null}
            <ReceiptFileImport state={receiptState} />
          </>
        ) : null
      }
    >
      {flow ? (
        <>
          {/* The step to take comes first; the whole repair order, with where each step stands,
              follows it. */}
          {eta ? (
            <p data-eta-run className="mt-2 max-w-[65ch] text-sm leading-relaxed text-ink-2">
              This run&apos;s blocker is the ETA recompute, not the payout job, so the payout
              job&apos;s refusal and checkpoint do not apply. Contain checkouts is optional. Then:
              Terminate the ETA recompute, Try order again, Finish and reconcile.
            </p>
          ) : null}
          {eta ? advancedCards : null}
          {taskCards(id, "operate").map(cardFor)}
          <RepairOrder lab={id} runId={run?.run_id ?? null} backlog={backlog} />
          {eta ? null : advancedCards}
        </>
      ) : null}
    </StepPanel>
  );
}
