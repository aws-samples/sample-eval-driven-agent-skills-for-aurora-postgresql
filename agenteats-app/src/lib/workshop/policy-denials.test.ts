import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { POLICY_DENIALS } from "./policy-denials.ts";

const root = new URL("../../../../workshop/live/", import.meta.url);
const executor = readFileSync(new URL("executor_policies.py", root), "utf8");
const diagnostics = readFileSync(new URL("diagnostics_policies.py", root), "utf8");
const ownersBlock = executor.slice(executor.indexOf("TOOL_OWNERS"), executor.indexOf("}"));
const owners = Object.fromEntries(
  [...ownersBlock.matchAll(/^\s+"([a-z_]+)": "([a-z_]+)",$/gm)].map((match) => [
    match[1],
    match[2],
  ]),
);

describe("Friday's table of calls Cedar refuses", () => {
  it("names the forbid the live run renders", () => {
    assert.match(diagnostics, /FORBID = "forbid-agent-executor"/);
    assert.match(POLICY_DENIALS[0].why, /forbid-agent-executor/);
  });

  it("states each permit's owner as the lane renders it", () => {
    assert.equal(owners.terminate_backend, "eta");
    assert.equal(owners.request_checkpoint, "settlement");
    assert.match(POLICY_DENIALS[1].why, /terminate_backend permit requires owner eta/);
    assert.match(POLICY_DENIALS[2].why, /request_checkpoint permit requires owner settlement/);
  });
});
