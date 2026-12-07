import assert from "node:assert/strict";
import test from "node:test";
import { GLOSSARY, glossaryEntry } from "./glossary.ts";

/** The words a definition may not open with: the term itself or any of its forms, with or
 * without a leading article or code quotes. */
function opensWithTerm(entry: (typeof GLOSSARY)[number]): boolean {
  const opening = entry.text
    .replace(/^`|`/, "")
    .replace(/^(the|a|an)\s+/i, "")
    .toLowerCase();
  return [entry.term, ...entry.forms].some((word) => opening.startsWith(word.toLowerCase()));
}

test("a definition starts with the definition, not with the word it defines", () => {
  assert.deepEqual(
    GLOSSARY.filter(opensWithTerm).map((entry) => entry.term),
    [],
  );
});

test("the opening check catches a definition that repeats its term", () => {
  assert.equal(
    opensWithTerm({ term: "rubric", forms: [], text: "Rubric: the seven checks." }),
    true,
  );
  assert.equal(
    opensWithTerm({ term: "grader", forms: ["grader.py"], text: "`grader.py`: a function." }),
    true,
  );
  assert.equal(opensWithTerm({ term: "rubric", forms: [], text: "The seven checks." }), false);
});

test("a word finds its entry by term or form in any case", () => {
  assert.equal(glossaryEntry("RUBRIC")?.term, "rubric");
  assert.equal(glossaryEntry("grader.py")?.term, "grader");
});
