import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { guessGate, QUOTES_AFTER_GUESS } from "./guess-gate.ts";

describe("what Evaluate shows of the reviewers before the guess", () => {
  it("opens no quote and no reason, anywhere, before the guess is committed", () => {
    const gate = guessGate(false);
    assert.equal(gate.heroQuote, false);
    assert.equal(gate.whyPanels, false);
    assert.equal(gate.gradeEvidence, false);
    assert.equal(gate.answerMarks, false);
    assert.equal(gate.tableCaption, QUOTES_AFTER_GUESS);
  });

  it("opens every surface at once after it, and the table says how to read the quotes", () => {
    const gate = guessGate(true);
    for (const [name, open] of Object.entries(gate))
      if (name !== "tableCaption") assert.equal(open, true, name);
    assert.equal(gate.tableCaption, "Select a result to read their quotes.");
  });

  it("says in plain words that the quotes follow the guess", () => {
    assert.match(QUOTES_AFTER_GUESS, /open after you write your guess/);
    assert.doesNotMatch(QUOTES_AFTER_GUESS, /[\u00b7\u2013\u2014]/);
    assert.ok(QUOTES_AFTER_GUESS.length < 80);
  });

  it("has exactly the surfaces the page reads, so a new one cannot skip the gate", () => {
    assert.deepEqual(Object.keys(guessGate(false)).sort(), [
      "answerMarks",
      "gradeEvidence",
      "heroQuote",
      "tableCaption",
      "whyPanels",
    ]);
  });
});
