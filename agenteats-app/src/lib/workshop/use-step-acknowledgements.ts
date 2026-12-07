import { useCallback, useEffect, useState } from "react";
import type { WeekId } from "./week";

/** The two steps a participant completes by saying so: Customer impact, by selecting Next in
 * it or by leaving it once the symptom is confirmed (`impactLeftOnRun`), and the lab itself, by
 * finishing it. Kept per lab in this browser, each with the run it
 * was said on, so a later run needs its own Next and its own Finish (`impactSeen`). */
export type Acknowledgement = "impact" | "finished";

export function acknowledgementKey(lab: WeekId, kind: Acknowledgement): string {
  return `agenteats-step-${kind}:${lab}`;
}

function read(lab: WeekId, kind: Acknowledgement): string | null {
  try {
    return localStorage.getItem(acknowledgementKey(lab, kind));
  } catch {
    return null;
  }
}

export function useStepAcknowledgements(lab: WeekId) {
  const [held, setHeld] = useState<{
    /** The run the participant selected Next on in Customer impact: "" with none, null never. */
    impactRun: string | null;
    /** The run the participant finished the lab on, or null. */
    finishedRun: string | null;
    read: boolean;
  }>({ impactRun: null, finishedRun: null, read: false });
  useEffect(() => {
    setHeld({
      impactRun: read(lab, "impact"),
      finishedRun: read(lab, "finished"),
      read: true,
    });
  }, [lab]);
  const acknowledge = useCallback(
    (kind: Acknowledgement, run?: string | null) => {
      const value = run ?? "";
      setHeld((current) =>
        kind === "finished" ? { ...current, finishedRun: value } : { ...current, impactRun: value },
      );
      try {
        localStorage.setItem(acknowledgementKey(lab, kind), value);
      } catch {
        /* It holds for this visit when storage is unavailable. */
      }
    },
    [lab],
  );
  return { ...held, acknowledge };
}
