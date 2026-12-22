import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { draftBase, formDraftKey, keepDraft, keptDraft } from "./form-draft.ts";
import { labStorageKey } from "./lab-storage.ts";

function memory(): Storage {
  const items = new Map<string, string>();
  return {
    get length() {
      return items.size;
    },
    key: (index: number) => [...items.keys()][index] ?? null,
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => void items.set(key, value),
    removeItem: (key: string) => void items.delete(key),
    clear: () => items.clear(),
  };
}

const KEY = formDraftKey("friday", "rubric.json");

describe("a kept form draft", () => {
  it("comes back onto the file version it was written against", () => {
    const store = memory();
    keepDraft(store, KEY, "a".repeat(64), "Pass when the owner checkpoints first.");
    assert.equal(keptDraft(store, KEY, "a".repeat(64)), "Pass when the owner checkpoints first.");
  });

  it("gives way to a file that changed since, and to a forgotten draft", () => {
    const store = memory();
    keepDraft(store, KEY, "a".repeat(64), { ticked: true });
    assert.equal(keptDraft(store, KEY, "b".repeat(64)), null);
    keepDraft(store, KEY, "a".repeat(64), null);
    assert.equal(keptDraft(store, KEY, "a".repeat(64)), null);
  });

  it("belongs to the version its first edit saw, however often the file changes after", () => {
    const [first, newer] = ["a".repeat(64), "b".repeat(64)];
    const base = draftBase(null, first, "one edit");
    assert.equal(base, first);
    assert.equal(draftBase(base, newer, "a later edit"), first);
    assert.equal(draftBase(first, newer, null), null, "a saved or dropped draft starts afresh");
    assert.equal(draftBase(null, newer, "the next draft"), newer);
  });

  it("keeps nothing, and breaks nothing, when storage cannot be used", () => {
    const broken = {
      ...memory(),
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    } as Storage;
    keepDraft(broken, KEY, "a".repeat(64), "x");
    assert.equal(keptDraft(broken, KEY, "a".repeat(64)), null);
    assert.equal(keptDraft(null, KEY, "a".repeat(64)), null);
    const garbled = memory();
    garbled.setItem(KEY, "{not json");
    assert.equal(keptDraft(garbled, KEY, "a".repeat(64)), null);
  });

  it("is cleared by Start over with the rest of the lab", () => {
    assert.equal(labStorageKey(KEY, "friday"), true);
    assert.equal(labStorageKey(KEY, "midweek"), false);
  });
});
