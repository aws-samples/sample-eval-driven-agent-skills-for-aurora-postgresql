import { useCallback, useEffect, useRef, useState } from "react";
import { postLabAction, type LabJob } from "./lab-actions";
import {
  bindsRun,
  forgetRequest,
  jobPollMs,
  loadJob,
  mayStart,
  nextStall,
  recallRequest,
  rememberRequest,
  sentJob,
  STALL_LIMIT,
  STALLED,
  type JobView,
} from "./lab-action-job";
import { createPoller } from "./live-run-poller";
import type { WeekId } from "./week";

type Request = { id: string; run: string | null; params: Record<string, string> };

function storage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

/** One relay action from a card: a stable request ID per press, the job read every two
 * seconds through one bounded `setTimeout` chain while it runs, and `onSettled` once it ends.
 * A lost answer is never sent again on its own; Retry sends the same request ID, which the
 * relay never runs twice. `run` does nothing while `canRetry` is true (it would mint a second
 * request ID), so a card must offer Retry then and disable its run button. A running request
 * is kept in this browser until it settles, so a reload finds its job again: the card reads
 * Running and `onSettled` still follows, where a lost job would leave Finish's receipt unread. */
export function useLabAction(lab: WeekId, action: string, onSettled?: (job: LabJob) => void) {
  const [job, setJob] = useState<LabJob | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState(false);
  const pending = useRef<Request | null>(null);
  const last = useRef<Request | null>(null);
  /** A kept request whose first read after a reload failed: read on like a running one. */
  const [recalled, setRecalled] = useState<string | null>(null);
  const settled = useRef(onSettled);
  settled.current = onSettled;
  useEffect(() => {
    setJob(null);
    setError(null);
    setRecalled(null);
    pending.current = null;
    last.current = null;
    const store = storage();
    const kept = store ? recallRequest(store, lab, action) : null;
    if (!store || !kept) return;
    let gone = false;
    last.current = kept;
    void loadJob(lab, kept.id).then((view) => {
      if (gone) return;
      if (view.state !== "ok") return setRecalled(kept.id);
      setJob(view.job);
      if (view.job.status === "running") return;
      forgetRequest(store, lab, action);
      settled.current?.(view.job);
    });
    return () => {
      gone = true;
    };
  }, [lab, action]);
  const requestId = job ? (job.status === "running" ? job.request_id : null) : recalled;
  useEffect(() => {
    if (!requestId) return;
    let ended = false;
    let stall = 0;
    const began = Date.now();
    const chain = createPoller<JobView>(
      {
        load: () => loadJob(lab, requestId),
        onView: (view) => {
          if (ended) return;
          stall = nextStall(stall, view);
          // A kept request never read since the reload may be long gone: stop asking for it, and
          // leave the card free rather than stalled on a job it never showed.
          if (recalled === requestId && view.state !== "ok") {
            if (stall >= STALL_LIMIT) setRecalled(null);
            return;
          }
          if (stall >= STALL_LIMIT && last.current) {
            pending.current = last.current;
            setError(STALLED);
          }
          if (view.state !== "ok") return;
          if (pending.current && stall === 0) {
            pending.current = null;
            setError(null);
          }
          setRecalled(null);
          setJob(view.job);
          if (view.job.status === "running") return;
          ended = true;
          chain.stop();
          const store = storage();
          if (store) forgetRequest(store, lab, action);
          settled.current?.(view.job);
        },
        visible: () => document.visibilityState === "visible",
        schedule: (run, ms) => window.setTimeout(run, ms),
        cancel: (handle) => window.clearTimeout(handle as number | undefined),
      },
      () => jobPollMs(Date.now() - began),
    );
    chain.start();
    return () => chain.stop();
  }, [lab, action, requestId, recalled]);
  const send = useCallback(
    async (request: Request) => {
      last.current = request;
      setRecalled(null);
      setSending(true);
      setError(null);
      const response = await postLabAction(lab, action, request.run, request.id, request.params);
      const sent = sentJob(response, request.id, action);
      if (sent.job) {
        pending.current = null;
        setJob(sent.job);
        const store = storage();
        if (store && sent.job.status === "running") rememberRequest(store, lab, action, request);
        if (sent.job.status !== "running") settled.current?.(sent.job);
      } else {
        if (sent.rejected) pending.current = null;
        setError(sent.error);
      }
      setSending(false);
    },
    [lab, action],
  );
  const running = sending || job?.status === "running";
  const canRetry = Boolean(error && pending.current && !sending);
  const run = (expectedRun: string | null, params: Record<string, string> = {}) => {
    if (!mayStart({ running, retryPending: canRetry })) return;
    pending.current = {
      id: crypto.randomUUID(),
      run: bindsRun(action) ? expectedRun : null,
      params,
    };
    void send(pending.current);
  };
  const retry = () => {
    if (pending.current && !sending) void send(pending.current);
  };
  return {
    job,
    error,
    sending,
    running,
    canRetry,
    run,
    retry,
  };
}
