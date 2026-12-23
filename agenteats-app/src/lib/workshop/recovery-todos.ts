import todoData from "../../../../workshop/exercises/recovery-todos.json" with { type: "json" };
import type { WeekId } from "./week";

/* Prove recovery's TODOs as choices of condition. `workshop/exercises/recovery-todos.json` holds,
 * per lab, the starter's marked block, a template with one slot per TODO, and three or four
 * candidate conditions per slot: exactly one behaves like the solution recovery check, and every
 * other lets a named practice case through (`test_recovery_todos.py` runs each one through the
 * real practice check). This file renders the template exactly as that test does and decides what
 * a pick may write; it never touches anything outside the editor's block. */

export type TodoOption = {
  code: string;
  right: boolean;
  /** The practice case a wrong option lets through. */
  case?: string;
  /** What a participant reads after picking a wrong option. */
  why?: string;
};
/** What the shuffle, the right index and the trap read of any pick-the-condition question:
 * Prove recovery's TODOs and Evaluate's grader TODO alike. */
export type ChoiceTodo = { n: number; options: readonly TodoOption[] };
export type RecoveryTodo = {
  n: number;
  /** Index into the lab's `RECOVERY_READS.accepts` of the requirement this TODO writes. */
  requirement: number;
  title: string;
  comment: string;
  hint: string;
  options: readonly TodoOption[];
};
export type TodoLab = {
  starter_block: string;
  template: string;
  todos: readonly RecoveryTodo[];
  rendered: { unpicked: string; solved: string };
};

export const RECOVERY_TODOS = todoData as unknown as Readonly<Record<WeekId, TodoLab>>;

/** Which option each TODO number has written in, if any. */
export type Picks = Readonly<Record<number, number | null | undefined>>;

const SLOT = /\{\{(\d+)\}\}/;

/** The block with each picked option written into its slot, and every other TODO left as a
 * `False` that says what to write; the same rule as `render` in `test_recovery_todos.py`. */
export function renderBlock(lab: WeekId, picks: Picks): string {
  const entry = RECOVERY_TODOS[lab];
  const lines: string[] = [];
  for (const line of entry.template.split("\n")) {
    const found = SLOT.exec(line);
    if (!found) {
      lines.push(line);
      continue;
    }
    const number = Number(found[1]);
    const todo = entry.todos[number - 1];
    const prefix = line.slice(0, found.index);
    const indent = line.slice(0, line.length - line.trimStart().length);
    const pick = picks[number];
    if (pick === null || pick === undefined) {
      const label = entry.todos.length > 1 ? `TODO ${number}` : "TODO";
      lines.push(`${prefix}False  # ${label}: ${todo.comment}`);
      continue;
    }
    const code = todo.options[pick].code.split("\n");
    lines.push(prefix + code[0]);
    for (const extra of code.slice(1)) lines.push(indent + extra);
  }
  return lines.join("\n");
}

const squash = (text: string) => text.replace(/\s+/g, " ").trim();
const withoutComments = (text: string) =>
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

/** The index of a TODO's right option. */
export function rightIndex(todo: ChoiceTodo): number {
  return todo.options.findIndex((option) => option.right);
}

/** Which TODOs the block already holds the right condition for, read from the code itself, so a
 * reload, the solution button or a hand-typed condition all count. */
export function filledTodos(lab: WeekId, block: string): Picks {
  // Comments are left out: a TODO's own comment can quote the condition it asks for.
  const text = squash(withoutComments(block));
  const picks: Record<number, number> = {};
  for (const todo of RECOVERY_TODOS[lab].todos) {
    const index = rightIndex(todo);
    if (text.includes(squash(todo.options[index].code))) picks[todo.n] = index;
  }
  return picks;
}

/** Whether the block still waits on a TODO the step card writes: one is not yet the right
 * condition and the block still says TODO. A check written by hand, its TODO comments gone, waits
 * on nothing, so its practice check is never held back. */
export function todosOpen(lab: WeekId, block: string): boolean {
  const filled = filledTodos(lab, block);
  return (
    RECOVERY_TODOS[lab].todos.some((todo) => filled[todo.n] === undefined) &&
    /#\s*TODO\b/.test(block)
  );
}

/** Whether the participant has written code of their own while a TODO comment still holds the step
 * open. Nothing else on the page says that the comment is what it waits for. The starter, and a
 * block the choices wrote so far, are not the participant's own code. */
export function todoCommentHolds(lab: WeekId, block: string): boolean {
  const code = (text: string) => squash(withoutComments(text));
  const mine = code(block);
  return (
    todosOpen(lab, block) &&
    mine !== code(RECOVERY_TODOS[lab].starter_block) &&
    mine !== code(renderBlock(lab, filledTodos(lab, block)))
  );
}

/** How the TODO the step card asks now is named ("TODO 2", or "TODO" when the lab has one), or
 * null once none is open. */
export function openTodoMark(lab: WeekId, block: string | null): string | null {
  if (block === null || !todosOpen(lab, block)) return null;
  const filled = filledTodos(lab, block);
  const todos = RECOVERY_TODOS[lab].todos;
  const asked = todos.find((todo) => filled[todo.n] === undefined);
  if (!asked) return null;
  return todos.length > 1 ? `TODO ${asked.n}` : "TODO";
}

/** The order a TODO's options are shown in: a fixed shuffle per question, never with the right
 * option first. Returns indexes into `todo.options`. */
export function shownOrder(todo: ChoiceTodo): number[] {
  const order = todo.options.map((_, index) => index);
  const seed = todo.n + 2;
  for (let i = order.length - 1; i > 0; i -= 1) {
    const j = (seed * 7 + i * 3) % (i + 1);
    [order[i], order[j]] = [order[j], order[i]];
  }
  if (order[0] === rightIndex(todo)) order.push(order.shift() as number);
  return order;
}

export type PickResult =
  | { kind: "wrong"; why: string }
  | { kind: "written"; block: string }
  /** The code was edited by hand, so nothing is written until the participant agrees. */
  | { kind: "edited"; block: string };

/** What picking option `index` of TODO `number` does to `block`. A wrong option changes nothing.
 * The right option writes the template with every right condition so far, when the block is still
 * the starter or exactly what an earlier pick wrote; a block the participant has edited since is
 * left alone and offered the replacement. */
export function pickOption(lab: WeekId, number: number, index: number, block: string): PickResult {
  const entry = RECOVERY_TODOS[lab];
  const option = entry.todos[number - 1].options[index];
  if (!option.right) return { kind: "wrong", why: option.why ?? "" };
  const before = filledTodos(lab, block);
  const target = renderBlock(lab, { ...before, [number]: index });
  const untouched =
    trimEnds(block) === trimEnds(entry.starter_block) ||
    trimEnds(block) === trimEnds(renderBlock(lab, before)) ||
    trimEnds(block) === trimEnds(target);
  return untouched ? { kind: "written", block: target } : { kind: "edited", block: target };
}

/** The keys a condition reads, in order: `evidence["checkout"]["accepted_order_ids"]` reads
 * `checkout` and `accepted_order_ids`. */
export function readKeys(code: string): string[] {
  return [...new Set([...code.matchAll(/\["([A-Za-z_]\w*)"\]/g)].map((match) => match[1]))];
}

export type TrapField = {
  key: string;
  value: unknown;
  /** The wrong condition reads this field. */
  read: boolean;
  /** What the right condition requires of it, when it names a literal (`== "checkpoint"`,
   * `is True`); a value that differs is the break. */
  expected?: string | boolean;
};

/** The literals a condition requires: `decision["action"] == "checkpoint"` requires
 * `action` to be "checkpoint", `evidence["consumer_repaired"] is True` requires true. */
export function expectations(code: string): Map<string, string | boolean> {
  const found = new Map<string, string | boolean>();
  for (const match of code.matchAll(/\["(\w+)"\]\s*(?:==|is)\s*(?:"([^"]*)"|(True|False))/g))
    found.set(match[1], match[2] !== undefined ? match[2] : match[3] === "True");
  return found;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Where `key` sits in a record, at any depth, or undefined. */
function find(record: Record<string, unknown>, key: string): unknown {
  if (key in record) return record[key];
  for (const value of Object.values(record))
    if (isRecord(value)) {
      const found = find(value, key);
      if (found !== undefined) return found;
    }
  return undefined;
}

/** What the trap spotlights: of the recorded repair a wrong condition lets through, every field
 * the wrong or the right condition reads (a record they read stands for its own fields), each
 * marked whether the wrong one reads it, so what it never checked shows beside what it did. */
export function trapFields(
  wrong: string,
  right: string,
  evidence: Record<string, unknown>,
): TrapField[] {
  const read = new Set(readKeys(wrong));
  const fields = new Map<string, TrapField>();
  const add = (key: string, value: unknown, byWrong: boolean) => {
    const held = fields.get(key);
    if (held) held.read ||= byWrong;
    else fields.set(key, { key, value, read: byWrong });
  };
  for (const [code, byWrong] of [
    [wrong, true],
    [right, false],
  ] as const)
    for (const key of readKeys(code)) {
      const value = find(evidence, key);
      if (value === undefined) continue;
      if (isRecord(value))
        for (const [inner, held] of Object.entries(value))
          if (!isRecord(held)) add(inner, held, byWrong && read.has(inner));
      if (!isRecord(value)) add(key, value, byWrong);
    }
  const required = expectations(right);
  return [...fields.values()].map((field) =>
    required.has(field.key) ? { ...field, expected: required.get(field.key) } : field,
  );
}

/** Whether a spotlighted field breaks what the right condition requires. */
export function breaks(field: TrapField): boolean {
  return field.expected !== undefined && field.value !== field.expected;
}

/** The trap of a TODO: its first wrong option, the one the card names after a right pick. */
export function trapOf(todo: ChoiceTodo): TodoOption | undefined {
  return todo.options.find((option) => !option.right);
}

/** Where one TODO stands among the lab's, in digits: "TODO 1 of 3", or "Your TODO" when it is
 * the only one. */
export function todoPosition(n: number, total: number): string {
  return total > 1 ? `TODO ${n} of ${total}` : "Your TODO";
}

/** How many TODOs the evaluator still holds, in digits: "3 TODOs left", "1 TODO left". */
export function todosLeftText(count: number): string {
  return count > 0 ? `${count} TODO${count === 1 ? "" : "s"} left` : "No TODO left";
}

/** What each workshop helper a condition calls checks, in plain words, shown under the question
 * so a choice that calls one says what it stands for. */
const HELPER_NOTES: Readonly<Record<string, string>> = {
  checkout_proof:
    "checks that every order the customer saw succeed committed exactly once, and that no failed order committed.",
  horizon_proof:
    "checks that the idle export was released, a VACUUM ran after it and the VACUUM reclaimed the dead tuples.",
  settlement_proof: "checks that every due payout has exactly one effective provider payment and the matching Aurora completion receipt.",
};

/** The helpers the options call, each with what it checks, in the order they first appear. */
export function helperNotes(options: readonly { code: string }[]): [name: string, note: string][] {
  return Object.entries(HELPER_NOTES).filter(([name]) =>
    options.some((option) => option.code.includes(`${name}(`)),
  );
}
