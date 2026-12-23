import { useEffect, useRef, useState } from "react";
import { TriangleAlert } from "lucide-react";
import { reducedMotion } from "@/lib/workshop/use-smooth-height";
import { TONE } from "@/lib/status-tone";
import { WarnMark } from "@/components/warn-mark";
import type { LabCard } from "@/lib/workshop/lab-cards";
import {
  filledTodos,
  pickOption,
  RECOVERY_TODOS,
  rightIndex,
  shownOrder,
  todoPosition,
  todoCommentHolds,
  todosOpen,
  breaks,
  trapFields,
  trapOf,
  type RecoveryTodo,
  type TodoOption,
} from "@/lib/workshop/recovery-todos";
import { useOpenCases } from "@/lib/workshop/use-check-results";
import type { FileEditor } from "@/lib/workshop/use-file-editor";
import type { WeekId } from "@/lib/workshop/week";
import { cn } from "@/lib/utils";
import { ACTION, CHOICE, LINK, PRIMARY } from "./control-styles";
import { CreateFiles } from "./create-files";
import { HelperNotes } from "./helper-notes";
import { TourReplay } from "./tour-replay";

/** A condition, set as code, in the shared choice row. */
const CODE_CHOICE = cn(CHOICE, "whitespace-pre-wrap break-words font-mono text-xs leading-relaxed");

/** One segment per TODO: written, open, or to come. */
function TodoBar({ total, at }: { total: number; at: number }) {
  if (total < 2) return null;
  return (
    <div aria-hidden="true" data-fill-bar className="flex gap-1.5">
      {Array.from({ length: total }, (_, index) => (
        <i
          key={index}
          className={cn(
            "h-1.5 flex-1 rounded-pill",
            index < at ? TONE.proven.mark : index === at ? "bg-ink" : "bg-line-strong",
          )}
        />
      ))}
    </div>
  );
}

/** A wrong option's reason without the practice case it opens with, which the trap names. */
const reasonOf = (option: TodoOption) =>
  (option.why ?? "")
    .replace(/^Lets through [A-Za-z0-9_]+:\s*/, "")
    .replace(/^./, (c) => c.toUpperCase());

/** The trap, spotlighted: a wrong condition that looks right lets a recorded repair through that
 * is not recovered. It shows that repair's fields the wrong and the right conditions read, marking
 * what the wrong one never checks, the check's answer beside the truth, and why. */
function Trap({
  todo,
  option,
  opened,
}: {
  todo: RecoveryTodo;
  option: TodoOption;
  opened: ReturnType<typeof useOpenCases>["cases"][string] | undefined;
}) {
  const evidence =
    opened && opened !== "reading" && opened.state === "ok" ? opened.value.evidence : null;
  const fields = evidence
    ? trapFields(option.code, todo.options[rightIndex(todo)].code, evidence)
    : [];
  const box = useRef<HTMLDivElement>(null);
  // The trap comes into view as it opens, and again when another wrong pick fills it.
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
      data-recovery-trap
      className={`flex flex-col gap-2 rounded-sm p-3.5 ${TONE.fail.panel}`}
    >
      <p className="flex items-center gap-2 text-sm font-semibold">
        <TriangleAlert size={16} aria-hidden="true" className={`shrink-0 ${TONE.fail.text}`} />
        Looks right. It lets a broken repair through.
      </p>
      {option.case ? (
        <p className="text-xs text-ink-2">
          The practice case <code className="font-mono">{option.case}</code> shows an incomplete
          repair:
        </p>
      ) : null}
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
          Your check says: <strong>recovered</strong>
        </span>
        <span>
          Truth: <strong className={TONE.fail.text}>not recovered</strong>
        </span>
      </p>
      <p className="text-sm">{reasonOf(option)}</p>
    </div>
  );
}

/** One TODO, as the prototype asks it: which condition belongs here, the conditions in a fixed
 * shuffle, why a wrong one is wrong (the practice case it lets through), a hint and the solution
 * on request. The right one goes into the editor's draft, shown on the left, and Add to
 * evaluator.py saves it. Code the participant edited by hand is only replaced once they agree. */
function TodoFill({
  lab,
  card,
  editor,
  todo,
  index,
  total,
}: {
  lab: WeekId;
  card: LabCard;
  editor: FileEditor;
  todo: RecoveryTodo;
  index: number;
  total: number;
}) {
  const [wrong, setWrong] = useState<number | null>(null);
  // Whether a wrong option was picked for this TODO, so the trap is never called avoided then.
  const [fell, setFell] = useState(false);
  const cases = useOpenCases(lab);
  const [hint, setHint] = useState(false);
  const [offer, setOffer] = useState<string | null>(null);
  const picked = filledTodos(lab, editor.draft)[todo.n] !== undefined;
  const trap = trapOf(todo);
  const busy = editor.phase !== "idle" || editor.conflict;
  const pick = (option: number) => {
    const result = pickOption(lab, todo.n, option, editor.draft);
    if (result.kind === "wrong") {
      setOffer(null);
      setWrong(option);
      setFell(true);
      const name = todo.options[option].case;
      if (name) cases.open(name);
      return;
    }
    setWrong(null);
    if (result.kind === "written") editor.setDraft(result.block);
    else setOffer(result.block);
  };
  return (
    <>
      <TodoBar total={total} at={index} />
      <p className="max-w-[65ch] text-base leading-relaxed">
        {`${todoPosition(todo.n, total)}: `}
        <span className="font-semibold">{todo.title}.</span> Which condition belongs here?
      </p>
      {picked ? (
        <p
          role="status"
          data-recovery-todo-state="filled"
          className={`flex items-center gap-2.5 rounded-sm px-3 py-2.5 text-sm font-semibold ${TONE.proven.text} ${TONE.proven.wash}`}
        >
          <span
            aria-hidden="true"
            className={`size-2.5 shrink-0 rounded-full ${TONE.proven.mark}`}
          />
          {editor.dirty
            ? "Correct. It is in evaluator.py, not saved yet. Add to evaluator.py saves it."
            : "Correct. It is saved in evaluator.py."}
        </p>
      ) : (
        <>
          <HelperNotes options={todo.options} />
          <div role="group" aria-label={todo.title} className="grid gap-2">
            {shownOrder(todo).map((option) => (
              <button
                key={option}
                type="button"
                data-recovery-choice={todo.options[option].right ? "right" : "wrong"}
                aria-pressed={wrong === option}
                disabled={busy}
                className={CODE_CHOICE}
                onClick={() => pick(option)}
              >
                {todo.options[option].code}
              </button>
            ))}
          </div>
          {wrong !== null ? (
            <Trap
              todo={todo}
              option={todo.options[wrong]}
              opened={cases.cases[todo.options[wrong].case ?? ""]}
            />
          ) : null}
          {hint ? (
            <p data-recovery-todo-hint className="rounded-sm bg-raised p-3 text-sm">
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
              data-recovery-solve
              className={`${LINK} min-h-9`}
              onClick={() => pick(rightIndex(todo))}
            >
              Show the solution
            </button>
          </div>
        </>
      )}
      {picked && trap && !fell ? (
        <p data-recovery-trap-avoided className="text-xs leading-relaxed text-ink-2">
          The trap you avoided:{" "}
          <code className="font-mono [overflow-wrap:anywhere]">{trap.code}</code> looks right, and
          lets <code className="font-mono">{trap.case}</code> through.
        </p>
      ) : null}
      {offer !== null ? (
        <div role="alert" data-recovery-todos-offer className={`rounded-sm p-3 ${TONE.warn.panel}`}>
          <p className="flex items-start gap-2.5 text-sm font-semibold">
            <WarnMark />
            You changed the code, so nothing was written.
          </p>
          <p className="mt-1 text-sm">
            Replace it with the conditions picked so far? Your own edits would be dropped.
          </p>
          <div className="mt-2 flex flex-wrap gap-3">
            <button
              type="button"
              className={ACTION}
              onClick={() => {
                editor.setDraft(offer);
                setOffer(null);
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
      <div className="flex flex-wrap items-center gap-3.5">
        <button
          type="button"
          data-card-run={card.id}
          className={picked && !busy ? PRIMARY : ACTION}
          disabled={!picked || busy}
          onClick={() => void editor.save()}
        >
          {card.button}
        </button>
      </div>
    </>
  );
}

/** Author the check in the existing editor. Supplied conditions are explicit optional help. */
export function RecoveryFillCard({
  lab,
  card,
  editor,
}: {
  lab: WeekId;
  card: LabCard;
  editor: FileEditor | undefined;
}) {
  if (!editor || editor.status !== "ready" || editor.saved === null)
    return (
      <div className="flex flex-col gap-3">
        <p data-recovery-todos="unavailable" className="text-sm text-ink-2">
          {editor?.status === "reading"
            ? "Reading your evaluator.py…"
            : (editor?.unavailable ?? "Your evaluator.py cannot be edited here. Use Code Editor.")}
        </p>
        {editor?.missing ? (
          <CreateFiles lab={lab} file={editor.file} onCreated={editor.reload} />
        ) : null}
      </div>
    );
  const todos = RECOVERY_TODOS[lab].todos;
  const saved = filledTodos(lab, editor.saved);
  const at = todos.findIndex((todo) => saved[todo.n] === undefined);
  return (
    <div data-recovery-todos data-tour="recovery-todo" className="flex flex-col gap-3.5">
      <TourReplay
        lab={lab}
        tour="evaluator-intro"
        label="What is a recovery check?"
        marker="data-evaluator-intro-tour"
      />
      {at >= 0 && todosOpen(lab, editor.saved) ? (
        <>
          <p className="text-sm text-ink-2">
            Write your conditions in evaluator.py, replace their TODO comments, then Save. Explain
            which incomplete repair each condition rejects before testing it.
          </p>
          {todoCommentHolds(lab, editor.saved) && todosOpen(lab, editor.draft) ? (
            <p role="status" data-recovery-todo-comment className="text-sm font-semibold">
              Your code is saved, and a # TODO comment is still in it. Delete each comment once its
              condition is written, then Save. Check my recovery check opens next.
            </p>
          ) : null}
          <details data-recovery-assistance className="rounded-sm border border-line p-3">
            <summary className="cursor-pointer text-sm font-semibold">
              Optional help: choose supplied conditions
            </summary>
            <p className="my-3 text-sm text-ink-2">
              These choices can write the answer for you. Use them to study a failed attempt;
              completing them demonstrates an assisted exercise, not independent Python authoring.
            </p>
            <TodoFill
              key={todos[at].n}
              lab={lab}
              card={card}
              editor={editor}
              todo={todos[at]}
              index={at}
              total={todos.length}
            />
          </details>
        </>
      ) : (
        <p
          role="status"
          data-recovery-todos-left={0}
          className={`flex items-center gap-2.5 rounded-sm px-3 py-2.5 text-sm font-semibold ${TONE.proven.text} ${TONE.proven.wash}`}
        >
          <span
            aria-hidden="true"
            className={`size-2.5 shrink-0 rounded-full ${TONE.proven.mark}`}
          />
          No TODO is left in your evaluator.py.
        </p>
      )}
      {editor.error ? (
        <p role="alert" className={`text-sm ${TONE.fail.text}`}>
          {editor.error}
        </p>
      ) : null}
    </div>
  );
}
