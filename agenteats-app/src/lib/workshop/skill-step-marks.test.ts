import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { markStep, skillSections } from "./skill-step-marks";

const marked = (text: string) =>
  markStep(text)
    .filter((part) => part.mark)
    .map((part) => [part.mark, part.text]);

describe("markStep", () => {
  it("marks the scaffold's example step: tag, owner, what finishes first, what is never done", () => {
    assert.deepEqual(
      marked(
        "[warm_cache] Ask the cache owner to preload the hot keys, wait until its own readiness check passes, then confirm hit rate on a fresh read. Never flush the cache to speed this up.",
      ),
      [
        ["tag", "[warm_cache]"],
        ["owner", "cache owner"],
        ["first", "wait until its own readiness check passes"],
        ["never", "Never flush the cache to speed this up."],
      ],
    );
  });

  it("marks an owner named in code font, as the runbooks and the solutions write it", () => {
    assert.deepEqual(
      marked(
        "[resume_consumer] Ask the `orders_cdc` owner to write the compatible configuration.",
      ),
      [
        ["tag", "[resume_consumer]"],
        ["owner", "`orders_cdc` owner"],
      ],
    );
    assert.deepEqual(marked("[request_checkpoint] For a `checkpoint` owner, ask it.")[1], [
      "owner",
      "`checkpoint` owner",
    ]);
  });

  it("keeps every character, in order", () => {
    const text =
      "[evict_pool] After every acknowledgement, ask each service owner to retire its pool. Do not evict the proxy.";
    assert.equal(
      markStep(text)
        .map((part) => part.text)
        .join(""),
      text,
    );
    assert.deepEqual(marked(text), [
      ["tag", "[evict_pool]"],
      ["first", "After every acknowledgement"],
      ["owner", "service owner"],
      ["never", "Do not evict the proxy."],
    ]);
  });

  it("leaves a step without the four parts unmarked", () => {
    assert.deepEqual(marked("TODO"), []);
    assert.deepEqual(marked("Check the run."), []);
  });
});

describe("skillSections", () => {
  it("splits a SKILL.md into its sections, keeping prompts and TODO as written", () => {
    const sections = skillSections(
      "---\nname: x\n---\n\n# Title\n\nIntro.\n\n## When to use\n\nText.\n\n## Execution sequence\n\n<!-- Prompt: write it -->\n- [a] One.\nTODO\n",
    );
    assert.deepEqual(
      sections.map((section) => section.heading),
      ["When to use", "Execution sequence"],
    );
    assert.equal(sections[1].body, "<!-- Prompt: write it -->\n- [a] One.\nTODO");
  });
});
