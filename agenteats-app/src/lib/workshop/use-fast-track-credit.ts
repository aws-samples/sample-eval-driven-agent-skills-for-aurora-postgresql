import { fastTrackCredit, type FastTrackCredit } from "./fast-track";
import { useOptionalFastTrack } from "./fast-track-context";
import { useOptionalLabWork } from "./lab-work-context";

/** What the records say of the current run's fast track (`fastTrackCredit`), or null when the
 * run was not fast-tracked. The fast-tracked note and Key takeaways both read it, so they agree. */
export function useFastTrackCredit(): FastTrackCredit | null {
  const fast = useOptionalFastTrack();
  const work = useOptionalLabWork();
  if (!fast?.fastTracked) return null;
  return fastTrackCredit({
    tracked: fast.evidence.tracked,
    ended: fast.fastTracked,
    agent: fast.agent,
    journal: work?.journal ?? [],
    journalWhole: work?.journalWhole ?? false,
    files: work?.files ?? {},
  });
}
