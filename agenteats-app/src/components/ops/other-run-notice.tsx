import { Link } from "@tanstack/react-router";
import { useState } from "react";
import { WarnMark } from "@/components/warn-mark";
import { TONE } from "@/lib/status-tone";
import { RESET_NAME } from "@/lib/workshop/lab-reset";
import { endOtherRun, type OtherRunBlock } from "@/lib/workshop/other-runs";
import { ACTION } from "./control-styles";

/** Another lab's live, unfinished run holds this lab's start: what it costs to end it, and an
 * outlined End button that is that lab's own Reset the run. Nothing ends while that lab's
 * comparison runs, so the button is not offered then. */
export function OtherRunNotice({ block, onEnded }: { block: OtherRunBlock; onEnded: () => void }) {
  const [ending, setEnding] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const name = RESET_NAME[block.lab];
  const end = async () => {
    setEnding(true);
    setProblem(null);
    const outcome = await endOtherRun(block);
    setEnding(false);
    onEnded();
    if (!outcome.ok) setProblem(outcome.reason);
  };
  return (
    <div
      data-other-run={block.lab}
      className={`mt-3 flex items-start gap-2.5 rounded-xl px-4 py-3 text-sm ${TONE.warn.panel}`}
    >
      <WarnMark />
      <div className="min-w-0">
        <p className="leading-relaxed">{block.text}</p>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <Link
            to="/lab/$eventId"
            params={{ eventId: block.lab }}
            search={block.activity === "comparison" ? { step: "evaluate" } : {}}
            className={ACTION}
          >
            Return to {name}
          </Link>
          {block.activity === "unknown" ? (
            <button type="button" className={ACTION} onClick={onEnded}>
              Check again
            </button>
          ) : null}
          {block.activity === "idle" ? (
            <button
              type="button"
              data-end-other-run={block.lab}
              className={ACTION}
              disabled={ending}
              aria-busy={ending || undefined}
              onClick={() => void end()}
            >
              {ending ? `Ending ${name}'s run…` : `End ${name}'s run`}
            </button>
          ) : null}
        </div>
        {problem ? (
          <p role="alert" className={`mt-2 ${TONE.fail.text}`}>
            {problem}
          </p>
        ) : null}
      </div>
    </div>
  );
}
