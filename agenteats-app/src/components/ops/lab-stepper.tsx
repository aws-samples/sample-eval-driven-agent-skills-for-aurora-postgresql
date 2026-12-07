import { X } from "lucide-react";
import { Fragment, useEffect, useLayoutEffect, useRef, useState, type MouseEvent } from "react";
import { STEPS, type StepId, type StepState } from "@/lib/workshop/steps";
import { stepperSizeChanged, type StepperSize } from "@/lib/workshop/stepper-size";
import { fitStep, type StepResult, type StepperFit } from "@/lib/workshop/step-results";
import type { WeekId } from "@/lib/workshop/week";
import { TONE } from "@/lib/status-tone";
import { useOpenStep } from "@/lib/workshop/use-open-step";
import { STEP_CURRENT } from "./control-styles";

type Props = {
  lab: WeekId;
  steps?: readonly { id: StepId; number: number; name: string }[];
  /** The open step; none until the page has pinned one. */
  open: StepId | null;
  states: Record<StepId, StepState>;
  /** The result line under each done step's name, or null where there is none. */
  results?: Partial<Record<StepId, StepResult | null>>;
  /** The step whose completion is playing, if any. */
  completing: StepId | null;
  /** The step after the latest completion, until another step is opened. */
  upNext: StepId | null;
  /** Said once when a step completes. */
  announcement: string;
  /** The participant selected a step's link. */
  onChoose?: () => void;
};

/** The fill a done step's marker, dot and connector take: green, the same check a finished
 * guided step shows, so done reads one way everywhere. */
const DONE_FILL = TONE.proven.mark;

/** A step's name as a screen reader hears it: its number, its name and its state. */
function stepLabel(
  step: { number: number; name: string },
  state: StepState,
  result: StepResult | null = null,
): string {
  const said =
    state === "done"
      ? result
        ? `, Done: ${result.text}`
        : ", Done"
      : state === "not-proven"
        ? ", Not proven"
        : "";
  return `${step.number} ${step.name}${said}`;
}

/** A drawn check, so its stroke can be drawn in when the step completes. */
export function CheckMark() {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true" className="size-3.5">
      <path
        d="M3.5 8.5l3 3 6-7"
        fill="none"
        stroke="currentColor"
        strokeWidth="2.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

/** A step's marker: a hairline number while it waits, a green check circle when it is done, a
 * red cross when its receipt is NOT PROVEN. The open step's marker carries the orange disc, which slides from the step before. */
function Marker({
  number,
  state,
  completing,
}: {
  number: number;
  state: StepState;
  completing: boolean;
}) {
  if (state === "done")
    return (
      <span
        data-completing={completing ? "" : undefined}
        className={`step-marker-done grid size-[22px] place-items-center rounded-pill text-canvas ${DONE_FILL}`}
      >
        <CheckMark />
      </span>
    );
  if (state === "not-proven")
    return (
      <span
        className={`grid size-[22px] place-items-center rounded-pill text-canvas ${TONE.fail.mark}`}
      >
        <X size={13} strokeWidth={3} aria-hidden="true" />
      </span>
    );
  return (
    <span className="grid size-[22px] place-items-center rounded-pill border border-line-strong text-xs font-semibold tabular text-ink-3">
      {number}
    </span>
  );
}

/** The lab's six steps in one rounded bar, joined by connectors. Any step opens at any time;
 * none is locked, and the open one carries `aria-current="step"`. Done comes only from the
 * evidence `states` hold. On a phone the bar folds to the open step's name, "Step n of 6" and
 * a row of dots. */
export function LabStepper({
  lab,
  steps = STEPS,
  open,
  states,
  results = {},
  completing,
  upNext,
  announcement,
  onChoose,
}: Props) {
  const navigate = useOpenStep(lab);
  const openStep = (step: StepId, event: MouseEvent) => {
    if (navigate(step, event)) onChoose?.();
  };
  const disc = useRef<HTMLSpanElement>(null);
  const discLeft = useRef<number | null>(null);
  const current = open ? steps.find((step) => step.id === open) : null;
  /** The open step's own result, for the phone layout, which has no room for six. */
  const openResult =
    current && states[current.id] === "done" ? (results[current.id] ?? null) : null;
  // FLIP: the disc is drawn in the open step's marker, then played from where it was.
  useLayoutEffect(() => {
    const element = disc.current;
    if (!element) return;
    const left = element.getBoundingClientRect().left;
    const from = discLeft.current;
    discLeft.current = left;
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (from === null || from === left || reduce || !element.animate) return;
    element.animate(
      [{ transform: `translateX(${from - left}px)` }, { transform: "translateX(0)" }],
      { duration: 500, easing: "cubic-bezier(0.22, 1, 0.36, 1)" },
    );
  }, [open]);
  const resultKey = steps.map((step) => results[step.id]?.text ?? "").join("|");
  // The result lines are fitted to the bar, not to a breakpoint: the full lines when the steps
  // fit one row, else the short ones, else the names alone, whatever the window, the font, the
  // lab's words or Stage mode's larger type make of the widths. `styles.css` draws the form
  // `data-fit` names; before the first measure it shows the short lines below 1280 px.
  const [fit, setFit] = useState<StepperFit>("full");
  /** Counts the times the bar's width, the rem or Stage mode changed, so each one measures again. */
  const [measured, setMeasured] = useState(0);
  const list = useRef<HTMLOListElement>(null);
  const rem = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const bar = list.current?.parentElement;
    const probe = rem.current;
    if (!bar || !probe || typeof ResizeObserver === "undefined") return;
    const again = () => setMeasured((count) => count + 1);
    const size = (): StepperSize => ({
      bar: bar.getBoundingClientRect().width,
      rem: probe.getBoundingClientRect().width,
    });
    let last = size();
    const resized = new ResizeObserver(() => {
      const next = size();
      if (!stepperSizeChanged(last, next)) return;
      last = next;
      again();
    });
    resized.observe(bar);
    // A text-only zoom or a font-size change leaves the bar's width alone: the probe's width is
    // one rem, so it moves with the text and tells the bar to measure again.
    resized.observe(probe);
    const staged = new MutationObserver(again);
    staged.observe(document.documentElement, { attributes: true, attributeFilter: ["data-stage"] });
    return () => {
      resized.disconnect();
      staged.disconnect();
    };
  }, []);
  // Everything that can change the steps' widths: the lines, each step's state (a mark, the Not
  // proven label), the open step's bold name, the bar's width and Stage mode.
  const stateKey = steps.map((step) => states[step.id] ?? "").join("|");
  const basis = `${resultKey}/${stateKey}/${open ?? ""}/${measured}`;
  const fitted = useRef<string | null>(null);
  // One pass, before a paint (`fitStep`). When the basis changes the bar starts from the full
  // lines again, in this same effect, and steps that run past the bar then get the next narrower
  // form, one at a time, down to the names. Every change of form runs the effect again, so the
  // bar is never left unmeasured.
  useLayoutEffect(() => {
    const element = list.current;
    if (!element) return;
    const fresh = fitted.current !== basis;
    fitted.current = basis;
    const next = fitStep(fit, fresh, element.scrollWidth > element.clientWidth);
    if (next) setFit(next);
  }, [fit, basis]);
  // A line that arrives later, or a change of form, widens a step and moves the markers after
  // it: keep the stored position current, without playing the slide.
  useLayoutEffect(() => {
    const element = disc.current;
    if (element) discLeft.current = element.getBoundingClientRect().left;
  }, [resultKey, fit]);
  return (
    <nav
      data-tour="steps"
      aria-label="Lab steps"
      data-stepper
      data-fit={fit}
      data-completing={completing ?? undefined}
      className="rounded-[22px] bg-tile px-4 py-1.5 lg:px-5"
    >
      <p role="status" data-step-announcement className="sr-only">
        {announcement}
      </p>
      <span
        ref={rem}
        aria-hidden="true"
        data-stepper-rem
        className="pointer-events-none invisible absolute h-0 w-[1rem]"
      />
      <ol ref={list} className="hidden items-center gap-2.5 lg:flex">
        {steps.map((step, index) => {
          const state = states[step.id];
          const result = state === "done" ? (results[step.id] ?? null) : null;
          const isOpen = step.id === open;
          const following = steps[index + 1];
          return (
            <Fragment key={step.id}>
              <li className="shrink-0">
                <a
                  href={`/lab/${lab}?step=${step.id}`}
                  onClick={(event) => openStep(step.id, event)}
                  aria-current={isOpen ? "step" : undefined}
                  aria-label={stepLabel(step, state, result)}
                  data-step-link={step.id}
                  data-step-state={state ?? undefined}
                  className={`flex min-h-11 items-center gap-3 whitespace-nowrap text-sm transition-colors hover:text-ink lg:min-h-13 ${
                    isOpen ? "font-semibold text-ink" : state === "done" ? "text-ink" : "text-ink-2"
                  }`}
                >
                  <span data-marker={step.id} aria-hidden="true" className="relative shrink-0">
                    {isOpen && state === null ? (
                      <span
                        ref={disc}
                        data-current-disc
                        className={`grid size-[22px] place-items-center rounded-pill text-xs font-semibold tabular ${STEP_CURRENT}`}
                      >
                        {step.number}
                      </span>
                    ) : (
                      <Marker
                        number={step.number}
                        state={state}
                        completing={completing === step.id}
                      />
                    )}
                    {isOpen && state !== null ? (
                      <span
                        ref={disc}
                        aria-hidden="true"
                        data-current-disc
                        className="pointer-events-none absolute -inset-1 rounded-pill ring-2 ring-accent"
                      />
                    ) : null}
                    {upNext === step.id ? (
                      <span
                        aria-hidden="true"
                        data-up-next
                        className="step-up-next pointer-events-none absolute -inset-1.5 rounded-pill ring-2 ring-ink-3"
                      />
                    ) : null}
                  </span>
                  {/* The full result is this text's tooltip, for a bar showing the short line or
                      the name alone. It is hidden from assistive technology with the text: the
                      link's own label already says the step and its result, and a tooltip on
                      the link would be read out as well, saying the result twice. */}
                  <span title={result?.text} aria-hidden="true" className="flex min-w-0 flex-col">
                    <span className="leading-snug">{step.name}</span>
                    {state === "not-proven" ? (
                      <span className={`text-xs font-semibold ${TONE.fail.text}`}>Not proven</span>
                    ) : null}
                    {result ? (
                      <>
                        <span
                          data-step-result={step.id}
                          className={`hidden text-xs font-normal ${result.tone ? TONE[result.tone].text : "text-ink-2"}`}
                        >
                          {result.text}
                        </span>
                        <span
                          data-step-short={step.id}
                          className={`hidden text-xs font-normal ${result.tone ? TONE[result.tone].text : "text-ink-2"}`}
                        >
                          {result.short}
                        </span>
                      </>
                    ) : null}
                  </span>
                </a>
              </li>
              {following ? (
                <li
                  aria-hidden="true"
                  className="relative h-0.5 min-w-3 flex-1 overflow-hidden rounded-pill bg-line-strong"
                >
                  <span
                    data-connector={step.id}
                    data-completing={completing === step.id ? "" : undefined}
                    className={`step-connector-fill absolute inset-0 ${DONE_FILL} ${state === "done" ? "" : "scale-x-0"}`}
                  />
                </li>
              ) : null}
            </Fragment>
          );
        })}
      </ol>
      <div className="flex flex-wrap items-center justify-between gap-x-3 lg:hidden">
        <p className="min-h-12 min-w-40 flex-1 py-1">
          {current ? (
            <>
              <span className="flex flex-wrap gap-x-2 text-xs text-ink-3">
                <span>
                  Step {current.number} of {steps.length}
                </span>
                {openResult ? (
                  <span
                    data-step-open-result
                    // The open step's own link, among the dots, already names this result.
                    aria-hidden="true"
                    className={openResult.tone ? TONE[openResult.tone].text : "text-ink-2"}
                  >
                    {openResult.text}
                  </span>
                ) : null}
              </span>
              <span className="block text-base font-semibold">{current.name}</span>
            </>
          ) : null}
        </p>
        <ol className="-mx-2 flex shrink-0">
          {steps.map((step) => {
            const state = states[step.id];
            const isOpen = step.id === open;
            return (
              <li key={step.id}>
                <a
                  href={`/lab/${lab}?step=${step.id}`}
                  onClick={(event) => openStep(step.id, event)}
                  aria-current={isOpen ? "step" : undefined}
                  data-step-link={step.id}
                  data-step-state={state ?? undefined}
                  className="grid size-11 place-items-center rounded-pill"
                >
                  {/* The open dot keeps its state's fill and gains a ring. */}
                  <span
                    aria-hidden="true"
                    className={`block rounded-pill ${isOpen ? "size-3" : "size-2.5"} ${
                      state === "done"
                        ? DONE_FILL
                        : state === "not-proven"
                          ? TONE.fail.mark
                          : isOpen
                            ? STEP_CURRENT
                            : "border border-line-strong"
                    } ${isOpen && state ? "outline-2 outline-offset-2 outline-accent-ink" : ""}`}
                  />
                  <span className="sr-only">
                    {stepLabel(step, state, state === "done" ? (results[step.id] ?? null) : null)}
                  </span>
                </a>
              </li>
            );
          })}
        </ol>
      </div>
      {states.operate === "not-proven" ? (
        <p aria-hidden="true" className={`pb-1 text-xs font-semibold lg:hidden ${TONE.fail.text}`}>
          5 Operate, not proven
        </p>
      ) : null}
    </nav>
  );
}
