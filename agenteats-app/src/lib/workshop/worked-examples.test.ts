import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";
import { graderTodo, renderGrader } from "./grader-todos.ts";
import { RECOVERY_TODOS, rightIndex } from "./recovery-todos.ts";
import {
  dedented,
  exampleTexts,
  exerciseBegun,
  followsScreen,
  graderExample,
  opensOnArrival,
  recoveryExample,
} from "./worked-examples.ts";
import { WEEK_IDS } from "./week.ts";

const ROOT = join(import.meta.dirname, "..", "..", "..", "..");
const FOLDER = {
  midweek: "01-midweek-munch",
  friday: "02-friday-frenzy",
  superbowl: "03-super-bowl-sunday",
} as const;
const BANNED = /[\u00b7\u2013\u2014]/;

const read = (...parts: string[]) => readFileSync(join(ROOT, ...parts), "utf8");
const codeLines = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.length > 12 && !line.startsWith("#"));

describe("the worked examples", () => {
  it("give every lab a grader example and a recovery check example", () => {
    for (const lab of WEEK_IDS) {
      const grader = graderExample(lab);
      assert.match(grader.code, /def confirmed\(evidence: dict\) -> bool:/);
      assert.ok(grader.record.startsWith("{"), grader.record);
      assert.equal(grader.answer, true);
      assert.equal(grader.notes.length, 3);
      const recovery = recoveryExample(lab);
      assert.ok(recovery.code.length > 0);
      assert.ok(recovery.facts.length >= 1 && recovery.facts.length <= 3);
      assert.ok(recovery.notes.length <= 3);
    }
  });

  it("keep every sentence short and free of the banned dashes and dots", () => {
    for (const lab of WEEK_IDS)
      for (const text of exampleTexts(lab)) {
        assert.doesNotMatch(text, BANNED, text);
        assert.ok(text.length <= 160, `${lab}: ${text}`);
        assert.doesNotMatch(text, /\bgate\b|\bverdict\b|\barm\b|\bbaseline\b/i, text);
      }
  });

  it("keep the file names but call the thing a recovery check", () => {
    for (const lab of WEEK_IDS) {
      const notes = recoveryExample(lab).notes.join(" ");
      assert.match(notes, /Check my recovery check/);
      assert.doesNotMatch(notes, /\bevaluator\b(?!\.py)/);
    }
  });

  it("show no line of a lab's solution grader or its starter grader's exercise", () => {
    const boilerplate = new Set([
      "def confirmed(evidence: dict) -> bool:",
      "except (KeyError, TypeError, ValueError):",
    ]);
    for (const lab of WEEK_IDS) {
      const reference = read("labs", FOLDER[lab], "reference", "grader.py");
      const starter = read("labs", FOLDER[lab], "eval", "grader.py");
      const shown = codeLines(graderExample(lab).code).filter((line) => !boilerplate.has(line));
      for (const line of shown) {
        assert.ok(!reference.includes(line), `${lab} repeats the solution: ${line}`);
        assert.ok(!starter.includes(line), `${lab} repeats the starter: ${line}`);
      }
      assert.doesNotMatch(exampleTexts(lab).join(" "), /checkout_proof|settlement_proof.*grader/);
    }
  });

  it("show the quoted condition from the left edge, keeping its inner indent", () => {
    assert.equal(dedented("        and a\n            and b\n"), "and a\n    and b\n");
    for (const lab of WEEK_IDS)
      assert.match(dedented(recoveryExample(lab).code), /^\S/, `${lab} starts at the left edge`);
  });

  it("quote the starter outside its TODOs, or ask another question, and show no TODO's answer", () => {
    const todos = JSON.parse(read("workshop", "exercises", "recovery-todos.json")) as Record<
      string,
      { todos: { options: { code: string; right?: boolean }[] }[] }
    >;
    for (const lab of WEEK_IDS) {
      const example = recoveryExample(lab);
      const starter = read("labs", FOLDER[lab], "evaluator-starter.py");
      if (example.fromStarter) assert.ok(starter.includes(example.code), lab);
      else {
        // A check for another question is none of the TODOs' choices, right or wrong.
        const choices = todos[lab].todos.flatMap((todo) =>
          todo.options.flatMap((option) => codeLines(option.code)),
        );
        assert.ok(!starter.includes(example.code), lab);
        for (const line of codeLines(example.code))
          assert.ok(!choices.includes(line), `${lab} shows the choice ${line}`);
      }
      assert.doesNotMatch(example.code, /TODO/);
      const answers = todos[lab].todos.flatMap((todo) =>
        todo.options.filter((option) => option.right).flatMap((option) => codeLines(option.code)),
      );
      const shown = [...codeLines(example.code), ...example.facts, ...example.notes];
      for (const answer of answers)
        assert.ok(!shown.some((line) => line.includes(answer)), `${lab} shows ${answer}`);
    }
  });
});

describe("when a worked example folds", () => {
  it("stays open until the exercise's first TODO is saved with its right condition", () => {
    for (const lab of WEEK_IDS) {
      assert.equal(exerciseBegun("grader", lab, null), false, lab);
      assert.equal(exerciseBegun("grader", lab, renderGrader(lab, null)), false, lab);
      const todo = graderTodo(lab);
      const wrong = todo.options.findIndex((option) => !option.right);
      assert.equal(exerciseBegun("grader", lab, renderGrader(lab, wrong)), false, lab);
      assert.equal(exerciseBegun("grader", lab, renderGrader(lab, rightIndex(todo))), true, lab);

      const [first] = RECOVERY_TODOS[lab].todos;
      assert.equal(exerciseBegun("evaluator", lab, null), false, lab);
      assert.equal(exerciseBegun("evaluator", lab, "        # TODO: write it here"), false, lab);
      const right = `        if ${first.options[rightIndex(first)].code}:\n            return`;
      assert.equal(exerciseBegun("evaluator", lab, right), true, lab);
      const other = first.options.find((option) => !option.right)!;
      assert.equal(exerciseBegun("evaluator", lab, `        if ${other.code}:`), false, lab);
    }
  });
});

describe("whether a worked example opens on arrival", () => {
  it("opens before the exercise is begun, except on a phone, where it pushes the card", () => {
    assert.equal(opensOnArrival(false, false), true);
    assert.equal(opensOnArrival(false, true), false);
  });

  it("never opens once the exercise is begun", () => {
    assert.equal(opensOnArrival(true, false), false);
    assert.equal(opensOnArrival(true, true), false);
  });
});

describe("an example nobody has seen yet follows the screen", () => {
  const fresh = { touched: false, begun: false, touring: false, seen: false };

  it("folds on a phone and opens off one before it has ever been on screen", () => {
    assert.equal(followsScreen(fresh, true), false);
    assert.equal(followsScreen(fresh, false), true);
  });

  it("never moves under a reader: once seen, touched, begun or toured it stays as it is", () => {
    for (const held of [{ seen: true }, { touched: true }, { begun: true }, { touring: true }]) {
      assert.equal(followsScreen({ ...fresh, ...held }, true), null, JSON.stringify(held));
      assert.equal(followsScreen({ ...fresh, ...held }, false), null, JSON.stringify(held));
    }
  });
});
