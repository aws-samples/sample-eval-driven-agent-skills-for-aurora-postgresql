import { describe, it } from "node:test";
import assert from "node:assert/strict";

import {
  LABEL_TONE,
  outcomeTone,
  TERMINAL,
  TONE,
  customerTone,
  labelKey,
  toneOf,
  toneText,
  toolStatusTone,
  type Tone,
} from "./status-tone.ts";

/* The overhaul plan's colour table, word for word, then the labels each screen shows. */
const MEANINGS: Record<Tone, string[]> = {
  proven: [
    "Pass",
    "PASS",
    "Passed",
    "RECOVERED",
    "Recovered",
    "VERIFIED",
    "Recovery verified",
    "Verified in reference",
    "Live-verified",
    "Restored",
    "Order confirmed",
  ],
  warn: [
    "Partial",
    "PARTIAL",
    "Disputed",
    "DISPUTED",
    "Missing review",
    "MISSING_REVIEW",
    "invalid-review",
    "stale",
    "Earlier run",
    "Earlier run (not used)",
    "Run not confirmed",
    "Not used",
    "unavailable",
    "Evidence unavailable",
    "Status unavailable",
    "mismatch",
    "Different tools",
    "Test fixture",
    "Test fixture only",
    "Archived",
  ],
  fail: [
    "Fail",
    "FAIL",
    "Failed",
    "NOT PROVEN",
    "NOT_PROVEN",
    "Not proven",
    "Not recovered",
    "Recovery not verified",
    "Error",
    "ERROR",
    "refused",
    "Checkout failed",
    "Degraded",
  ],
  neutral: [
    "Not assessed",
    "NOT_ASSESSABLE",
    "Not run",
    "NOT_RUN",
    "Incomplete",
    "Incomplete (3 of 4)",
    "Investigating",
    "Being judged",
    "Being reviewed",
    "in-progress",
    "Not in this receipt",
    "NOT_IN_RECEIPT",
    "No receipt loaded",
    "Checking your current run",
    "Not yet proven",
    "NOT_YET_PROVEN",
    "Not yet proved",
    "No gain",
    "Already strong",
    "Healthy",
    "Improved",
    "Worse",
    "success",
    "status not recorded",
    "done",
  ],
};

const STATE_WORDS = ["proven", "warn", "fail"] as const;
const ACTION_TOKEN = /accent/;

describe("status tone", () => {
  for (const [tone, labels] of Object.entries(MEANINGS) as [Tone, string[]][]) {
    it(`reads every ${tone} label as ${tone}`, () => {
      for (const label of labels) assert.equal(toneOf(label), tone, label);
    });
  }

  it("lists every label it knows under the meaning the plan gives it", () => {
    const covered = new Set(Object.values(MEANINGS).flat().map(labelKey));
    for (const key of Object.keys(LABEL_TONE)) assert.ok(covered.has(key), `${key} is tested`);
  });

  it("reads an unknown label as neutral, so it never claims a state", () => {
    assert.equal(toneOf("Track this order"), "neutral");
    assert.equal(toneOf(""), "neutral");
  });

  it("gives every tone its own tokens and never the action colour", () => {
    for (const [tone, classes] of Object.entries(TONE) as [Tone, Record<string, string>][]) {
      for (const [role, value] of Object.entries(classes)) {
        assert.doesNotMatch(value, ACTION_TOKEN, `${tone}.${role} uses an action token`);
        for (const other of STATE_WORDS.filter((word) => word !== tone))
          assert.doesNotMatch(value, new RegExp(`\\b${other}\\b`), `${tone}.${role} is ${other}`);
        if (tone !== "neutral")
          assert.match(value, new RegExp(`\\b${tone}\\b`), `${tone}.${role} names ${tone}`);
      }
    }
    assert.equal(toneText("PASS"), "text-proven");
    assert.equal(toneText("Not run"), "text-ink-2");
  });

  it("normalizes spelling, case and a trailing count", () => {
    assert.equal(labelKey("Not proven"), "NOT_PROVEN");
    assert.equal(labelKey("  Missing-review "), "MISSING_REVIEW");
    assert.equal(labelKey("Incomplete (2 of 4)"), "INCOMPLETE");
  });

  it("keeps action words and pass counts out of the state labels", () => {
    // A chapter bar may say Done; a comparison's Improved or Worse counts passes, not proof.
    for (const word of ["Done", "Success", "Proven", "Warning", "Improved", "Worse"])
      assert.ok(!(labelKey(word) in LABEL_TONE), `${word} is not a state label`);
  });

  it("paints only a customer the participant's receipt restored green", () => {
    assert.equal(customerTone({ resolved: true }), "proven");
    assert.equal(customerTone({ unaffected: true }), "neutral");
    assert.equal(customerTone({ unaffected: false, resolved: false }), "fail");
    assert.equal(customerTone({}), "fail");
  });

  it("calls a tool call that did not succeed a failure", () => {
    assert.equal(toolStatusTone("success"), "neutral");
    assert.equal(toolStatusTone("status not recorded"), "neutral");
    assert.equal(toolStatusTone("error"), "fail");
    assert.equal(toolStatusTone("timeout"), "fail");
  });
});

describe("command results", () => {
  it("colours a passing check and a repair that ran green and a saved record grey", () => {
    assert.equal(outcomeTone("done", "proof"), "proven");
    assert.equal(outcomeTone("done", "repair"), "proven");
    assert.equal(outcomeTone("done", "record"), "neutral");
  });

  it("colours every failed check, refusal and failure red, whatever the command", () => {
    for (const effect of ["proof", "repair", "record"] as const)
      for (const outcome of ["not_passed", "refused", "failed"] as const)
        assert.equal(outcomeTone(outcome, effect), "fail", `${outcome} ${effect}`);
  });

  it("claims nothing while a command runs, and warns when its outcome is unknown", () => {
    for (const effect of ["proof", "repair", "record"] as const) {
      assert.equal(outcomeTone("running", effect), "neutral");
      assert.equal(outcomeTone("unknown", effect), "warn");
    }
  });
});

describe("the terminal palette", () => {
  it("draws every terminal line on the inverse surface, in its own token", () => {
    assert.equal(TERMINAL.surface, "bg-inverse text-inverse-ink");
    assert.deepEqual(
      [TERMINAL.prompt, TERMINAL.section, TERMINAL.fail, TERMINAL.file, TERMINAL.policy],
      [
        "text-term-prompt",
        "text-term-section",
        "text-term-fail",
        "text-term-file",
        "text-term-policy",
      ],
    );
  });
});
