import type { EvalLearningRecord } from "./eval-loop";
import { freezeStale } from "./lab-records";

/** Whether the freeze came after the fast track that finished the lab. Times that cannot be read
 * count as before it, as they did when fast track alone hid the warning. */
function frozenAfter(learning: EvalLearningRecord, fastTrackEnded: string): boolean {
  const frozen = Date.parse(learning.records.freeze?.created_at ?? "");
  return frozen > Date.parse(fastTrackEnded);
}

/** The warning about an earlier freeze, or null when none helps. A lab finished by fast track has
 * its receipt from the workshop's solutions, so a freeze from the participant's earlier hands-on
 * files, made before that receipt, no longer asks for anything. A freeze made by hand after it
 * does, and a hands-on lab keeps the warning.
 *
 * Args:
 *   learning: The lab's learning record.
 *   fastTrackEnded: When the fast track's receipt was finished, or null when the lab was not
 *     finished by fast track.
 */
export function staleFreezeAlert(
  learning: EvalLearningRecord,
  fastTrackEnded: string | null,
): string | null {
  if (!learning.stale) return null;
  if (fastTrackEnded !== null && !frozenAfter(learning, fastTrackEnded)) return null;
  return freezeStale(learning)
    ? "Your freeze is for earlier files or an earlier run. Freeze again and review a new comparison."
    : "Your graded answers or decision are from an earlier freeze. Run a new comparison, then grade its answers and decide again.";
}
