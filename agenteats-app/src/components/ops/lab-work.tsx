import type { ReactNode } from "react";
import { TONE } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import { staleFreezeAlert } from "@/lib/workshop/learning-alerts";
import { LabWorkContext, useLabWork, type LabWork } from "@/lib/workshop/lab-work-context";

/** Gives the lab's records, as `useLabWorkRead` read them, to everything below it. */
export function LabWorkProvider({ work, children }: { work: LabWork; children: ReactNode }) {
  return <LabWorkContext.Provider value={work}>{children}</LabWorkContext.Provider>;
}

/** What changed since the participant's last freeze or grader check, said once at the top of
 * the task column. A lab finished by fast track drops the warning about a freeze made before it. */
export function LearningAlerts({ fastTrackEnded }: { fastTrackEnded: string | null }) {
  const { learning } = useLabWork();
  if (!learning) return null;
  const stale = staleFreezeAlert(learning, fastTrackEnded);
  return (
    <>
      {stale ? (
        <p
          role="alert"
          className={`mb-4 flex items-start gap-2.5 rounded-xl p-4 text-sm ${TONE.warn.panel}`}
        >
          <WarnMark />
          {stale}
        </p>
      ) : null}
      {learning.grader_stale ? (
        <p
          role="alert"
          className={`mb-4 flex items-start gap-2.5 rounded-xl p-4 text-sm ${TONE.warn.panel}`}
        >
          <WarnMark />
          Your grader changed since its last check. Check your grader again, then the reserved case
          and your decision.
        </p>
      ) : null}
    </>
  );
}
