import type { GlossaryEntry } from "@/lib/workshop/glossary";
import { codeSpans } from "@/lib/workshop/lab-cards";
import { stepParts } from "@/lib/workshop/step-text";
import { useTip } from "@/lib/workshop/use-tip";
import { TipBubble } from "./tip";

/** Text with its backticked spans set as code. */
export function Coded({ text }: { text: string }) {
  return (
    <>
      {codeSpans(text).map((part, index) =>
        part.code ? (
          <code key={index} className="break-words font-mono text-xs">
            {part.text}
          </code>
        ) : (
          <span key={index}>{part.text}</span>
        ),
      )}
    </>
  );
}

/** A glossary word in a step: a real button with a dotted underline whose definition shows on
 * hover, keyboard focus or a tap, and goes on Escape (`useTip`). */
export function GlossaryTerm({ text, entry }: { text: string; entry: GlossaryEntry }) {
  const { root, shown, tipId, trigger } = useTip();
  return (
    <span ref={root} className="relative">
      <button
        type="button"
        data-term={entry.term}
        {...trigger}
        className="cursor-help underline decoration-ink-3 decoration-dotted decoration-2 underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        {text}
      </button>
      {shown ? (
        <TipBubble id={tipId} data-term-tip>
          <Coded text={entry.text} />
        </TipBubble>
      ) : null}
    </span>
  );
}

/** One step's text: its screen labels bold, its glossary words with their definitions and its
 * code spans as code. */
export function StepText({ step }: { step: string }) {
  return (
    <>
      {stepParts(step).map((part, index) => {
        if (part.kind === "label")
          return (
            <span key={index} className="font-semibold">
              {part.text}
            </span>
          );
        if (part.kind === "code")
          return (
            <code key={index} className="break-words font-mono text-xs">
              {part.text}
            </code>
          );
        if (part.kind === "term") return <GlossaryTerm key={index} {...part} />;
        return <span key={index}>{part.text}</span>;
      })}
    </>
  );
}

/** A card's Do this: one step as a line, several as a numbered list, none as nothing. A card
 * that is one button has no steps; its Why and its button say it all. */
export function CardSteps({ steps }: { steps: readonly string[] }) {
  if (!steps.length) return null;
  if (steps.length === 1)
    return (
      <p data-card-steps className="mt-2 max-w-[65ch] text-sm leading-relaxed">
        <span className="font-semibold">Do this:</span> <StepText step={steps[0]} />
      </p>
    );
  return (
    <div data-card-steps className="mt-2 max-w-[65ch] text-sm leading-relaxed">
      <p className="font-semibold">Do this</p>
      <ol className="mt-1 list-decimal space-y-1 pl-5 marker:text-ink-2">
        {steps.map((step) => (
          <li key={step}>
            <StepText step={step} />
          </li>
        ))}
      </ol>
    </div>
  );
}
