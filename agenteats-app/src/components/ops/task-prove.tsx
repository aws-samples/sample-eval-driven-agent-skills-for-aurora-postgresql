import { Fragment, useId } from "react";
import { resultLine, todosRow } from "@/lib/workshop/action-results";
import { commandArgv, taskCards, type LabCard } from "@/lib/workshop/lab-cards";
import { latestRecord } from "@/lib/workshop/lab-records";
import { useGuidedPlan, useGuidedView } from "@/lib/workshop/guided-context";
import { stepCards } from "@/lib/workshop/guided-cards";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { usePracticeUnchecked } from "@/lib/workshop/use-check-results";
import type { labFlow } from "@/lib/workshop/lab-bundle";
import type { useLabReports } from "@/lib/workshop/use-lab-reports";
import type { Person } from "@/lib/workshop/people";
import { GATE_HINT, WEEK, type WeekId, leadCustomerOf } from "@/lib/workshop/week";
import { ActionCard, CardResult, NowLine } from "./action-card";
import { SOLUTION_CONFIRM } from "@/lib/workshop/lab-confirmations";
import { pyBlock, useOptionalPyEditors } from "@/lib/workshop/py-editors-context";
import { RECOVERY_TODOS, todosOpen } from "@/lib/workshop/recovery-todos";
import { ACTION, PRIMARY } from "./control-styles";
import { RecoveryFillCard } from "./recovery-fill-card";
import { LabResults, ReportFileImport, SubmitReportStatus } from "./lab-flow";
import { ParticipantResults } from "./participant-results";
import { RelayAction } from "./relay-action";
import { AboutTask, StepPanel } from "./step-panel";
import { RecoveryWorkedExample } from "./worked-example";

type Incident = (typeof WEEK)[number];
type SceneCustomer = ReturnType<typeof leadCustomerOf>;

/** The grade card's Do slot: open both answers (the form is there), then the compare result. */
function GradeAnswersDo({ lab, card, ready }: { lab: WeekId; card: LabCard; ready: boolean }) {
  const work = useLabWork();
  const reasonId = useId();
  const compare = work.learning?.records.compare;
  const current = useGuidedView(card.id) === "current";
  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <button
          type="button"
          data-card-run={card.id}
          className={current && ready ? PRIMARY : ACTION}
          disabled={!ready}
          aria-describedby={ready ? undefined : reasonId}
          onClick={() => work.openPanel("answers")}
        >
          Read both answers and grade them
        </button>
        {ready ? null : (
          <p id={reasonId} data-card-reason className="text-xs text-ink-3">
            Both answers appear once your comparison has finished.
          </p>
        )}
      </div>
      <CardResult
        result={resultLine(lab, card, {
          job: null,
          record: latestRecord(work.journal, commandArgv(card)),
          checkout: null,
          calibration: null,
        })}
      />
      {compare ? (
        <p className="mt-2 max-w-[65ch] text-sm">
          {compare.regression
            ? "With skill did worse: the Without skill answer passed your criterion and the With skill answer did not."
            : "Read each result. A tie, or a passing Without skill answer, is a valid result."}
        </p>
      ) : null}
    </div>
  );
}

/** Step 4: Prove recovery as its cards (write the recovery check, check it, the optional solution,
 * Submit, grade both answers), or the participant's own results without a
 * guided flow. `answers` says both answers can open. */
export function ProveStep({
  id,
  open,
  flow,
  reportState,
  person,
  customer,
  incident,
  answers,
}: {
  id: WeekId;
  open: boolean;
  flow: ReturnType<typeof labFlow>;
  reportState: ReturnType<typeof useLabReports>;
  person: Person;
  customer: SceneCustomer;
  incident: Incident;
  answers: boolean;
}) {
  const editors = useOptionalPyEditors();
  const evaluator = editors?.evaluator;
  const grader = editors?.grader;
  const practiceUnchecked = usePracticeUnchecked(id, evaluator);
  const saveFirst = (tag: string) =>
    evaluator ? async () => (await evaluator.saveBeforeCheck(tag)) === "saved" : undefined;
  // While a TODO is still to fill, the TODO card is the one step shown, as the prototype has it;
  // Check my recovery check follows once the block holds no TODO (or the file cannot be read).
  const filling =
    evaluator?.status === "reading" ||
    (evaluator?.status === "ready" && evaluator.saved !== null && todosOpen(id, evaluator.saved));
  // The TODO card folds to its row once no TODO is left, whatever the plan still says of it (it
  // finishes with Check my recovery check), so the top line counts it done then.
  const written = evaluator?.status === "ready" && !filling;
  const plan = useGuidedPlan();
  const marks = (() => {
    let now = false;
    return stepCards(id, "prove").map((card) => {
      if (card.kind === "edit") {
        if (written) return "done" as const;
        now = true;
        return "now" as const;
      }
      const view = plan?.[card.id];
      if (view === "done") return "done" as const;
      if (view === "current" && !now) {
        now = true;
        return "now" as const;
      }
      return "todo" as const;
    });
  })();
  const todos = RECOVERY_TODOS[id].todos.length;
  return (
    <StepPanel
      id="prove"
      open={open}
      heading="Prove recovery"
      deeper={
        <>
          <AboutTask
            text={`Write a recovery check that rejects incomplete repairs. ${GATE_HINT[id]}`}
          />
          <ReportFileImport state={reportState} />
        </>
      }
    >
      {flow ? (
        <>
          {taskCards(id, "prove").map((card) => (
            <Fragment key={card.id}>
              {card.kind === "edit" && !written ? <RecoveryWorkedExample lab={id} /> : null}
              <ActionCard
                card={card}
                view={
                  card.kind === "edit" && written
                    ? "done"
                    : filling && card.id === "check-recovery"
                      ? "hidden"
                      : undefined
                }
                doneLine={card.kind === "edit" ? todosRow(todos) : undefined}
                look={{ eyebrow: <NowLine task="Prove recovery" marks={marks} /> }}
              >
                {card.kind === "edit" ? (
                  <RecoveryFillCard lab={id} card={card} editor={evaluator} />
                ) : card.id === "solution" ? (
                  <RelayAction
                    lab={id}
                    card={card}
                    expectedRun={null}
                    blocked={null}
                    confirm={SOLUTION_CONFIRM}
                    onSettled={() => {
                      evaluator?.reload();
                      grader?.reload();
                    }}
                  />
                ) : card.id === "grade-answers" ? (
                  <GradeAnswersDo lab={id} card={card} ready={answers} />
                ) : card.id === "submit" ? (
                  <>
                    <RelayAction
                      lab={id}
                      card={card}
                      expectedRun={null}
                      blocked={pyBlock(evaluator)}
                      auto={evaluator?.autoFor("submit") ?? null}
                      beforeRun={saveFirst("submit")}
                      onSettled={(job) => {
                        if (job.status === "completed") void reportState.refresh();
                      }}
                    />
                    {/* Submit's report appears here by itself once it ran, with what it found. */}
                    <SubmitReportStatus state={reportState} />
                    <LabResults
                      reports={reportState.reports}
                      currentEvaluator={reportState.currentEvaluator}
                    />
                  </>
                ) : card.action ? (
                  <>
                    {card.action === "check" && practiceUnchecked ? (
                      <p data-practice-unchecked className="mb-2 text-sm text-ink-2">
                        The practice cases have not been checked for the evaluator.py you saved.
                        Select {card.button} to check it.
                      </p>
                    ) : null}
                    <RelayAction
                      lab={id}
                      card={card}
                      expectedRun={null}
                      blocked={card.action === "check" ? pyBlock(evaluator) : null}
                      auto={card.action === "check" ? (evaluator?.autoFor("check") ?? null) : null}
                      beforeRun={card.action === "check" ? saveFirst("check") : undefined}
                      hideDoneResult={card.action === "check" && practiceUnchecked}
                    />
                  </>
                ) : null}
              </ActionCard>
            </Fragment>
          ))}
        </>
      ) : (
        <ParticipantResults
          id={id}
          customerName={person.name}
          customerStory={customer.story}
          question={incident.lab_question}
        />
      )}
    </StepPanel>
  );
}
