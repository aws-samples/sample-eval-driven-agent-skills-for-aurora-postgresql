import { Fragment, useCallback, useEffect, useState, type ReactNode } from "react";
import { guessRow, todosRow } from "@/lib/workshop/action-results";
import { runLead } from "@/lib/workshop/comparison-clock";
import { cardById, taskCards } from "@/lib/workshop/lab-cards";
import { useGradesHeld } from "@/lib/workshop/use-plan-judgement";
import { RUN_ROW_HELD } from "@/lib/workshop/plan-judgement";
import { GUESS_QUESTION } from "@/lib/workshop/diagnosis";
import { useGuessCommitted } from "@/lib/workshop/use-diagnosis";
import { comparisonCounts } from "@/lib/workshop/skill-comparison";
import { LAB_CLI } from "@/lib/workshop/lab-flow";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import type { LiveRunView } from "@/lib/workshop/live-run";
import type { SkillComparison as ComparisonReport } from "@/lib/workshop/skill-comparison";
import type { useLiveReceipt } from "@/lib/workshop/use-live-receipt";
import type { SkillState } from "@/lib/workshop/use-loaded-skill";
import { cliLab, type WeekId } from "@/lib/workshop/week";
import { GRADER_SOLUTION_CONFIRM } from "@/lib/workshop/lab-confirmations";
import { ActionCard } from "./action-card";
import { useGuidedView } from "@/lib/workshop/guided-context";
import { pyBlock, useOptionalPyEditors } from "@/lib/workshop/py-editors-context";
import { GraderFillCard } from "./grader-fill-card";
import { ACTION } from "./control-styles";
import { LabCommand } from "./lab-flow";
import { RelayAction } from "./relay-action";
import { AGENT_LABEL } from "@/lib/workshop/agent-name";
import { SkillComparison } from "./skill-comparison";
import { StepPanel } from "./step-panel";
import { GraderWorkedExample } from "./worked-example";
import { FAST_TRACK_GRADER_NOTE } from "@/lib/workshop/fast-track";
import { useFastTrackCredit } from "@/lib/workshop/use-fast-track-credit";

/** The cards the comparison's own controls carry, framed in place. */
const FRAMED = new Set(["diagnosis", "run-comparison"]);

/** Step 3: Evaluate as its cards. The diagnosis, the skill and Run are the comparison's own
 * controls, framed as cards; the wait, the grader edit, the labels and Check my grader follow,
 * before the step's last row. */
export function EvaluateStep({
  id,
  open,
  current,
  onReport,
  loaded,
  live,
  onRead,
}: {
  id: WeekId;
  open: boolean;
  current: ReturnType<typeof useLiveReceipt>["current"];
  onReport: (report: ComparisonReport | null, running: boolean) => void;
  loaded: SkillState;
  live: LiveRunView;
  onRead: () => void;
}) {
  const work = useLabWork();
  const solutionGrader = useFastTrackCredit()?.solution.grader === true;
  const [importSlot, setImportSlot] = useState<HTMLElement | null>(null);
  const [waitSlot, setWaitSlot] = useState<HTMLElement | null>(null);
  // The comparison's report is said in full by What your skill changed on the left; Run's row
  // keeps its check counts once every planned attempt has finished.
  const [reported, setReported] = useState<ComparisonReport | null>(null);
  const gradesWait = useGradesHeld(id, reported, false);
  const report = useCallback(
    (next: ComparisonReport | null, running: boolean) => {
      setReported(running ? null : next);
      onReport(next, running);
    },
    [onReport],
  );
  const [guessSaved] = useGuessCommitted(id);
  const rowLine = useCallback(
    (cardId: string) => {
      if (cardId === "diagnosis") return guessRow(guessSaved);
      if (cardId === "run-comparison" && reported)
        return gradesWait ? RUN_ROW_HELD : comparisonCounts(reported, id);
      return undefined;
    },
    [id, guessSaved, reported, gradesWait],
  );
  const grader = useOptionalPyEditors()?.grader;
  // The guess and the comparison read as the prototype has them: its question, and what Run does.
  const frame = useCallback(
    (cardId: string, content: ReactNode) => (
      <ActionCard
        card={cardById(id, cardId)}
        doneLine={rowLine(cardId)}
        look={
          cardId === "diagnosis"
            ? {
                lead: `${GUESS_QUESTION[id]} Pick one to start from, or write your own. Nothing grades it.`,
              }
            : cardId === "run-comparison"
              ? { lead: runLead(id) }
              : undefined
        }
      >
        {content}
      </ActionCard>
    ),
    [id, rowLine],
  );
  // The solution grader is offered only once the grader work is reached.
  const graderReached = (useGuidedView("fix-grader") ?? "hidden") !== "hidden";
  const held = new Set(["grader-solution"]);
  const after = taskCards(id, "evaluate")
    .filter((card) => !FRAMED.has(card.id))
    .map((card) => (
      <Fragment key={card.id}>
        {card.kind === "edit" ? <GraderWorkedExample lab={id} /> : null}
        {card.action === "loop-calibrate" && solutionGrader ? (
          <p data-fast-track-grader-note className="mb-2 text-sm text-ink-2">
            {FAST_TRACK_GRADER_NOTE}
          </p>
        ) : null}
        <ActionCard
          card={card}
          view={held.has(card.id) && !graderReached ? "hidden" : undefined}
          doneLine={card.kind === "edit" ? todosRow(1) : undefined}
        >
          {card.kind === "edit" ? (
            <GraderFillCard lab={id} editor={grader} />
          ) : card.id === "grader-solution" ? (
            <RelayAction
              lab={id}
              card={card}
              expectedRun={null}
              blocked={null}
              confirm={GRADER_SOLUTION_CONFIRM}
              onSettled={() => grader?.reload()}
            />
          ) : card.action ? (
            <>
              <RelayAction
                lab={id}
                card={card}
                expectedRun={null}
                blocked={card.action === "loop-calibrate" ? pyBlock(grader) : null}
                auto={
                  card.action === "loop-calibrate" ? (grader?.autoFor("calibrate") ?? null) : null
                }
                beforeRun={
                  card.action === "loop-calibrate" && grader
                    ? async () => (await grader.saveBeforeCheck("calibrate")) === "saved"
                    : undefined
                }
              />
              {id === "midweek" && work.unlocked.has("after_first_calibration") ? (
                <button
                  type="button"
                  data-open-card="grader"
                  className={`${ACTION} mt-2`}
                  onClick={() => work.openPanel("grader")}
                >
                  Open the grader playground
                </button>
              ) : null}
            </>
          ) : null}
        </ActionCard>
      </Fragment>
    ));
  // Once Check my grader agrees, the grader.py the card opened has done its work: the panel goes
  // back to the Trace while the comparison runs, or to the result after it, unless the file has
  // unsaved changes or the participant chose the editor in the switch.
  const editors = useOptionalPyEditors();
  const graderChecked = useGuidedView("check-grader") === "done";
  const giveBack =
    graderChecked &&
    editors?.view.evaluate === "file" &&
    editors.openedBy.evaluate === "card" &&
    !editors.grader.dirty;
  const setPyView = editors?.setView;
  useEffect(() => {
    if (giveBack && setPyView) setPyView("evaluate", "main");
  }, [giveBack, setPyView]);
  return (
    <StepPanel
      id="evaluate"
      open={open}
      heading="Evaluate"
      deeper={
        <>
          <section aria-label="How the comparison works" data-comparison-reading>
            <h4 className="text-sm font-semibold">How the comparison works</h4>
            <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
              The {AGENT_LABEL} investigates this live incident twice, without your skill and with
              it. Two AI reviewers grade both answers on the same seven checks; only an agreed Pass
              counts.
            </p>
          </section>
          <section aria-label="Inspect before you compare" data-inspect-reading>
            <h4 className="text-sm font-semibold">Inspect before you compare</h4>
            <LabCommand
              command={
                live.state === "ok" && live.status.state === "incident"
                  ? `${LAB_CLI} live ${cliLab(id)} inspect`
                  : live.state === "ok" && live.status.state === "started"
                    ? `${LAB_CLI} status ${cliLab(id)}\n${LAB_CLI} live ${cliLab(id)} inspect`
                    : `${LAB_CLI} live ${cliLab(id)} start\n${LAB_CLI} live ${cliLab(id)} inject\n${LAB_CLI} live ${cliLab(id)} inspect`
              }
              label="Copy incident commands"
            />
            <p className="mt-3 max-w-[65ch] text-sm text-ink-2">
              If you already started this incident, run only inspect, and before you select Run live
              comparison: <code>inspect</code> refuses while a comparison runs, because its database
              session would appear in what the agent reads. While it runs, <code>watch</code>,
              CloudWatch and Database Insights show the same incident without a session.
            </p>
          </section>
          <section aria-label="While the comparison runs" data-wait-reading>
            <h4 className="text-sm font-semibold">While the comparison runs</h4>
            <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
              The agent&apos;s calls arrive in the Trace. A practice question and where to look in
              Code Editor and CloudWatch show here while it runs.
            </p>
            <div ref={setWaitSlot} />
          </section>
          <section aria-label="Working from a downloaded file?" data-import-comparison>
            <h4 className="text-sm font-semibold">Working from a downloaded file?</h4>
            <p className="mt-1 max-w-[65ch] text-sm leading-relaxed text-ink-2">
              The comparison runs here, and Reopen lists the ones kept for you. Use a file only if
              you saved one with Download comparison.
            </p>
            <div ref={setImportSlot} />
          </section>
        </>
      }
    >
      <SkillComparison
        key={id}
        scenario={id}
        receipt={current}
        onReport={report}
        loaded={loaded}
        live={live}
        onRead={onRead}
        frame={frame}
        after={after}
        importSlot={importSlot}
        waitSlot={waitSlot}
        open={open}
      />
    </StepPanel>
  );
}
