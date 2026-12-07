import { createContext, useContext } from "react";
import type { LabJob } from "./lab-actions";
import type { Unlocked } from "./lab-cards";
import type { WorkSnapshot } from "./lab-records";
import type { WeekId } from "./week";

/** The lab's in-page views that open over the page, one at a time. */
export type LabPanel = "journal" | "grader" | "answers" | null;

/** What the lab's host records say, read for every card in the step column. */
export type LabWork = WorkSnapshot & {
  lab: WeekId;
  /** The deployment offers the workspace routes to a signed-in participant. */
  relay: boolean;
  /** The current freeze a comparison may use. */
  freeze: string | null;
  unlocked: Unlocked;
  /** The newest check passed but this page cannot read the grader files to compare them;
   * show `GRADER_UNREADABLE_NOTE`, not "not passed". */
  graderUnreadable: boolean;
  /** Reads the records again now, as after an action settles. */
  refresh: () => void;
  /** Takes a settled command's own journal record as read now, until the journal lists it. */
  settle: (job: LabJob) => void;
  panel: LabPanel;
  openPanel: (panel: LabPanel) => void;
};

export const LabWorkContext = createContext<LabWork | null>(null);

export function useLabWork(): LabWork {
  const work = useContext(LabWorkContext);
  if (!work) throw new Error("useLabWork needs a LabWorkProvider around it.");
  return work;
}

/** The lab's work where a component may also render outside the Incident Lab. */
export function useOptionalLabWork(): LabWork | null {
  return useContext(LabWorkContext);
}
