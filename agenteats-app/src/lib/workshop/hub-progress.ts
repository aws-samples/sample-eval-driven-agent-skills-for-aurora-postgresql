import type { HubFastTrack } from "./fast-track";
import { nextLab } from "./steps";
import type { WeekId } from "./week";

/** What this browser holds for one lab: its exercise report's state, whether a live receipt
 * is saved, and whether the participant has begun it at all. `finishedRun` is the run Finish
 * recorded, or null when the stored record names none (M7): the hub then says which run, not a
 * run-blind "this lab" that would say the same thing again after a new run starts. */
export type LabProgress = {
  exercise: string;
  receipt: boolean;
  begun: boolean;
  finished: boolean;
  finishedRun: string | null;
  /** The lab's Fast track is live on the host, which no browser storage records. */
  fastTrack?: HubFastTrack;
};

/** The lab's progress with what the host says of its Fast track: a lab with a live one has begun,
 * whatever this browser holds. */
export function withFastTrack(progress: LabProgress, state: HubFastTrack | undefined): LabProgress {
  return state ? { ...progress, begun: true, fastTrack: state } : progress;
}

/** The words on a lab's card for where the participant stands, before its receipt and finish
 * lines. */
export function cardStatus(progress: LabProgress): string {
  if (progress.fastTrack === "running") return "Fast track running";
  if (progress.fastTrack === "stopped") return "Fast track stopped";
  return progress.begun ? `Your exercise: ${progress.exercise}` : "Not started";
}

/** The hub's one pill: the first lab with a live Fast track, else `nextLab`'s choice. */
export function hubNext(labs: readonly WeekId[], progressOf: (id: WeekId) => LabProgress) {
  return nextLab(labs, (id) => {
    const progress = progressOf(id);
    return { ...progress, fastTrack: progress.fastTrack !== undefined };
  });
}
