import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import { clockText } from "./customer-incident";
import { captureReady } from "./lab-records";
import { isBusyRefusal } from "./relay-contract";
import { useLabAction } from "./use-lab-action";
import type { LabWork } from "./lab-work-context";
import type { WeekId } from "./week";

/** Where a freeze pressed before the incident's capture waits, with when it was pressed, for this
 * tab: a reload keeps it. */
const queuedKey = (lab: WeekId) => `agenteats-freeze-queued:${lab}`;

/** When a kept wait began: the press time this tab wrote, or `now` for a value without one (a tab
 * that queued before the time was kept). */
export function queuedSince(value: string | null, now: number): number | null {
  if (value === null) return null;
  // Only the ISO time this module writes: `Date.parse("1")` reads as the year 2001.
  const at = /^\d{4}-\d{2}-\d{2}T/.test(value) ? Date.parse(value) : Number.NaN;
  return Number.isFinite(at) ? at : now;
}

/** The wait as the form shows it beside its reason (the maintainer's decision of 1 November 2026:
 * a newcomer met a grey button with no time and could not tell it was still waiting). */
export function freezeWaitLine(since: number, now: number): string {
  return `Waiting ${clockText((now - since) / 1000)} for the capture.`;
}

function readQueued(lab: WeekId): number | null {
  try {
    return queuedSince(sessionStorage.getItem(queuedKey(lab)), Date.now());
  } catch {
    return null;
  }
}

function writeQueued(lab: WeekId, since: number | null) {
  try {
    if (since !== null) sessionStorage.setItem(queuedKey(lab), new Date(since).toISOString());
    else sessionStorage.removeItem(queuedKey(lab));
  } catch {
    /* Without storage the wait holds for this visit only. */
  }
}

/** The lab's freeze action and the freeze waiting for the capture. */
export type PendingFreeze = {
  freeze: ReturnType<typeof useLabAction>;
  queued: boolean;
  /** When the waiting freeze was pressed, or null when none waits. */
  queuedAt: number | null;
  /** Holds a freeze until the capture lands; the form has already saved. */
  queue: () => void;
};

/** How long a refused or lost freeze waits before it is sent again. */
export const FREEZE_RETRY_MS = 3000;
/** How many times a refused freeze is sent again before the press is given back. */
export const FREEZE_RETRY_LIMIT = 100;

/** What a queued freeze does next, from what the lab page knows. `accepted` means the relay has
 * taken a freeze sent for this queue (the action holds a job it did not hold when the queue
 * began); `refused` says how the last send was refused: `busy`, the 409 a command holding the
 * lab's files gives (the capture itself, a save), which forgets the request and is worth sending
 * again, or `other`, a refusal that lasts (the run changed, the files are off), which gives the
 * press back at once with its reason; `canRetry` means the answer was lost and the same request
 * can be sent again. */
export type FreezeStep = "hold" | "send" | "send-again" | "retry" | "done" | "give-up";

export function freezeStep(state: {
  queued: boolean;
  captured: boolean;
  running: boolean;
  accepted: boolean;
  canRetry: boolean;
  refused: "busy" | "other" | false;
  attempts: number;
}): FreezeStep {
  if (!state.queued) return "hold";
  if (state.accepted) return "done";
  if (!state.captured || state.running) return "hold";
  if (state.canRetry) return "retry";
  if (state.refused === "other") return "give-up";
  if (state.refused === "busy")
    return state.attempts < FREEZE_RETRY_LIMIT ? "send-again" : "give-up";
  return "send";
}

/** Runs the queued freeze once the capture lands. It lives with the lab page, not the Write skill
 * card, so a participant who has moved on to Evaluate still gets the freeze: the records are read
 * at the page level and this effect sends `loop-freeze` for a queued press until the relay accepts
 * it. A send the relay refuses (on the second 1 November 2026 test event the capture itself still
 * held the lab's files when the queued freeze reached the backend, 409, twice) is sent again after
 * `FREEZE_RETRY_MS`, as a new request, at most `FREEZE_RETRY_LIMIT` times, while any other refusal
 * gives the press back at once with its reason; a lost answer is sent again with the same request
 * ID. The queue clears only once a freeze is accepted or given back, so a press never goes
 * silent. */
export function usePendingFreeze(lab: WeekId, work: LabWork): PendingFreeze {
  const refresh = work.refresh;
  const freeze = useLabAction(lab, "loop-freeze", () => refresh());
  const captured = captureReady(work.learning);
  const [queuedAt, setQueuedAt] = useState<number | null>(null);
  useEffect(() => setQueuedAt(readQueued(lab)), [lab]);
  const queued = queuedAt !== null;
  const jobId = freeze.job?.request_id ?? null;
  // The job the action held when the queue began; a different one is the queue's own freeze.
  const jobBefore = useRef<string | null>(null);
  const jobNow = useRef<string | null>(null);
  jobNow.current = jobId;
  const attempts = useRef(0);
  // The action's functions are new on every render; refs keep the effect's timers from resetting.
  const send = useRef(freeze.run);
  send.current = freeze.run;
  const resend = useRef(freeze.retry);
  resend.current = freeze.retry;
  const { running, canRetry, error } = freeze;
  useEffect(() => {
    const step = freezeStep({
      queued,
      captured,
      running,
      accepted: jobId !== null && jobId !== jobBefore.current,
      canRetry,
      refused: error === null ? false : isBusyRefusal(error) ? "busy" : "other",
      attempts: attempts.current,
    });
    if (step === "done" || step === "give-up") {
      setQueuedAt(null);
      writeQueued(lab, null);
      attempts.current = 0;
      return;
    }
    if (step === "send") {
      send.current(null);
      return;
    }
    if (step === "retry") {
      const timer = window.setTimeout(() => resend.current(), FREEZE_RETRY_MS);
      return () => window.clearTimeout(timer);
    }
    if (step === "send-again") {
      const timer = window.setTimeout(() => {
        attempts.current += 1;
        send.current(null);
      }, FREEZE_RETRY_MS);
      return () => window.clearTimeout(timer);
    }
  }, [queued, captured, running, jobId, canRetry, error, lab]);
  const queue = useCallback(() => {
    const now = Date.now();
    jobBefore.current = jobNow.current;
    attempts.current = 0;
    setQueuedAt(now);
    writeQueued(lab, now);
  }, [lab]);
  return { freeze, queued, queuedAt, queue };
}

export const PendingFreezeContext = createContext<PendingFreeze | null>(null);

export function usePendingFreezeContext(): PendingFreeze {
  const pending = useContext(PendingFreezeContext);
  if (!pending) throw new Error("usePendingFreezeContext needs LabContexts around it.");
  return pending;
}
