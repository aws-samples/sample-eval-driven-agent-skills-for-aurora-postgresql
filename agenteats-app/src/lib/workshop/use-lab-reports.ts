import { useCallback, useEffect, useRef, useState } from "react";
import { decodeReportFragment } from "./participant-report";
import { mergeLabReport, parseLabReport, restoreLabReports, type LabReports } from "./lab-reports";
import type { WeekId } from "./week";
import {
  failureMessage,
  loadWorkspaceFile,
  takeReport,
  type LoaderMessage,
} from "./workspace-files";

const exportedTime = (iso: string) =>
  new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

/** A lab's reports, kept in this browser, and the `evaluator.py` the last report read named.
 *
 * With `readOnArrival` (a deployment that offers the workspace loaders), the page reads the
 * report route when it opens and again when `refresh` is called, as when Submit settles, and
 * takes what it finds through the file import's own validation. A report that tested an
 * earlier `evaluator.py` is not taken and stops any shown one counting as passed. A participant
 * who is not signed in gets nothing back. `evidenceRead` says the arrival read is over. */
export function useLabReports(lab: WeekId, enabled: boolean, readOnArrival = false) {
  const [ready, setReady] = useState(false);
  const [reports, setReports] = useState<LabReports>({});
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState("");
  // The SHA-256 of `evaluator.py` as the last report load named it: undefined until one
  // does. A shown report that tested another evaluator stops counting as passed.
  const [currentEvaluator, setCurrentEvaluator] = useState<string | null | undefined>(undefined);
  const [loaded, setLoaded] = useState<LoaderMessage | null>(null);
  const [evidenceRead, setEvidenceRead] = useState(!readOnArrival);
  const current = useRef<LabReports>({});
  // The held report was imported by hand in this visit, not loaded from the workspace.
  const imported = useRef(false);
  // Each workspace read's number: an answer to an earlier read than the newest is dropped.
  const reads = useRef(0);
  // A read that says why no report was taken is on its way; a quiet read waits for it, and one
  // asked for meanwhile runs once that read answers.
  const loudReading = useRef(false);
  const quietOwed = useRef(false);
  const readRef = useRef<(loud: boolean) => Promise<void>>(async () => {});
  const acceptRef = useRef<(text: string, options?: { announce?: boolean }) => { stored: boolean }>(
    () => ({ stored: false }),
  );
  const key = `agenteats-lab-reports:${lab}`;
  /** Validates and keeps a lab report, and says whether this browser stored it. The
   * workspace loader announces its own result, so it passes `announce: false`. */
  const accept = useCallback(
    (text: string, { announce = true }: { announce?: boolean } = {}): { stored: boolean } => {
      const incoming = parseLabReport(text, lab);
      if (incoming.kind !== "exercise")
        throw new Error(
          "Import your recovery check report here. Live comparisons belong in the comparison section.",
        );
      const next = mergeLabReport(current.current, incoming);
      current.current = next;
      imported.current = announce;
      setReports(next);
      setError(null);
      let stored = true;
      try {
        localStorage.setItem(key, JSON.stringify(Object.values(next).map((r) => r.text)));
      } catch {
        stored = false;
        // A quota failure must not silently restore an older passing draft on reload.
        try {
          localStorage.setItem(key, "[]");
        } catch {
          /* Storage may be disabled entirely. */
        }
      }
      setNotice(
        !announce
          ? ""
          : stored
            ? "Recovery check results loaded. Skill evaluation and customer recovery remain separate."
            : "Report loaded for this visit. Browser storage is unavailable; keep your file.",
      );
      return { stored };
    },
    [key, lab],
  );
  acceptRef.current = accept;
  useEffect(() => {
    if (!enabled) return;
    current.current = {};
    imported.current = false;
    setReports({});
    try {
      const saved = localStorage.getItem(key);
      const texts: unknown = saved
        ? JSON.parse(saved)
        : [
            localStorage.getItem(`agenteats-skill-comparison:${lab}`),
            localStorage.getItem(`agenteats-exercise-report:${lab}`),
          ].filter(Boolean);
      const restored = restoreLabReports(texts, lab);
      current.current = restored.exercise ? { exercise: restored.exercise } : {};
      setReports(current.current);
    } catch {
      setError("Saved reports could not be restored. Select Submit to write a new one.");
    }
    setReady(true);
    const importLink = () => {
      if (!window.location.hash.startsWith("#exercise=")) return;
      let destination = "exercise-results";
      try {
        const text = decodeReportFragment(window.location.hash);
        if (text) accept(text);
      } catch (cause) {
        destination = "lab-report-import";
        setError(cause instanceof Error ? cause.message : "The report could not be read.");
      }
      window.history.replaceState(
        window.history.state,
        "",
        `${window.location.pathname}${window.location.search}#${destination}`,
      );
      document
        .getElementById(
          destination === "exercise-results"
            ? "participant-results-heading"
            : "lab-report-import-heading",
        )
        ?.focus();
    };
    importLink();
    window.addEventListener("hashchange", importLink);
    return () => window.removeEventListener("hashchange", importLink);
  }, [accept, enabled, key, lab]);
  /** Lets go of the report this browser holds. The workspace has none: a Start over typed in the
   * terminal moved it to the archive with the rest of the lab's work. A report imported by hand
   * in this visit stays. The key is kept, empty, and the keys it replaced are cleared, so a reload
   * restores no older report. Says whether it let one go. */
  const forget = useCallback((): boolean => {
    if (imported.current || !Object.keys(current.current).length) return false;
    current.current = {};
    setReports({});
    try {
      localStorage.setItem(key, "[]");
      localStorage.removeItem(`agenteats-skill-comparison:${lab}`);
      localStorage.removeItem(`agenteats-exercise-report:${lab}`);
    } catch {
      /* Storage may be disabled entirely. */
    }
    return true;
  }, [key, lab]);
  /** Reads the newest report in the workspace; `loud` also says why none was taken, and clears
   * the last result first, so a repeated result is announced again. A quiet read waits while a
   * loud one is on its way and runs once it answers, and never clears a message it did not cause.
   * A workspace with no report leaves this browser none either. */
  const read = useCallback(
    async (loud: boolean) => {
      if (!loud && loudReading.current) {
        quietOwed.current = true;
        return;
      }
      if (loud) {
        setLoaded(null);
        loudReading.current = true;
      }
      const mine = ++reads.current;
      const result = await loadWorkspaceFile(lab, "report");
      if (mine !== reads.current) return;
      loudReading.current = false;
      try {
        if (result.state === "missing" && forget()) setLoaded(null);
        if (result.state !== "ok") {
          if (loud) setLoaded(failureMessage("report", lab, result));
          return;
        }
        setLoaded(
          takeReport(
            result.value,
            (text) => acceptRef.current(text, { announce: false }),
            exportedTime,
            setCurrentEvaluator,
          ),
        );
      } finally {
        if (quietOwed.current) {
          quietOwed.current = false;
          void readRef.current(false);
        }
      }
    },
    [forget, lab],
  );
  readRef.current = read;
  const recheck = useCallback(
    () => (readOnArrival ? read(false) : Promise.resolve()),
    [read, readOnArrival],
  );
  useEffect(() => {
    setLoaded(null);
    setCurrentEvaluator(undefined);
    if (!readOnArrival) {
      setEvidenceRead(true);
      return;
    }
    setEvidenceRead(false);
    // A loud read of the lab this page showed before must not hold back this lab's first read.
    loudReading.current = false;
    quietOwed.current = false;
    let active = true;
    void read(false).then(() => {
      if (active) setEvidenceRead(true);
    });
    return () => {
      active = false;
    };
  }, [read, readOnArrival]);
  return {
    reports,
    currentEvaluator,
    learnCurrentEvaluator: setCurrentEvaluator,
    loaded,
    refresh: () => (readOnArrival ? read(true) : Promise.resolve()),
    /** Reads the newest report again without announcing it, so the evaluator.py it is held
     * against is the one saved now: a save after Submit stops the shown report counting. */
    recheck,
    evidenceRead,
    error,
    notice,
    accept,
    setError,
    ready,
  };
}
