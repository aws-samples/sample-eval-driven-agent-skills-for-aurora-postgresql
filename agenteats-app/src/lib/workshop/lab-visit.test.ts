import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { incidentLabLabel, labVisited, markLabVisited } from "./lab-visit.ts";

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

describe("the storefront's link to the Incident Lab", () => {
  it("says Open until the lab has been visited, then Back", () => {
    const store = memory();
    assert.equal(incidentLabLabel(labVisited(store)), "Open Incident Lab");
    markLabVisited(store);
    assert.equal(incidentLabLabel(labVisited(store)), "Back to Incident Lab");
  });

  it("keeps saying Open when storage is missing or refused", () => {
    assert.doesNotThrow(() => markLabVisited(refusing));
    assert.equal(labVisited(refusing), false);
    assert.equal(labVisited(undefined), false);
    markLabVisited(undefined);
  });
});
