import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  WORKSHOP_STEPS_KEY,
  readStepsHidden,
  useWorkshopSteps,
  workshopStep,
  writeStepsHidden,
} from "./workshop-steps.ts";

type Storage = { getItem(key: string): string | null; setItem(k: string, v: string): void };

function withStorage(storage: Partial<Storage> & { removeItem?(key: string): void }) {
  (globalThis as { window?: unknown }).window = { localStorage: storage };
}

const memory = () => {
  const map = new Map<string, string>();
  return {
    map,
    getItem: (key: string) => map.get(key) ?? null,
    setItem: (key: string, value: string) => void map.set(key, value),
    removeItem: (key: string) => void map.delete(key),
  };
};

describe("workshop steps", () => {
  it("marks step 1 for an empty bag, 2 for a bag with items and 3 once an order exists", () => {
    assert.equal(workshopStep({ bagItems: 0, hasOrder: false }), 1);
    assert.equal(workshopStep({ bagItems: 2, hasOrder: false }), 2);
    assert.equal(workshopStep({ bagItems: 0, hasOrder: true }), 3);
    assert.equal(workshopStep({ bagItems: 3, hasOrder: true }), 3, "a new bag after ordering");
  });

  it("remembers hiding and showing in localStorage", () => {
    const storage = memory();
    withStorage(storage);
    assert.equal(readStepsHidden(), false);
    writeStepsHidden(true);
    assert.equal(storage.map.get(WORKSHOP_STEPS_KEY), "hidden");
    assert.equal(readStepsHidden(), true);
    writeStepsHidden(false);
    assert.equal(storage.map.has(WORKSHOP_STEPS_KEY), false);
    assert.equal(readStepsHidden(), false);
  });

  it("shows the steps and still follows a choice when storage throws", () => {
    const refuse = () => {
      throw new Error("SecurityError: storage is disabled");
    };
    withStorage({ getItem: refuse, setItem: refuse, removeItem: refuse });
    assert.equal(readStepsHidden(), false);
    assert.doesNotThrow(() => writeStepsHidden(true));
    useWorkshopSteps.getState().setHidden(true);
    assert.equal(useWorkshopSteps.getState().hidden, true, "hidden for this page");
    useWorkshopSteps.getState().read();
    assert.equal(useWorkshopSteps.getState().hidden, false, "nothing was stored to read back");
  });

  it("shows the steps when there is no window, as the server renders them", () => {
    delete (globalThis as { window?: unknown }).window;
    assert.equal(readStepsHidden(), false);
    assert.doesNotThrow(() => writeStepsHidden(true));
  });

  it("opens the phone's one-line summary to its steps for this page only", () => {
    const storage = memory();
    withStorage(storage);
    assert.equal(useWorkshopSteps.getState().expanded, false);
    useWorkshopSteps.getState().setExpanded(true);
    assert.equal(useWorkshopSteps.getState().expanded, true);
    assert.equal(storage.map.size, 0, "nothing is stored");
    useWorkshopSteps.getState().setExpanded(false);
  });
});
