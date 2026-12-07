import { useEffect, useRef, useState, type ReactNode } from "react";
import { ChevronRight } from "lucide-react";
import { TERMINAL, TONE } from "@/lib/status-tone";
import { useGuidedView } from "@/lib/workshop/guided-context";
import { useOptionalPyEditors } from "@/lib/workshop/py-editors-context";
import { useTour } from "@/lib/workshop/use-tour";
import { matchesNow, PHONE_QUERY } from "@/lib/workshop/viewport";
import {
  dedented,
  exerciseBegun,
  followsScreen,
  graderExample,
  opensOnArrival,
  recoveryExample,
  type GraderExample,
  type RecoveryExample,
} from "@/lib/workshop/worked-examples";
import type { WeekId } from "@/lib/workshop/week";

const CODE = `relative overflow-x-auto whitespace-pre rounded-sm p-3 font-mono text-xs leading-relaxed ${TERMINAL.surface}`;
const NOTES = "mt-3 list-disc space-y-1 pl-5 text-sm leading-relaxed text-ink-2";

/** Tours whose stops ring parts of a worked example open it, so a folded example never hides a
 * stop. */
function useOpenWhileTouring(kind: "grader" | "evaluator") {
  const box = useRef<HTMLDetailsElement>(null);
  const touring = useTour((state) => state.key?.startsWith(kind) ?? false);
  useEffect(() => {
    if (touring && box.current) box.current.open = true;
  }, [touring]);
  return { box, touring };
}

/** Whether the participant has begun the exercise `kind` leads, read from the file as saved, or
 * null while that file is still being read: the example then waits, so a reload after the first
 * TODO never draws it open only to fold it a moment later. A file this page cannot read counts as
 * not begun. */
function useBegun(kind: "grader" | "evaluator", lab: WeekId): boolean | null {
  const editor = useOptionalPyEditors()?.[kind];
  if (editor?.status === "reading") return null;
  return exerciseBegun(kind, lab, editor?.status === "ready" ? editor.saved : null);
}

/** A foldable card the exercise's step shows before the exercise: open until the participant has
 * begun the exercise (a row from the start on a phone), then a row (`exerciseBegun`). It folds
 * once, when the first TODO is saved. Until it has first been on screen it follows the screen
 * across the phone width (`followsScreen`); after that it never moves under the reader. It has no
 * action of its own. */
function Fold({
  kind,
  title,
  lead,
  begun,
  children,
}: {
  kind: "grader" | "evaluator";
  title: string;
  lead: string;
  begun: boolean;
  children: ReactNode;
}) {
  const { box, touring } = useOpenWhileTouring(kind);
  // Open on arrival before the exercise is begun; React keeps the first value, so a click that
  // folds or opens it is never undone by a later render.
  const [openOnArrival] = useState(() => opensOnArrival(begun, matchesNow(PHONE_QUERY)));
  const wasBegun = useRef(begun);
  useEffect(() => {
    if (begun && !wasBegun.current && box.current) box.current.open = false;
    wasBegun.current = begun;
  }, [begun, box]);
  const touched = useRef(false);
  const seen = useRef(false);
  useEffect(() => {
    const element = box.current;
    if (!element || typeof IntersectionObserver === "undefined") {
      seen.current = true;
      return;
    }
    const watch = new IntersectionObserver((entries) => {
      if (!entries.some((entry) => entry.isIntersecting)) return;
      seen.current = true;
      watch.disconnect();
    });
    watch.observe(element);
    return () => watch.disconnect();
  }, [box]);
  const touringNow = useRef(touring);
  touringNow.current = touring;
  useEffect(() => {
    const media = window.matchMedia(PHONE_QUERY);
    const follow = () => {
      const open = followsScreen(
        {
          touched: touched.current,
          begun: wasBegun.current,
          touring: touringNow.current,
          seen: seen.current,
        },
        media.matches,
      );
      if (open !== null && box.current) box.current.open = open;
    };
    media.addEventListener("change", follow);
    return () => media.removeEventListener("change", follow);
  }, [box]);
  return (
    <details
      ref={box}
      open={openOnArrival}
      data-worked-example={kind}
      data-tour={kind === "grader" ? "grader-example" : "recovery-example"}
      className="group mt-3 rounded-card bg-tile px-5 py-4"
    >
      <summary
        onClick={() => {
          touched.current = true;
        }}
        className="flex min-h-9 cursor-pointer list-none items-center gap-1.5 text-sm [&::-webkit-details-marker]:hidden focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
      >
        <span className="min-w-0 flex-1 font-semibold">{title}</span>
        <ChevronRight
          aria-hidden="true"
          size={16}
          className="shrink-0 text-ink-2 transition-transform duration-200 group-open:rotate-90 motion-reduce:transition-none"
        />
      </summary>
      <div className="mt-2 space-y-3">
        <p className="text-sm leading-relaxed text-ink-2">{lead}</p>
        {children}
      </div>
    </details>
  );
}

function GraderBody({ example }: { example: GraderExample }) {
  const word = example.answer ? "yes" : "no";
  return (
    <>
      <p className="text-sm font-semibold">{example.question}</p>
      <pre
        tabIndex={0}
        aria-label="The example grader"
        data-tour="grader-example-code"
        data-worked-code
        className={CODE}
      >
        {example.code}
      </pre>
      <div data-tour="grader-example-record" data-worked-record className="space-y-2">
        <p className="text-xs font-semibold text-ink-2">One repair the workshop already labelled</p>
        <pre tabIndex={0} aria-label="The labelled repair" className={CODE}>
          {example.record}
        </pre>
        <p className="text-sm">
          This grader: {word}. Workshop answer: {word}.{" "}
          <span data-worked-verdict="agrees" className={`font-semibold ${TONE.proven.text}`}>
            Agrees
          </span>
        </p>
      </div>
      <ul data-worked-notes className={NOTES}>
        {example.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </>
  );
}

function RecoveryBody({ example }: { example: RecoveryExample }) {
  const run = example.suite === "practice" ? "A practice case" : "A case Submit runs";
  return (
    <>
      <pre
        tabIndex={0}
        aria-label={
          example.fromStarter ? "The condition from your starter" : "A check for another question"
        }
        data-worked-code
        className={CODE}
      >
        {dedented(example.code)}
      </pre>
      <div data-tour="recovery-example-case" data-worked-record className="space-y-2">
        <p className="text-sm font-semibold">
          {run}: <code className="font-mono text-xs">{example.case}</code>, {example.title}
        </p>
        <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed">
          {example.facts.map((fact) => (
            <li key={fact}>{fact}</li>
          ))}
        </ul>
        <p data-worked-verdict="rejected" className="text-sm font-semibold">
          {example.result}
        </p>
      </div>
      <ul data-worked-notes className={NOTES}>
        {example.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
    </>
  );
}

/** Evaluate's worked example: a tiny grader for another question, read against one labelled
 * repair. It shows while grader.py's exercise is shown and never carries the exercise's answer. */
export function GraderWorkedExample({ lab }: { lab: WeekId }) {
  const view = useGuidedView("fix-grader");
  const begun = useBegun("grader", lab);
  if (!view || view === "hidden" || begun === null) return null;
  return (
    <Fold
      kind="grader"
      begun={begun}
      title="Worked example: how a grader reads a repair"
      lead="This grader asks a different question from yours. Read how it ends up agreeing with the workshop, then write yours."
    >
      <GraderBody example={graderExample(lab)} />
    </Fold>
  );
}

/** Prove recovery's worked example: one condition read against one case it rejects, from the
 * starter where it holds one outside the TODOs, else a check for another question. It never shows a
 * TODO's answer. */
export function RecoveryWorkedExample({ lab }: { lab: WeekId }) {
  const view = useGuidedView("write-evaluator");
  const begun = useBegun("evaluator", lab);
  if (!view || view === "hidden" || begun === null) return null;
  const example = recoveryExample(lab);
  return (
    <Fold
      kind="evaluator"
      begun={begun}
      title="Worked example: one condition, one case"
      lead={
        example.fromStarter
          ? "This part of your starter is already written, outside the TODOs. By itself, it rejects this case."
          : "This check asks a different question from your TODOs. Read how it rejects this case, then write yours."
      }
    >
      <RecoveryBody example={example} />
    </Fold>
  );
}
