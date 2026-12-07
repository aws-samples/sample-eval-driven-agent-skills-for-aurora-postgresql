import { useEffect, useState } from "react";
import type { MechanismView } from "./mechanism";
import { keepSamples, ticketRate, type BacklogSample } from "./repair-order";

export type Backlog = { committed: number; ticketed: number; perSecond: number | null };

/** Sunday's orders and kitchen tickets from How it breaks' reads, with how fast the kitchen is
 * catching up over the last ten seconds of reads; null while no read holds them. */
export function useBacklog(view: MechanismView): Backlog | null {
  const [samples, setSamples] = useState<BacklogSample[]>([]);
  const read = view.state === "ok" ? view.view : null;
  const counts = read?.backlog ?? null;
  const at = read ? Date.parse(read.observed_at) : null;
  const committed = counts?.committed ?? null;
  const ticketed = counts?.ticketed ?? null;
  useEffect(() => {
    if (at === null || committed === null || ticketed === null) return;
    setSamples((kept) => keepSamples(kept, { at, committed, ticketed }));
  }, [at, committed, ticketed]);
  if (committed === null || ticketed === null) return null;
  return { committed, ticketed, perSecond: ticketRate(samples) };
}
