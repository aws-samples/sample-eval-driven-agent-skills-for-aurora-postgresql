import { useEffect, useRef } from "react";
import { answeredBy, useAnswerArrival } from "@/lib/workshop/answer-arrival";
import { Route as RootRoute } from "@/routes/__root";
import { useFileEditor } from "@/lib/workshop/use-file-editor";
import { Link } from "@tanstack/react-router";
import { ArrowRight, Check } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import type { EvalLearningRecord } from "@/lib/workshop/eval-loop";
import { answerRow as answerRowOf } from "@/lib/workshop/action-results";
import { reservedCaseResult } from "@/lib/workshop/reserved-case";
import { finishFilled } from "@/lib/workshop/do-next";
import { useDoNext } from "@/lib/workshop/do-next-context";
import { RESERVED_WAITS, runBlock } from "@/lib/workshop/lab-action-job";
import { taskCards } from "@/lib/workshop/lab-cards";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import type { LiveRun } from "@/lib/workshop/live-run";
import { receiptOutcomes, type LiveReceipt } from "@/lib/workshop/live-receipt";
import { personById, type Person } from "@/lib/workshop/people";
import type { StepId, StepState } from "@/lib/workshop/steps";
import type { useLiveReceipt } from "@/lib/workshop/use-live-receipt";
import {
  CUSTOMER_ANSWER,
  DAY,
  WEEK,
  WEEK_IDS,
  leadCustomerOf,
  workPath,
  type WeekId,
} from "@/lib/workshop/week";
import { ActionCard } from "./action-card";
import { ACTION, LINK, PRIMARY } from "./control-styles";
import { ExportKit } from "./export-kit";
import { DecisionForm } from "./eval-forms";
import { EvidenceTrail } from "./evidence-trail";
import { RepairReading } from "./incident-reading";
import { KeyTakeaways, KeyTakeawaysButton } from "./key-takeaways";
import { LabReturn, TakeHome } from "./lab-flow";
import { RelayAction } from "./relay-action";
import { NotesBox } from "./notes-box";
import { StepPanel } from "./step-panel";

type Incident = (typeof WEEK)[number];

/** Try the reserved case's finding in plain words, under the command's own result line. */
function ReservedCaseResult({ learning }: { learning: EvalLearningRecord | null }) {
  const result = reservedCaseResult(learning);
  if (!result) return null;
  const tone = result.passed ? TONE.neutral : TONE.warn;
  return (
    <p
      data-reserved-result={result.passed ? "handled" : "not-handled"}
      className={`mt-2 max-w-full break-words rounded-sm px-3 py-2 text-sm ${tone.text} ${tone.wash}`}
    >
      {result.text}
    </p>
  );
}

const NEXT_IN_STUDIO: Record<WeekId, string> = {
  midweek: "Next in Workshop Studio: Lab 2: Friday Frenzy.",
  friday: "Next in Workshop Studio: Lab 3: Super Bowl Sunday.",
  superbowl: "Next in Workshop Studio: Wrap-up.",
};

/** What Finish says of a RECOVERED receipt whose run the page could not confirm: with the
 * loaders, to load the receipt again; without them, that this deployment cannot confirm a run,
 * so the lab cannot be finished here. */
function unconfirmedNote(run: string, canConfirm: boolean): string {
  return canConfirm
    ? `Your receipt reads RECOVERED, but this page could not confirm that ${run} is your current run. Return to this tab, or select Finish and reconcile in 5 Operate again, to read it once more.`
    : "Your receipt reads RECOVERED, but this deployment cannot confirm your current run, so Return to customer cannot be finished here.";
}

/** Step 6's close: finish the lab once the current run's receipt is RECOVERED, then go on.
 * Finish is the step's filled action only while that receipt is confirmed; then the next lab
 * is, but only when the Do next bar offers nothing (`finishFilled`). A RECOVERED receipt whose run the page could not confirm leaves Finish disabled, and the
 * note names what to do instead. */
function FinishLab({
  id,
  title,
  finishable,
  unconfirmed,
  canConfirm,
  finished,
  onFinish,
}: {
  id: WeekId;
  title: string;
  /** Operate is done: the current run's receipt is RECOVERED. */
  finishable: boolean;
  /** The run of a RECOVERED receipt this page could not confirm as current, if any. */
  unconfirmed: string | null;
  /** The deployment offers the loaders, which can confirm the current run. */
  canConfirm: boolean;
  finished: boolean;
  onFinish: () => void;
}) {
  const next = WEEK_IDS[WEEK_IDS.indexOf(id) + 1];
  const fill = finishFilled(finished, useDoNext().next);
  const note = finished
    ? `You finished ${title}.`
    : finishable
      ? "Your receipt proves recovery. Finish the lab when you are ready."
      : unconfirmed
        ? unconfirmedNote(unconfirmed, canConfirm)
        : "Finishing needs your current run's RECOVERED receipt, loaded in 5 Operate.";
  return (
    <div data-finish-row className="mt-4 flex flex-wrap items-center justify-end gap-x-5 gap-y-2">
      <Link
        to="/lab"
        activeOptions={{ exact: true }}
        className={`${fill && !next ? PRIMARY : LINK} mr-auto`}
      >
        Back to the week
      </Link>
      {!finished ? (
        <button
          type="button"
          data-finish-lab
          data-card-run="finish-lab"
          aria-disabled={finishable ? undefined : true}
          aria-describedby="finish-lab-note"
          onClick={() => finishable && onFinish()}
          className={`${finishable ? PRIMARY : ACTION} aria-disabled:cursor-not-allowed aria-disabled:opacity-60`}
        >
          Finish {title}
        </button>
      ) : null}
      {next && finished ? (
        <Link to="/lab/$eventId" params={{ eventId: next }} className={fill ? PRIMARY : LINK}>
          Continue to {DAY[next]} <ArrowRight aria-hidden="true" size={16} />
        </Link>
      ) : null}
      <p id="finish-lab-note" className="basis-full text-sm text-ink-2">
        {note} {NEXT_IN_STUDIO[id]}
      </p>
    </div>
  );
}

/** The lab's lead customer beside their completed lab, with a check in the proven colour. */
function CompletionPortrait({ id }: { id: WeekId }) {
  const lead = personById(leadCustomerOf(id).person_id);
  if (!lead) return <Check aria-hidden="true" size={28} className={TONE.proven.text} />;
  return (
    <span className="relative shrink-0 self-start">
      <img src={lead.portrait} alt="" className="size-24 rounded-full object-cover" />
      <span
        aria-hidden="true"
        className={`absolute -bottom-1 -right-1 grid size-8 place-items-center rounded-full text-canvas ${TONE.proven.mark}`}
      >
        <Check size={18} strokeWidth={3} />
      </span>
    </span>
  );
}

/** What the receipt's own passing checks observed for the customer, such as "52456 of 52456
 * accepted orders committed". */
function CompletionEvidence({ receipt }: { receipt: LiveReceipt }) {
  const shown = receiptOutcomes(receipt).filter((row) => row.status === "PASS" && row.detail);
  if (!shown.length) return null;
  return (
    <ul data-completion-evidence className="mt-3 space-y-1 break-words text-sm leading-relaxed">
      {shown.map((row) => (
        <li key={row.id}>
          <span className="font-semibold">{row.label}:</span> {row.detail}
        </li>
      ))}
    </ul>
  );
}

/** Step 6: Return to customer: the answer to the customer, its cards and Finish. The lab so far
 * and the receipt's snapshot are the task's left panel (`ReceiptSnapshot`). */
export function ReturnStep({
  id,
  open,
  receiptState,
  confirmed,
  person,
  incident,
  states,
  canConfirm,
  live,
  onFinish,
}: {
  id: WeekId;
  open: boolean;
  live: LiveRun | null;
  receiptState: ReturnType<typeof useLiveReceipt>;
  confirmed: ReturnType<typeof useLiveReceipt>["confirmed"];
  person: Person;
  incident: Incident;
  states: Record<StepId, StepState>;
  canConfirm: boolean;
  onFinish: () => void;
}) {
  const work = useLabWork();
  const { gate } = RootRoute.useLoaderData();
  const notes = useFileEditor(id, "worksheet.md", gate.workspaceFiles, open);
  const answerArrives = useAnswerArrival(id, answeredBy(confirmed), open);
  // Finish moves into the completion section once the lab is finished, so the focus follows the
  // task's own state here, which stays mounted, never Finish's.
  const finished = states.return === "done";
  const wasFinished = useRef(finished);
  useEffect(() => {
    if (finished && !wasFinished.current)
      document.getElementById("lab-completion-heading")?.focus();
    wasFinished.current = finished;
  }, [finished]);
  // The Answer card's row keeps the receipt that answers it, as Finish and reconcile's row does.
  const answerRow = answerRowOf(confirmed);
  const finishRow = (
    <FinishLab
      id={id}
      title={incident.title}
      finishable={states.operate === "done"}
      unconfirmed={
        receiptState.current?.recovered === true && states.operate !== "done"
          ? receiptState.current.run_id
          : null
      }
      canConfirm={canConfirm}
      finished={states.return === "done"}
      onFinish={onFinish}
    />
  );
  return (
    <StepPanel
      id="return"
      open={open}
      heading="Return to customer"
      deeper={
        <>
          <TakeHome />
          <RepairReading id={id} />
        </>
      }
    >
      {states.return === "done" && confirmed?.recovered ? (
        <section
          aria-labelledby="lab-completion-heading"
          data-lab-complete={id}
          className={`my-5 flex flex-col gap-5 rounded-xl p-5 sm:flex-row sm:items-start sm:p-6 ${TONE.proven.wash}`}
        >
          <CompletionPortrait id={id} />
          <div className="min-w-0">
            <h3
              id="lab-completion-heading"
              tabIndex={-1}
              className="text-2xl font-semibold leading-tight"
            >
              {`Congratulations. ${incident.title} is complete.`}
            </h3>
            <p className="mt-3 text-base leading-relaxed">
              {id === "superbowl"
                ? "Your receipt shows you preserved the delivery bookmark, delivered your run's orders once, and proved the session table could be reclaimed. That is more than a successful command: it is recovery you can explain to the customer."
                : id === "friday"
                  ? "Your receipt shows checkout recovered at Red Hook Wings and each payout due in this run was paid exactly once."
                  : "Your receipt shows you restored checkout in your live run, kept the fix through a restart, and accounted for every accepted order."}
            </p>
            <CompletionEvidence receipt={confirmed} />
            <p className="mt-3 text-sm leading-relaxed">
              Keep your SKILL.md, evaluator.py and recovery receipt. {NEXT_IN_STUDIO[id]}
            </p>
            {states.evaluate !== "done" ? (
              <p className="mt-3 text-sm font-semibold">
                Your agent comparison is still incomplete. Note its missing or failed attempts; this
                completion records your executed recovery.
              </p>
            ) : null}
            <p className="mt-3 break-all font-mono text-xs">{confirmed.run_id}</p>
            {finishRow}
            <KeyTakeawaysButton lab={id} />
          </div>
        </section>
      ) : null}
      {confirmed?.recovered ? <KeyTakeaways lab={id} receipt={confirmed} /> : null}
      {taskCards(id, "return").map((card) => (
        <ActionCard
          key={card.id}
          card={card}
          view={card.id === "answer-customer" && answerArrives ? "current" : undefined}
          doneLine={
            card.id === "answer-customer"
              ? answerRow?.text
              : card.id === "finish-lab" && finished
                ? `${incident.title} is complete`
                : undefined
          }
          doneTone={card.id === "answer-customer" ? answerRow?.tone : undefined}
        >
          {card.id === "answer-customer" ? (
            <>
              <LabReturn
                receipt={confirmed}
                unconfirmed={receiptState.unconfirmed?.run_id ?? null}
                customerName={person.name}
                answer={CUSTOMER_ANSWER[id]}
                next={
                  <Link
                    to="/lab/$eventId"
                    params={{ eventId: id }}
                    search={{ step: "operate" }}
                    data-answer-next="operate"
                    className={LINK}
                  >
                    Go to 5 Operate <ArrowRight size={16} aria-hidden="true" />
                  </Link>
                }
              />
              <NotesBox lab={id} editor={notes} />
            </>
          ) : card.action === "loop-held-out" ? (
            <>
              <RelayAction
                lab={id}
                card={card}
                expectedRun={null}
                blocked={work.unlocked.has("after_grader_passes") ? null : RESERVED_WAITS}
              />
              <ReservedCaseResult learning={work.learning} />
            </>
          ) : card.id === "decide" ? (
            <DecisionForm lab={id} card={card} />
          ) : card.id === "export-kit" ? (
            <>
              <ExportKit lab={id} card={card} />
              {confirmed?.recovered ? <KeyTakeawaysButton lab={id} /> : null}
            </>
          ) : card.id === "finish-lab" ? (
            <>
              <EvidenceTrail lab={id} states={states} />
              {states.return === "done" ? null : finishRow}
            </>
          ) : card.id === "reset" ? (
            <RelayAction
              lab={id}
              card={card}
              expectedRun={live?.run_id ?? null}
              blocked={runBlock("live-stop", live)}
              confirm={{
                question: "Reset the run?",
                text: `Reset stops this run's services. Its evidence stays in ${workPath(id, "live/")}. A comparison or receipt can no longer record this run; start a new run to start the incident again. Your skill, rubric, grader.py, evaluator.py, notes and results are kept.`,
                button: "Reset now",
              }}
            />
          ) : null}
        </ActionCard>
      ))}
    </StepPanel>
  );
}
