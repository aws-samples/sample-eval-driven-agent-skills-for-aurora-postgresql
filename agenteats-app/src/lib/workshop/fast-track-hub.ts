import { hasFastTrack, hubFastTrack, type HubFastTrack } from "./fast-track";
import { requestWorkshopRelay, type RelayRequestOptions } from "./relay-client";
import { WEEK_IDS, type WeekId } from "./week";

/* What the hub knows of each lab's Fast track: one read of the host's job per Fast track lab, from
 * the route the lab's own page follows, made once when the hub opens and never repeated. */

export type HubFastTracks = Partial<Record<WeekId, HubFastTrack>>;

async function readLab(lab: WeekId, options?: RelayRequestOptions): Promise<HubFastTrack | null> {
  try {
    const outcome = await requestWorkshopRelay<unknown>(
      `/agenteats/workspace/${lab}/fast-track`,
      undefined,
      options,
    );
    return outcome.state === "ok" ? hubFastTrack(outcome.value, lab) : null;
  } catch {
    return null;
  }
}

/** The labs whose Fast track is running or stopped on the host. A read that fails, in any way,
 * says nothing for its lab: the hub then reads as it did before. */
export async function readHubFastTracks(options?: RelayRequestOptions): Promise<HubFastTracks> {
  const labs = WEEK_IDS.filter(hasFastTrack);
  const states = await Promise.all(labs.map((lab) => readLab(lab, options)));
  const found: HubFastTracks = {};
  labs.forEach((lab, index) => {
    const state = states[index];
    if (state) found[lab] = state;
  });
  return found;
}

/** Starts the one read, or none when the deployment has no workspace routes, and hands its answer
 * to `onRead` unless the returned function ran first (the hub closed during the read). */
export function startHubRead(
  enabled: boolean,
  onRead: (found: HubFastTracks) => void,
  options?: RelayRequestOptions,
): () => void {
  if (!enabled) return () => {};
  let current = true;
  void readHubFastTracks(options).then((found) => {
    if (current) onRead(found);
  });
  return () => {
    current = false;
  };
}
