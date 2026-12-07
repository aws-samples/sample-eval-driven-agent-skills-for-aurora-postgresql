import { useEffect, useRef, useState } from "react";
import { TriangleAlert } from "lucide-react";
import { exampleName } from "@/lib/workshop/grader-playground";
import {
  graderFilled,
  graderReason,
  graderTodo,
  misgrades,
  pickGrader,
} from "@/lib/workshop/grader-todos";
import { useLabWork } from "@/lib/workshop/lab-work-context";
import { useOptionalPyEditors } from "@/lib/workshop/py-editors-context";
import {
  breaks,
  rightIndex,
  shownOrder,
  trapFields,
  trapOf,
  type TodoOption,
} from "@/lib/workshop/recovery-todos";
import type { FileEditor } from "@/lib/workshop/use-file-editor";
import { reducedMotion } from "@/lib/workshop/use-smooth-height";
import type { WeekId } from "@/lib/workshop/week";
import { TONE } from "@/lib/status-tone";
import { cn } from "@/lib/utils";
import { WarnMark } from "@/components/warn-mark";
import { ACTION, CHOICE, LINK } from "./control-styles";
import { CreateFiles } from "./create-files";
import { HelperNotes } from "./helper-notes";
import { TourReplay } from "./tour-replay";

/** A condition, set as code, in the shared choice row. */
const CODE_CHOICE = cn(CHOICE, "whitespace-pre-wrap break-words font-mono text-xs leading-relaxed");

/** The trap, spotlighted: a condition that looks right misgrades one of the four calibration
 * examples. It shows that example's fields the wrong and the right conditions read, the grader's
 * answer beside the reviewed one, and why, naming the example only by its place. */
function Trap({ lab, option }: { lab: WeekId; option: TodoOption }) {
  const examples = useLabWork().learning?.examples;
  const todo = graderTodo(lab);
  const evidence = examples?.find((example) => example.key === option.case)?.evidence;
  const fields = evidence
    ? trapFields(option.code, todo.options[rightIndex(todo)].code, evidence)
    : [];
  const name = exampleName(examples, option.case ?? "");
  const passes = misgrades(option) === "passes";
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.scrollIntoView({
      block: "nearest",
      behavior: reducedMotion() ? "auto" : "smooth",
    });
    // Only a pick brings it into view: its fields arriving later (a read of the cases) must not
    // scroll the panel back to it from wherever the participant has gone.
  }, [option.code]);
  return (
    <div
      ref={box}
      role="status"
      data-grader-trap={passes ? "false-pass" : "false-fail"}
      className={`flex flex-col gap-2 rounded-sm p-3.5 ${TONE.fail.panel}`}
    >
      <p className="flex items-center gap-2 text-sm font-semibold">
        <TriangleAlert size={16} aria-hidden="true" className={`shrink-0 ${TONE.fail.text}`} />
        {passes
          ? `Looks right. It passes ${name}, which is not a recovery.`
          : `Looks right. It fails ${name}, which is a recovery.`}
      </p>
      {fields.length ? (
        <dl
          data-trap-fields
          className="grid grid-cols-[auto_1fr] items-baseline gap-x-3 gap-y-1 rounded-sm bg-raised p-2.5 font-mono text-xs"
        >
          {fields.map((field) => {
            const broken = breaks(field);
            return (
              <div key={field.key} className="contents">
                <dt className={broken ? `font-semibold ${TONE.fail.text}` : "text-ink-2"}>
                  {field.key}
                </dt>
                <dd className="min-w-0 [overflow-wrap:anywhere]">
                  <span className={broken ? `rounded-xs px-1 font-semibold ${TONE.fail.wash}` : ""}>
                    {JSON.stringify(field.value)}
                  </span>{" "}
                  <span
                    data-trap-field={broken ? "break" : field.read ? "read" : "unchecked"}
                    className={`font-sans font-semibold ${broken ? TONE.fail.text : "text-ink-3"}`}
                  >
                    {broken
                      ? `should be ${JSON.stringify(field.expected)}${field.read ? "" : ", never checked"}`
                      : field.read
                        ? "your condition reads this"
                        : "never checked"}
                  </span>
                </dd>
              </div>
            );
          })}
        </dl>
      ) : null}
      <p className="flex flex-wrap gap-x-5 text-sm">
        <span>
          Your grader says: <strong>{passes ? "recovered" : "not recovered"}</strong>
        </span>
        <span>
          Reviewed:{" "}
          <strong className={TONE.fail.text}>{passes ? "not recovered" : "recovered"}</strong>
        </span>
      </p>
      <p className="text-sm">{graderReason(option)}</p>
    </div>
  );
}

/** Evaluate's grader card as a choice of condition, the way Prove recovery asks its TODOs: the
 * conditions in a fixed shuffle, a wrong one's trap (the calibration example it misgrades), a
 * hint and the solution on request. The right one writes the solved grader.py into the editor's
 * draft, shown on the left, and Check my grader saves it before it runs. A file edited by hand is replaced only
 * once the participant agrees; editing by hand stays one link away. */
export function GraderFillCard({ lab, editor }: { lab: WeekId; editor: FileEditor | undefined }) {
  const editors = useOptionalPyEditors();
  const [wrong, setWrong] = useState<number | null>(null);
  const [fell, setFell] = useState(false);
  const [hint, setHint] = useState(false);
  const [offer, setOffer] = useState<string | null>(null);
  const examples = useLabWork().learning?.examples;
  if (!editor || editor.status !== "ready" || editor.saved === null)
    return (
      <div className="flex flex-col gap-3">
        <p data-grader-todos="unavailable" className="text-sm text-ink-2">
          {editor?.status === "reading"
            ? "Reading your grader.py…"
            : (editor?.unavailable ?? "Your grader.py cannot be edited here. Use Code Editor.")}
        </p>
        {editor?.missing ? (
          <CreateFiles lab={lab} file={editor.file} onCreated={editor.reload} />
        ) : null}
      </div>
    );
  const todo = graderTodo(lab);
  const filled = graderFilled(lab, editor.draft);
  const saved = graderFilled(lab, editor.saved);
  const trap = trapOf(todo);
  const busy = editor.phase !== "idle" || editor.conflict;
  // The card opens grader.py for the condition it writes; the panel comes back by itself once
  // Check my grader agrees. The link is the participant's own choice, which stays.
  const showFile = () => editors?.setView("evaluate", "file", "card");
  const chooseFile = () => editors?.setView("evaluate", "file", "choice");
  const pick = (index: number) => {
    const result = pickGrader(lab, index, editor.draft);
    if (result.kind === "wrong") {
      setOffer(null);
      setWrong(index);
      setFell(true);
      return;
    }
    setWrong(null);
    if (result.kind === "written") {
      editor.setDraft(result.text);
      showFile();
    } else setOffer(result.text);
  };
  return (
    <div data-grader-todos data-tour="grader-edit" className="flex flex-col gap-3.5">
      <TourReplay
        lab={lab}
        tour="grader-intro"
        label="What is a grader?"
        marker="data-grader-intro-tour"
      />
      {saved ? (
        <p
          role="status"
          data-grader-todo-state="saved"
          className={`flex items-center gap-2.5 rounded-sm px-3 py-2.5 text-sm font-semibold ${TONE.proven.text} ${TONE.proven.wash}`}
        >
          <span
            aria-hidden="true"
            className={`size-2.5 shrink-0 rounded-full ${TONE.proven.mark}`}
          />
          Your grader.py holds the condition. Check it against the four examples next.
        </p>
      ) : (
        <>
          <p data-grader-vs-recovery className="max-w-[65ch] text-sm text-ink-2">
            Test one rule in grader.py on four labelled examples. In Prove recovery, write the check
            that Finish runs alongside the workshop&apos;s own checks on live records.
          </p>
          <p className="max-w-[65ch] text-base leading-relaxed">
            Your TODO: <span className="font-semibold">{todo.title}.</span> Which condition belongs
            in grader.py?
          </p>
          {filled ? (
            <p
              role="status"
              data-grader-todo-state="filled"
              className={`flex items-center gap-2.5 rounded-sm px-3 py-2.5 text-sm font-semibold ${TONE.proven.text} ${TONE.proven.wash}`}
            >
              <span
                aria-hidden="true"
                className={`size-2.5 shrink-0 rounded-full ${TONE.proven.mark}`}
              />
              Correct. It is in your grader.py draft. Check my grader saves it first.
            </p>
          ) : (
            <>
              <HelperNotes options={todo.options} />
              <div role="group" aria-label={todo.title} className="grid gap-2">
                {shownOrder(todo).map((index) => (
                  <button
                    key={index}
                    type="button"
                    data-grader-choice={todo.options[index].right ? "right" : "wrong"}
                    aria-pressed={wrong === index}
                    disabled={busy}
                    className={CODE_CHOICE}
                    onClick={() => pick(index)}
                  >
                    {todo.options[index].code}
                  </button>
                ))}
              </div>
              {wrong !== null ? <Trap lab={lab} option={todo.options[wrong]} /> : null}
              {hint ? (
                <p data-grader-todo-hint className="rounded-sm bg-raised p-3 text-sm">
                  <span className="font-semibold">Hint.</span> {todo.hint}
                </p>
              ) : null}
              <div className="flex flex-wrap gap-x-5">
                <button
                  type="button"
                  aria-expanded={hint}
                  className={`${LINK} min-h-9`}
                  onClick={() => setHint(!hint)}
                >
                  {hint ? "Hide the hint" : "Give me a hint"}
                </button>
                <button
                  type="button"
                  data-grader-solve
                  className={`${LINK} min-h-9`}
                  onClick={() => pick(rightIndex(todo))}
                >
                  Show the solution
                </button>
              </div>
            </>
          )}
          {filled && trap && !fell ? (
            <p data-grader-trap-avoided className="text-xs leading-relaxed text-ink-2">
              The trap you avoided:{" "}
              <code className="font-mono [overflow-wrap:anywhere]">{trap.code}</code> looks right,
              and {misgrades(trap)} {exampleName(examples, trap.case ?? "")}.
            </p>
          ) : null}
          {offer !== null ? (
            <div
              role="alert"
              data-grader-todos-offer
              className={`rounded-sm p-3 ${TONE.warn.panel}`}
            >
              <p className="flex items-start gap-2.5 text-sm font-semibold">
                <WarnMark />
                You changed grader.py, so nothing was written.
              </p>
              <p className="mt-1 text-sm">
                Replace it with this condition? Your own edits would be dropped.
              </p>
              <div className="mt-2 flex flex-wrap gap-3">
                <button
                  type="button"
                  className={ACTION}
                  onClick={() => {
                    editor.setDraft(offer);
                    setOffer(null);
                    showFile();
                  }}
                >
                  Replace my code
                </button>
                <button type="button" className={LINK} onClick={() => setOffer(null)}>
                  Keep my code
                </button>
              </div>
            </div>
          ) : null}
          <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
            <button
              type="button"
              data-grader-edit
              className={`${LINK} min-h-9`}
              onClick={chooseFile}
            >
              Edit grader.py yourself
            </button>
          </div>
        </>
      )}
      {editor.error ? (
        <p role="alert" className={`text-sm ${TONE.fail.text}`}>
          {editor.error}
        </p>
      ) : null}
    </div>
  );
}
