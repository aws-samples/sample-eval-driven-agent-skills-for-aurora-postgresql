import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { labHealth } from "./lab-health.ts";
import type { LiveRun } from "./live-run.ts";

const status = (state: LiveRun["state"], recovered: boolean | null = null): LiveRun => ({
  lab: "friday",
  run_id: state === "none" ? null : "friday-20261002T120000Z-0a1b2c3d",
  state,
  started_at: null,
  expires_at: null,
  deadline_verb: "finish",
  deadline_at: null,
  incident_established: state === "incident",
  recovered,
  observed_at: "2026-10-02T12:00:00+00:00",
});

describe("the storefront's lab health line", () => {
  it("names the customer and the lab path, never the storefront's own checkout", () => {
    const degraded = labHealth("friday", status("incident"))!;
    assert.equal(degraded.word, "Degraded");
    assert.match(degraded.text, /Omar F's lab orders are failing in the Incident Lab/);
    assert.equal(degraded.step, "impact");
  });
  it("says Healthy before induction and Recovered only on a RECOVERED receipt", () => {
    assert.equal(labHealth("friday", status("started"))!.word, "Healthy");
    assert.equal(labHealth("friday", status("finished", true))!.word, "Recovered");
    assert.equal(labHealth("friday", status("finished", false))!.word, "Not proven");
    assert.equal(labHealth("friday", status("finished", true))!.step, "return");
  });
  it("shows nothing for a run that claims no state", () => {
    for (const state of ["none", "stopped", "expired", "unknown"] as const)
      assert.equal(labHealth("friday", status(state)), null, state);
  });
});
