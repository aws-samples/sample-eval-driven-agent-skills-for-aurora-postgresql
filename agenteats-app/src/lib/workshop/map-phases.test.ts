import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  customerCard,
  customerDetail,
  MAP_PHASES,
  mapAnnouncement,
  MAP_VIEWS,
  nameList,
  phaseView,
  statusGroups,
  VIEW_LABELS,
} from "./map-phases.ts";
import type { LiveReceipt } from "./live-receipt.ts";
import { WEEK, type WeekId } from "./week.ts";

/* Who is hit and who is restored, per the definition's section 4
 * (docs/superpowers/specs/2026-09-26-dat432-story-arc-and-platform-design.md). */
const AFFECTED: Record<WeekId, string[]> = {
  midweek: ["maya-r", "omar-f", "alex-k"],
  friday: ["omar-f", "alex-k"],
  superbowl: ["alex-k", "maya-r", "omar-f"],
};

it("offers Your run first and the three story phases after it", () => {
  assert.deepEqual([...MAP_VIEWS], ["live", "before", "during", "after"]);
  assert.equal(VIEW_LABELS.live, "Your run");
  const incident = WEEK.find((item) => item.id === "superbowl")!;
  const view = phaseView(incident.map_scene, "superbowl", "after", null);
  assert.equal(view.restoredBy, null);
  assert.ok(view.customers.every((customer) => !customer.resolved));
});

function receipt(scenario: WeekId, recovered: boolean): LiveReceipt {
  return {
    schema_version: "live-receipt-v1",
    evidence_kind: "participant_live_aurora",
    scenario,
    run_id: `${scenario}-20260926T201500Z-1a2b3c4d`,
    source_revision: "a".repeat(40),
    started_at: "2026-09-26T20:15:00Z",
    finished_at: "2026-09-26T20:31:07Z",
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

describe("customer map phases in scenarios.json", () => {
  for (const incident of WEEK) {
    const id = incident.id as WeekId;
    const scene = incident.map_scene;
    const people = scene.customers.map((customer) => customer.person_id);

    it(`${id}: every phase lists the scene's customers in order`, () => {
      assert.deepEqual(Object.keys(scene.phases), [...MAP_PHASES]);
      for (const phase of MAP_PHASES)
        assert.deepEqual(
          scene.phases[phase].map((row) => row.person_id),
          people,
          phase,
        );
    });

    it(`${id}: before is healthy, during is the scene, after restores the affected`, () => {
      for (const row of scene.phases.before) {
        assert.equal(row.affected, false);
        assert.equal(row.resolved, false);
      }
      scene.phases.during.forEach((row, index) => {
        assert.equal(row.affected, scene.customers[index].affected);
        assert.equal(row.status, scene.customers[index].status);
        assert.equal(row.resolved, false);
      });
      assert.deepEqual(
        scene.phases.during.filter((row) => row.affected).map((row) => row.person_id),
        AFFECTED[id],
      );
      scene.phases.after.forEach((row, index) => {
        assert.equal(row.affected, scene.phases.during[index].affected);
        assert.equal(row.resolved, row.affected);
        if (row.resolved) assert.notEqual(row.status, scene.phases.during[index].status);
      });
    });
  }
});

describe("the map's after phase needs the participant's own recovered receipt", () => {
  const scene = WEEK.find((item) => item.id === "friday")!.map_scene;

  it("shows before and during from the scenario, whatever was imported", () => {
    for (const imported of [null, receipt("friday", true)]) {
      assert.deepEqual(
        phaseView(scene, "friday", "before", imported).customers,
        scene.phases.before,
      );
      assert.deepEqual(
        phaseView(scene, "friday", "during", imported).customers,
        scene.phases.during,
      );
    }
  });

  it("states that no recovery was imported and keeps customers affected", () => {
    const view = phaseView(scene, "friday", "after", null);
    assert.equal(view.note, "No live recovery receipt yet.");
    assert.equal(view.restoredBy, null);
    assert.deepEqual(view.customers, scene.phases.during);
    assert.ok(view.customers.every((row) => !row.resolved));
  });

  it("keeps customers affected for a not-proven or another lab's receipt", () => {
    const notProven = phaseView(scene, "friday", "after", receipt("friday", false));
    assert.deepEqual(notProven.customers, scene.phases.during);
    assert.match(notProven.note!, /friday-20260926T201500Z-1a2b3c4d is not proven/);
    const elsewhere = phaseView(scene, "friday", "after", receipt("midweek", true));
    assert.deepEqual(elsewhere.customers, scene.phases.during);
    assert.equal(elsewhere.restoredBy, null);
  });

  it("resolves customers only from a recovered receipt, which it names without its run ID", () => {
    const view = phaseView(scene, "friday", "after", receipt("friday", true));
    assert.deepEqual(view.customers, scene.phases.after);
    assert.equal(view.restoredBy, "friday-20260926T201500Z-1a2b3c4d");
    assert.equal(view.note, "Restored according to your live receipt.");
  });
});

describe("a selected customer's detail matches the phase shown", () => {
  const incident = WEEK.find((item) => item.id === "midweek")!;
  const scene = incident.map_scene;
  const maya = scene.customers[0];

  it("tells the incident story only during the incident", () => {
    const during = phaseView(scene, "midweek", "during", null);
    assert.equal(customerDetail(during, "during", maya.person_id, maya.story), maya.story);
    for (const [phase, imported] of [
      ["before", null],
      ["after", null],
      ["after", receipt("midweek", true)],
    ] as const) {
      const view = phaseView(scene, "midweek", phase, imported);
      const detail = customerDetail(view, phase, maya.person_id, maya.story);
      assert.notEqual(detail, maya.story, phase);
      assert.ok(detail.includes(view.customers[0].status), `${phase}: ${detail}`);
    }
  });

  it("names the receipt that restored the customer, and says so when none did", () => {
    const restored = phaseView(scene, "midweek", "after", receipt("midweek", true));
    assert.equal(
      customerDetail(restored, "after", maya.person_id, maya.story),
      "After: Checkout restored, according to your live receipt.",
    );
    const unproven = phaseView(scene, "midweek", "after", null);
    assert.equal(
      customerDetail(unproven, "after", maya.person_id, maya.story),
      "After: Checkout failed. No live recovery is proven for this customer yet.",
    );
    const before = phaseView(scene, "midweek", "before", null);
    assert.equal(
      customerDetail(before, "before", maya.person_id, maya.story),
      "Before the incident: Checkout working.",
    );
  });

  it("says when the only receipt is from an earlier run", () => {
    assert.equal(phaseView(scene, "midweek", "after", null).note, "No live recovery receipt yet.");
    const earlier = phaseView(scene, "midweek", "after", null, { earlier: true });
    assert.equal(earlier.state, "After: recovery not proven");
    assert.equal(
      earlier.note,
      "Your receipt is from an earlier run, so these customers stay affected.",
    );
    assert.equal(earlier.restoredBy, null);
    assert.deepEqual(earlier.customers, scene.phases.during);
    assert.equal(phaseView(scene, "midweek", "during", null, { earlier: true }).note, null);
  });

  it("keeps the customers affected for a receipt whose run is not confirmed", () => {
    const run = receipt("midweek", true).run_id;
    const unconfirmed = phaseView(scene, "midweek", "after", null, { unconfirmed: run });
    assert.equal(unconfirmed.state, "After: recovery not proven");
    assert.equal(
      unconfirmed.note,
      `Your live receipt ${run} is not confirmed as your current run, so these customers stay affected.`,
    );
    assert.equal(unconfirmed.restoredBy, null);
    assert.deepEqual(unconfirmed.customers, scene.phases.during);
    assert.equal(phaseView(scene, "midweek", "during", null, { unconfirmed: run }).note, null);
  });
});

describe("a selected customer's card is the scenario's story", () => {
  const scene = WEEK.find((item) => item.id === "friday")!.map_scene;
  const [omar, , maya] = scene.customers;
  const card = (phase: "before" | "during" | "after", imported: LiveReceipt | null, who = omar) =>
    customerCard(scene, phaseView(scene, "friday", phase, imported), phase, who.person_id);

  it("always carries the customer, their symptom and their story", () => {
    for (const phase of MAP_PHASES) {
      const shown = card(phase, null)!;
      assert.equal(shown.personId, "omar-f");
      assert.equal(shown.symptom, "Restaurant timeout");
      assert.equal(shown.affected, true);
      assert.equal(shown.story, omar.story);
      // Maya orders elsewhere on Friday: her line is the story, not a symptom.
      assert.equal(card(phase, null, maya)!.affected, false);
    }
    assert.equal(
      customerCard(scene, phaseView(scene, "friday", "during", null), "during", "nobody"),
      null,
    );
  });

  it("gives the phase shown in one line, and nothing extra during the incident", () => {
    assert.equal(card("before", null)!.scene, "Before the incident: Checkout working.");
    assert.equal(card("during", null)!.scene, null);
    assert.equal(
      card("after", null)!.scene,
      "After: Restaurant timeout. No live recovery is proven for this customer yet.",
    );
    assert.equal(card("after", null)!.after, null);
  });

  it("shows the story's After scene only beside a recovered receipt's run", () => {
    const run = "friday-20260926T201500Z-1a2b3c4d";
    const restored = card("after", receipt("friday", true))!;
    assert.equal(restored.scene, null);
    assert.deepEqual(restored.after, { status: "Red Hook Wings checkout restored", run });
    assert.deepEqual(card("after", receipt("friday", true), maya)!.after, {
      status: "Unaffected throughout",
      run,
    });
    const notProven = card("after", receipt("friday", false))!;
    assert.equal(notProven.after, null);
    assert.equal(
      notProven.scene,
      "After: Restaurant timeout. No live recovery is proven for this customer yet.",
    );
    assert.equal(card("before", receipt("friday", true))!.after, null);
    assert.equal(card("after", receipt("midweek", true))!.after, null, "another lab's receipt");
  });

  // A guard for slice 2's live counts: slice 1 shows none, so today this checks authored text.
  it("never phrases a count as the customer's own order (guard for slice 2)", () => {
    for (const phase of MAP_PHASES)
      for (const imported of [null, receipt("friday", true), receipt("friday", false)]) {
        const shown = card(phase, imported)!;
        const text = [shown.symptom, shown.story, shown.scene, shown.after?.status]
          .filter(Boolean)
          .join(" ");
        assert.doesNotMatch(text, /\b(your order|\d+ (committed|failed))\b/i);
      }
  });
});

describe("the map announces only what the participant does on it", () => {
  const scene = WEEK.find((item) => item.id === "friday")!.map_scene;
  const [omar, , maya] = scene.customers;
  const run = "friday-20260926T201500Z-1a2b3c4d";
  const say = (
    phase: "before" | "during" | "after",
    imported: LiveReceipt | null,
    who: typeof omar | null,
    earlier = false,
  ) => {
    const view = phaseView(scene, "friday", phase, imported, { earlier });
    const shown = who ? customerCard(scene, view, phase, who.person_id) : null;
    return mapAnnouncement(view, shown, who ? who.person_id.replace("-", " ") : null);
  };

  it("reads the phase note, then the selected customer's line", () => {
    assert.equal(say("during", null, null), "");
    assert.equal(say("during", null, omar), `omar f: ${omar.story}`);
    assert.equal(say("before", null, omar), "omar f: Before the incident: Checkout working.");
    assert.equal(
      say("after", null, omar),
      "No live recovery receipt yet. omar f: After: Restaurant timeout. No live recovery is proven for this customer yet.",
    );
    assert.equal(
      say("after", null, null, true),
      "Your receipt is from an earlier run, so these customers stay affected.",
    );
    assert.equal(
      say("after", receipt("friday", true), maya),
      `Restored according to your live receipt. maya r, after, in the story: Unaffected throughout. Your live run: ${run}.`,
    );
  });
});

describe("the map's status line", () => {
  it("lists names as a sentence does", () => {
    assert.equal(nameList(["Maya"]), "Maya");
    assert.equal(nameList(["Maya", "Omar"]), "Maya and Omar");
    assert.equal(nameList(["Maya", "Omar", "Alex"]), "Maya, Omar and Alex");
  });

  it("groups customers by status and tone, in the scene's order", () => {
    const row = (person_id: string, status: string, affected: boolean, resolved = false) => ({
      person_id,
      status,
      affected,
      resolved,
    });
    assert.deepEqual(
      statusGroups([
        row("omar-f", "Restaurant timeout", true),
        row("alex-k", "Restaurant timeout", true),
        row("maya-r", "Order placed elsewhere", false),
      ]),
      [
        { personIds: ["omar-f", "alex-k"], status: "Restaurant timeout", tone: "fail" },
        { personIds: ["maya-r"], status: "Order placed elsewhere", tone: "neutral" },
      ],
    );
    assert.deepEqual(statusGroups([row("maya-r", "Checkout restored", true, true)]), [
      { personIds: ["maya-r"], status: "Checkout restored", tone: "proven" },
    ]);
  });
});
