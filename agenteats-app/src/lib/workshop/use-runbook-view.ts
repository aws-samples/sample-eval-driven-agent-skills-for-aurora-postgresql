import { useEffect, useState } from "react";
import { RUNBOOK_OPEN_EVENT, type RunbookOpen } from "./runbook-open";
import type { WeekId } from "./week";

/** What Write skill's left panel shows: your SKILL.md as its parts, its text to edit by hand, the
 * lab's runbook, or the solution for the parts you write. */
export type PanelView = "skill" | "edit" | "runbook" | "solution";

/** The panel's view and where in the runbook to look. A `workshop:runbook-open` event for this
 * lab (a hint's link, a help link) switches to the runbook and names the heading; asking for the
 * same heading twice scrolls twice. */
export function useRunbookView(lab: WeekId) {
  const [view, setView] = useState<PanelView>("skill");
  const [target, setTarget] = useState<{ heading: string; n: number } | null>(null);
  useEffect(() => {
    setView("skill");
    setTarget(null);
  }, [lab]);
  useEffect(() => {
    const onOpen = (event: Event) => {
      const open = (event as CustomEvent<RunbookOpen>).detail;
      if (!open || open.lab !== lab) return;
      setView("runbook");
      setTarget((now) => ({ heading: open.heading, n: (now?.n ?? 0) + 1 }));
    };
    window.addEventListener(RUNBOOK_OPEN_EVENT, onOpen);
    return () => window.removeEventListener(RUNBOOK_OPEN_EVENT, onOpen);
  }, [lab]);
  return { view, setView, target };
}
