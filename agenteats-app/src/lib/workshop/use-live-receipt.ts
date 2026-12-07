import { useCallback, useEffect, useRef, useState } from "react";
import {
  confirmedReceipt,
  liveReceiptKey,
  parseLiveReceipt,
  receiptStanding,
  replacementError,
  type LiveReceipt,
} from "./live-receipt";
import type { WeekId } from "./week";
import {
  failureMessage,
  loadWorkspaceFile,
  takeReceipt,
  type LoaderMessage,
} from "./workspace-files";

function forget(key: string) {
  try {
    localStorage.removeItem(key);
  } catch {
    /* Storage may be disabled entirely; nothing was kept. */
  }
}

const EARLIER_RUN_NOTICE = " It is from an earlier run and is not used.";

/** The participant's live receipt for one lab, read from the workspace by itself and kept in this browser. `current` is
 * the receipt not known to be of another run, which Your executed recovery matches against
 * its comparison's run; `confirmed` is the one the map, Return to customer and the receipt
 * panel may treat as the current run's. Where the deployment offers the workspace loaders
 * (`readRun`), the page reads the lab's current run after mount and again whenever the tab
 * becomes visible, and loads the receipt it finds there through the file import's own validation, so a
 * receipt of any other run stops counting and the current run's appears without a button press;
 * `refresh` reads again when Finish settles and says what it found; until
 * that first read answers, no receipt counts, and a read that gets no answer, at mount or on a
 * later return, confirms none until a read names the run again. A loader that names the run
 * replaces what an earlier read said. */
export function useLiveReceipt(lab: WeekId, readRun: boolean) {
  const [receipt, setReceipt] = useState<LiveReceipt | null>(null);
  const [currentRun, setCurrentRun] = useState<string | null | undefined>(undefined);
  const [pending, setPending] = useState(readRun);
  const [error, setErrorMessage] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  const [loaded, setLoaded] = useState<LoaderMessage | null>(null);
  const current = useRef<LiveReceipt | null>(null);
  // Every read of the current run and every loader result takes the next number; only the
  // latest may set the run, so a slow read never overwrites a later load.
  const reads = useRef(0);
  const key = liveReceiptKey(lab);
  const setError = useCallback((message: string | null) => {
    setNotice("");
    setErrorMessage(message);
  }, []);
  useEffect(() => {
    current.current = null;
    setReceipt(null);
    setError(null);
    let saved: string | null = null;
    try {
      saved = localStorage.getItem(key);
    } catch {
      return;
    }
    if (!saved) return;
    try {
      current.current = parseLiveReceipt(saved, lab);
      setReceipt(current.current);
    } catch {
      // A receipt stored under an older contract would fail on every visit.
      forget(key);
      setError(
        "Your saved live receipt no longer passes the receipt checks and was removed. Finish and reconcile writes a new one.",
      );
    }
  }, [key, lab, setError]);
  // The run the page last learned, so a change of run can drop what was said of the other.
  const knownRun = useRef<string | null | undefined>(undefined);
  const learnCurrentRun = useCallback((run: string | null) => {
    reads.current += 1;
    // A line about the receipt of another run no longer applies; a load that follows says its own.
    if (knownRun.current !== undefined && knownRun.current !== run) setLoaded(null);
    knownRun.current = run;
    setCurrentRun(run);
    setPending(false);
  }, []);
  const acceptRef = useRef<(text: string, options?: { announce?: boolean }) => { stored: boolean }>(
    () => ({ stored: false }),
  );
  /** Reads the receipt route: the lab's current run, and the receipt written there, taken
   * exactly as the file import would take it. `loud` says what a read found when nothing
   * usable is there, and clears the last result first, so a repeated result is announced
   * again; a quiet read, as on arrival, says only what it loaded. */
  const sync = useCallback(
    async (loud: boolean) => {
      const ticket = ++reads.current;
      if (loud) setLoaded(null);
      const result = await loadWorkspaceFile(lab, "receipt");
      const latest = ticket === reads.current;
      // A newer read named the run meanwhile, as the live run's poll does on arrival. This read
      // still brings its receipt when it names that same run; only one naming another run is
      // dropped, and only the newest read sets the run.
      const sameRun = result.state === "ok" && result.value.current_run_id === knownRun.current;
      if (!latest && !sameRun) return;
      if (result.state !== "ok") {
        // A read that gets no answer leaves no run known, even after an earlier read named one:
        // the participant may have started another run meanwhile, so a receipt the page
        // confirmed before stops counting until a read names the run again.
        setCurrentRun(result.state === "missing" ? result.currentRun : undefined);
        setPending(false);
        setLoaded(loud ? failureMessage("receipt", lab, result) : null);
        return;
      }
      const message = takeReceipt(
        result.value,
        lab,
        (text) => acceptRef.current(text, { announce: false }),
        latest ? learnCurrentRun : () => undefined,
      );
      setLoaded(loud || message.tone === "proven" || message.tone === "fail" ? message : null);
    },
    [lab, learnCurrentRun],
  );
  useEffect(() => {
    setCurrentRun(undefined);
    setPending(readRun);
    setLoaded(null);
    if (!readRun) return;
    const onVisible = () => {
      if (document.visibilityState === "visible") void sync(false);
    };
    void sync(false);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [lab, readRun, sync]);
  /** Validates and keeps a receipt, and says whether this browser stored it. The workspace
   * loader announces its own result, so it passes `announce: false` and this hook stays
   * silent. */
  const accept = useCallback(
    (text: string, { announce = true }: { announce?: boolean } = {}): { stored: boolean } => {
      const next = parseLiveReceipt(text, lab);
      const refused = replacementError(current.current, next);
      if (refused) throw new Error(refused);
      current.current = next;
      setReceipt(next);
      setErrorMessage(null);
      let stored = true;
      try {
        localStorage.setItem(key, text);
      } catch {
        stored = false;
      }
      const earlier = receiptStanding(next, currentRun, pending) === "earlier";
      setNotice(
        !announce
          ? ""
          : (stored
              ? "Live receipt loaded. It stays separate from the recorded reference run."
              : "Receipt loaded for this visit. Browser storage is unavailable; keep your file.") +
              (earlier ? EARLIER_RUN_NOTICE : ""),
      );
      return { stored };
    },
    [currentRun, key, lab, pending],
  );
  acceptRef.current = accept;
  const remove = useCallback(() => {
    current.current = null;
    setReceipt(null);
    forget(key);
    setErrorMessage(null);
    setLoaded(null);
    setNotice("Receipt removed. Finish and reconcile writes a new one.");
  }, [key]);
  const reread = useCallback(() => (readRun ? sync(false) : Promise.resolve()), [readRun, sync]);
  const standing = receiptStanding(receipt, currentRun, pending);
  const confirmed = confirmedReceipt(receipt, currentRun, { readRun, pending });
  return {
    receipt,
    current: standing === "current" ? receipt : null,
    /** The receipt of the run this page knows is current, or, without loaders, `current`. */
    confirmed,
    /** A receipt that may be the current run's but whose run this page could not confirm. */
    unconfirmed: standing === "current" && !confirmed ? receipt : null,
    /** True when the shown receipt is not the current run's, so nothing uses it. */
    earlier: standing === "earlier",
    /** The lab's current run as the workspace last named it: undefined while unknown. */
    currentRun: pending ? undefined : currentRun,
    /** False until the page's first read of the current run has answered, where it reads one. */
    settled: !pending,
    learnCurrentRun,
    /** What the last read of the workspace receipt said, for the card that shows it. */
    loaded,
    /** Reads the workspace receipt again and says what it found, as when Finish settles. */
    refresh: () => (readRun ? sync(true) : Promise.resolve()),
    /** Reads it again quietly, as when the run reports it finished: Finish may have run in
     * Code Editor's terminal or in another tab, where this page had no job to settle. */
    reread,
    error,
    notice,
    accept,
    remove,
    setError,
  };
}
