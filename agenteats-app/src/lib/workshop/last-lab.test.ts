import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  currentLab,
  LAST_LAB_KEY,
  readLastLab,
  readLastStep,
  rememberLab,
  rememberStep,
  skillsFilter,
} from "./last-lab.ts";

function memory() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
  };
}
const refusing = {
  getItem: () => {
    throw new Error("SecurityError");
  },
  setItem: () => {
    throw new Error("QuotaExceededError");
  },
};

describe("the lab Skills opens on", () => {
  it("is the lab the address names, or every lab for all", () => {
    assert.equal(skillsFilter("friday", "superbowl"), "friday");
    assert.equal(skillsFilter("all", "superbowl"), "all");
  });

  it("is the last lab opened when the address names none or a lab that does not exist", () => {
    assert.equal(skillsFilter(undefined, "superbowl"), "superbowl");
    assert.equal(skillsFilter("thursday", "friday"), "friday");
    assert.equal(skillsFilter(3, "friday"), "friday");
  });

  it("is Midweek Munch when nothing names a lab", () => {
    assert.equal(skillsFilter(undefined, null), "midweek");
  });
});

describe("the last lab opened", () => {
  it("is remembered and read back, and anything else stored is ignored", () => {
    const store = memory();
    assert.equal(readLastLab(store), null);
    rememberLab(store, "friday");
    assert.equal(readLastLab(store), "friday");
    store.setItem(LAST_LAB_KEY, "thursday");
    assert.equal(readLastLab(store), null);
  });

  it("survives a browser that refuses storage, or has none", () => {
    assert.doesNotThrow(() => rememberLab(refusing, "friday"));
    assert.equal(readLastLab(refusing), null);
    assert.equal(readLastLab(undefined), null);
    assert.equal(skillsFilter(undefined, readLastLab(refusing)), "midweek");
  });
});

describe("the lab a page is about and its open step", () => {
  it("is the address's lab, else the last lab opened, else Midweek Munch", () => {
    assert.equal(currentLab("friday", "superbowl"), "friday");
    assert.equal(currentLab("all", "superbowl"), "superbowl");
    assert.equal(currentLab("thursday", null), "midweek");
    assert.equal(currentLab(undefined, null), "midweek");
  });

  it("remembers the step open in each lab, and knows nothing else", () => {
    const store = memory();
    assert.equal(readLastStep(store, "midweek"), null);
    rememberStep(store, "midweek", "prove");
    assert.equal(readLastStep(store, "midweek"), "prove");
    assert.equal(readLastStep(store, "friday"), null, "each lab keeps its own");
    store.setItem("agenteats-last-step:friday", "chapter-3");
    assert.equal(readLastStep(store, "friday"), null);
    assert.doesNotThrow(() => rememberStep(refusing, "friday", "skill"));
    assert.equal(readLastStep(refusing, "friday"), null);
  });
});
