import { useEffect, useRef, useState } from "react";
import { lintDraft, type DraftLint, type LintProblem } from "./workspace-files";
import type { WeekId } from "./week";

/** How long typing must pause before the draft is sent for lint. The first lint after a lab
 * opens is not held back. */
export const DRAFT_LINT_PAUSE_MS = 800;

/** The host's lint of the draft as it is now: `checking` while the text has changed since the
 * last answer, `ready` with that answer's problems, or `unavailable` when the host could not lint
 * it (too large to send, or no answer), when the editor's own hints still work. Nothing is saved
 * and no command runs; the call is the relay's `lint` route, which reads and writes no file. */
export type DraftLintView =
  | { state: "checking" }
  | { state: "ready"; problems: LintProblem[] }
  | { state: "unavailable" };

type Answer = { lab: WeekId; text: string; result: DraftLint };

export function useDraftLint(lab: WeekId, text: string | null): DraftLintView {
  const [answer, setAnswer] = useState<Answer | null>(null);
  /** The lab whose first lint has been scheduled, so only that first one skips the pause. */
  const started = useRef<WeekId | null>(null);
  useEffect(() => {
    if (text === null) return;
    let current = true;
    const pause = started.current === lab ? DRAFT_LINT_PAUSE_MS : 0;
    started.current = lab;
    const timer = window.setTimeout(() => {
      void lintDraft(lab, text).then((result) => {
        if (current) setAnswer({ lab, text, result });
      });
    }, pause);
    return () => {
      current = false;
      window.clearTimeout(timer);
    };
  }, [lab, text]);
  if (text === null || answer?.lab !== lab || answer.text !== text) return { state: "checking" };
  return answer.result.state === "ok"
    ? { state: "ready", problems: answer.result.problems }
    : { state: "unavailable" };
}
