import { useEffect, useState } from "react";
import type { WeekId } from "./week";

/* The advanced tracks open once the lab has recovered once (`advancedTrackOpen`). The journal
 * shows it, but the host lists only its newest records, so a long session after the recovery could
 * push that finish out of the listing. This browser also remembers it, under a key Start over
 * clears with the rest of the lab (`lab-storage.ts`); storage that cannot be read or written only
 * leaves the journal and the receipt to decide. */

/** The key that remembers `lab` recovered once in this browser. */
export function recoveredOnceKey(lab: WeekId): string {
  return `agenteats-recovered-once:${lab}`;
}

function store(): Storage | null {
  try {
    return typeof window === "undefined" ? null : window.localStorage;
  } catch {
    return null;
  }
}

/** Whether this browser remembers the lab recovering, and remembers it from now on once
 * `recoveredNow` is true. False on the first render, so the server's page and the client's agree. */
export function useRecoveredOnce(lab: WeekId, recoveredNow: boolean): boolean {
  const [remembered, setRemembered] = useState(false);
  useEffect(() => {
    try {
      setRemembered(store()?.getItem(recoveredOnceKey(lab)) === "1");
    } catch {
      setRemembered(false);
    }
  }, [lab]);
  useEffect(() => {
    if (!recoveredNow) return;
    try {
      store()?.setItem(recoveredOnceKey(lab), "1");
    } catch {
      /* Without storage the journal and the receipt still decide. */
    }
    setRemembered(true);
  }, [lab, recoveredNow]);
  return remembered;
}
