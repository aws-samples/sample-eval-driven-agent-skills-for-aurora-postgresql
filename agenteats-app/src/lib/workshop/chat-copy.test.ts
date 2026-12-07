import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";
import { CHAT_NOTE, arrivalLabel, minimizedLabel } from "./chat-copy.ts";

describe("the customer chat's account of itself", () => {
  it("says it is a sample with a simulated customer, not a support bot, ungraded and harmless", () => {
    for (const phrase of ["sample chat", "simulated customer", "not a support bot", "not graded"]) {
      assert.ok(CHAT_NOTE.replace("nothing here is graded", "not graded").includes(phrase), phrase);
    }
    assert.ok(CHAT_NOTE.includes("changes nothing in your lab"));
    const banned = [0xb7, 0x2013, 0x2014].map((code) => String.fromCharCode(code));
    assert.ok(banned.every((mark) => !CHAT_NOTE.includes(mark)));
  });

  it("names the pills as a sample message from a simulated customer", () => {
    assert.equal(
      arrivalLabel("Maya"),
      "Sample message from Maya, a simulated customer. Unread. Open the chat.",
    );
    assert.equal(
      minimizedLabel("Maya", true),
      "Talk to Maya, a simulated customer, unread message",
    );
    assert.equal(minimizedLabel("Maya", false), "Talk to Maya, a simulated customer");
  });

  it("is what the chat component shows", () => {
    const source = readFileSync(
      join(import.meta.dirname, "../../components/ops/customer-chat.tsx"),
      "utf8",
    );
    for (const use of ["CHAT_NOTE", "arrivalLabel(", "minimizedLabel("])
      assert.ok(source.includes(use), use);
  });
});
