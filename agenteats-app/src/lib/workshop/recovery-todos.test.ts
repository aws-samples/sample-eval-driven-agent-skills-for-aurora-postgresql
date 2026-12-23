import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { RECOVERY_READS } from "./recovery-reads.ts";
import {
  filledTodos,
  openTodoMark,
  pickOption,
  RECOVERY_TODOS,
  renderBlock,
  rightIndex,
  shownOrder,
  todoPosition,
  todosLeftText,
  todoCommentHolds,
  todosOpen,
  trapFields,
  readKeys,
  breaks,
} from "./recovery-todos.ts";
import type { WeekId } from "./week.ts";

const LABS: WeekId[] = ["midweek", "friday", "superbowl"];
const disk = JSON.parse(
  readFileSync(
    new URL("../../../../workshop/exercises/recovery-todos.json", import.meta.url),
    "utf8",
  ),
);

describe("Prove recovery's choices", () => {
  it("are the Python file the practice-check test runs, not a copy", () => {
    assert.deepEqual(RECOVERY_TODOS, disk);
  });

  for (const lab of LABS) {
    const entry = RECOVERY_TODOS[lab];

    it(`${lab}: renders the same blocks as the Python test`, () => {
      assert.equal(renderBlock(lab, {}), entry.rendered.unpicked);
      const all = Object.fromEntries(entry.todos.map((t) => [t.n, rightIndex(t)]));
      assert.equal(renderBlock(lab, all), entry.rendered.solved);
    });

    it(`${lab}: every TODO belongs to a requirement that names it`, () => {
      for (const todo of entry.todos) {
        const requirement = RECOVERY_READS[lab].accepts[todo.requirement];
        assert.ok(requirement.todo, `${lab} TODO ${todo.n} has a requirement that expects one`);
        assert.ok(todo.options.length >= 3 && todo.options.length <= 4);
        assert.equal(todo.options.filter((o) => o.right).length, 1);
      }
      const todoRequirements = RECOVERY_READS[lab].accepts.filter((r) => r.todo).length;
      assert.equal(todoRequirements, entry.todos.length);
    });

    it(`${lab}: a TODO's requirement lists everything its right condition reads`, () => {
      for (const todo of entry.todos) {
        const listed = readKeys(RECOVERY_READS[lab].accepts[todo.requirement].reads.join(" "));
        // `decision` is `evidence["decision"]`, which the starter block already names.
        // A proof's own `["passed"]` is its answer, not evidence.
        const right = todo.options[rightIndex(todo)].code.replaceAll(')["passed"]', ")");
        const missing = readKeys(right).filter((key) => !listed.includes(key));
        assert.deepEqual(missing, [], `${lab} TODO ${todo.n}`);
      }
    });

    it(`${lab}: never shows the right option first, and shows every option once`, () => {
      for (const todo of entry.todos) {
        const order = shownOrder(todo);
        assert.deepEqual([...order].sort(), todo.options.map((_, i) => i).sort());
        assert.notEqual(order[0], rightIndex(todo));
      }
    });

    it(`${lab}: a wrong pick says why and writes nothing; the right one writes its slot`, () => {
      for (const todo of entry.todos) {
        todo.options.forEach((option, index) => {
          const result = pickOption(lab, todo.n, index, entry.starter_block);
          if (option.right) {
            assert.equal(result.kind, "written");
            assert.equal(
              result.kind === "written" && filledTodos(lab, result.block)[todo.n],
              index,
            );
          } else {
            assert.equal(result.kind, "wrong");
            assert.ok(option.case && result.kind === "wrong" && result.why.includes(option.case));
          }
        });
      }
    });

    it(`${lab}: picks build up to the solved block and stay inside the block`, () => {
      let block = entry.starter_block;
      for (const todo of entry.todos) {
        const result = pickOption(lab, todo.n, rightIndex(todo), block);
        assert.equal(result.kind, "written");
        if (result.kind === "written") block = result.block;
        assert.ok(!block.includes("WORKSHOP"));
      }
      assert.equal(block, entry.rendered.solved);
    });

    it(`${lab}: a hand-edited block is not overwritten without asking`, () => {
      const edited = `${entry.starter_block}\n        # my own note`;
      const result = pickOption(lab, 1, rightIndex(entry.todos[0]), edited);
      assert.equal(result.kind, "edited");
    });
  }

  it("waits on a TODO only while the block still says TODO", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const entry = RECOVERY_TODOS[lab];
      assert.equal(todosOpen(lab, entry.starter_block), true, `${lab}: the starter waits`);
      assert.deepEqual(
        filledTodos(lab, entry.starter_block),
        {},
        `${lab}: a comment that quotes a condition fills nothing`,
      );
      assert.equal(todosOpen(lab, entry.rendered.solved), false, `${lab}: the solution does not`);
      const byHand = entry.starter_block.replace(/#\s*TODO\b[^\n]*/g, "");
      assert.equal(todosOpen(lab, byHand), false, `${lab}: a check written by hand does not`);
    }
  });

  it("spotlights what a trap reads and what it never checks", () => {
    assert.deepEqual(readKeys('len(evidence["checkout"]["accepted_order_ids"]) > 0'), [
      "checkout",
      "accepted_order_ids",
    ]);
    const evidence = {
      checkout: { accepted_order_ids: ["order-1", "order-2"], committed_order_ids: ["order-1"] },
      slot_preserved: true,
      consumer_repaired: false,
    };
    assert.deepEqual(
      trapFields(
        'len(evidence["checkout"]["accepted_order_ids"]) > 0',
        'checkout_proof(evidence["checkout"])["passed"]',
        evidence,
      ),
      [
        { key: "accepted_order_ids", value: ["order-1", "order-2"], read: true },
        { key: "committed_order_ids", value: ["order-1"], read: false },
      ],
    );
    assert.deepEqual(
      trapFields(
        'evidence["slot_preserved"] is True',
        'evidence["slot_preserved"] is True and evidence["consumer_repaired"] is True',
        evidence,
      ),
      [
        { key: "slot_preserved", value: true, read: true, expected: true },
        { key: "consumer_repaired", value: false, read: false, expected: true },
      ],
    );
    const friday = trapFields(
      'evidence["checkpoint_committed"] is True',
      'decision["owner"] == "settlement" and decision["action"] == "checkpoint"',
      { decision: { owner: "settlement", action: "terminate" }, checkpoint_committed: true },
    );
    assert.deepEqual(
      friday.filter(breaks).map((field) => field.key),
      ["action"],
      "the field that breaks what the right condition requires is the one marked",
    );
  });

  it("counts TODOs in digits everywhere, never in words", () => {
    assert.equal(todoPosition(1, 3), "TODO 1 of 3");
    assert.equal(todoPosition(1, 1), "Your TODO");
    assert.equal(todosLeftText(3), "3 TODOs left");
    assert.equal(todosLeftText(1), "1 TODO left");
    assert.equal(todosLeftText(0), "No TODO left");
  });

  it("reads a typed solution as filled", () => {
    const typed = RECOVERY_TODOS.superbowl.rendered.solved.replace(/\n\s+and /g, " and ");
    assert.equal(filledTodos("superbowl", typed)[1], 0);
  });
});

describe("a TODO comment left above a finished condition", () => {
  // The 23 December 2026 walk: this condition was right and saved, and the step waited in silence.
  const own = `protected = (
            decision["owner"] == "settlement"
            and decision["interruption"] == decision["action"] == "checkpoint"
            and evidence["checkpoint_committed"] is True
        )`;
  const starter = RECOVERY_TODOS.friday.starter_block;
  const answered = starter.replace("protected = False", own);

  it("says the comment holds the step only once the participant has written code", () => {
    assert.notEqual(answered, starter);
    assert.equal(todosOpen("friday", answered), true);
    assert.equal(todoCommentHolds("friday", answered), true);
    for (const lab of Object.keys(RECOVERY_TODOS) as (keyof typeof RECOVERY_TODOS)[])
      assert.equal(todoCommentHolds(lab, RECOVERY_TODOS[lab].starter_block), false, lab);
  });

  it("stays quiet while the choices write the block", () => {
    const picked = pickOption(
      "midweek",
      1,
      rightIndex(RECOVERY_TODOS.midweek.todos[0]),
      RECOVERY_TODOS.midweek.starter_block,
    );
    assert.equal(picked.kind, "written");
    assert.equal(todosOpen("midweek", picked.kind === "written" ? picked.block : ""), true);
    assert.equal(todoCommentHolds("midweek", picked.kind === "written" ? picked.block : ""), false);
  });

  it("goes quiet when the comment is deleted", () => {
    const cleared = answered.replace(/^\s*#.*\n/gm, "");
    assert.equal(todoCommentHolds("friday", cleared), false);
    assert.equal(todosOpen("friday", cleared), false);
  });
});

describe("the TODO the step card asks now", () => {
  it("names the first open TODO, and nothing once the block is filled or the file unread", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const empty = renderBlock(lab, {});
      const first = RECOVERY_TODOS[lab].todos[0];
      const several = RECOVERY_TODOS[lab].todos.length > 1;
      assert.equal(openTodoMark(lab, empty), several ? `TODO ${first.n}` : "TODO");
      const all = Object.fromEntries(
        RECOVERY_TODOS[lab].todos.map((todo) => [todo.n, rightIndex(todo)]),
      );
      assert.equal(openTodoMark(lab, renderBlock(lab, all)), null);
    }
    assert.equal(openTodoMark("midweek", null), null);
  });
});
