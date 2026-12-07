import { useEffect, useRef, useState } from "react";
import { loadLiveRun, type LiveRunView } from "./live-run";
import { createLiveRunPoller } from "./live-run-poller";
import type { WeekId } from "./week";

/** The lab's live run, reread by `createLiveRunPoller` every 15 seconds while the page is
 * visible, at once when it becomes visible again, and at once whenever `wake` changes, such as
 * when an inject starts or ends. `enabled` is false outside a deployment that offers the
 * workspace routes; the view is then unavailable. A view read for another lab is never
 * returned, not even for the one render after a lab change. */
export function useLiveRun(lab: WeekId, enabled: boolean, wake?: unknown): LiveRunView {
  const poller = useRef<ReturnType<typeof createLiveRunPoller> | null>(null);
  const [read, setRead] = useState<{ lab: WeekId; view: LiveRunView }>({
    lab,
    view: { state: enabled ? "reading" : "unavailable" },
  });
  useEffect(() => {
    if (!enabled) {
      setRead({ lab, view: { state: "unavailable" } });
      return;
    }
    setRead({ lab, view: { state: "reading" } });
    const chain = createLiveRunPoller({
      load: () => loadLiveRun(lab),
      onView: (view) => setRead({ lab, view }),
      visible: () => document.visibilityState === "visible",
      schedule: (run, ms) => window.setTimeout(run, ms),
      cancel: (handle) => window.clearTimeout(handle as number | undefined),
    });
    poller.current = chain;
    const onVisible = () => chain.wake();
    document.addEventListener("visibilitychange", onVisible);
    chain.start();
    return () => {
      chain.stop();
      poller.current = null;
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [lab, enabled]);
  useEffect(() => {
    poller.current?.wake();
  }, [wake]);
  if (read.lab !== lab) return { state: enabled ? "reading" : "unavailable" };
  return read.view;
}
