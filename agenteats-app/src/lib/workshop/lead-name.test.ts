import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { leadFirstName } from "./lead-name.ts";

describe("the lead customer's first name", () => {
  it("names Maya, Omar and Alex for the three labs", () => {
    assert.equal(leadFirstName("midweek"), "Maya");
    assert.equal(leadFirstName("friday"), "Omar");
    assert.equal(leadFirstName("superbowl"), "Alex");
  });
});
