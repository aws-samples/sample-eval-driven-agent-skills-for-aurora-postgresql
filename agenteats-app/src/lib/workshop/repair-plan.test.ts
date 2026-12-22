import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { repairPlan, shortened } from "./repair-plan";

/* The shapes below are those of answers the agent gave on live runs in September and October 2026,
 * shortened. */
const steps = (answer: string) => repairPlan(answer).flatMap((section) => section.steps);
const leads = (answer: string) => steps(answer).map((step) => step.lead);

describe("the repair a run planned", () => {
  it("is the numbered steps of the repair section as written, and nothing after it", () => {
    const [plan, ...others] = repairPlan(
      [
        "## Root cause",
        "1. **Pinning** is not a repair step.",
        "## Recommended recovery procedure (diagnose-only; nothing was changed)",
        "1. **Restore pool capacity** (highest impact): raise `MaxConnectionsPercent`.",
        "2. **Eliminate pinning:** remove `InitQuery`.",
        "3. Ask the **owner** to drain the worker **after** the repair.",
        "## Closure checks",
        "1. **Fresh probe**",
      ].join("\n"),
    );
    assert.equal(others.length, 0);
    assert.equal(
      plan.heading,
      "Recommended recovery procedure (diagnose-only; nothing was changed)",
    );
    assert.deepEqual(plan.steps, [
      {
        lead: "Restore pool capacity",
        text: " (highest impact): raise MaxConnectionsPercent.",
        short: null,
      },
      { lead: "Eliminate pinning:", text: " remove InitQuery.", short: null },
      { lead: "", text: "Ask the owner to drain the worker after the repair.", short: null },
    ]);
  });

  it("keeps a step's last warning and the lines under it, and marks a short form as short", () => {
    const [step] = steps(
      "## Recommended recovery\n1. **Drain it.** Restart the pool. Do not treat the drain as a fix.\n   - Keep `InitQuery`.\nThen a closing paragraph.",
    );
    assert.equal(
      step.text,
      " Restart the pool. Do not treat the drain as a fix.\n\u2022 Keep InitQuery.",
    );
    assert.equal(step.short, " Restart the pool.");
  });

  it("loses no line of the section: an indented one is its step's, a later one closes it", () => {
    const [plan] = repairPlan(
      "## Recommended recovery\n1. **Drain it.**\n   Only after the owner approves.\n   - Then watch.\n2. **Repair it.**\n   Check first.\n\nDo not treat this as pinning.\n- Nor as a leak.",
    );
    assert.deepEqual(
      plan.steps.map((step) => step.text),
      ["Only after the owner approves.\n\u2022 Then watch.", "Check first."],
    );
    assert.equal(plan.after, "Do not treat this as pinning.\n\u2022 Nor as a leak.");
  });

  it("reads a bold opening that is, or starts with, a code name", () => {
    assert.deepEqual(
      leads(
        "## Recommended recovery\n1. **`persist_corrected_config`** \u2014 Persist it.\n2. **`request_checkpoint` on owner `settlement`** (recovery).",
      ),
      ["persist_corrected_config", "request_checkpoint on owner settlement"],
    );
  });

  it("reads steps numbered inside bold paragraphs, as Friday's skill answers write them", () => {
    assert.deepEqual(
      steps(
        "## Proposed controls, in order\n**1. `request_checkpoint` \u2014 the only control.** Policy decides.\n\n**2. `scope_lock_timeout`.** Scope it.\n\n**Explicitly excluded: `terminate_backend`.** Not a step.",
      ).map((step) => [step.lead, step.text]),
      [
        ["request_checkpoint \u2014 the only control.", " Policy decides."],
        ["scope_lock_timeout.", " Scope it."],
      ],
    );
  });

  it("shows every repair section an answer has, in its order", () => {
    const plan = repairPlan(
      "## Immediate mitigation\n1. **Clear the blocker.**\n## Closure checks\n1. **Probe**\n## Durable repair\n1. **Shorten the transaction.**",
    );
    assert.deepEqual(
      plan.map((section) => section.heading),
      ["Immediate mitigation", "Durable repair"],
    );
  });

  it("knows the other names real answers give the section", () => {
    for (const heading of [
      "Immediate mitigation (minutes \u2014 settlement on-call + DBA)",
      "What the operator should do next (priority order)",
      "What the operator should do next (proposals only \u2014 nothing has been executed)",
      "Recommended actions (diagnosis only)",
      "Recommendation",
      "Recommended next steps (proposals, in order)",
      "Proposed recovery \u2014 proposal only, nothing was changed",
    ])
      assert.deepEqual(leads(`## ${heading}\n1. **Do this** now.`), ["Do this"], heading);
  });

  it("never takes steps from another section, and gives none when there is no repair", () => {
    for (const heading of [
      "Closure checks",
      "Material gaps (evidence I could not obtain)",
      "How to decide the incident is resolved after the repair",
      "Alternatives considered before the recommended one",
      "What I did not repair",
      "Proposed root cause",
    ])
      assert.deepEqual(repairPlan(`## ${heading}\n1. **Not a repair** step.`), [], heading);
    assert.deepEqual(repairPlan("Recommended: terminate it.\n1. **Loose** step."), []);
    assert.deepEqual(repairPlan("## Recommended recovery\nAsk the owner."), []);
    assert.deepEqual(repairPlan(""), []);
  });

  it("shortens only what loses something, at a sentence or a word", () => {
    assert.equal(shortened("Raise it to 0.25 s, e.g. now."), null);
    assert.equal(shortened("Raise it to 0.25 s. Next."), "Raise it to 0.25 s.");
    const cut = shortened(`${"word ".repeat(60)}end.`)!;
    assert.ok(cut.length <= 200 && cut.endsWith("word"), cut);
  });
});
