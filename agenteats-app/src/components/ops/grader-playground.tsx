import { useRef, useState } from "react";
import { X } from "lucide-react";
import { TERMINAL, TONE } from "@/lib/status-tone";
import {
  calibrationLines,
  calibrationSummary,
  compareOffer,
  exampleName,
  graderEdited,
  idChips,
  rowVerdict,
  solutionAfter,
  type Chip,
  type Solution,
} from "@/lib/workshop/grader-playground";
import { GRADER_UNREADABLE_NOTE, loadSolutionGrader } from "@/lib/workshop/lab-records";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { useModal } from "@/lib/workshop/use-modal";
import { cliLab, workPath } from "@/lib/workshop/week";
import { ACTION } from "./control-styles";

const CHIP_TONE = {
  match: "neutral",
  missing: "fail",
  unexpected: "fail",
  duplicate: "fail",
} as const;

function Chips({ label, chips }: { label: string; chips: Chip[] }) {
  return (
    <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
      <span className="w-20 font-semibold text-ink-2">{label}</span>
      {chips.map((chip, index) => (
        <span
          key={`${chip.id}-${index}`}
          data-chip={chip.state}
          className={`rounded-pill px-2 py-0.5 font-mono ${TONE[CHIP_TONE[chip.state]].text} ${TONE[CHIP_TONE[chip.state]].wash}`}
        >
          {chip.id}
          {chip.state === "match" ? "" : ` (${chip.state})`}
        </span>
      ))}
      <span className="text-ink-2">count {chips.length}</span>
    </div>
  );
}

const LOCKED_NOTE =
  "Compare with the solution opens once your own grader agrees on all four examples.";

/** Midweek's grader playground (design 4.4): the participant's own `grader.py` as the host holds
 * it, each calibration example as order-ID chips with the grader's answer and the reference,
 * and the calibration in the terminal palette. It opens after the first Check my grader, so the
 * references it shows are already in the participant's own record. Compare with the solution
 * appears only once the participant's own grader agrees on all four examples, and the solution
 * itself comes from the host, which checks that again. */
export function GraderPlayground() {
  const work = useLabWork();
  const dialog = useRef<HTMLDialogElement>(null);
  const [solution, setSolution] = useState<Solution>({ state: "closed" });
  useModal(dialog, work.panel === "grader");
  const check = work.learning?.records.calibrate;
  const grader = work.files["grader.py"];
  const offer = compareOffer({
    passed: work.unlocked.has("after_grader_passes"),
    graderUnreadable: work.graderUnreadable,
  });
  const reveal = async () => {
    if (solution.state !== "closed") return;
    setSolution({ state: "reading" });
    setSolution(solutionAfter(await loadSolutionGrader(work.lab), LOCKED_NOTE));
  };
  return (
    <dialog
      ref={dialog}
      data-grader-playground
      aria-label="Grader playground"
      onClose={() => work.openPanel(null)}
      className="m-auto w-[min(64rem,calc(100vw-2rem))] rounded-card bg-raised p-5 text-ink backdrop:bg-ink/40"
    >
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-xl font-semibold">Grader playground</h2>
        <button
          type="button"
          className={ACTION}
          aria-label="Close the grader playground"
          onClick={() => work.openPanel(null)}
        >
          <X size={16} aria-hidden="true" />
        </button>
      </div>
      <p className="mt-1 max-w-[72ch] text-sm text-ink-2">
        <span className="font-semibold text-ink">Why: </span>See which order IDs your grader judged,
        and why its answer was right or wrong. Your own <code>grader.py</code> and your own check,
        read from your host.
      </p>
      {!check ? (
        <p className="mt-3 text-sm text-ink-2">It opens after your first Check my grader.</p>
      ) : (
        <>
          <ol className="mt-3 space-y-2">
            {check.rows.map((row) => {
              const chips = idChips(row.evidence);
              const verdict = rowVerdict(row);
              return (
                <li
                  key={row.id}
                  data-playground-row={exampleName(work.learning?.examples, row.id)}
                  className="rounded-sm bg-tile p-3"
                >
                  <p className="flex flex-wrap items-center gap-x-3 text-sm">
                    <span className="font-semibold">
                      {exampleName(work.learning?.examples, row.id)}
                    </span>
                    <span className={verdict === "agrees" ? "text-ink-2" : TONE.fail.text}>
                      {verdict}
                    </span>
                  </p>
                  <p className="mt-1 text-sm text-ink-2">{row.reason}</p>
                  {chips ? (
                    <>
                      <Chips label="Accepted" chips={chips.accepted} />
                      <Chips label="Committed" chips={chips.committed} />
                    </>
                  ) : (
                    <p className="mt-1 text-xs text-ink-2">
                      No checkout evidence: missing is not confirmed.
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
          <div
            className={`mt-3 rounded-card p-4 font-mono text-xs leading-relaxed ${TERMINAL.surface}`}
          >
            <p className={TERMINAL.muted}>
              {workPath(work.lab, "grader.py")}
              {graderEdited(grader?.sha256, check.artifacts) ? (
                <span data-grader-edited className={`ml-3 ${TERMINAL.fail}`}>
                  edited since this check
                </span>
              ) : null}
            </p>
            <pre className="mt-1 whitespace-pre-wrap break-words">
              {grader?.text ??
                (work.filesReadable ? "not recorded" : "Your host's copy could not be read.")}
            </pre>
          </div>
          <div
            role="log"
            aria-label="Your last grader check"
            className={`mt-3 rounded-card p-4 font-mono text-xs leading-relaxed ${TERMINAL.surface}`}
          >
            <p>
              <span className={TERMINAL.prompt}>$</span> workshop.py loop {cliLab(work.lab)} check-grader
            </p>
            {calibrationLines(check.rows).map((line) => (
              <p key={line.text} className={line.failed ? TERMINAL.fail : TERMINAL.text}>
                {line.text}
              </p>
            ))}
            <p className={TERMINAL.muted}>{calibrationSummary(check.counts)}</p>
          </div>
          {offer === "offer" ? (
            <details
              data-solution
              className="mt-3 border-t border-line"
              onToggle={(event) => event.currentTarget.open && void reveal()}
            >
              <summary className="min-h-11 cursor-pointer py-2 text-sm font-semibold">
                Compare with the solution
              </summary>
              {solution.state === "shown" ? (
                <pre
                  className={`whitespace-pre-wrap break-words rounded-card p-4 font-mono text-xs ${TERMINAL.surface}`}
                >
                  {solution.text}
                </pre>
              ) : (
                <p className="text-sm text-ink-2">
                  {solution.state === "closed" && solution.note
                    ? solution.note
                    : "Reading the solution from your host…"}
                </p>
              )}
            </details>
          ) : (
            <p data-solution-locked className="mt-3 text-sm text-ink-2">
              {offer === "unreadable" ? GRADER_UNREADABLE_NOTE : LOCKED_NOTE}
            </p>
          )}
        </>
      )}
    </dialog>
  );
}
