import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { CustomerCheckout, CustomerIncident } from "./customer-incident.ts";
import type { LiveReceipt } from "./live-receipt.ts";
import type { LiveRun, LiveRunView } from "./live-run.ts";
import { customerCard, customerDetail } from "./map-phases.ts";
import {
  observedHeadline,
  observedView,
  rememberSymptom,
  symptomSeen,
  type RunEvidence,
} from "./map-observed.ts";
import { pulsePhase } from "./customer-pulse.ts";
import { WEEK, type WeekId } from "./week.ts";

const RUN = (lab: WeekId) => `${lab}-20261005T120000Z-12345678`;
const scene = (lab: WeekId) => WEEK.find((item) => item.id === lab)!.map_scene;
const LEAD: Record<WeekId, string> = { midweek: "maya-r", friday: "omar-f", superbowl: "alex-k" };

function status(lab: WeekId, state: LiveRun["state"], established: boolean): LiveRun {
  return {
    lab,
    run_id: RUN(lab),
    state,
    started_at: "2026-10-05T12:00:00+00:00",
    expires_at: "2026-10-05T12:45:00+00:00",
    deadline_verb: "finish",
    deadline_at: "2026-10-05T12:43:30+00:00",
    incident_established: established,
    recovered: null,
    observed_at: "2026-10-05T12:05:00+00:00",
  };
}

function probe(lab: WeekId, phase: "before" | "during", failed: boolean): CustomerCheckout {
  const sunday = lab === "superbowl";
  return {
    run_id: RUN(lab),
    order_id: `${RUN(lab)}-manual-abcdef12`,
    participant_attempt: true,
    outcome: failed && !sunday ? "ERROR" : "COMMITTED",
    database_rows: failed && !sunday ? 0 : 1,
    kitchen_tickets: sunday ? (failed ? 0 : 1) : null,
    observed_at: "2026-10-05T12:04:00+00:00",
    sqlstate: failed && !sunday ? "57014" : null,
    incident_phase: phase,
  };
}

function incident(lab: WeekId, run: LiveRun, attempts: CustomerCheckout[]): CustomerIncident {
  return {
    lab,
    live: run,
    checkout: attempts.at(-1) ?? null,
    attempts,
    controls_enabled: true,
    job: null,
  };
}

function receipt(lab: WeekId, recovered: boolean): LiveReceipt {
  return {
    schema_version: "live-receipt-v1",
    evidence_kind: "participant_live_aurora",
    scenario: lab,
    run_id: RUN(lab),
    source_revision: "a".repeat(40),
    started_at: "2026-10-05T12:00:00Z",
    finished_at: "2026-10-05T12:31:07Z",
    mechanical: {
      passed: recovered,
      checks: [{ id: "reconciled", passed: recovered, detail: "" }],
    },
    participant_gate: { sha256: "b".repeat(64), passed: true, unchanged: true, error: null },
    authorizations: [],
    recovered,
    scope: "Fixture.",
  } as LiveReceipt;
}

function evidence(
  lab: WeekId,
  run: LiveRun | null,
  attempts: CustomerCheckout[] | null,
  imported: LiveReceipt | null = null,
): RunEvidence {
  const live: LiveRunView = run ? { state: "ok", status: run } : { state: "unavailable" };
  return {
    live,
    incident: run && attempts ? incident(lab, run, attempts) : null,
    receipt: imported,
  };
}

const states = (lab: WeekId, e: RunEvidence) =>
  Object.fromEntries(
    observedView(scene(lab), lab, e).customers.map((c) => [c.person_id, c.observed]),
  );
const labels = (lab: WeekId, e: RunEvidence) =>
  Object.fromEntries(
    observedView(scene(lab), lab, e).customers.map((c) => [c.person_id, c.status]),
  );

describe("the map's live view shows only what the current run observed", () => {
  for (const lab of ["midweek", "friday", "superbowl"] as const) {
    const people = scene(lab).customers.map((customer) => customer.person_id);
    const all = (state: string) => Object.fromEntries(people.map((p) => [p, state]));

    it(`${lab}: nothing is observed with no run, an unreadable run or a new run`, () => {
      assert.deepEqual(states(lab, evidence(lab, null, null)), all("not-checked"));
      assert.deepEqual(
        states(lab, evidence(lab, status(lab, "none", false), [])),
        all("not-checked"),
      );
      assert.deepEqual(
        states(lab, evidence(lab, status(lab, "started", false), [])),
        all("not-checked"),
      );
      for (const customer of observedView(scene(lab), lab, evidence(lab, null, null)).customers) {
        assert.equal(customer.status, "Not checked");
        assert.equal(customer.affected, false);
        assert.equal(customer.resolved, false);
      }
    });

    it(`${lab}: a healthy order checks only its own customer, in the scenario's words`, () => {
      const run = status(lab, "started", false);
      const seen = states(lab, evidence(lab, run, [probe(lab, "before", false)]));
      for (const person of people)
        assert.equal(seen[person], person === LEAD[lab] ? "healthy" : "not-checked", person);
      const before = scene(lab).phases.before.find((row) => row.person_id === LEAD[lab])!;
      assert.equal(
        labels(lab, evidence(lab, run, [probe(lab, "before", false)]))[LEAD[lab]],
        before.status,
      );
    });

    it(`${lab}: a verified incident alone shows no failure`, () => {
      const run = status(lab, "incident", true);
      assert.deepEqual(
        states(lab, evidence(lab, run, [probe(lab, "before", false)])),
        states(lab, evidence(lab, status(lab, "started", false), [probe(lab, "before", false)])),
      );
      assert.ok(
        Object.values(states(lab, evidence(lab, run, []))).every((s) => s === "not-checked"),
      );
    });

    it(`${lab}: the failing tagged order fails exactly the affected customers`, () => {
      const run = status(lab, "incident", true);
      const attempts = [probe(lab, "before", false), probe(lab, "during", true)];
      const seen = states(lab, evidence(lab, run, attempts));
      const said = labels(lab, evidence(lab, run, attempts));
      for (const row of scene(lab).phases.during) {
        if (row.affected) {
          assert.equal(seen[row.person_id], "failed", row.person_id);
          assert.equal(said[row.person_id], row.status);
        } else {
          assert.notEqual(seen[row.person_id], "failed", row.person_id);
        }
      }
    });

    it(`${lab}: a failing order from another run or a stopped run shows nothing`, () => {
      const stale = status(lab, "incident", true);
      const other = { ...stale, run_id: RUN(lab).replace("12345678", "87654321") };
      const attempts = [probe(lab, "during", true)];
      const mixed: RunEvidence = {
        live: { state: "ok", status: other },
        incident: incident(lab, stale, attempts),
        receipt: null,
      };
      assert.deepEqual(states(lab, mixed), all("not-checked"));
      const stopped = status(lab, "stopped", false);
      assert.deepEqual(states(lab, evidence(lab, stopped, attempts)), all("not-checked"));
    });

    it(`${lab}: recovered needs this run's own RECOVERED receipt`, () => {
      const run = status(lab, "incident", true);
      const attempts = [probe(lab, "during", true)];
      for (const imported of [null, receipt(lab, false)])
        assert.ok(
          Object.values(states(lab, evidence(lab, run, attempts, imported))).every(
            (s) => s !== "recovered",
          ),
        );
      const view = observedView(scene(lab), lab, evidence(lab, run, attempts, receipt(lab, true)));
      for (const row of scene(lab).phases.during)
        assert.equal(
          view.customers.find((c) => c.person_id === row.person_id)!.observed === "recovered",
          row.affected,
        );
      assert.equal(view.restoredBy, RUN(lab));
    });
  }

  it("a failing order is no symptom while the run does not hold an established incident", () => {
    for (const lab of ["midweek", "friday", "superbowl"] as const) {
      const run = status(lab, "started", false);
      const seen = states(lab, evidence(lab, run, [probe(lab, "during", true)]));
      assert.ok(
        Object.values(seen).every((s) => s !== "failed"),
        lab,
      );
    }
  });

  it("midweek and friday: an order that commits during the incident is not the symptom", () => {
    for (const lab of ["midweek", "friday"] as const) {
      const run = status(lab, "incident", true);
      const committed = probe(lab, "during", false);
      assert.ok(
        Object.values(states(lab, evidence(lab, run, [committed]))).every((s) => s !== "failed"),
        lab,
      );
    }
  });

  it("superbowl: a confirmation with a ticket is not the symptom", () => {
    const run = status("superbowl", "incident", true);
    const ticketed = { ...probe("superbowl", "during", false) };
    assert.ok(
      Object.values(states("superbowl", evidence("superbowl", run, [ticketed]))).every(
        (s) => s !== "failed",
      ),
    );
  });

  it("friday: the checkout at another restaurant is never reported failed", () => {
    const run = status("friday", "incident", true);
    const seen = states("friday", evidence("friday", run, [probe("friday", "during", true)]));
    assert.deepEqual(seen, { "omar-f": "failed", "alex-k": "failed", "maya-r": "not-checked" });
  });

  it("says in words why a receipt is not used", () => {
    const run = status("midweek", "started", false);
    const base = evidence("midweek", run, []);
    const earlier = observedView(scene("midweek"), "midweek", base, { earlier: true });
    assert.match(earlier.note!, /earlier run/);
    const unconfirmed = observedView(scene("midweek"), "midweek", base, {
      unconfirmed: RUN("midweek"),
    });
    assert.match(unconfirmed.note!, /not confirmed as your current run/);
  });

  it("details, cards and pulse say Your run and stay quiet for unchecked customers", () => {
    const lab = "friday";
    const run = status(lab, "incident", true);
    const view = observedView(scene(lab), lab, evidence(lab, run, [probe(lab, "during", true)]));
    const omar = scene(lab).customers[0];
    assert.equal(
      customerDetail(view, "live", "omar-f", omar.story),
      "Your run: Restaurant timeout.",
    );
    assert.match(customerDetail(view, "live", "maya-r", "x"), /^Your run: Not checked\./);
    assert.equal(
      customerCard(scene(lab), view, "live", "omar-f")!.scene,
      "Your run: Restaurant timeout.",
    );
    assert.equal(pulsePhase("live", view, "omar-f"), "during");
    assert.equal(pulsePhase("live", view, "maya-r"), null);
  });
});

describe("Customer impact's heading", () => {
  const headline = (lab: WeekId, given: RunEvidence) =>
    observedHeadline(scene(lab), lab, given, LEAD[lab]);
  it("says what the current run observed of the lead customer, never the scenario's headline", () => {
    const started = status("midweek", "started", false);
    assert.equal(headline("midweek", evidence("midweek", null, null)), "Not checked yet");
    assert.equal(headline("midweek", evidence("midweek", started, [])), "Not checked yet");
    const healthy = evidence("midweek", started, [probe("midweek", "before", false)]);
    assert.notEqual(headline("midweek", healthy), "Not checked yet");
    assert.doesNotMatch(
      headline("midweek", healthy),
      /fail/i,
      "a healthy order never reads failed",
    );
    const failing = evidence("midweek", status("midweek", "incident", true), [
      probe("midweek", "before", false),
      probe("midweek", "during", true),
    ]);
    assert.match(headline("midweek", failing), /fail/i);
  });
  it("forgets the run once it is reset", () => {
    const stopped = status("midweek", "stopped", true);
    const old = evidence("midweek", stopped, [probe("midweek", "during", true)]);
    assert.equal(headline("midweek", old), "Not checked yet");
  });
});

describe("symptomSeen keeps the failure the run showed after a repair order commits", () => {
  for (const lab of ["midweek", "friday", "superbowl"] as const) {
    it(`${lab}: true from the failed order on, through the order after the repair`, () => {
      const run = status(lab, "incident", true);
      const before = probe(lab, "before", false);
      const failed = probe(lab, "during", true);
      const repaired = probe(lab, "during", false);
      assert.equal(symptomSeen(lab, evidence(lab, run, [before])), false, "healthy only");
      assert.equal(symptomSeen(lab, evidence(lab, run, [before, failed])), true, "failing");
      const after = evidence(lab, run, [before, failed, repaired]);
      assert.equal(symptomSeen(lab, after), true, "after the repair order");
      assert.notEqual(states(lab, after)[LEAD[lab]], "failed", "the lead customer reads current");
      assert.equal(symptomSeen(lab, evidence(lab, null, null)), false, "no run read");
      const other = { ...incident(lab, run, [before, failed]), live: { ...run, run_id: "x" } };
      assert.equal(symptomSeen(lab, { ...after, incident: other }), false, "another run's orders");
    });
  }
});

describe("rememberSymptom outlasts the 12 orders the page reads", () => {
  for (const lab of ["midweek", "friday", "superbowl"] as const) {
    it(`${lab}: holds the failure after more than 12 later orders, and drops it on a new run`, () => {
      const run = status(lab, "incident", true);
      const before = probe(lab, "before", false);
      const failed = probe(lab, "during", true);
      const first = rememberSymptom(
        { run: null, seen: false },
        lab,
        evidence(lab, run, [before, failed]),
      );
      assert.deepEqual(first, { run: run.run_id, seen: true });
      const later = Array.from({ length: 12 }, () => probe(lab, "during", false));
      const pushedOut = evidence(lab, run, later);
      assert.equal(symptomSeen(lab, pushedOut), false, "the list no longer holds the failure");
      assert.equal(rememberSymptom(first, lab, pushedOut).seen, true, "the memory does");
      const next = { ...status(lab, "started", false), run_id: `${lab}-20261006T120000Z-aaaaaaaa` };
      assert.equal(rememberSymptom(first, lab, evidence(lab, next, [])).seen, false, "new run");
      assert.equal(rememberSymptom(first, lab, evidence(lab, null, null)).seen, false, "no run");
    });
  }
});
