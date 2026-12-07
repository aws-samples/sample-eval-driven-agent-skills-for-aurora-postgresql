import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { LabJob } from "./lab-actions";
import { keepEtaStarts, settledIn, type SettledByLab } from "./do-next";
import { unlockedFrom } from "./lab-cards";
import {
  frozenFile,
  type HeldWork,
  LAB_WORK_POLL_MS,
  learningProgress,
  loadWork,
  snapshot,
  withSettled,
  type WorkView,
} from "./lab-records";
import type { LabPanel, LabWork } from "./lab-work-context";
import { createPoller } from "./live-run-poller";
import type { WeekId } from "./week";

/** Reads the lab's learning record, run journal and authored files from the host every 15
 * seconds while the page is visible, at once when it becomes visible, and whenever `refresh`
 * is called, through one bounded `setTimeout` chain. Outside a deployment that offers the
 * workspace routes (`relay` false) it reads nothing. A read of another lab is never shown. The
 * lab page reads it once, for the stepper's states and for `LabWorkProvider`. */
export function useLabWorkRead(lab: WeekId, relay: boolean): LabWork {
  const [read, setRead] = useState<{ lab: WeekId; view: WorkView; startedAt?: number }>({
    lab,
    view: { state: relay ? "reading" : "unavailable" },
  });
  const [opened, setOpened] = useState<{ lab: WeekId; panel: LabPanel }>({ lab, panel: null });
  const panel = opened.lab === lab ? opened.panel : null;
  const [settled, setSettled] = useState<SettledByLab>({});
  const settle = useCallback(
    (job: LabJob) => {
      const record = job.status === "completed" ? job.result : null;
      if (!record) return;
      setSettled((held) =>
        settledIn(held, lab, (copies) => [...copies, { record, at: Date.now() }].slice(-50)),
      );
    },
    [lab],
  );
  const chain = useRef<{ wake: () => void } | null>(null);
  useEffect(() => {
    if (!relay) {
      setRead({ lab, view: { state: "unavailable" } });
      return;
    }
    setRead({ lab, view: { state: "reading" } });
    const held: HeldWork = {};
    let startedAt = Date.now();
    const poller = createPoller<WorkView>(
      {
        load: () => {
          startedAt = Date.now();
          return loadWork(lab, undefined, held);
        },
        onView: (view) => setRead({ lab, view, startedAt }),
        visible: () => document.visibilityState === "visible",
        schedule: (run, ms) => window.setTimeout(run, ms),
        cancel: (handle) => window.clearTimeout(handle as number | undefined),
      },
      LAB_WORK_POLL_MS,
    );
    chain.current = poller;
    const onVisible = () => poller.wake();
    document.addEventListener("visibilitychange", onVisible);
    poller.start();
    return () => {
      poller.stop();
      chain.current = null;
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [lab, relay]);
  // A copy of a command's record that a whole read, begun well after it settled, does not list
  // belongs to a journal that was replaced (a Start over typed in the terminal): the page lets go.
  useEffect(() => {
    if (read.lab !== lab || read.view.state !== "ok" || read.startedAt === undefined) return;
    const { journal, journalWhole } = snapshot(read.view);
    const startedAt = read.startedAt;
    // The record of the run's ETA inject is kept like a settled command's: the host lists only
    // its newest records, and the run's route (`etaRun`) must not flip back when it scrolls out.
    setSettled((held) =>
      settledIn(held, lab, (copies) =>
        keepEtaStarts(lab, copies, { journal, whole: journalWhole }, startedAt),
      ),
    );
  }, [lab, read]);
  const value = useMemo<LabWork>(() => {
    const view: WorkView =
      read.lab === lab ? read.view : { state: relay ? "reading" : "unavailable" };
    const work = snapshot(view);
    const own = (settled[lab] ?? []).map((copy) => copy.record);
    if (view.state === "ok") work.journal = withSettled(work.journal, own);
    const progress = learningProgress(work.learning, work.files, work.filesReadable);
    return {
      ...work,
      lab,
      relay,
      freeze: frozenFile(work.learning),
      unlocked: unlockedFrom(progress),
      graderUnreadable: progress.graderUnreadable,
      refresh: () => chain.current?.wake(),
      settle,
      panel,
      openPanel: (next: LabPanel) => setOpened({ lab, panel: next }),
    };
  }, [lab, relay, read, panel, settled, settle]);
  return value;
}
