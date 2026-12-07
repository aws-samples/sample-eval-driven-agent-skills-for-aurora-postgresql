import todoData from "../../../../workshop/exercises/grader-todos.json" with { type: "json" };
import { rightIndex, type ChoiceTodo, type TodoOption } from "./recovery-todos";
import type { WeekId } from "./week";

/* Evaluate's grader.py TODO as a choice of condition, the way Prove recovery offers its TODOs.
 * `workshop/exercises/grader-todos.json` holds, per lab, the starter grader.py, the whole file as
 * a template with one slot, and three or four conditions: exactly one agrees with every
 * calibration example, and every other misgrades the example it names (`test_grader_todos.py`
 * runs each one through the real calibration). grader.py is edited whole, so a right pick writes
 * the whole solved file, and only over the starter or a file an earlier pick wrote. */

export type GraderTodo = ChoiceTodo & { title: string; comment: string; hint: string };
export type GraderLab = {
  starter: string;
  template: string;
  todos: readonly GraderTodo[];
  rendered: { solved: string };
};

export const GRADER_TODOS = todoData as unknown as Readonly<Record<WeekId, GraderLab>>;

/** The lab's one grader TODO. */
export const graderTodo = (lab: WeekId): GraderTodo => GRADER_TODOS[lab].todos[0];

const SLOT = /\{\{1\}\}/;

/** grader.py with the picked option written into the slot, or the slot left as a `False` that
 * says what to write; the same rule as `render` in `test_grader_todos.py`. */
export function renderGrader(lab: WeekId, pick: number | null): string {
  const todo = graderTodo(lab);
  const lines: string[] = [];
  for (const line of GRADER_TODOS[lab].template.split("\n")) {
    const found = SLOT.exec(line);
    if (!found) {
      lines.push(line);
      continue;
    }
    const prefix = line.slice(0, found.index);
    if (pick === null) {
      lines.push(`${prefix}False  # TODO: ${todo.comment}`);
      continue;
    }
    const indent = line.slice(0, line.length - line.trimStart().length);
    const code = todo.options[pick].code.split("\n");
    lines.push(prefix + code[0]);
    for (const extra of code.slice(1)) lines.push(indent + extra);
  }
  return lines.join("\n");
}

const squash = (text: string) => text.replace(/\s+/g, " ").trim();
const code = (text: string) =>
  text
    .split("\n")
    .map((line) => line.replace(/#.*$/, ""))
    .join("\n");
const trimEnds = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trimEnd())
    .join("\n")
    .trim();

/** Whether grader.py already holds the right condition, read from the code itself (comments
 * left out), so the solution grader, a reload or a condition typed by hand all count. */
export function graderFilled(lab: WeekId, text: string): boolean {
  const todo = graderTodo(lab);
  return squash(code(text)).includes(squash(todo.options[rightIndex(todo)].code));
}

export type GraderPick =
  | { kind: "wrong"; why: string }
  | { kind: "written"; text: string }
  /** grader.py was edited by hand, so nothing is written until the participant agrees. */
  | { kind: "edited"; text: string };

/** What picking option `index` does to grader.py. A wrong option changes nothing. The right one
 * writes the solved file over the starter, or over what an earlier pick wrote; a file edited by
 * hand since is left alone and offered the replacement. */
export function pickGrader(lab: WeekId, index: number, text: string): GraderPick {
  const option = graderTodo(lab).options[index];
  if (!option.right) return { kind: "wrong", why: option.why ?? "" };
  const entry = GRADER_TODOS[lab];
  const untouched = [entry.starter, entry.rendered.solved].some(
    (known) => trimEnds(text) === trimEnds(known),
  );
  return { kind: untouched ? "written" : "edited", text: entry.rendered.solved };
}

/** How a wrong option misgrades its example: it passes one that is not a recovery, or fails one
 * that is. */
export const misgrades = (option: TodoOption): "passes" | "fails" =>
  option.why?.startsWith("Rejects ") ? "fails" : "passes";

/** A wrong option's reason without the example key it opens with: the app names examples only
 * by their place (Example 1 to 4), because a key gives the answer away. */
export const graderReason = (option: TodoOption) =>
  (option.why ?? "")
    .replace(/^(?:Lets through|Rejects) [A-Za-z0-9_]+:\s*/, "")
    .replace(/^./, (c) => c.toUpperCase());
