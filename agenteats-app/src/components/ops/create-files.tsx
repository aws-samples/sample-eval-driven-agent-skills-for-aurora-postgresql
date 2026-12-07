import { useEffect } from "react";
import { TONE } from "@/lib/status-tone";
import { useCreateFilesShown } from "@/lib/workshop/create-files-shown";
import { LAB_CLI } from "@/lib/workshop/lab-flow";
import { useLabAction } from "@/lib/workshop/use-lab-action";
import { cliLab, type WeekId } from "@/lib/workshop/week";
import { PRIMARY } from "./control-styles";

/** A panel whose file the lab folder no longer holds (Write skill's `SKILL.md`, or `file`): one
 * button that runs the CLI's `init` through the lab actions (`lab_actions.py`). `init` keeps any
 * file already there and writes each missing one from the lab's starter, never the solution, so
 * pressing it can only add what is missing. It is the view's one filled action while it shows, so
 * the task's own card buttons are outlined meanwhile (`files-missing.ts`). When the file exists
 * the editor takes over by itself; `onCreated` asks it to read the file now rather than at its
 * next turn. */
export function CreateFiles({
  lab,
  file = null,
  onCreated,
}: {
  lab: WeekId;
  /** The missing file this panel edits; Write skill's panel, when it is the whole set, omits it. */
  file?: string | null;
  onCreated: () => void;
}) {
  const show = useCreateFilesShown((state) => state.show);
  useEffect(() => show(), [show]);
  const action = useLabAction(lab, "init", (job) => {
    if (job.status === "completed") onCreated();
  });
  const job = action.job;
  const stopped = job && job.status !== "running" && job.status !== "completed";
  return (
    <div data-skill-create className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          data-skill-create-run
          className={PRIMARY}
          disabled={action.running || action.canRetry}
          aria-busy={action.running || undefined}
          onClick={() => action.run(null)}
        >
          {action.running ? "Creating…" : "Create my files"}
        </button>
        <span className="text-xs text-ink-3">
          {file
            ? `Puts back ${file} and any other starting file that is missing.`
            : "Adds SKILL.md, evaluator.py and worksheet.md to your lab folder."}
        </span>
      </div>
      {job?.status === "completed" ? (
        <p role="status" className="text-sm text-ink-2">
          Created. Opening your {file ?? "SKILL.md"}.
        </p>
      ) : null}
      {stopped ? (
        <p role="alert" className={`text-sm ${TONE.fail.text}`}>
          {job.reason ?? job.message} If it keeps failing, run{" "}
          <code>{`${LAB_CLI} init ${cliLab(lab)}`}</code> in Code Editor&apos;s terminal.
        </p>
      ) : null}
      {action.error ? (
        <p role="alert" className={`text-sm ${TONE.fail.text}`}>
          {action.error}
        </p>
      ) : null}
      {action.canRetry ? (
        <button type="button" className="text-sm underline" onClick={action.retry}>
          Retry same request
        </button>
      ) : null}
    </div>
  );
}
