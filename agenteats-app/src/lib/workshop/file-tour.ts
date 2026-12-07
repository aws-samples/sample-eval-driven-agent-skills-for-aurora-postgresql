import { guideDue, markGuideSeen } from "./guides";
import type { FileTourKey } from "./tours";
import { useTour } from "./use-tour";
import type { WeekId } from "./week";

/** Opens grader.py's or evaluator.py's short tour the first time that file opens in this browser,
 * whether or not the task's own tour ran; its What is this? link replays the idea and then this
 * tour any time. The file's introduction (`grader-intro`, `evaluator-intro`) never opens by
 * itself: each exercise card has a quiet replay control, and a press on a card picks, never tours
 * (the maintainer's decision of 8 November 2026, after a live walk lost the first press). */
export function firstFileTour(lab: WeekId, file: FileTourKey): void {
  const id = file === "grader" ? "file:grader" : "file:evaluator";
  if (!guideDue(id)) return;
  markGuideSeen(id);
  useTour.getState().start(file, lab);
}
