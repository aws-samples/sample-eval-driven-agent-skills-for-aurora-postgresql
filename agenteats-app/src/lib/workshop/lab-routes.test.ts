import assert from "node:assert/strict";
import { describe, it } from "node:test";

import { labTitle, legacyLabRedirect } from "./lab-routes.ts";

describe("legacy Incident Lab paths", () => {
  it("maps /ops and /incident-lab and their children onto /lab", () => {
    assert.equal(legacyLabRedirect("/ops", ""), "/lab");
    assert.equal(legacyLabRedirect("/ops/", ""), "/lab");
    assert.equal(legacyLabRedirect("/ops/midweek", ""), "/lab/midweek");
    assert.equal(
      legacyLabRedirect("/incident-lab/skills/vacuum-analysis", "?x=1"),
      "/lab/skills/vacuum-analysis?x=1",
    );
    assert.equal(legacyLabRedirect("/ops/anything.json", ""), "/lab/anything.json");
  });
});

describe("lab page titles", () => {
  it("names the page first, then the Incident Lab", () => {
    assert.equal(labTitle("Midweek Munch"), "Midweek Munch, Incident Lab");
    assert.equal(labTitle("Skills"), "Skills, Incident Lab");
    assert.equal(labTitle(), "Incident Lab, AgentEats");
  });
});
