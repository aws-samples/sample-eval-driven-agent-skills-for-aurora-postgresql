import { useEffect, useState } from "react";
import { createPoller } from "./live-run-poller";
import { loadMechanism, MECHANISM_POLL_MS, type MechanismView } from "./mechanism";
import type { WeekId } from "./week";

/** The lab's request waterfall, read every two seconds while `active` (How it breaks is shown)
 * and the page is visible, through one bounded `setTimeout` chain (`createPoller`); a hidden
 * page waits. `enabled` is false outside a deployment that offers the workspace routes, and the
 * view is then unavailable. A view read for another lab is never returned. */
export function useMechanism(lab: WeekId, enabled: boolean, active: boolean): MechanismView {
  const [read, setRead] = useState<{ lab: WeekId; view: MechanismView }>({
    lab,
    view: { state: enabled ? "reading" : "unavailable" },
  });
  useEffect(() => {
    if (!enabled) {
      setRead({ lab, view: { state: "unavailable" } });
      return;
    }
    if (!active) return;
    const chain = createPoller<MechanismView>(
      {
        load: () => loadMechanism(lab),
        onView: (view) => setRead({ lab, view }),
        visible: () => document.visibilityState === "visible",
        schedule: (run, ms) => window.setTimeout(run, ms),
        cancel: (handle) => window.clearTimeout(handle as number | undefined),
      },
      MECHANISM_POLL_MS,
    );
    const onVisible = () => chain.wake();
    document.addEventListener("visibilitychange", onVisible);
    chain.start();
    return () => {
      chain.stop();
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [lab, enabled, active]);
  if (read.lab !== lab) return { state: enabled ? "reading" : "unavailable" };
  return read.view;
}
