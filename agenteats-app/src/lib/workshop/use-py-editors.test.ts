import { test } from "node:test";
import assert from "node:assert/strict";
import { viewsAfter } from "./use-py-editors";

const main = {
  view: { evaluate: "main", prove: "main" },
  openedBy: { evaluate: null, prove: null },
} as const;

test("a file view opened by the card remembers the card, and the main view forgets", () => {
  const byCard = viewsAfter(main, "evaluate", "file");
  assert.equal(byCard.view.evaluate, "file");
  assert.equal(byCard.openedBy.evaluate, "card");
  assert.equal(byCard.view.prove, "main");
  const back = viewsAfter(byCard, "evaluate", "main");
  assert.equal(back.view.evaluate, "main");
  assert.equal(back.openedBy.evaluate, null);
});

test("the participant's own choice is kept apart from the card's", () => {
  const chosen = viewsAfter(main, "evaluate", "file", "choice");
  assert.equal(chosen.openedBy.evaluate, "choice");
  // One task's view never moves the other's.
  const prove = viewsAfter(chosen, "prove", "file");
  assert.deepEqual(prove.openedBy, { evaluate: "choice", prove: "card" });
  assert.deepEqual(prove.view, { evaluate: "file", prove: "file" });
});
