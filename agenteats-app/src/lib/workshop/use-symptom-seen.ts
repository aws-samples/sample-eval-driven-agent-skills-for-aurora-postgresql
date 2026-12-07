import { useRef } from "react";
import { rememberSymptom, type RunEvidence, type SymptomMemory } from "./map-observed";
import type { WeekId } from "./week";

/** Whether the current run ever showed the customer symptom to the participant's own order,
 * held for the run so that orders pushing it out of the page's 12 do not unsay it. */
export function useSymptomSeen(lab: WeekId, evidence: RunEvidence): boolean {
  const memory = useRef<SymptomMemory>({ run: null, seen: false });
  memory.current = rememberSymptom(memory.current, lab, evidence);
  return memory.current.seen;
}
