import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { ADVANCED_CONFIRM, OPERATE_CONFIRM } from "./lab-confirmations";
import { labCards, taskCards } from "./lab-cards";
import { WEEK_IDS } from "./week";

describe("hard-to-undo actions confirm in the page", () => {
  it("gives every advanced incident start of Customer impact its own confirmation", () => {
    const advanced = WEEK_IDS.flatMap((lab) => taskCards(lab, "impact", "advanced"));
    assert.ok(advanced.length >= 2);
    for (const card of advanced) {
      const confirm = ADVANCED_CONFIRM[card.id];
      assert.ok(confirm, `${card.id} has no confirmation`);
      assert.match(confirm.question, /\?$/);
      assert.match(confirm.button, / now$/);
      assert.match(confirm.text, /A run takes one incident\./);
    }
  });

  it("confirms nothing that is not an advanced incident start", () => {
    const known = new Set(
      WEEK_IDS.flatMap((lab) => labCards(lab).filter((card) => card.track === "advanced")).map(
        (card) => card.id,
      ),
    );
    for (const id of Object.keys(ADVANCED_CONFIRM)) assert.ok(known.has(id), `${id} is not a card`);
  });

  it("wires the confirmation under the button and never opens a browser dialog", () => {
    const source = readFileSync(
      new URL("../../components/ops/relay-action.tsx", import.meta.url),
      "utf8",
    );
    assert.match(source, /<ConfirmPanel \{\.\.\.confirm\}/);
    assert.doesNotMatch(source, /\b(?:window\.)?(?:confirm|alert)\(/);
  });

  it("confirms Finish and reconcile in every lab and nothing for Friday's payout termination", () => {
    for (const lab of WEEK_IDS) {
      const ids = taskCards(lab, "operate").map((card) => card.id);
      assert.ok(ids.includes("finish"), `${lab} has no Finish and reconcile card`);
    }
    assert.ok(taskCards("friday", "operate").some((card) => card.id === "try-terminate"));
    for (const [id, confirm] of Object.entries(OPERATE_CONFIRM)) {
      assert.match(confirm.button, / now$/, id);
      assert.match(confirm.question, /\?$/, id);
    }
    assert.deepEqual(Object.keys(OPERATE_CONFIRM).sort(), ["finish"]);
  });

  it("wires every Operate card to its own confirmation and no browser dialog", () => {
    const source = readFileSync(
      new URL("../../components/ops/task-operate.tsx", import.meta.url),
      "utf8",
    );
    assert.match(source, /confirm=\{OPERATE_CONFIRM\[card\.id\]\}/);
    assert.doesNotMatch(source, /\b(?:window\.)?(?:confirm|alert)\(|setInterval/);
  });
});
