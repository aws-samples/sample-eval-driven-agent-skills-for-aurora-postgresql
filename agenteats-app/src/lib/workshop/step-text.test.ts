import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { GLOSSARY, glossaryEntry } from "./glossary";
import { labCards } from "./lab-cards";
import { stepParts, stepPlain } from "./step-text";
import { WEEK_IDS } from "./week";

describe("card steps", () => {
  it("reads labels, terms and code in order", () => {
    assert.deepEqual(
      stepParts("Select {Save}, then read `grader.py` as a [[grader]].").map((part) => [
        part.kind,
        part.text,
      ]),
      [
        ["text", "Select "],
        ["label", "Save"],
        ["text", ", then read "],
        ["code", "grader.py"],
        ["text", " as a "],
        ["term", "grader"],
        ["text", "."],
      ],
    );
  });

  it("keeps a bracket inside code as code", () => {
    assert.deepEqual(stepParts("Find `[resume_consumer]`."), [
      { kind: "text", text: "Find " },
      { kind: "code", text: "[resume_consumer]" },
      { kind: "text", text: "." },
    ]);
  });

  it("leaves a word the glossary lacks as plain text", () => {
    assert.deepEqual(stepParts("A [[widget]]."), [
      { kind: "text", text: "A " },
      { kind: "text", text: "widget" },
      { kind: "text", text: "." },
    ]);
  });

  it("finds a term by any of its forms, in any case", () => {
    assert.equal(glossaryEntry("Reviewers")?.term, "reviewer");
    assert.equal(glossaryEntry("pinned")?.term, "session pinning");
    assert.equal(glossaryEntry("nothing"), undefined);
  });

  it("reads plain words without the markup", () => {
    assert.equal(stepPlain("Select {Save} and [[freeze]]."), "Select Save and freeze.");
  });

  for (const lab of WEEK_IDS) {
    it(`${lab}: every step term is in the glossary and every list names its button`, () => {
      for (const card of labCards(lab)) {
        for (const step of card.steps) {
          for (const part of stepParts(step)) {
            assert.notEqual(part.text.includes("[["), true, `${card.id}: ${step}`);
          }
          const words = [...step.replace(/`[^`]*`/g, "").matchAll(/\[\[([^[\]]+)\]\]/g)];
          for (const [, word] of words) assert.ok(glossaryEntry(word), `${card.id}: ${word}`);
        }
        const labels = card.steps.flatMap((step) =>
          stepParts(step).flatMap((part) => (part.kind === "label" ? [part.text] : [])),
        );
        if (card.steps.length && card.button) assert.ok(labels.includes(card.button), card.id);
      }
    });
  }

  it("defines every glossary word once", () => {
    const words = GLOSSARY.flatMap((entry) => [entry.term, ...entry.forms]).map((word) =>
      word.toLowerCase(),
    );
    assert.equal(new Set(words).size, words.length);
  });
});
