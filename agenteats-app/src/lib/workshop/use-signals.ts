import { useEffect, useRef, useState } from "react";
import { createPoller } from "./live-run-poller";
import { loadSignals, SIGNALS_POLL_MS, type SignalsView } from "./signals";
import type { WeekId } from "./week";

/** The lab's live signals, read every minute while `active` (Customer impact is shown) and the
 * page is visible, through one bounded `setTimeout` chain (`createPoller`); a hidden page waits.
 * `enabled` is false outside a deployment that offers the workspace routes, and the view is then
 * unavailable. A read also happens at once whenever `wake` changes (`signalsWake`: the run's
 * incident becoming established), not a minute later. A view read for another lab is never
 * returned. */
export function useSignals(
  lab: WeekId,
  enabled: boolean,
  active: boolean,
  wake?: unknown,
): SignalsView {
  const poller = useRef<ReturnType<typeof createPoller<SignalsView>> | null>(null);
  const [read, setRead] = useState<{ lab: WeekId; view: SignalsView }>({
    lab,
    view: { state: enabled ? "reading" : "unavailable" },
  });
  useEffect(() => {
    if (!enabled) {
      setRead({ lab, view: { state: "unavailable" } });
      return;
    }
    if (!active) return;
    const chain = createPoller<SignalsView>(
      {
        load: () => loadSignals(lab),
        onView: (view) => setRead({ lab, view }),
        visible: () => document.visibilityState === "visible",
        schedule: (run, ms) => window.setTimeout(run, ms),
        cancel: (handle) => window.clearTimeout(handle as number | undefined),
      },
      SIGNALS_POLL_MS,
    );
    poller.current = chain;
    const onVisible = () => chain.wake();
    document.addEventListener("visibilitychange", onVisible);
    chain.start();
    return () => {
      chain.stop();
      poller.current = null;
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [lab, enabled, active]);
  // Read at once when `wake` changes, such as when the run's incident becomes established.
  useEffect(() => {
    poller.current?.wake();
  }, [wake]);
  if (read.lab !== lab) return { state: enabled ? "reading" : "unavailable" };
  return read.view;
}
