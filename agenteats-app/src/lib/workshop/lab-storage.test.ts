import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { forgetLab, labStorageKey } from "./lab-storage.ts";

class MemoryStorage {
  private items = new Map<string, string>();
  get length() {
    return this.items.size;
  }
  key(index: number) {
    return [...this.items.keys()][index] ?? null;
  }
  getItem(key: string) {
    return this.items.get(key) ?? null;
  }
  setItem(key: string, value: string) {
    this.items.set(key, value);
  }
  removeItem(key: string) {
    this.items.delete(key);
  }
  clear() {
    this.items.clear();
  }
  keys() {
    return [...this.items.keys()].sort();
  }
}

describe("what starting a lab over clears in this browser", () => {
  it("names every key the lab page keeps for one lab, and only those", () => {
    for (const key of [
      "agenteats-step-impact:midweek",
      "agenteats-live-receipt:midweek",
      "agenteats-skill-draft:midweek",
      "agenteats-py-draft:midweek:evaluator.py",
      "agenteats-learning-midweek",
      "agenteats-learning-read:midweek",
      "agenteats:evaluate-view:midweek",
      "agenteats-chat-seen:midweek",
      "agenteats-chat:midweek",
    ])
      assert.equal(labStorageKey(key, "midweek"), true, key);
    for (const key of [
      "agenteats-step-impact:friday",
      "agenteats-learning-superbowl",
      "agenteats-learning-read:superbowl",
      "agenteats-theme",
      "other:midweek",
    ])
      assert.equal(labStorageKey(key, "midweek"), false, key);
  });
  it("removes them from every store and leaves the other labs and settings", () => {
    const local = new MemoryStorage();
    const session = new MemoryStorage();
    local.setItem("agenteats-step-impact:midweek", "run");
    local.setItem("agenteats-step-impact:friday", "run");
    local.setItem("agenteats-theme", "dark");
    session.setItem("agenteats:evaluate-view:midweek", "changes");
    forgetLab("midweek", [local, session] as unknown as Storage[]);
    assert.deepEqual(local.keys(), ["agenteats-step-impact:friday", "agenteats-theme"]);
    assert.deepEqual(session.keys(), []);
  });
});

describe("Write skill's walk", () => {
  it("is cleared with the lab's other keys, and only that lab's", () => {
    assert.equal(labStorageKey("agenteats-skill-fill:midweek", "midweek"), true);
    assert.equal(labStorageKey("agenteats-skill-fill:friday", "midweek"), false);
  });
});
