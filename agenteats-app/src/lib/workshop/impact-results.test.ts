import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { NOT_RECORDED, RUNNING_LINE } from "./action-results";
import { impactResult, START_AGAIN, type ImpactJob } from "./impact-results";
import type { CustomerCheckout, JournalRecord } from "./lab-actions";
import { cardById, commandArgv } from "./lab-cards";

const RUN = "midweek-20261007T120000Z-0a1b2c3d";
const order = (fields: Partial<CustomerCheckout>): CustomerCheckout => ({
  run_id: RUN,
  order_id: `${RUN}-probe-0000000a`,
  participant_attempt: true,
  outcome: "COMMITTED",
  database_rows: 1,
  kitchen_tickets: null,
  observed_at: "2026-10-07T12:00:30+00:00",
  sqlstate: null,
  incident_phase: "before",
  ...fields,
});
const journal = (id: string, startedAt: string): JournalRecord => ({
  name: `20261007T120000000001Z-${"a".repeat(12)}.json`,
  request_id: null,
  argv: commandArgv(cardById("midweek", id)),
  locked: true,
  started_at: startedAt,
  finished_at: new Date(Date.parse(startedAt) + 60_000).toISOString(),
  exit_code: 0,
  outcome: "done",
  stop: null,
  policy_refusal: null,
  summary: {},
  files: [],
  files_omitted: 0,
  policy: [],
  run_id: RUN,
});
const job = (fields: Partial<ImpactJob>): ImpactJob => ({
  request_id: "00000000-0000-4000-8000-000000000000",
  action: "start",
  expected_run_id: null,
  status: "completed",
  message: "done",
  checkout: null,
  reason: null,
  started_at: null,
  finished_at: null,
  result: null,
  ...fields,
});
const base = {
  lab: "midweek" as const,
  journal: [],
  job: null,
  order: null,
  current: -1,
  runId: RUN,
};

describe("each Customer impact card's one result line", () => {
  it("shows no record of another run, and none with no run", () => {
    const old = journal("start-traffic", "2026-10-07T12:00:00+00:00");
    const fresh = "midweek-20261007T140000Z-0a1b2c3d";
    assert.equal(impactResult({ ...base, index: 0, journal: [old], runId: fresh }), null);
    assert.equal(impactResult({ ...base, index: 0, journal: [old], runId: null }), null);
    assert.notEqual(impactResult({ ...base, index: 0, journal: [old] }), null);
  });

  it("shows nothing for a command that has not run", () => {
    for (const index of [0, 1, 2, 3]) assert.equal(impactResult({ ...base, index }), null);
  });

  it("builds Start traffic and Start incident from their own journal records", () => {
    const traffic = impactResult({
      ...base,
      index: 0,
      journal: [journal("start-traffic", "2026-10-07T12:00:00+00:00")],
    });
    assert.equal(traffic!.text, cardById("midweek", "start-traffic").expected);
    const incident = impactResult({
      ...base,
      index: 2,
      journal: [journal("start-incident", "2026-10-07T12:01:00+00:00")],
    });
    assert.equal(incident!.text, cardById("midweek", "start-incident").expected);
  });

  it("keeps no next action on Start traffic once its run is over", () => {
    const started = [journal("start-traffic", "2026-10-07T12:00:00+00:00")];
    for (const runState of ["finished", "stopped"]) {
      const over = impactResult({ ...base, index: 0, journal: started, runState });
      assert.equal(over!.text, START_AGAIN);
      assert.doesNotMatch(over!.text, /next action/);
    }
    const live = impactResult({ ...base, index: 0, journal: started, runState: "started" });
    assert.equal(live!.text, cardById("midweek", "start-traffic").expected);
  });

  it("gives each order its own journal record, though both run one command", () => {
    const records = [
      journal("place-order", "2026-10-07T12:00:00+00:00"),
      journal("try-order-again", "2026-10-07T12:10:00+00:00"),
    ];
    const before = order({ observed_at: "2026-10-07T12:00:30+00:00" });
    const during = order({
      incident_phase: "during",
      outcome: "ERROR",
      database_rows: 0,
      sqlstate: "08006",
      observed_at: "2026-10-07T12:10:30+00:00",
    });
    const first = impactResult({ ...base, index: 1, journal: records, order: before });
    assert.equal(first!.text, cardById("midweek", "place-order").expected);
    const second = impactResult({ ...base, index: 3, journal: records, order: during });
    assert.equal(
      second!.text,
      "Symptom confirmed: Checkout failed (SQLSTATE 08006). 0 committed Aurora rows. Keep this run active.",
    );
    assert.equal(second!.tone, "fail", "a failed order is red");
  });

  it("gives a later order no record when the journal holds only the earlier order's", () => {
    const during = order({
      incident_phase: "during",
      outcome: "ERROR",
      database_rows: 0,
      sqlstate: "08006",
      observed_at: "2026-10-07T12:10:30+00:00",
    });
    const line = impactResult({
      ...base,
      index: 3,
      journal: [journal("place-order", "2026-10-07T12:00:00+00:00")],
      order: during,
    });
    assert.match(line!.text, /^Symptom confirmed: Checkout failed/);
    assert.equal(line!.tone, "fail");
  });

  it("falls back to the order's own record when the journal holds none", () => {
    const line = impactResult({ ...base, index: 3, order: order({ outcome: "ERROR" }) });
    assert.equal(line!.tone, "fail");
  });

  it("says a running command is running, on the card the job belongs to", () => {
    const running = job({ action: "checkout", status: "running" });
    const line = (index: number) => impactResult({ ...base, index, job: running, current: 3 });
    assert.equal(line(3)!.text, RUNNING_LINE);
    assert.equal(line(1), null, "the other checkout card is not running");
    assert.equal(impactResult({ ...base, index: 0, job: running, current: 3 }), null);
  });

  it("shows a refusal's own reason in red, and not recorded when a done order has no record", () => {
    const refused = job({ action: "inject", status: "refused", reason: "The run is stopped." });
    const line = impactResult({ ...base, index: 2, job: refused });
    assert.equal(line!.text, "The run is stopped.");
    assert.equal(line!.tone, "fail");
    const lost = impactResult({
      ...base,
      index: 1,
      journal: [journal("place-order", "2026-10-07T12:00:00+00:00")],
    });
    assert.equal(lost!.text, `Test order: ${NOT_RECORDED}.`);
  });
});
