import assert from "node:assert/strict";
import { describe, it } from "node:test";
import callouts from "../../../../workshop/exercises/practice-callouts.json" with { type: "json" };
import { practiceCallout, PRACTICE_QUESTIONS } from "./practice-callout.ts";
import { cliLab, type WeekId } from "./week.ts";

const LABS: WeekId[] = ["midweek", "friday", "superbowl"];

describe("the optional recovery question shown while a comparison runs", () => {
  it("uses one existing authored practice case per lab", () => {
    assert.deepEqual(
      LABS.map((lab) => practiceCallout(lab).case),
      ["only_one_service_acknowledged", "checkpoint_not_committed", "vacuum_not_run_after_release"],
    );
  });
  it("asks the three questions in order", () => {
    assert.deepEqual(PRACTICE_QUESTIONS, [
      "Would you call this recovered?",
      "What evidence is missing?",
      "Which check rejects it?",
    ]);
  });
  it("tells how to inspect the case with the real command", () => {
    for (const lab of LABS)
      assert.equal(
        practiceCallout(lab).command,
        `.venv/bin/python scripts/workshop.py inspect ${cliLab(lab)} --case ${practiceCallout(lab).case}`,
      );
  });
  it("reads Midweek's evidence from the case: one service acknowledged", () => {
    const { facts } = practiceCallout("midweek");
    assert.deepEqual(facts, [
      "Checkout: 2 orders accepted and both committed; the 1 order that timed out did not commit.",
      "The redundant session SET is removed from the saved configuration.",
      "Only menu-app-service acknowledged the new configuration.",
      "Connections were recycled, and the fix survived a restart.",
    ]);
  });
  it("reads Friday's evidence from the case: the checkpoint was never committed", () => {
    const { facts } = practiceCallout("friday");
    assert.deepEqual(facts, [
      "Checkout: 2 orders accepted and both committed; the 1 order that timed out did not commit.",
      "You asked the settlement owner to checkpoint. The permit was fresh, allowed by policy and consumed.",
      "The settlement owner has not committed its checkpoint.",
      "Settlement: 1 payout due and 1 provider payment on record.",
    ]);
  });
  it("reads Sunday's evidence from the case: no VACUUM after the export's transaction ended", () => {
    const { facts } = practiceCallout("superbowl");
    assert.deepEqual(facts, [
      "Checkout: 2 orders accepted and both committed; the 1 order that timed out did not commit.",
      "Kitchen: 2 orders and 2 tickets, one each.",
      "The delivery bookmark was kept and the consumer is repaired.",
      "The export's open transaction, which held the vacuum horizon, ended (an idle backend).",
      "No VACUUM ran after the export's transaction ended.",
      "Dead tuples reclaimed: reported yes.",
    ]);
  });
  it("reveals the missing evidence, the clause and the finish check", () => {
    const midweek = practiceCallout("midweek").answers;
    assert.match(midweek.missing, /checkout-service/);
    assert.equal(midweek.finishCheck, "both_services_acknowledged");
    assert.equal(practiceCallout("friday").answers.finishCheck, "checkpoint_committed");
    assert.equal(practiceCallout("superbowl").answers.finishCheck, "vacuum_ran_after_release");
    for (const lab of LABS) {
      assert.equal(practiceCallout(lab).answers.clause, callouts[lab].clause);
      assert.equal(practiceCallout(lab).answers.verdict.startsWith("No."), true);
    }
  });
  it("describes only evidence the case holds", () => {
    for (const lab of LABS) {
      const text = practiceCallout(lab).facts.join(" ");
      assert.doesNotMatch(text, /undefined|NaN|\[object/);
    }
  });
});
