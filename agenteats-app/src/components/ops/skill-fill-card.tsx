import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type RefObject,
  type ReactNode,
} from "react";
import { Check, ChevronDown, ExternalLink, X } from "lucide-react";
import { TONE } from "@/lib/status-tone";
import { useCodeEditorUrl } from "@/lib/workshop/code-editor";
import type { LabCard } from "@/lib/workshop/lab-cards";
import type { LabFlow } from "@/lib/workshop/lab-flow";
import {
  exampleSegments,
  fillAt,
  fillReady,
  proofsRight,
  referenceStep,
  SKILL_FILL,
  shownOrder,
  turnTitle,
  stepRight,
  withProofs,
  writtenRange,
  savedLine,
  saveNotice,
  droppedKeys,
  editorStand,
  subjectOf,
  unsavedKeys,
  PROOFS,
  WRITTEN_CAPTION,
  type DoneState,
  wrongProofs,
  withStep,
  type FillAt,
  type FillBlank,
  type FillStep,
} from "@/lib/workshop/skill-fill";
import { useLabPicks, useSkillFill } from "@/lib/workshop/skill-fill-store";
import { writingLine } from "@/lib/workshop/skill-parts";
import type { SkillEditor } from "@/lib/workshop/use-skill-editor";
import type { WeekId } from "@/lib/workshop/week";
import { cn } from "@/lib/utils";
import { NowLine as TaskNowLine } from "./action-card";
import { ACTION, CHOICE, CHOICE_PILL, CHOICE_PILL_FRAME, LINK, PRIMARY } from "./control-styles";

/** A blank in a sentence: filled right in the proven colour, the one being asked underlined in
 * ink, a later one in grey, a wrong pick struck through in the failure colour. The underline has
 * no side padding, so it hugs the words exactly; the spaces around a blank stay outside it. The
 * words always say which it is. */
export function Blank({
  piece,
}: {
  piece: { blank: number; text: string; state: "right" | "open" | "next" | "wrong" };
}) {
  return (
    <span
      data-blank={piece.state}
      className={cn(
        "rounded-t-sm border-b-2 font-semibold",
        piece.state === "right"
          ? `${TONE.proven.border} ${TONE.proven.wash} ${TONE.proven.text}`
          : piece.state === "open"
            ? "border-ink bg-raised text-ink"
            : piece.state === "wrong"
              ? `${TONE.fail.border} ${TONE.fail.wash} ${TONE.fail.text} line-through`
              : "border-line-strong text-ink-3",
      )}
    >
      {piece.text}
    </span>
  );
}

type Mark = "done" | "now" | "todo";

/** Where the participant is in Write skill: each step they write (and Midweek's proofs), then
 * Check my skill and the freeze, which come once the writing is done. */
function taskMarks(lab: WeekId, at: FillAt, open: "write" | "check" | "freeze"): Mark[] {
  const fill = SKILL_FILL[lab];
  const parts = fill.steps.length + (fill.proofs ? 1 : 0);
  const now =
    open !== "write" || at.kind === "done"
      ? parts
      : at.kind === "step"
        ? at.index
        : fill.steps.length;
  const writing = Array.from({ length: parts }, (_, index): Mark =>
    index < now ? "done" : index === now ? "now" : "todo",
  );
  const check: Mark = open === "freeze" ? "done" : now === parts ? "now" : "todo";
  return [...writing, check, open === "freeze" ? "now" : "todo"];
}

/** Write skill's top line: its dashes count each step the participant writes (and Midweek's
 * proofs), then Check my skill and the freeze. */
export function NowLine({
  lab,
  editor,
  open,
}: {
  lab: WeekId;
  editor: SkillEditor;
  open: "write" | "check" | "freeze";
}) {
  const at: FillAt = editor.status === "ready" ? fillAt(lab, editor.drafts) : { kind: "done" };
  return <TaskNowLine task="Write skill" marks={taskMarks(lab, at, open)} />;
}

/** Which part of Your SKILL.md this card is writing, so the two read as one. */
function WritingPart({ line }: { line: string | null }) {
  if (!line) return null;
  return (
    <p data-writing-part className="text-xs font-semibold text-ink-3">
      {line}
    </p>
  );
}

/** One segment per step of the Execution sequence: done, now, or to come. */
function StepBar({ lab, index }: { lab: WeekId; index: number }) {
  const steps = SKILL_FILL[lab].steps.length;
  if (steps < 2) return null;
  return (
    <div aria-hidden="true" data-fill-bar className="flex gap-1.5">
      {Array.from({ length: steps }, (_, at) => (
        <i
          key={at}
          className={cn(
            "h-1.5 flex-1 rounded-pill",
            at < index ? TONE.proven.mark : at === index ? "bg-ink" : "bg-line-strong",
          )}
        />
      ))}
    </div>
  );
}

/** How the last save of an added step went, when it did not simply save. */
function SaveState({ editor }: { editor: SkillEditor }) {
  const notice = saveNotice(editor);
  if (!notice) return null;
  const tone = notice.tone === "plain" ? "text-ink-2" : TONE[notice.tone].text;
  return (
    <p role={notice.role ?? undefined} data-save-notice className={`text-sm ${tone}`}>
      {notice.text}
    </p>
  );
}

/** A result line: green with its dot once right, red when a pick is wrong. */
function Result({ tone, children }: { tone: "proven" | "fail"; children: ReactNode }) {
  return (
    <p
      role="status"
      data-fill-result={tone === "proven" ? "right" : "wrong"}
      className={`flex items-center gap-2.5 rounded-sm px-3 py-2.5 text-sm font-semibold ${TONE[tone].text} ${TONE[tone].wash}`}
    >
      <span aria-hidden="true" className={`size-2.5 shrink-0 rounded-full ${TONE[tone].mark}`} />
      <span>{children}</span>
    </p>
  );
}

/** The element that scrolls the page around `node`: the nearest ancestor with its own vertical
 * scroll, else the document. */
function scrollerOf(node: Element): Element {
  for (let up = node.parentElement; up; up = up.parentElement) {
    const { overflowY } = getComputedStyle(up);
    if ((overflowY === "auto" || overflowY === "scroll") && up.scrollHeight > up.clientHeight)
      return up;
  }
  return document.scrollingElement ?? document.documentElement;
}

/** The example step, written for the participant, as the prototype's worked example has it: the
 * step's own words with each part marked, and one plain note on why the step says it. Open on
 * arrival before the first step the participant writes, and folded to a row on later steps. It
 * folds by itself once, when the participant makes their first choice on the step; after that
 * only the participant's own click opens or folds it, and a later pick never touches it. The
 * fold scrolls by the room it took, so the questions stay where the participant aimed. */
function ExampleStep({
  lab,
  openOnArrival,
  chosen,
}: {
  lab: WeekId;
  openOnArrival: boolean;
  /** The participant has picked an answer on this step. */
  chosen: boolean;
}) {
  const { example } = SKILL_FILL[lab];
  const [open, setOpen] = useState(openOnArrival);
  const box = useRef<HTMLDetailsElement>(null);
  const started = useRef(chosen);
  const held = useRef<{ node: Element; top: number } | null>(null);
  useEffect(() => {
    if (!chosen || started.current) return;
    started.current = true;
    const node = box.current?.nextElementSibling;
    if (node && box.current?.open) held.current = { node, top: node.getBoundingClientRect().top };
    setOpen(false);
  }, [chosen]);
  // The fold takes its room out from above the questions. Scrolling by what it took keeps the
  // question under the pointer where it was, so the next pick lands on the pill aimed at.
  useLayoutEffect(() => {
    const hold = held.current;
    held.current = null;
    if (!hold || open) return;
    const moved = hold.node.getBoundingClientRect().top - hold.top;
    if (moved === 0) return;
    const scroller = scrollerOf(hold.node);
    scroller.scrollTo({ top: scroller.scrollTop + moved, behavior: "instant" });
  }, [open]);
  return (
    <details
      ref={box}
      data-fill-example={example.tag}
      data-tour="skill-example-card"
      open={open}
      onToggle={(event) => setOpen(event.currentTarget.open)}
      className="group rounded-card bg-raised ring-1 ring-line"
    >
      <summary className="flex min-h-11 cursor-pointer items-center gap-2 rounded-card px-3.5 py-2 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus">
        <span className="min-w-0 flex-1">
          Example, read it first: <span className="font-mono text-xs">[{example.tag}]</span>
        </span>
        <ChevronDown
          size={16}
          aria-hidden="true"
          className="shrink-0 text-ink-2 transition-transform group-open:rotate-180"
        />
      </summary>
      <div className="grid gap-3 px-3.5 pb-3.5">
        <p data-fill-example-line className="max-w-[65ch] text-sm leading-relaxed">
          {exampleSegments(lab).map((segment, at) =>
            segment.note === null ? (
              <span key={at}>{segment.text}</span>
            ) : (
              <mark key={at} className="rounded-sm bg-tile px-1 font-semibold text-ink">
                {segment.text}
                <sup aria-hidden="true" className="ml-0.5 text-xs text-ink-2">
                  {segment.note + 1}
                </sup>
              </mark>
            ),
          )}
        </p>
        <ol className="grid gap-1 text-sm text-ink-2">
          {example.marks.map((mark, at) => (
            <li key={at} data-fill-example-note className="flex gap-2">
              <span aria-hidden="true" className="shrink-0 font-semibold text-ink">
                {at + 1}
              </span>
              <span>{mark.note}</span>
            </li>
          ))}
        </ol>
      </div>
    </details>
  );
}

/** One question of the step, asked with the others: its short answers as pills side by side,
 * the chosen right one green, a wrong one red with the runbook's reason under the question,
 * which is announced. A pick can be changed. */
function Question({
  blank,
  chosen,
  seed,
  onPick,
}: {
  blank: FillBlank;
  chosen: number | undefined;
  seed: number;
  onPick: (option: number) => void;
}) {
  const reason = chosen !== undefined && chosen !== 0 ? blank.options[chosen][1] : null;
  return (
    <fieldset data-fill-question className="m-0 grid min-w-0 gap-2 border-0 p-0">
      <legend className="mb-2 p-0 text-sm font-semibold">{blank.ask}</legend>
      <div className="flex flex-wrap gap-2">
        {shownOrder(blank.options.length, seed).map((option) => {
          const on = chosen === option;
          return (
            <span
              key={option}
              className={cn(
                CHOICE_PILL_FRAME,
                on && option === 0 ? `${TONE.proven.border} ${TONE.proven.wash}` : "",
                on && option !== 0 ? `${TONE.fail.border} ${TONE.fail.wash}` : "",
              )}
            >
              <button
                type="button"
                aria-pressed={on}
                data-fill-option={option === 0 ? "right" : "wrong"}
                className={CHOICE_PILL}
                onClick={() => onPick(option)}
              >
                {blank.options[option][0]}
                {/* The mark's slot is in every pill, so a pick never changes a pill's width and
                    no row reflows under the pointer. */}
                <span
                  aria-hidden="true"
                  data-fill-mark-slot
                  className="ml-2 inline-flex size-4 shrink-0 items-center justify-center"
                >
                  {on ? (
                    option === 0 ? (
                      <Check size={16} className={TONE.proven.text} />
                    ) : (
                      <X size={16} className={TONE.fail.text} />
                    )
                  ) : null}
                </span>
              </button>
            </span>
          );
        })}
      </div>
      <div className="grid">
        {/* One status element for the question's whole life: a screen reader announces a change
            in a live region it already knows, and often not one that arrives with its text. */}
        <p
          role="status"
          data-fill-why={reason ? "" : undefined}
          className={reason ? cn("col-start-1 row-start-1 text-sm", TONE.fail.text) : "sr-only"}
        >
          {reason ? (
            <>
              <span className="font-semibold">Not this one.</span> {reason}
            </>
          ) : chosen === 0 ? (
            "Correct."
          ) : null}
        </p>
        {/* The room for the longest reason is held from the start, so a wrong pick never moves
            the questions under it. */}
        {blank.options.slice(1).map(([, why]) => (
          <p key={why} aria-hidden="true" className="invisible col-start-1 row-start-1 text-sm">
            <span className="font-semibold">Not this one.</span> {why}
          </p>
        ))}
      </div>
    </fieldset>
  );
}

/** The line Add this step writes, folded behind a disclosure and shown in the runbook's own
 * wording once every question is right, which can say more than the step the questions built
 * (8 November 2026: Midweek's step saved words the participant had not seen, so their line seemed
 * to change on Add). The left pane already shows the step as it is picked, so this stays closed
 * until the participant asks for it. */
function SavedWording({ lab, tag }: { lab: WeekId; tag: string }) {
  return (
    <details data-fill-saved-fold>
      <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus">
        What Add this step writes, in the runbook&apos;s words
      </summary>
      <figure
        data-fill-saved
        className="m-0 grid gap-2 rounded-[12px] bg-raised p-3.5 ring-1 ring-line"
      >
        <p className="whitespace-pre-wrap font-mono text-sm leading-relaxed">
          {referenceStep(lab, tag)}
        </p>
        <figcaption className="text-sm text-ink-2">
          The tag in brackets names the control the step uses. It grants no permission and runs
          nothing.
        </figcaption>
      </figure>
    </details>
  );
}

/** What the card says of what Add put in SKILL.md, in the one place a participant always sees it
 * (open, or under the folded row). It reads the SAVED file: once saved, the step as the file
 * holds it, which the agent reads and which can say more than the short sentence the questions
 * built; while a save runs, that it runs; if the step is in the draft and not in the file, that,
 * with the one action that mends it (Try again, or the conflict choice when Code Editor saved a
 * newer file). Typing in Your SKILL.md before any Add raises nothing but a plain note under the
 * finished card. The card never folds to its green row unless this shows the written line. */
export function AddedStep({
  lab,
  added,
  state,
  saved,
  settled,
  saving,
  unsaved,
  dropped,
  onTryAgain,
}: {
  lab: WeekId;
  added: readonly string[];
  state: DoneState;
  saved: string | null;
  /** The added keys in the draft and not the file, named in the alert, all of them. */
  unsaved: readonly string[];
  /** Added steps that Take Code Editor's removed from the draft. */
  dropped: boolean;
  /** The finished card's slot: the only place the plain note for a typed, unsaved draft shows. */
  settled: boolean;
  /** A save runs, so Try again waits. */
  saving: boolean;
  onTryAgain: () => void;
}) {
  const last = added.at(-1) ?? null;
  const subject = subjectOf(lab, unsaved);
  // The conflict has one alert, Code Editor's own beside the step card (`SaveState`); this line
  // says what it means for the step, as plain text, so it is not announced twice.
  if (state === "conflict")
    return (
      <p data-fill-conflict className={`text-sm ${TONE.warn.text}`}>
        Code Editor saved your SKILL.md meanwhile, so {subject.toLowerCase()} is not saved. Choose
        Keep mine or Take Code Editor&apos;s in Your SKILL.md.
      </p>
    );
  if (state === "unsaved")
    return (
      <div
        role="alert"
        data-fill-unsaved={last ?? "draft"}
        className={`flex flex-col items-start gap-2 text-sm ${TONE.warn.text}`}
      >
        <p>
          {subject} is not saved yet. Select Try again to save it. If it stays unsaved, select Save
          in Your SKILL.md.
        </p>
        <button
          type="button"
          data-fill-retry
          className={ACTION}
          disabled={saving}
          onClick={onTryAgain}
        >
          Try again
        </button>
      </div>
    );
  if (state === "saving")
    return (
      <p role="status" data-fill-saving className="text-sm text-ink-2">
        Saving {subject.replace(/^Your/, "your")}.
      </p>
    );
  if (state === "draft")
    return settled ? (
      <p data-fill-draft className="text-sm text-ink-2">
        Your SKILL.md has changes that are not saved yet. Select Save in Your SKILL.md.
      </p>
    ) : null;
  if (dropped && !settled)
    return (
      <p data-fill-dropped className="text-sm text-ink-2">
        Code Editor&apos;s file does not have this step yet. Add it again.
      </p>
    );
  const text = state === "written" && last ? savedLine(lab, saved, last) : null;
  if (!last || !text) return null;
  return (
    <details data-fill-written-fold>
      <summary className="min-h-11 cursor-pointer py-3 text-sm font-semibold focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus">
        What the agent reads
      </summary>
      <figure
        data-fill-written={last}
        className="m-0 grid gap-2 rounded-[12px] bg-raised p-3.5 ring-1 ring-line"
      >
        <figcaption className="text-sm font-semibold text-ink-2">{WRITTEN_CAPTION}</figcaption>
        <p className="whitespace-pre-wrap font-mono text-sm leading-relaxed">{text}</p>
      </figure>
    </details>
  );
}

/** One step to write, decide first: the worked example, then the step's questions together, the
 * sentence they write filling in below, why a wrong choice is wrong, and Show the solution line.
 * Once every question is right, Add this step puts the step into SKILL.md as the runbook words
 * it, and saves. */
function StepFill({
  lab,
  card,
  editor,
  step,
  index,
  onAdded,
}: {
  lab: WeekId;
  card: LabCard;
  editor: SkillEditor;
  step: FillStep;
  index: number;
  onAdded: (key: string) => void;
}) {
  const fill = SKILL_FILL[lab];
  const picks = useLabPicks(lab).steps[step.tag] ?? [];
  const pick = useSkillFill((state) => state.pick);
  const solve = useSkillFill((state) => state.solve);
  const right = stepRight(step, picks);
  const busy = editor.phase !== "idle";
  const add = () => {
    onAdded(step.tag);
    void editor.putAndSave({
      [fill.section]: withStep(lab, editor.drafts[fill.section] ?? "", step.tag),
    });
  };
  return (
    <>
      <StepBar lab={lab} index={index} />
      <ExampleStep
        lab={lab}
        openOnArrival={index === 0 && !picks.length}
        chosen={picks.some((pick) => pick !== undefined)}
      />
      <p className="flex flex-wrap items-center gap-x-2 text-base font-semibold">
        <span data-fill-title>{turnTitle(lab, step.tag)}</span>
        <code className="rounded-sm bg-canvas px-2 py-0.5 font-mono text-xs font-normal">
          [{step.tag}]
        </code>
      </p>
      {step.note ? <p className="max-w-[65ch] text-sm text-ink-2">{step.note}</p> : null}
      {SKILL_FILL[lab].ownerNote ? (
        <p data-fill-owner-note className="max-w-[65ch] text-sm text-ink-2">
          {SKILL_FILL[lab].ownerNote}
        </p>
      ) : null}
      <div data-tour="skill-questions" className="grid gap-4">
        {step.blanks.map((blank, at) => (
          <Question
            key={blank.ask}
            blank={blank}
            chosen={picks[at]}
            seed={index * 3 + at + 1}
            onPick={(option) => pick(lab, step.tag, at, option)}
          />
        ))}
      </div>
      {/* The link keeps its place once the step is right, so Add this step does not move. */}
      <button
        type="button"
        data-fill-solve
        aria-hidden={right || undefined}
        tabIndex={right ? -1 : undefined}
        className={cn(LINK, "min-h-9 self-start", right && "invisible")}
        onClick={() =>
          solve(
            lab,
            step.tag,
            step.blanks.map(() => 0),
          )
        }
      >
        Show the solution line
      </button>
      <div className="flex flex-wrap items-center gap-3.5">
        <button
          type="button"
          data-card-run={card.id}
          className={right && !busy ? PRIMARY : ACTION}
          disabled={!right || busy}
          onClick={add}
        >
          {card.button}
        </button>
      </div>
      {/* What Add writes is told below the button, so it never pushes the button down. */}
      {right ? (
        <>
          <Result tone="proven">Correct. Add this step saves it.</Result>
          <SavedWording lab={lab} tag={step.tag} />
        </>
      ) : null}
    </>
  );
}

/** Midweek's Validation, as the prototype has it: pick every proof the runbook's Verify recovery
 * asks for. A wrong pick says why; Add to my skill puts the section in as the runbook words it,
 * and saves. */
function ProofsFill({
  lab,
  editor,
  writing,
  onAdded,
}: {
  lab: WeekId;
  editor: SkillEditor;
  writing: string | null;
  onAdded: (key: string) => void;
}) {
  const proofs = SKILL_FILL[lab].proofs!;
  const picked = useLabPicks(lab).proofs;
  const toggle = useSkillFill((state) => state.toggleProof);
  const solve = useSkillFill((state) => state.solve);
  const wrong = wrongProofs(proofs, picked);
  const right = proofsRight(proofs, new Set(picked));
  const busy = editor.phase !== "idle";
  const add = () => {
    onAdded(PROOFS);
    void editor.putAndSave({
      [proofs.section]: withProofs(lab, editor.drafts[proofs.section] ?? ""),
    });
  };
  return (
    <>
      <WritingPart line={writing} />
      <p className="max-w-[65ch] text-base leading-relaxed">
        {proofs.ask} Pick the {proofs.right} the runbook&apos;s{" "}
        <span className="font-semibold">Verify recovery</span> asks for.
      </p>
      <div role="group" aria-label={proofs.ask} className="grid gap-2">
        {proofs.shown.map((option) => {
          const on = picked.includes(option);
          const bad = on && option >= proofs.right;
          const good = on && option < proofs.right;
          return (
            <div key={option} className={cn("rounded-[12px]", bad && TONE.fail.wash)}>
              <button
                type="button"
                aria-pressed={on}
                data-fill-proof={option < proofs.right ? "right" : "wrong"}
                data-fill-proof-marked={bad ? "wrong" : good ? "right" : undefined}
                className={cn(
                  CHOICE,
                  "flex items-start gap-2",
                  bad && "aria-pressed:bg-transparent",
                )}
                onClick={() => toggle(lab, option)}
              >
                <span className="min-w-0 flex-1">{proofs.options[option][0]}</span>
                {/* A pick is marked inside its own row, in a slot every row keeps, so a pick
                    never moves the rows after it. The reason a wrong one is wrong is told below
                    the list, in room held for the longest. */}
                {good ? <span className="sr-only">Correct.</span> : null}
                {bad ? <span className="sr-only">Not a proof.</span> : null}
                <span
                  aria-hidden="true"
                  className="mt-0.5 inline-flex size-4 shrink-0 items-center justify-center"
                >
                  {good ? <Check size={16} className={TONE.proven.text} /> : null}
                  {bad ? <X size={16} className={TONE.fail.text} /> : null}
                </span>
              </button>
            </div>
          );
        })}
      </div>
      <div className="grid text-sm">
        <div role="status" className="col-start-1 row-start-1 grid gap-1">
          {wrong.map((option) => (
            <p key={option} data-fill-why className={TONE.fail.text}>
              <span className="font-semibold">Not a proof.</span> {proofs.options[option][1]}
            </p>
          ))}
          {wrong.length ? (
            <p data-fill-proofs-blocked className="text-ink-2">
              Select the red ones again to remove them, then add the section.
            </p>
          ) : null}
        </div>
        {proofs.options.slice(proofs.right).map(([, why]) => (
          <div
            key={why}
            aria-hidden="true"
            className="invisible col-start-1 row-start-1 grid gap-1"
          >
            <p>
              <span className="font-semibold">Not a proof.</span> {why}
            </p>
            <p>Select the red ones again to remove them, then add the section.</p>
          </div>
        ))}
      </div>
      <button
        type="button"
        data-fill-solve
        className={`${LINK} min-h-9 self-start`}
        onClick={() => solve(lab, null, [...Array(proofs.right).keys()])}
      >
        Show the solution
      </button>
      <div className="flex flex-wrap items-center gap-3.5">
        <button
          type="button"
          data-fill-proofs-add
          className={right && !busy ? PRIMARY : ACTION}
          disabled={!right || busy}
          onClick={add}
        >
          Add to my skill
        </button>
      </div>
    </>
  );
}

/** Keeps the room of the step form the participant just finished while the last step saves. The
 * card is then open with nothing in it, until the saved line arrives: without this its tile
 * shrinks to the heading for a frame or two, then grows back, and a slow machine paints the dip
 * as a snap. The height is the form's last one, read by an observer, so no change of the card's
 * own (the next step, a window resize) is held. Let go once the save ends. */
function useHeldRoom(box: RefObject<HTMLElement | null>, hold: boolean) {
  const last = useRef(0);
  useLayoutEffect(() => {
    const node = box.current;
    if (!node) return;
    if (hold) {
      node.style.minHeight = `${last.current}px`;
      return () => {
        node.style.minHeight = "";
      };
    }
    last.current = node.getBoundingClientRect().height;
    if (typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(() => {
      last.current = node.getBoundingClientRect().height;
    });
    watch.observe(node);
    return () => watch.disconnect();
  }, [box, hold]);
}

/** Write skill's edit card, step by step (the maintainer's prototype, 14 October 2026, decided
 * first with a worked example, 23 October 2026): a step already written is shown as an example,
 * each step the participant writes is a few questions decided from the runbook together, and
 * Add this step saves the runbook's own wording of it into SKILL.md, which the left panel shows
 * as it grows. Where the participant is comes from the draft itself, so a step written in the
 * text or in Code Editor counts. Without the editor it says where to write instead. */
export function SkillFillCard({
  lab,
  card,
  editor,
  flow,
  added,
  state,
  onAdded,
  onTryAgain,
}: {
  lab: WeekId;
  card: LabCard;
  editor: SkillEditor;
  flow?: LabFlow;
  /** What the participant added with the buttons, kept by the task so it outlives this fold. */
  added: readonly string[];
  state: DoneState;
  onAdded: (key: string) => void;
  onTryAgain: () => void;
}) {
  const codeEditor = useCodeEditorUrl();
  const fill = SKILL_FILL[lab];
  const room = useRef<HTMLDivElement>(null);
  const lastStepSaving =
    editor.status === "ready" &&
    fillReady(lab, editor.drafts) &&
    fillAt(lab, editor.drafts).kind === "done" &&
    state === "saving";
  useHeldRoom(room, lastStepSaving);
  if (editor.status !== "ready")
    return (
      <div data-skill-fill="unavailable" className="flex flex-col gap-2 text-sm text-ink-2">
        <p>
          {editor.missing
            ? "Select Create my files in Your SKILL.md first. " +
              "The steps are written into your SKILL.md."
            : editor.status === "reading"
              ? "Reading your SKILL.md…"
              : (editor.unavailable ?? "Your SKILL.md cannot be edited here.")}
        </p>
        {codeEditor && editor.status === "unavailable" && !editor.missing ? (
          <a href={codeEditor} target="_blank" rel="noreferrer" className={`${LINK} self-start`}>
            Open in Code Editor <ExternalLink size={14} aria-hidden="true" />
          </a>
        ) : null}
      </div>
    );
  if (!fillReady(lab, editor.drafts))
    return (
      <p data-skill-fill="no-section" className="text-sm text-ink-2">
        Your SKILL.md has no <code className="font-mono text-xs">## {fill.section}</code> section to
        add steps to. Add the heading back in Code Editor; the steps can then be added here.
      </p>
    );
  const at = fillAt(lab, editor.drafts);
  const section = at.kind === "proofs" ? (fill.proofs?.section ?? null) : fill.section;
  const writing = flow && section && at.kind !== "done" ? writingLine(flow, section) : null;
  return (
    <div
      ref={room}
      data-skill-fill={at.kind === "step" ? fill.steps[at.index].tag : at.kind}
      className="flex flex-col gap-3.5"
    >
      {at.kind === "done" ? null : (
        <AddedStep
          lab={lab}
          added={added}
          state={state}
          saved={editor.base?.text ?? null}
          settled={false}
          saving={editor.phase !== "idle"}
          unsaved={unsavedKeys(lab, added, editorStand(editor))}
          dropped={droppedKeys(lab, added, editorStand(editor)).length > 0}
          onTryAgain={onTryAgain}
        />
      )}
      {at.kind === "step" ? (
        <StepFill
          key={fill.steps[at.index].tag}
          lab={lab}
          card={card}
          editor={editor}
          step={fill.steps[at.index]}
          index={at.index}
          onAdded={onAdded}
        />
      ) : at.kind === "proofs" ? (
        <ProofsFill lab={lab} editor={editor} writing={writing} onAdded={onAdded} />
      ) : state === "arrived" || state === "written" ? (
        <Result tone="proven">
          {fill.steps.length > 1
            ? `Your steps ${writtenRange(lab)}${fill.proofs ? ` and your ${fill.proofs.section}` : ""} are in your SKILL.md.`
            : `Your [${fill.steps[0].tag}] step is in your SKILL.md.`}
        </Result>
      ) : null}
      <SaveState editor={editor} />
    </div>
  );
}
