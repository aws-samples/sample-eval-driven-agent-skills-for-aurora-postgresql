import { useRef, useState } from "react";
import { RotateCcw, X } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { useOptionalFastTrack } from "@/lib/workshop/fast-track-context";
import { forgetLab } from "@/lib/workshop/lab-storage";
import {
  defaultChoice,
  hasWorkers,
  commandResetBlock,
  RESET_NAME,
  resetButton,
  resetLab,
  RESET_DEPS,
  runResetBlock,
  type ResetChoice,
} from "@/lib/workshop/lab-reset";
import type { CustomerAction } from "@/lib/workshop/customer-incident";
import type { LiveRun } from "@/lib/workshop/live-run";
import { useModal } from "@/lib/workshop/use-modal";
import { workPath, type WeekId } from "@/lib/workshop/week";
import { ACTION, CHOICE, PRIMARY } from "./control-styles";

/** Reset in the lab's title row, after Fast track: outlined, never the view's filled action. Its
 * sheet offers Reset the run, which keeps every file, or Start the lab over, which resets the run
 * and then gives the participant fresh files; either opens 1 Customer impact again. */
export function LabResetButton({
  lab,
  live,
  running,
}: {
  lab: WeekId;
  live: LiveRun | null;
  /** The customer command running on this lab, if the page knows of one. */
  running: CustomerAction | null;
}) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        data-lab-reset-open
        aria-haspopup="dialog"
        className="ml-1 inline-flex min-h-9 shrink-0 items-center gap-1.5 rounded-pill border border-line-strong bg-raised px-3 text-sm font-semibold text-ink hover:bg-tile focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
        onClick={() => setOpen(true)}
      >
        <RotateCcw size={16} aria-hidden="true" />
        Reset {RESET_NAME[lab]}
      </button>
      {open ? (
        <LabResetSheet lab={lab} live={live} running={running} onClose={() => setOpen(false)} />
      ) : null}
    </>
  );
}

function LabResetSheet({
  lab,
  live,
  running,
  onClose,
}: {
  lab: WeekId;
  live: LiveRun | null;
  running: CustomerAction | null;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  useModal(dialog, true);
  const fast = useOptionalFastTrack();
  const name = RESET_NAME[lab];
  const held = commandResetBlock(running);
  const runBlock = held ?? runResetBlock(live);
  const [choice, setChoice] = useState<ResetChoice | null>(defaultChoice(live));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function go() {
    if (choice === null) return;
    setBusy(true);
    setError(null);
    const outcome = await resetLab(lab, choice, live, {
      ...RESET_DEPS,
      stopFastTrack: fast?.session ? () => fast.stop(null) : undefined,
    });
    if (!outcome.ok) {
      setBusy(false);
      setError(outcome.reason);
      return;
    }
    if (choice === "lab") forgetLab(lab);
    window.location.assign(`/lab/${lab}?step=impact`);
  }
  const option = (value: ResetChoice, title: string, text: string, disabled: string | null) => (
    <button
      type="button"
      data-reset-choice={value}
      aria-pressed={choice === value}
      disabled={busy || disabled !== null}
      className={CHOICE}
      onClick={() => setChoice(value)}
    >
      <span className="block font-semibold">{title}</span>
      <span className="mt-0.5 block leading-relaxed text-ink-2">{disabled ?? text}</span>
    </button>
  );
  return (
    <dialog
      ref={dialog}
      data-lab-reset-sheet
      aria-labelledby="lab-reset-title"
      onClose={onClose}
      className="m-auto max-h-[calc(100dvh-2rem)] w-[min(36rem,calc(100vw-2rem))] overflow-y-auto rounded-card bg-raised p-5 text-ink backdrop:bg-ink/40 sm:p-6"
    >
      <div className="flex items-start justify-between gap-3">
        <h2 id="lab-reset-title" className="text-xl font-semibold">
          Reset {name}
        </h2>
        <button type="button" className={ACTION} aria-label="Close reset" onClick={onClose}>
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      <div className="mt-4 grid gap-3">
        {option(
          "run",
          "Reset the run",
          `Stops ${name}'s live services. Your SKILL.md, evaluator.py, notes and results stay, and every database row stays as evidence; Start traffic begins a new run.`,
          runBlock,
        )}
        {option(
          "lab",
          `Start ${name} over`,
          `Resets the run if one is live, then moves every file in ${workPath(lab, "")} to my-work/.archive/ and gives you fresh ones, so you start again at step 1. Your receipt, report and exported kits move too: Your week so far and Download available kits stop showing them until you finish ${name} again. Export your kit first to keep it. Nothing is deleted.`,
          held,
        )}
      </div>
      {fast?.session ? <p className="mt-3 text-sm text-ink-2">Fast track stops too.</p> : null}
      {error ? (
        <p role="alert" className={`mt-3 text-sm ${TONE.fail.text}`}>
          {error}
        </p>
      ) : null}
      <div className="mt-5 flex flex-wrap gap-3">
        <button
          type="button"
          data-lab-reset-go={choice ?? "none"}
          className={PRIMARY}
          disabled={
            busy || choice === null || held !== null || (choice === "run" && runBlock !== null)
          }
          aria-busy={busy || undefined}
          onClick={() => void go()}
        >
          {busy
            ? choice === "run" || hasWorkers(live)
              ? "Resetting the run…"
              : "Starting over…"
            : resetButton(lab, choice)}
        </button>
        <button type="button" className={ACTION} disabled={busy} onClick={onClose}>
          Cancel
        </button>
      </div>
    </dialog>
  );
}
