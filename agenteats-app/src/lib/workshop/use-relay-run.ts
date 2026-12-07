import { useEffect, useRef, useState } from "react";
import { AUTO_RETRY_MS, autoBusyStep, resendStep, shownRefusal } from "./auto-retry";
import { resultLine } from "./action-results";
import { afterRepair } from "./do-next";
import { useGuidedEtaKnown } from "./guided-context";
import { jobForRun, RETRY_REASON, runDisabled } from "./lab-action-job";
import type { CustomerCheckout, LabJob } from "./lab-actions";
import { commandArgv, type LabCard } from "./lab-cards";
import { newest, recordForRun } from "./lab-records";
import { useLabWork } from "./lab-work-context";
import { useCardGate } from "./card-gate";
import { useLabAction } from "./use-lab-action";
import type { WeekId } from "./week";

const RELAY_ABSENT =
  "Buttons need your signed-in workshop host. Run the command in Behind the scenes from Code Editor.";

type RelayRunInput = {
  lab: WeekId;
  card: LabCard;
  expectedRun: string | null;
  blocked: string | null;
  checkout?: CustomerCheckout | null;
  params?: () => Record<string, string> | null;
  onSettled?: (job: LabJob) => void;
  auto?: string | null;
  /** Whether `auto` may fire now. */
  autoAllowed: boolean;
  beforeRun?: () => Promise<boolean>;
};

/** A relay card's run: its action, the result line from the command's own record, why it cannot
 * run now, and `go`. `auto` runs it by itself, once for each new key, while `autoAllowed` and it
 * can run. An automatic run the lab refuses only because another command holds it (the capture
 * meeting the order Start incident tried again, which still held the lab) is sent again after
 * `AUTO_RETRY_MS`, bounded; meanwhile the action reads as running with no error, and after the
 * limit or on any other refusal it shows the refusal. The wait ends early only when the relay is
 * gone or `auto` is no longer the key that fired (`resendStep`); the card's `blocked` text and
 * `autoAllowed` are not consulted after the first send. The participant's own press is never
 * sent again. Held by a component that stays mounted, it keeps a running command across the folds
 * of the card that shows it. */
export function useRelayRun({
  lab,
  card,
  expectedRun,
  blocked,
  checkout = null,
  params,
  onSettled,
  auto = null,
  autoAllowed,
  beforeRun,
}: RelayRunInput) {
  const work = useLabWork();
  const eta = useGuidedEtaKnown();
  const raw = useLabAction(lab, card.action ?? "", (job) => {
    work.settle(job);
    work.refresh();
    onSettled?.(job);
  });
  const [armed, setArmed] = useState(false);
  const [tries, setTries] = useState(0);
  const [superseded, setSuperseded] = useState<string | null>(null);
  const busyStep = autoBusyStep({
    armed,
    error: raw.error,
    running: raw.running,
    canRetry: raw.canRetry,
    tries,
  });
  const waiting = busyStep === "wait";
  const action = waiting
    ? { ...raw, running: true, error: null }
    : { ...raw, error: shownRefusal(raw.error, superseded) };
  const job = jobForRun(card.action ?? "", action.job, expectedRun);
  const counts = work.learning?.records.calibrate?.counts;
  const result = resultLine(lab, card, {
    job,
    record: afterRepair(
      lab,
      card,
      work.journal,
      newest(job?.result, recordForRun(work.journal, commandArgv(card), expectedRun)),
      eta,
    ),
    checkout,
    orders: work.orders,
    calibration: counts ? { agreed: counts.agreed, examples: counts.examples } : null,
  });
  const gate = useCardGate();
  const reason = !work.relay
    ? RELAY_ABSENT
    : action.canRetry
      ? RETRY_REASON
      : action.running
        ? null
        : (gate ?? blocked);
  const disabled = runDisabled({
    reason,
    running: action.running,
    retryPending: action.canRetry,
  });
  const send = () => {
    const values = params ? params() : {};
    if (values === null) return;
    // The mark goes as the command is sent, not before a save that comes first, so the refusal
    // it hid does not show again while that save runs.
    const run = () => {
      setSuperseded(null);
      action.run(expectedRun, values);
    };
    if (!beforeRun) return run();
    void beforeRun().then((proceed) => {
      if (proceed) run();
    });
  };
  const go = () => {
    setArmed(false);
    send();
  };
  const sendNow = useRef(send);
  sendNow.current = send;
  const relayNow = useRef(work.relay);
  relayNow.current = work.relay;
  const autoNow = useRef(auto);
  autoNow.current = auto;
  const errorNow = useRef(raw.error);
  errorNow.current = raw.error;
  const autoRan = useRef<string | null>(null);
  useEffect(() => {
    if (!auto || auto === autoRan.current || !autoAllowed || disabled) return;
    autoRan.current = auto;
    setArmed(true);
    setTries(0);
    sendNow.current();
  }, [auto, autoAllowed, disabled]);
  useEffect(() => {
    if (busyStep === "give-up") setArmed(false);
    if (busyStep !== "wait") return;
    const timer = window.setTimeout(() => {
      const step = resendStep({
        relay: relayNow.current,
        fired: autoRan.current,
        current: autoNow.current,
      });
      if (step === "stop") {
        setSuperseded(errorNow.current);
        return setArmed(false);
      }
      setTries((count) => count + 1);
      sendNow.current();
    }, AUTO_RETRY_MS);
    return () => window.clearTimeout(timer);
  }, [busyStep, tries]);
  return { action, job, result, reason, disabled, go };
}
