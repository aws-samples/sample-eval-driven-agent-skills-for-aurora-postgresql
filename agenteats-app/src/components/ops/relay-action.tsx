import { useId, useState, type ReactNode } from "react";
import { RotateCcw } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import type { ResultLine } from "@/lib/workshop/action-results";
import type { CustomerCheckout, LabJob } from "@/lib/workshop/lab-actions";
import { stepOf, type LabCard } from "@/lib/workshop/lab-cards";
import { useGuidedView } from "@/lib/workshop/guided-context";
import { typicalWait } from "@/lib/workshop/wait-time";
import { useStepFilesMissing } from "@/lib/workshop/files-missing";
import { useRelayRun } from "@/lib/workshop/use-relay-run";
import type { WeekId } from "@/lib/workshop/week";
import { CardResult } from "./action-card";
import { LiveSay } from "./live-say";
import { commandClock } from "@/lib/workshop/live-rows";
import { ConfirmPanel, type Confirmation } from "./confirm-panel";
import { ACTION, PRIMARY } from "./control-styles";

/** A relay card's Do slot: one outlined button that runs the card's registered action, its
 * reason beside it when it cannot run now, the in-page confirmation for a hard-to-undo action,
 * the result line from the command's own record, and Retry same request after a lost answer.
 * While a retry waits the run button is disabled: a new press would be a second request, and an
 * ambiguous outcome is never run again as a new one. `expectedRun` is the live run the
 * participant sees; only a live action sends it. `params` returns the decision's parameters, or
 * null while its form is not ready. `auto` runs the card by itself, once for each new key, while
 * it is the open task's current step and can run: the button stays for a retry. `beforeRun`
 * lets a card settle something the action reads before it starts. */
export function RelayAction({
  lab,
  card,
  expectedRun,
  blocked,
  checkout = null,
  params,
  confirm,
  onSettled,
  auto = null,
  beforeRun,
  filled = false,
  afterResult,
  hideDoneResult = false,
}: {
  lab: WeekId;
  card: LabCard;
  expectedRun: string | null;
  blocked: string | null;
  checkout?: CustomerCheckout | null;
  params?: () => Record<string, string> | null;
  confirm?: Confirmation;
  onSettled?: (job: LabJob) => void;
  auto?: string | null;
  /** Runs first when the button is pressed (or `auto` fires), such as saving a draft the action
   * reads; the action starts only when it answers true. */
  beforeRun?: () => Promise<boolean>;
  /** The button is the view's one filled action whenever it can run, such as inside a dialog. */
  filled?: boolean;
  /** What to show under the result line, such as the way out of a refusal. */
  afterResult?: (result: ResultLine | null) => ReactNode;
  hideDoneResult?: boolean;
}) {
  const [confirming, setConfirming] = useState(false);
  const view = useGuidedView(card.id);
  const filesMissing = useStepFilesMissing(stepOf(card));
  const reasonId = useId();
  const { action, result, reason, disabled, go } = useRelayRun({
    lab,
    card,
    expectedRun,
    blocked,
    checkout,
    params,
    onSettled,
    auto,
    autoAllowed: view === "current",
    beforeRun,
  });
  const press = () => {
    setConfirming(false);
    go();
  };
  return (
    <div>
      <LiveSay
        card={card.id}
        source="run"
        text={action.running && typicalWait(lab, card.action ?? "") ? "Running" : null}
        clock={
          action.running
            ? commandClock(lab, card.action ?? "", result?.wait?.startedAt ?? null)
            : null
        }
      />
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <button
          type="button"
          data-card-run={card.id}
          className={
            (filled || view === "current") && !action.running && !disabled && !filesMissing
              ? PRIMARY
              : ACTION
          }
          disabled={disabled}
          aria-busy={action.running || undefined}
          aria-describedby={reason ? reasonId : undefined}
          aria-expanded={confirm ? confirming : undefined}
          onClick={() => (confirm ? setConfirming(true) : press())}
        >
          {action.running ? "Running…" : card.button}
        </button>
        {reason ? (
          <p id={reasonId} data-card-reason className="text-xs text-ink-3">
            {reason}
          </p>
        ) : null}
      </div>
      {confirm && confirming && !disabled ? (
        <ConfirmPanel {...confirm} onConfirm={press} onCancel={() => setConfirming(false)} />
      ) : null}
      <CardResult result={hideDoneResult && result?.outcome === "done" ? null : result} />
      {afterResult?.(result)}
      {action.error ? (
        <p role="alert" className={`mt-2 text-sm ${TONE.fail.text}`}>
          {action.error}
        </p>
      ) : null}
      {action.canRetry ? (
        <button type="button" className={`${ACTION} mt-2`} onClick={action.retry}>
          <RotateCcw size={16} aria-hidden="true" /> Retry same request
        </button>
      ) : null}
    </div>
  );
}
