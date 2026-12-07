import { useCallback, useEffect, useRef, useState } from "react";
import { pairRows } from "./answers";
import { resolveGrading, type Resolution } from "./grading-resolution";
import type { SkillComparison } from "./skill-comparison";
import type { WeekId } from "./week";

export const CHECKING = "Checking which comparison can be graded.";
export const UNREAD =
  "The list of your comparisons could not be read, so grades cannot be saved yet.";
const NO_ID =
  "This result has no saved comparison ID, so grades cannot be saved on it. Run the comparison again.";

type Held = { shownId: string; resolution: Resolution };

export type GradingTarget = {
  /** The report whose answers are graded: the one on screen, or the one the backend names. */
  report: SkillComparison | null;
  /** The line that says which comparison is graded when it is not the one on screen. */
  note: string | null;
  /** Why Save my grades is off, in plain words, until the backend allows grading. */
  blocked: string | null;
  /** Reads the list again; offered when the read failed. */
  retry: (() => void) | null;
  /** Reads the list again just before a save: true only when it still allows grading exactly
   * the comparison whose answers are on screen. */
  recheck: () => Promise<boolean>;
};

/** What Save my grades may grade, fail closed: off ("Checking which comparison can be graded")
 * until the backend's list is read and holds the comparison on screen, off with a retry when the
 * read fails, off with a reason when the rule rejects it and nothing else can be graded, and the
 * comparison the rule names, with a line saying so, when it rejects the one on screen. The list is
 * read again when a save is pressed (`recheck`), so a stale answer never grades. */
export function useGradingTarget(
  lab: WeekId,
  report: SkillComparison | null,
  enabled: boolean,
): GradingTarget {
  const [held, setHeld] = useState<Held | null>(null);
  const [tries, setTries] = useState(0);
  const shownId = report?.comparison_id ?? null;
  const active = enabled && pairRows(report) !== null;
  const gradedNow = useRef<string | null>(null);
  useEffect(() => {
    setHeld(null);
    if (!active || !shownId) return;
    const controller = new AbortController();
    void resolveGrading(lab, shownId, { signal: controller.signal }).then((resolution) => {
      if (!controller.signal.aborted) setHeld({ shownId, resolution });
    });
    return () => controller.abort();
  }, [active, shownId, lab, tries]);
  const current = held?.shownId === shownId ? held.resolution : null;
  const graded = current?.phase === "ready" && current.report ? current.report : report;
  gradedNow.current = graded?.comparison_id ?? null;
  const recheck = useCallback(async () => {
    if (!shownId) return false;
    const resolution = await resolveGrading(lab, shownId, { signal: new AbortController().signal });
    setHeld({ shownId, resolution });
    return resolution.phase === "ready" && resolution.gradedId === gradedNow.current;
  }, [lab, shownId]);
  const retry = useCallback(() => setTries((count) => count + 1), []);
  const passthrough = { report, note: null, retry: null, recheck };
  if (!active) return { ...passthrough, blocked: null };
  if (!shownId) return { ...passthrough, blocked: NO_ID };
  if (!current) return { ...passthrough, blocked: CHECKING };
  if (current.phase === "failed") return { ...passthrough, blocked: UNREAD, retry };
  if (current.phase === "blocked") return { ...passthrough, blocked: current.reason };
  return { ...passthrough, report: graded, note: current.note, blocked: null };
}
