import { useEffect, useState } from "react";
import { browserStorage } from "./load-evidence";

/** Set once any /lab page has rendered in this browser. `guides.ts` marks guides as seen, which
 * a participant can skip, so it cannot say whether the lab was ever opened. */
export const LAB_VISITED_KEY = "agenteats-lab-visited";

type Store = Pick<Storage, "getItem" | "setItem">;

/** Whether the Incident Lab has been opened here; a browser that refuses storage says no. */
export function labVisited(store: Store | undefined): boolean {
  try {
    return (store?.getItem(LAB_VISITED_KEY) ?? null) !== null;
  } catch {
    return false;
  }
}

/** Remembers that the lab was opened; a browser that refuses storage keeps nothing. */
export function markLabVisited(store: Store | undefined): void {
  try {
    store?.setItem(LAB_VISITED_KEY, "1");
  } catch {
    /* The storefront keeps saying Open Incident Lab. */
  }
}

/** The storefront's link to the lab: Back only for a participant who has been there. */
export function incidentLabLabel(visited: boolean): string {
  return visited ? "Back to Incident Lab" : "Open Incident Lab";
}

/** The label to show now. It starts as the first-visit wording so the server render and the
 * first client render agree, then follows storage. */
export function useIncidentLabLabel(): string {
  const [visited, setVisited] = useState(false);
  useEffect(() => setVisited(labVisited(browserStorage())), []);
  return incidentLabLabel(visited);
}

/** Called by the /lab layout, so every lab page counts. Reading `window.localStorage` itself
 * throws where storage is refused, and an effect that throws unmounts every lab page. */
export function useMarkLabVisited(): void {
  useEffect(() => markLabVisited(browserStorage()), []);
}
