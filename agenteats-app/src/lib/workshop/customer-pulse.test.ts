import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { CUSTOMER_POSTS, PULSE_PHASES, pulsePhase, pulsePost } from "./customer-pulse.ts";
import type { LiveReceipt } from "./live-receipt.ts";
import { MAP_PHASES, phaseView } from "./map-phases.ts";
import { WEEK, type WeekId } from "./week.ts";

function receipt(scenario: WeekId, recovered: boolean): LiveReceipt {
  return {
    schema_version: "live-receipt-v1",
    evidence_kind: "participant_live_aurora",
    scenario,
    run_id: `${scenario}-20261004T201500Z-1a2b3c4d`,
    source_revision: "a".repeat(40),
    started_at: "2026-10-04T20:15:00Z",
    finished_at: "2026-10-04T20:31:07Z",
    mechanical: {
      passed: recovered,
      checks: [{ id: "reconciled", passed: recovered, detail: "" }],
    },
    participant_gate: { sha256: "b".repeat(64), passed: true, unchanged: true, error: null },
    authorizations: [],
    recovered,
    scope: "Fixture.",
  };
}

describe("customer pulse posts", () => {
  for (const incident of WEEK) {
    const lab = incident.id as WeekId;
    const people = incident.map_scene.customers.map((customer) => customer.person_id);

    it(`${lab}: gives each scenario customer one short post per phase, and no one else`, () => {
      assert.deepEqual(Object.keys(CUSTOMER_POSTS[lab]).sort(), [...people].sort());
      for (const person of people)
        for (const phase of PULSE_PHASES) {
          const post = pulsePost(lab, person, phase);
          assert.ok(post && post.trim().length > 0, `${lab} ${person} ${phase} has a post`);
          assert.ok(post.length <= 110, `${lab} ${person} ${phase} fits one line pair`);
        }
      assert.equal(pulsePost(lab, "nobody", "during"), null);
    });
  }
});

describe("the pulse follows the map and never claims a recovery the map does not show", () => {
  for (const incident of WEEK) {
    const lab = incident.id as WeekId;
    const scene = incident.map_scene;

    it(`${lab}: before and during read as themselves`, () => {
      const person = incident.map_scene.customers[0].person_id;
      assert.equal(pulsePhase("before", phaseView(scene, lab, "before", null), person), "before");
      assert.equal(pulsePhase("during", phaseView(scene, lab, "during", null), person), "during");
    });

    it(`${lab}: after shows recovered posts only beside the lab's own recovered receipt`, () => {
      const own = phaseView(scene, lab, "after", receipt(lab, true));
      const person = incident.map_scene.customers[0].person_id;
      assert.equal(pulsePhase("after", own, person), "after");
      for (const unproven of [
        null,
        receipt(lab, false),
        receipt(lab === "friday" ? "midweek" : "friday", true),
      ])
        assert.equal(
          pulsePhase("after", phaseView(scene, lab, "after", unproven), person),
          "during",
        );
    });
  }

  it("names every map phase", () => {
    assert.deepEqual([...PULSE_PHASES], [...MAP_PHASES]);
  });
});
