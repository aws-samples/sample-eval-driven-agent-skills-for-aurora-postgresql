import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { taskCards } from "./lab-cards.ts";
import {
  keepSamples,
  repairMark,
  REPAIR_ORDER,
  repairUsual,
  ticketRate,
  type BacklogSample,
} from "./repair-order.ts";
import { WEEK_IDS } from "./week.ts";

const FOLDER = {
  midweek: "01-midweek-munch",
  friday: "02-friday-frenzy",
  superbowl: "03-super-bowl-sunday",
} as const;

describe("the repair order", () => {
  for (const lab of WEEK_IDS) {
    it(`${lab}: every row is a core Operate card, in the cards' own order`, () => {
      const cards = taskCards(lab, "operate").map((card) => card.id);
      const rows = REPAIR_ORDER[lab].map((row) => row.card);
      for (const row of rows) assert.ok(cards.includes(row), `${row} is not an Operate card`);
      assert.deepEqual(
        rows,
        cards.filter((id) => rows.includes(id)),
      );
      assert.equal(rows.at(-1), "finish");
    });

    it(`${lab}: every tag is one of the lab's controls`, () => {
      const manifest = JSON.parse(
        readFileSync(new URL(`../../../../labs/${FOLDER[lab]}/lab.json`, import.meta.url), "utf8"),
      ) as { controls: Record<string, string> };
      for (const row of REPAIR_ORDER[lab])
        for (const tag of row.tags)
          assert.ok(tag in manifest.controls, `${tag} is not a ${lab} control`);
    });
  }

  it("reads a row from its card's view", () => {
    assert.equal(repairMark("done"), "done");
    assert.equal(repairMark("current"), "next");
    for (const view of ["optional", "hidden", null] as const)
      assert.equal(repairMark(view), "later");
  });
});

describe("Sunday's backlog as the repair order counts it", () => {
  const read = (seconds: number, ticketed: number): BacklogSample => ({
    at: seconds * 1000,
    committed: 30_000,
    ticketed,
  });

  it("measures the drain over the last ten seconds of reads", () => {
    let kept: BacklogSample[] = [];
    for (const [seconds, ticketed] of [
      [0, 1_000],
      [2, 1_800],
      [4, 2_600],
      [12, 5_800],
    ])
      kept = keepSamples(kept, read(seconds, ticketed));
    assert.deepEqual(
      kept.map((sample) => sample.at),
      [2_000, 4_000, 12_000],
      "reads older than ten seconds leave",
    );
    assert.equal(ticketRate(kept), 400);
  });

  it("gives no rate from one read or reads too close together", () => {
    assert.equal(ticketRate([read(0, 10)]), null);
    assert.equal(ticketRate([read(0, 10), read(1, 400)]), null);
    assert.equal(ticketRate([read(0, 10), read(4, 10)]), 0, "a stalled kitchen drains nothing");
  });

  it("keeps a repeated read once and starts over when the tickets go back", () => {
    const kept = keepSamples([read(0, 10), read(2, 20)], read(2, 20));
    assert.equal(kept.length, 2);
    assert.deepEqual(keepSamples(kept, read(4, 3)), [read(4, 3)]);
  });

  it("knows the usual time of the repairs fast track measured, and no other", () => {
    assert.equal(repairUsual("superbowl", "finish"), 21);
    assert.equal(repairUsual("midweek", "finish"), null);
  });
});
