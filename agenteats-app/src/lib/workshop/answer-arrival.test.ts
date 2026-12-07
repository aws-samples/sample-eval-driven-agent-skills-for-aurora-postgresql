import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { answeredBy, answerShown, answerShownKey, markAnswerShown } from "./answer-arrival.ts";
import type { WeekId } from "./week.ts";

/** One whole visit: what it decided on arrival, recorded as it ends. */
function visit(store: Storage | null, lab: WeekId, run: string): boolean {
  const first = !answerShown(store, lab, run);
  markAnswerShown(store, lab, run);
  return first;
}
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

const RUN = "friday-20261101T010000Z-0a1b2c3d";
const NEXT = "friday-20261101T020000Z-1b2c3d4e";

describe("the Answer card's first arrival", () => {
  it("opens on the first arrival after a run's receipt, and folds on every later one", () => {
    const store = memory();
    assert.equal(visit(store, "friday", RUN), true);
    assert.equal(visit(store, "friday", RUN), false);
    assert.equal(visit(store, "friday", RUN), false);
  });

  it("opens again for each new run's receipt, and per lab", () => {
    const store = memory();
    visit(store, "friday", RUN);
    assert.equal(visit(store, "friday", NEXT), true);
    assert.equal(visit(store, "midweek", RUN), true);
  });

  it("opens every time when storage cannot be read or written", () => {
    const broken = {
      ...memory(),
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    } as Storage;
    assert.equal(visit(broken, "friday", RUN), true);
    assert.equal(visit(broken, "friday", RUN), true);
    assert.equal(visit(null, "friday", RUN), true);
  });

  it("opens again when a run's receipt changes its answer", () => {
    const store = memory();
    const notProven = answeredBy({ run_id: RUN, recovered: false })!;
    const recovered = answeredBy({ run_id: RUN, recovered: true })!;
    assert.equal(visit(store, "friday", notProven), true);
    assert.equal(visit(store, "friday", recovered), true);
    assert.equal(visit(store, "friday", recovered), false);
    assert.equal(answeredBy(null), null);
  });

  it("keeps the arrival unspent until a visit ends, so a reload mid-visit opens it again", () => {
    const store = memory();
    assert.equal(answerShown(store, "friday", RUN), false);
    assert.equal(answerShown(store, "friday", RUN), false, "arriving twice without leaving");
    markAnswerShown(store, "friday", RUN);
    assert.equal(answerShown(store, "friday", RUN), true);
  });

  it("is a key Start over clears with the rest of the lab", () => {
    assert.equal(labStorageKey(answerShownKey("friday", RUN), "friday"), true);
    assert.equal(labStorageKey(answerShownKey("friday", RUN), "midweek"), false);
  });
});
