import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { guessCommitted } from "./diagnosis.ts";
import { createGuessStore } from "./guess-store.ts";
import { diagnosisKey, guessCommittedKey } from "./diagnosis.ts";

/** A browser's storage, which outlives a page load. */
function disk(initial: Record<string, string> = {}) {
  const data = new Map(Object.entries(initial));
  return {
    getItem: (key: string) => data.get(key) ?? null,
    setItem: (key: string, value: string) => void data.set(key, value),
    removeItem: (key: string) => void data.delete(key),
  };
}

const SENTENCE = "a payout transaction holds the row";
const keystrokes = (sentence: string) => [...sentence].map((_, at) => sentence.slice(0, at + 1));

describe("the guess gate while the participant types", () => {
  it("stays shut at every keystroke, however often the page re-reads the store", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const store = createGuessStore(() => disk());
      store.committedText(lab);
      for (const typed of keystrokes(SENTENCE)) {
        store.type(lab, typed);
        // A re-mount, a poll or a parent key change reads the store again, any number of times.
        for (let read = 0; read < 3; read++)
          assert.equal(guessCommitted(store.committedText(lab)), false, `${lab}: ${typed}`);
      }
      assert.equal(store.text(lab), SENTENCE);
    }
  });

  it("stays shut when the first read happens only after typing began", () => {
    const storage = disk();
    const store = createGuessStore(() => storage);
    for (const typed of keystrokes(SENTENCE)) store.type("friday", typed);
    assert.equal(guessCommitted(store.committedText("friday")), false);
  });

  it("opens only on an explicit commit, and a half-typed commit does not count", () => {
    const store = createGuessStore(() => disk());
    store.committedText("friday");
    for (const typed of keystrokes(SENTENCE)) store.type("friday", typed);
    assert.equal(store.commit("friday", "a payout"), false);
    assert.equal(guessCommitted(store.committedText("friday")), false);
    assert.equal(store.commit("friday", SENTENCE), true);
    assert.equal(guessCommitted(store.committedText("friday")), true);
  });

  it("keeps a committed guess open while the sentence is edited", () => {
    const store = createGuessStore(() => disk());
    store.commit("friday", SENTENCE);
    store.type("friday", "a payout transaction");
    assert.equal(guessCommitted(store.committedText("friday")), true);
  });

  it("keeps labs apart", () => {
    const store = createGuessStore(() => disk());
    store.commit("midweek", SENTENCE);
    store.type("friday", "one two three four");
    assert.equal(guessCommitted(store.committedText("friday")), false);
  });
});

describe("a guess an earlier visit left", () => {
  it("counts, decided once when the page loads, as the sentence the earlier visit stored", () => {
    const storage = disk({ [diagnosisKey("friday")]: SENTENCE });
    const store = createGuessStore(() => storage);
    assert.equal(guessCommitted(store.committedText("friday")), true);
  });

  it("is not changed by typing in this visit: the snapshot was taken before the keystroke", () => {
    const storage = disk({ [diagnosisKey("friday")]: SENTENCE });
    const store = createGuessStore(() => storage);
    store.type("friday", "x");
    assert.equal(guessCommitted(store.committedText("friday")), true);
    const emptied = createGuessStore(() => disk({ [diagnosisKey("friday")]: "" }));
    emptied.type("friday", "one two three");
    assert.equal(guessCommitted(emptied.committedText("friday")), false);
  });

  it("is not made by the first keystroke when nothing was stored", () => {
    const storage = disk();
    const store = createGuessStore(() => storage);
    store.type("friday", "one two three");
    // The page is not read until after typing: still not an earlier visit's guess.
    assert.equal(guessCommitted(store.committedText("friday")), false);
  });

  it("counts after a reload that follows typing, because it is then an earlier visit's", () => {
    const storage = disk();
    const first = createGuessStore(() => storage);
    first.committedText("friday");
    first.type("friday", SENTENCE);
    assert.equal(guessCommitted(first.committedText("friday")), false);
    const reloaded = createGuessStore(() => storage);
    assert.equal(guessCommitted(reloaded.committedText("friday")), true);
  });

  it("counts the committed sentence an earlier visit stored", () => {
    const storage = disk({ [guessCommittedKey("midweek")]: SENTENCE });
    assert.equal(guessCommitted(createGuessStore(() => storage).committedText("midweek")), true);
  });

  it("is forgotten by a Start over, and typing again does not bring it back", () => {
    const storage = disk({ [diagnosisKey("friday")]: SENTENCE });
    const store = createGuessStore(() => storage);
    assert.equal(guessCommitted(store.committedText("friday")), true);
    storage.removeItem(diagnosisKey("friday"));
    store.forget("friday");
    assert.equal(guessCommitted(store.committedText("friday")), false);
    store.type("friday", "one two three");
    assert.equal(guessCommitted(store.committedText("friday")), false);
  });
});

describe("a browser with no storage", () => {
  it("keeps the guess for this visit and opens only on a commit", () => {
    const store = createGuessStore(() => null);
    store.type("friday", SENTENCE);
    assert.equal(store.text("friday"), SENTENCE);
    assert.equal(guessCommitted(store.committedText("friday")), false);
    store.commit("friday", SENTENCE);
    assert.equal(guessCommitted(store.committedText("friday")), true);
  });
});
