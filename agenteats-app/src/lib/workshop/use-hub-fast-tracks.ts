import { useEffect, useState } from "react";
import { startHubRead, type HubFastTracks } from "./fast-track-hub";

/** The labs whose Fast track is live on the host, read once when the hub opens
 * (`fast-track-hub.ts`). It never polls: the hub is a place to choose a lab, and the lab's own
 * page follows the job closely. */
export function useHubFastTracks(enabled: boolean): HubFastTracks {
  const [found, setFound] = useState<HubFastTracks>({});
  useEffect(() => startHubRead(enabled, setFound), [enabled]);
  return found;
}
