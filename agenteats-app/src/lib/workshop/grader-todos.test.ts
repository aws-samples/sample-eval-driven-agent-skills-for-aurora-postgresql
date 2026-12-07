import { describe, it } from "node:test";
import assert from "node:assert/strict";
import {
  GRADER_TODOS,
  graderFilled,
  graderReason,
  graderTodo,
  misgrades,
  pickGrader,
  renderGrader,
} from "./grader-todos";
import { rightIndex, shownOrder } from "./recovery-todos";
import { WEEK_IDS } from "./week";

describe("grader.py's choices", () => {
  it("render the solved file exactly as the Python proof does", () => {
    for (const lab of WEEK_IDS)
      assert.equal(renderGrader(lab, 0), GRADER_TODOS[lab].rendered.solved, lab);
  });

  it("count the starter as open and the solved file, or the right code typed by hand, as filled", () => {
    for (const lab of WEEK_IDS) {
      assert.equal(graderFilled(lab, GRADER_TODOS[lab].starter), false, lab);
      assert.equal(graderFilled(lab, GRADER_TODOS[lab].rendered.solved), true, lab);
      const right = graderTodo(lab).options[0].code;
      const typed = `${GRADER_TODOS[lab].starter}\n# by hand\n    x = ${right.replace(/\n/g, " ")}\n`;
      assert.equal(graderFilled(lab, typed), true, `${lab}: whitespace does not matter`);
      assert.equal(
        graderFilled(lab, `${GRADER_TODOS[lab].starter}# ${right}\n`),
        false,
        `${lab}: a comment is not code`,
      );
    }
  });

  it("write the solved file over the starter, and offer it over a file edited by hand", () => {
    for (const lab of WEEK_IDS) {
      const todo = graderTodo(lab);
      const right = rightIndex(todo);
      const written = pickGrader(lab, right, GRADER_TODOS[lab].starter);
      assert.deepEqual(written, { kind: "written", text: GRADER_TODOS[lab].rendered.solved }, lab);
      const again = pickGrader(lab, right, GRADER_TODOS[lab].rendered.solved);
      assert.equal(again.kind, "written", `${lab}: picking again changes nothing`);
      const edited = pickGrader(lab, right, `${GRADER_TODOS[lab].starter}# my note\n`);
      assert.deepEqual(edited, { kind: "edited", text: GRADER_TODOS[lab].rendered.solved }, lab);
    }
  });

  it("leave the file alone on a wrong pick and say which way it misgrades, by its neutral name", () => {
    const examples = ["complete", "matching_counts", "duplicate", "unknown"].map((key) => ({
      key,
      evidence: {},
    }));
    for (const lab of WEEK_IDS) {
      const todo = graderTodo(lab);
      for (const [index, option] of todo.options.entries()) {
        if (option.right) continue;
        const result = pickGrader(lab, index, GRADER_TODOS[lab].starter);
        assert.equal(result.kind, "wrong", lab);
        const reason = graderReason(option);
        assert.ok(reason.length > 0 && !reason.includes(option.case ?? "?"), `${lab}: ${reason}`);
        assert.equal(misgrades(option), option.why?.startsWith("Rejects") ? "fails" : "passes");
      }
    }
    const midweek = graderTodo("midweek").options.find((option) => option.case === "duplicate");
    assert.ok(midweek);
    assert.equal(misgrades(midweek), "passes");
    assert.equal(examples.findIndex((example) => example.key === midweek.case) + 1, 3);
  });

  it("are shown in a fixed shuffle that never puts the right one first", () => {
    for (const lab of WEEK_IDS) {
      const todo = graderTodo(lab);
      const order = shownOrder(todo);
      assert.deepEqual(
        [...order].sort(),
        todo.options.map((_, index) => index),
      );
      assert.notEqual(order[0], rightIndex(todo), lab);
      assert.deepEqual(shownOrder(todo), order, `${lab}: stable`);
    }
  });

  it("carry no middle dot, en-dash or em-dash in what a participant reads", () => {
    for (const lab of WEEK_IDS) {
      const todo = graderTodo(lab);
      for (const text of [todo.title, todo.hint, ...todo.options.map((o) => o.why ?? "")])
        assert.doesNotMatch(text, /[\u00b7\u2013\u2014]/, `${lab}: ${text}`);
    }
  });
});
