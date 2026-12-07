import { useEffect, useState } from "react";
import {
  AGENT_CALLS_POLL_MS,
  keepCalls,
  keptKey,
  keptOf,
  loadAgentCalls,
  parseKept,
  type AgentCallsView,
  type KeptCalls,
} from "./agent-calls";
import { createPoller } from "./live-run-poller";
import type { WeekId } from "./week";

function storedKept(lab: WeekId): KeptCalls {
  try {
    return parseKept(window.localStorage.getItem(keptKey(lab)));
  } catch {
    return {};
  }
}

function storeKept(lab: WeekId, kept: KeptCalls, comparisonId: string | null): void {
  if (!comparisonId) return;
  try {
    window.localStorage.setItem(keptKey(lab), JSON.stringify(keptOf(kept, comparisonId)));
  } catch {
    /* Without storage a reload shows the report's own calls only. */
  }
}

/** The investigating run's calls, read every two seconds while `active` (the comparison runs and
 * Evaluate is open) and the page is visible, through one bounded `setTimeout` chain
 * (`createPoller`); a hidden page waits. `kept` holds the calls last read for each run, so a run
 * that has just answered keeps its rows until the report brings its own list; the newest
 * comparison's are also kept in this browser, read back after the page first renders, so a
 * reload after the answers shows the calls the page showed. Outside a deployment that offers the
 * workspace routes, the view is unavailable. */
export function useAgentCalls(
  lab: WeekId,
  enabled: boolean,
  active: boolean,
): { view: AgentCallsView; kept: KeptCalls } {
  const [read, setRead] = useState<{ lab: WeekId; view: AgentCallsView; kept: KeptCalls }>({
    lab,
    view: { state: enabled ? "reading" : "unavailable" },
    kept: {},
  });
  useEffect(() => {
    if (!enabled) return;
    const stored = storedKept(lab);
    setRead((before) =>
      before.lab === lab ? { ...before, kept: { ...stored, ...before.kept } } : before,
    );
  }, [lab, enabled]);
  useEffect(() => {
    if (!enabled) {
      setRead({ lab, view: { state: "unavailable" }, kept: {} });
      return;
    }
    if (!active) return;
    const chain = createPoller<AgentCallsView>(
      {
        load: () => loadAgentCalls(lab),
        onView: (view) =>
          setRead((before) => {
            const held = before.lab === lab ? before.kept : {};
            if (view.state !== "ok") return { lab, view, kept: held };
            const kept = keepCalls(held, view.view);
            if (kept !== held) storeKept(lab, kept, view.view.comparison_id);
            return { lab, view, kept };
          }),
        visible: () => document.visibilityState === "visible",
        schedule: (run, ms) => window.setTimeout(run, ms),
        cancel: (handle) => window.clearTimeout(handle as number | undefined),
      },
      AGENT_CALLS_POLL_MS,
    );
    const onVisible = () => chain.wake();
    document.addEventListener("visibilitychange", onVisible);
    chain.start();
    return () => {
      chain.stop();
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [lab, enabled, active]);
  if (read.lab !== lab) return { view: { state: enabled ? "reading" : "unavailable" }, kept: {} };
  return { view: read.view, kept: read.kept };
}
