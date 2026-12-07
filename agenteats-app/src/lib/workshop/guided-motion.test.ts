import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  GUIDED_LINGER_MS,
  GUIDED_READ_LINGER_MS,
  foldSettledAt,
  lingerOf,
  morphDuration,
  noteFold,
  NO_PLAN_CHANGE,
  planChange,
  revealOf,
} from "./guided-motion";

const AT = 1_000_000;
const NO_REVEALS = () => false;

describe("morphDuration", () => {
  it("keeps short moves quick and gives long ones a little more", () => {
    assert.equal(morphDuration(0), 200);
    assert.equal(morphDuration(40), 200);
    assert.equal(morphDuration(-164), 242);
    assert.equal(morphDuration(-718), 519);
    assert.equal(morphDuration(5000), 640);
  });

  it("keeps a fold's first 50 ms frame under 160 px for cards up to 1,000 px tall", () => {
    // --ease-fold, easeOutQuad, starts at twice the move's mean speed (its first control point is
    // 0.5, 1).
    for (const delta of [100, 400, 718, 1000]) {
      const firstFrame = (delta / morphDuration(delta)) * 2 * 50;
      assert.ok(firstFrame < 160, `${delta} px moves ${Math.round(firstFrame)} px in one frame`);
    }
  });
});

describe("lingerOf", () => {
  it("keeps a card that reveals an answer open longer than one with a result line", () => {
    assert.equal(lingerOf(false), GUIDED_LINGER_MS);
    assert.equal(lingerOf(true), GUIDED_READ_LINGER_MS);
    assert.ok(GUIDED_READ_LINGER_MS > GUIDED_LINGER_MS);
  });
});

describe("planChange", () => {
  const impact = (plan: Record<string, "current" | "done" | "hidden">) => ({
    step: "impact" as const,
    plan,
  });

  it("folds when a current card of the same task finishes", () => {
    const change = planChange(
      impact({ "start-traffic": "current", "place-order": "hidden" }),
      impact({ "start-traffic": "done", "place-order": "current" }),
      AT,
      NO_REVEALS,
    );
    assert.deepEqual(change, { at: AT, sameStep: true, foldAfter: GUIDED_LINGER_MS });
  });

  it("waits longer for a finished card that reveals an answer", () => {
    const change = planChange(
      impact({ "place-order": "done", "start-incident": "current" }),
      impact({ "place-order": "done", "start-incident": "done" }),
      AT,
      (card) => card === "start-incident",
    );
    assert.equal(change.foldAfter, GUIDED_READ_LINGER_MS);
  });

  it("does not fold when a card appears without one finishing", () => {
    const change = planChange(
      impact({ "start-traffic": "done", wait: "hidden" }),
      impact({ "start-traffic": "done", wait: "current" }),
      AT,
      NO_REVEALS,
    );
    assert.deepEqual(change, { at: AT, sameStep: true, foldAfter: null });
  });

  it("does not animate opening another task, or the first plan", () => {
    const skill = { step: "skill" as const, plan: { lint: "current" as const } };
    assert.deepEqual(planChange(impact({ "start-traffic": "done" }), skill, AT, NO_REVEALS), {
      at: AT,
      sameStep: false,
      foldAfter: null,
    });
    assert.equal(planChange({ step: null, plan: null }, skill, AT, NO_REVEALS).sameStep, false);
  });
});

describe("revealOf", () => {
  const folding = { at: AT, sameStep: true, foldAfter: GUIDED_LINGER_MS };

  it("holds the next card until the finished one starts to fold, then unfolds it", () => {
    const { delay } = revealOf("current", folding, AT);
    assert.ok(delay > GUIDED_LINGER_MS && delay < GUIDED_LINGER_MS + 100, `${delay} ms`);
    assert.deepEqual(revealOf("current", folding, AT + 100), {
      delay: delay - 100,
      appear: true,
    });
  });

  it("unfolds a card at once when nothing is folding", () => {
    assert.deepEqual(revealOf("current", { ...folding, foldAfter: null }, AT), {
      delay: 0,
      appear: true,
    });
    assert.deepEqual(revealOf("done", folding, AT), { delay: 0, appear: true });
  });

  it("shows a card still when the task opens or the page loads", () => {
    assert.deepEqual(revealOf("current", { ...folding, sameStep: false }, AT), {
      delay: 0,
      appear: false,
    });
    assert.deepEqual(revealOf("current", NO_PLAN_CHANGE, AT), { delay: 0, appear: false });
    assert.deepEqual(revealOf("current", folding, AT + 5_000), { delay: 0, appear: false });
  });
});

describe("noteFold", () => {
  it("remembers when the last fold settles, never an earlier time", () => {
    noteFold(300, AT);
    assert.equal(foldSettledAt(), AT + 300);
    noteFold(100, AT);
    assert.equal(foldSettledAt(), AT + 300, "a shorter fold does not shorten the wait");
    noteFold(500, AT + 200);
    assert.equal(foldSettledAt(), AT + 700);
  });
});
