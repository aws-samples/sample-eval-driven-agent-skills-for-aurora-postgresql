import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { formatMoment } from "./moment.ts";

describe("formatMoment", () => {
  it("reads as month, day and a 12-hour clock without seconds", () => {
    assert.equal(formatMoment("2026-11-08T17:54:56Z", "America/New_York"), "Nov 8, 12:54 PM");
    assert.equal(formatMoment("2026-11-08T17:54:56Z", "UTC"), "Nov 8, 5:54 PM");
  });
  it("gives the same text whatever the machine's locale", () => {
    const text = formatMoment("2026-11-08T17:54:56Z", "UTC");
    assert.doesNotMatch(text, /\d\/\d|\d\.\d/);
  });
  it("hands back a time it cannot read", () => {
    assert.equal(formatMoment("not a time"), "not a time");
  });
});
