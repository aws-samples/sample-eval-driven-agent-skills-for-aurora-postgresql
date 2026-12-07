import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { labCards } from "./lab-cards";
import {
  checkAskedOn,
  checksRevealedOn,
  gateOf,
  LEARNING_CHECKS,
  HINT_PLACEHOLDER,
  predictHint,
  predictHintLine,
  revealCue,
  revealHead,
  revealShown,
} from "./learning-checks";
import { WEEK_IDS } from "./week";

describe("learning checks", () => {
  it("ask and reveal on cards each lab has, never revealing before asking", () => {
    for (const lab of WEEK_IDS) {
      const order = labCards(lab).map((card) => card.id);
      for (const check of LEARNING_CHECKS[lab]) {
        const asked = order.indexOf(check.askOn);
        const revealed = order.indexOf(check.revealOn);
        assert.ok(asked >= 0, `${lab} ${check.id}: no card ${check.askOn}`);
        assert.ok(revealed >= asked, `${lab} ${check.id}: reveals on ${check.revealOn} first`);
      }
    }
  });

  it("name no wait event: a static explanation has no observed one to name", () => {
    for (const lab of WEEK_IDS)
      for (const check of LEARNING_CHECKS[lab]) {
        const texts = [check.question, check.reveal, ...check.options.map((o) => o.why ?? "")];
        for (const text of texts)
          assert.doesNotMatch(text ?? "", /Lock:[A-Za-z]+/, `${lab} ${check.id}`);
      }
  });

  it("never give the fix away by its place: the right one moves between labs", () => {
    const places = WEEK_IDS.map((lab) => {
      const fix = LEARNING_CHECKS[lab].find((check) => check.kind === "choose");
      assert.ok(fix, lab);
      assert.notEqual(fix.correct, fix.options.length - 1, `${lab}: the right fix is not last`);
      assert.ok(
        fix.reveal === fix.options[fix.correct].why,
        `${lab}: the reveal is the right fix's why`,
      );
      return fix.correct;
    });
    assert.ok(new Set(places).size > 1, "the right fix is not in the same place in every lab");
  });

  it("offer three answers, one right, and say why each fix is right or wrong", () => {
    for (const lab of WEEK_IDS)
      for (const check of LEARNING_CHECKS[lab]) {
        assert.equal(check.options.length, 3, `${lab} ${check.id}`);
        assert.ok(check.correct >= 0 && check.correct < 3, `${lab} ${check.id}`);
        if (check.kind === "choose")
          assert.ok(
            check.options.every((option) => option.why),
            `${lab} ${check.id}`,
          );
      }
  });

  it("ask at most one check per card, and every lab chooses a fix and predicts its symptom", () => {
    for (const lab of WEEK_IDS) {
      const asked = LEARNING_CHECKS[lab].map((check) => check.askOn);
      assert.equal(new Set(asked).size, asked.length, lab);
      assert.equal(checkAskedOn(lab, "start-incident")?.kind, "predict", lab);
      assert.ok(
        LEARNING_CHECKS[lab].some((check) => check.kind === "choose"),
        lab,
      );
    }
    assert.equal(checkAskedOn("midweek", "fix-services")?.kind, "choose");
    assert.deepEqual(
      checksRevealedOn("midweek", "start-incident").map((check) => check.id),
      ["predict-symptom"],
    );
    assert.equal(checkAskedOn("midweek", "place-order"), null);
  });

  it("ask every lab the same three, in the journey's order", () => {
    for (const lab of WEEK_IDS)
      assert.deepEqual(
        LEARNING_CHECKS[lab].map((check) => check.id),
        ["predict-symptom", "choose-fix", "predict-finish"],
        lab,
      );
  });

  it("leave Evaluate one question, the diagnosis, before Run live comparison", () => {
    for (const lab of WEEK_IDS) {
      assert.equal(checkAskedOn(lab, "run-comparison"), null, lab);
      assert.equal(checkAskedOn(lab, "diagnosis"), null, lab);
      assert.deepEqual(checksRevealedOn(lab, "run-comparison"), [], lab);
    }
  });

  it("never hold a step for a prediction, and hold a fix until the right one", () => {
    const predict = checkAskedOn("midweek", "start-incident")!;
    const choose = checkAskedOn("midweek", "fix-services")!;
    assert.equal(gateOf(predict, undefined), null);
    assert.equal(gateOf(predict, 0), null);
    assert.equal(gateOf(choose, undefined), "Choose the repair you trust.");
    assert.equal(gateOf(choose, 0), "Choose the repair you trust.");
    assert.equal(gateOf(choose, choose.correct), null);
    assert.equal(gateOf(null, undefined), null);
    for (const lab of WEEK_IDS)
      for (const check of LEARNING_CHECKS[lab].filter((item) => item.kind === "predict"))
        assert.equal(gateOf(check, undefined), null, `${lab} ${check.id}`);
  });

  it("say that a prediction needs no answer, then that it is kept", () => {
    const predict = checkAskedOn("midweek", "start-incident")!;
    assert.equal(predictHint(predict, undefined), null);
    assert.equal(predictHint(predict, 2), "Prediction kept for later.");
    assert.equal(predictHint(checkAskedOn("midweek", "fix-services")!, 0), null);
  });

  it("hold the note's line before a prediction is answered, so nothing below it moves", () => {
    const predict = checkAskedOn("midweek", "start-incident")!;
    assert.equal(predictHintLine(predict, undefined), HINT_PLACEHOLDER);
    assert.equal(predictHintLine(predict, undefined)?.trim(), "");
    assert.equal(predictHintLine(predict, 1), "Prediction kept for later.");
    assert.equal(predictHintLine(checkAskedOn("midweek", "fix-services")!, undefined), null);
  });

  it("name what was predicted without marking it right or wrong", () => {
    const predict = checkAskedOn("midweek", "start-incident")!;
    assert.equal(
      revealHead(predict, 1),
      "You predicted: Checkout fails while the database looks healthy.",
    );
    assert.equal(revealHead(predict, 0), "You predicted: Checkout gets a little slower.");
    assert.equal(revealHead(predict, undefined), "You skipped the prediction.");
    assert.equal(revealHead(checkAskedOn("midweek", "fix-services")!, 2), "Correct choice.");
  });

  it("reveal a skipped prediction, a chosen fix only once chosen, and an outcome beside a recovery", () => {
    const predict = checkAskedOn("midweek", "start-incident")!;
    const finish = checkAskedOn("midweek", "finish")!;
    const choose = checkAskedOn("midweek", "fix-services")!;
    assert.equal(revealShown(predict, undefined, false), true);
    assert.equal(revealShown(predict, 0, false), true);
    assert.equal(revealShown(choose, undefined, true), false);
    assert.equal(revealShown(choose, 2, false), true);
    assert.equal(revealShown(finish, 1, false), false);
    assert.equal(revealShown(finish, undefined, false), false);
    assert.equal(revealShown(finish, undefined, true), true);
    assert.equal(revealShown(finish, 1, true), true);
  });
});

describe("revealCue", () => {
  const predict = LEARNING_CHECKS.midweek.find((check) => check.kind === "predict")!;
  const choose = LEARNING_CHECKS.midweek.find((check) => check.kind === "choose")!;
  const none: ReadonlySet<string> = new Set();

  it("points a finished row at its prediction without saying it was right or wrong", () => {
    assert.deepEqual(revealCue([predict], { [predict.id]: 0 }, false, none), {
      label: "Compare with your prediction",
      say: "Open the row to compare it with your prediction.",
    });
    assert.deepEqual(revealCue([predict], {}, false, none), {
      label: "See what happened",
      say: "Open the row to see what happened.",
    });
  });

  it("stops pointing once the participant has opened the reveal", () => {
    assert.equal(revealCue([predict], { [predict.id]: 0 }, false, new Set([predict.id])), null);
  });

  it("never points at a fix's reveal, which repeats the reason read when choosing it", () => {
    assert.equal(revealCue([choose], { [choose.id]: choose.correct }, true, none), null);
    assert.equal(revealCue([], {}, true, none), null);
  });
});
