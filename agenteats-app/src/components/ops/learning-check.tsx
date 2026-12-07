import { Info } from "lucide-react";
import { type ReactNode } from "react";
import { TONE } from "@/lib/status-tone";
import { CardGateContext, useCardGate } from "@/lib/workshop/card-gate";
import { answerCheck, useLearningAnswer } from "@/lib/workshop/learning-answers";
import {
  gateOf,
  predictHintLine,
  revealHead,
  revealShown,
  type LearningCheck,
} from "@/lib/workshop/learning-checks";
import type { WeekId } from "@/lib/workshop/week";
import { FUN_CHIP } from "@/lib/workshop/fun-label";
import { useTip } from "@/lib/workshop/use-tip";
import { TipBubble } from "./tip";
import { CHOICE } from "./control-styles";

/** The gate for a control drawn by a component that cannot read it as a hook. */
export function CardGate({ children }: { children: (gate: string | null) => ReactNode }) {
  return <>{children(useCardGate())}</>;
}

/** Predict first, or Choose the fix, on the card it is asked on, above the card's own controls,
 * which wait for it (`gateOf`). A wrong fix says why at once; the right one lets the action run.
 * Every card is drawn through it, with or without a question, so the card's own controls keep
 * their place, and what they hold (a loader's result), when the question goes. */
export function LearningAsk({
  lab,
  check,
  children,
}: {
  lab: WeekId;
  check: LearningCheck | null;
  children: ReactNode;
}) {
  const answer = useLearningAnswer(lab, check?.id ?? "");
  return (
    <>
      {check ? <Question lab={lab} check={check} answer={answer} /> : null}
      <CardGateContext.Provider value={check ? gateOf(check, answer) : null}>
        {children}
      </CardGateContext.Provider>
    </>
  );
}

/** What Choose the fix does to the lab, said under its question. A prediction says its own in
 * the (i) beside its heading. */
const PREDICT_TIP =
  "Any answer continues, and nothing is graded. It is just for you to compare with what happens. Your answer stays in this browser.";

/** The "Just for fun, not graded" chip with its (i): a real button whose text shows on hover,
 * on keyboard focus and on a click or tap, and goes on Escape. */
function InformationalChip() {
  const { root, shown, tipId, trigger } = useTip();
  return (
    <span ref={root} className="relative inline-flex items-center gap-1">
      <span
        data-learning-chip="informational"
        className="rounded-pill bg-raised px-2.5 py-0.5 text-xs font-semibold text-ink-2 ring-1 ring-line-strong"
      >
        {FUN_CHIP}
      </span>
      <button
        type="button"
        data-learning-info
        aria-label={`About ${FUN_CHIP}`}
        {...trigger}
        className="inline-flex size-6 items-center justify-center rounded-pill text-ink-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <Info size={16} aria-hidden="true" />
      </button>
      {shown ? (
        <TipBubble id={tipId} data-learning-tip>
          {PREDICT_TIP}
        </TipBubble>
      ) : null}
    </span>
  );
}

function Question({
  lab,
  check,
  answer,
}: {
  lab: WeekId;
  check: LearningCheck;
  answer: number | undefined;
}) {
  const heading = check.kind === "predict" ? "Predict first" : "Choose the fix";
  return (
    <>
      <section
        aria-label={heading}
        data-learning-check={check.id}
        className="mt-3 rounded-[14px] bg-raised p-4"
      >
        <div className="flex flex-wrap items-center gap-2">
          <p className="text-sm font-semibold text-ink-2">{heading}</p>
          {check.kind === "predict" ? <InformationalChip /> : null}
        </div>
        <p className="mt-1 max-w-[60ch] text-base leading-snug">{check.question}</p>
        <div className="mt-3 grid gap-2">
          {check.options.map((option, index) => (
            <button
              key={option.text}
              type="button"
              data-learning-option={index}
              aria-pressed={answer === index}
              onClick={() => answerCheck(lab, check.id, index)}
              className={CHOICE}
            >
              {option.text}
            </button>
          ))}
        </div>
        {predictHintLine(check, answer) !== null ? (
          <p data-learning-hint className="mt-3 text-xs text-ink-3">
            {predictHintLine(check, answer)}
          </p>
        ) : null}
        {check.kind === "choose" ? (
          // The room for the longest answer is held from the start, so the line never pushes the
          // card's action down when a pick lands (the same rule as a prediction's note).
          <div className="mt-3 grid">
            {answer !== undefined ? (
              <p
                role="status"
                data-learning-why={answer === check.correct ? "right" : "wrong"}
                className={`card-result-in col-start-1 row-start-1 text-sm leading-relaxed ${
                  answer === check.correct ? TONE.proven.text : TONE.fail.text
                }`}
              >
                {answer === check.correct ? <span className="font-semibold">Correct. </span> : null}
                {check.options[answer]?.why}
              </p>
            ) : null}
            {check.options.map((option) => (
              <p
                key={option.text}
                aria-hidden="true"
                className="invisible col-start-1 row-start-1 text-sm leading-relaxed"
              >
                <span className="font-semibold">Correct. </span>
                {option.why}
              </p>
            ))}
          </div>
        ) : null}
      </section>
    </>
  );
}

/** What a finished card's check found: for a prediction, the question it answered and what the
 * participant predicted; for a fix, that the chosen one was right; then what happened. Shown once answered, and for an outcome only beside a RECOVERED receipt. */
export function LearningReveal({
  lab,
  check,
  recovered,
  reserve = false,
}: {
  lab: WeekId;
  check: LearningCheck;
  recovered: boolean;
  /** Holds the reveal's room, unseen and unread, until its card finishes. */
  reserve?: boolean;
}) {
  const answer = useLearningAnswer(lab, check.id);
  if (!revealShown(check, answer, recovered)) return null;
  return (
    <div
      data-learning-reveal={reserve ? undefined : check.id}
      data-reveal-room={reserve ? check.id : undefined}
      aria-hidden={reserve || undefined}
      className={`mt-2 rounded-[12px] px-3 py-2 text-sm ${TONE.neutral.panel} ${reserve ? "invisible" : "card-result-in"}`}
    >
      {check.kind === "predict" ? (
        <p data-learning-question className="mb-1 text-xs text-ink-2">
          Predict first: {check.question}
        </p>
      ) : null}
      <p className="font-semibold">{revealHead(check, answer)}</p>
      <p className="mt-0.5 leading-relaxed">{check.reveal}</p>
    </div>
  );
}
