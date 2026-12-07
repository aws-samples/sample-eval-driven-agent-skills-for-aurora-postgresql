import { useCallback, useEffect, useState } from "react";
import { DEFAULT_EVALUATE_VIEW, isRememberedView, type RememberedView } from "./task-panel";
import type { WeekId } from "./week";

const key = (lab: WeekId) => `agenteats:evaluate-view:${lab}`;

function remembered(lab: WeekId): RememberedView | null {
  try {
    const stored = sessionStorage.getItem(key(lab));
    return isRememberedView(stored) ? stored : null;
  } catch {
    return null;
  }
}

/** The view of Evaluate's left panel the participant chose for this lab, kept for the session in
 * this browser tab. It starts on the table, so the server and the first client render agree,
 * and a storage that cannot be read leaves the table. */
export function useEvaluateView(lab: WeekId): [RememberedView, (view: RememberedView) => void] {
  const [view, setView] = useState<RememberedView>(DEFAULT_EVALUATE_VIEW);
  useEffect(() => {
    setView(remembered(lab) ?? DEFAULT_EVALUATE_VIEW);
  }, [lab]);
  const choose = useCallback(
    (next: RememberedView) => {
      setView(next);
      try {
        sessionStorage.setItem(key(lab), next);
      } catch {
        // The choice then lasts only until the page reloads.
      }
    },
    [lab],
  );
  return [view, choose];
}
