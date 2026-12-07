import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { LiveRun } from "./live-run.ts";
import { runClock, WARN_MINUTES } from "./run-clock.ts";

const START = Date.parse("2026-10-12T14:00:00Z");
const minutes = (n: number) => START + n * 60_000;
const iso = (n: number) => new Date(minutes(n)).toISOString();
const time = (instant: number) => new Date(instant).toISOString().slice(11, 16);

function run(state: LiveRun["state"], overrides: Partial<LiveRun> = {}): LiveRun {
  return {
    lab: "midweek",
    run_id: "midweek-20261012T140000Z-0123abcd",
    state,
    started_at: iso(0),
    expires_at: iso(45),
    deadline_verb: "finish",
    deadline_at: new Date(minutes(45) - 150_000).toISOString(),
    incident_established: state === "incident",
    recovered: null,
    observed_at: iso(0),
    ...overrides,
  };
}

describe("runClock", () => {
  it("says nothing while more than ten minutes are left", () => {
    assert.equal(runClock(run("incident"), minutes(10), time), null, "32 minutes left");
    const deadline = minutes(45) - 150_000;
    assert.equal(runClock(run("started"), deadline - WARN_MINUTES * 60_000 - 1, time), null);
  });

  it("warns, once, in the last ten minutes", () => {
    const deadline = minutes(45) - 150_000;
    const clock = runClock(run("started"), deadline - WARN_MINUTES * 60_000, time);
    assert.equal(clock?.tone, "warn");
    assert.equal(
      clock?.text,
      "Start Finish and reconcile by 14:42, 10 min from now. After that, this run can't finish.",
    );
    assert.equal(
      clock?.announce,
      "Start Finish and reconcile by 14:42, within 10 minutes. After that, this run can't finish.",
    );
    assert.equal(
      runClock(run("started"), deadline - 30_000, time)?.text,
      "Start Finish and reconcile now: after 14:42, this run can't finish.",
    );
  });

  it("names Sunday's checkout, which must start before finish", () => {
    const sunday = run("incident", {
      lab: "superbowl",
      run_id: "superbowl-20261012T140000Z-0123abcd",
      deadline_verb: "checkout",
      deadline_at: new Date(minutes(45) - 242_000).toISOString(),
    });
    assert.equal(runClock(sunday, minutes(5), time), null, "35 minutes left");
    assert.equal(
      runClock(sunday, minutes(35), time)?.text,
      "Start Try order again in 5 Operate by 14:40, 5 min from now. After that, this run can't finish.",
    );
  });

  it("says when the deadline has passed and what to do", () => {
    const clock = runClock(run("incident"), minutes(44), time);
    assert.equal(clock?.tone, "fail");
    assert.equal(
      clock?.text,
      "Too late for Finish and reconcile on this run: its latest start was 14:42. Reset the run, then start a new run.",
    );
  });

  it("says the services stopped, from the run's state or the clock", () => {
    const stopped = "This run's services stopped at 14:45. Reset the run, then start a new run.";
    assert.equal(runClock(run("expired"), minutes(46), time)?.text, stopped);
    assert.equal(runClock(run("incident"), minutes(45), time)?.text, stopped);
    assert.equal(runClock(run("incident"), minutes(45), time)?.tone, "fail");
  });

  it("says nothing once the page holds this run's receipt, before the run poll catches up", () => {
    const status = run("incident");
    const deadline = minutes(45) - 150_000;
    assert.equal(runClock(status, deadline - 60_000, time)?.tone, "warn", "the poll still says live");
    assert.equal(
      runClock(status, deadline - 60_000, time, { receiptRun: status.run_id }),
      null,
      "RECOVERED or not, a receipt ends the run",
    );
    assert.equal(
      runClock(status, minutes(44), time, { receiptRun: status.run_id }),
      null,
      "no too-late line for a finished run",
    );
    assert.equal(
      runClock(status, deadline - 60_000, time, { receiptRun: "midweek-20261012T130000Z-4567cdef" })
        ?.tone,
      "warn",
      "another run's receipt does not end this one",
    );
  });

  it("does not count down on a run that cannot go on", () => {
    const status = run("started");
    const deadline = minutes(45) - 150_000;
    for (const now of [minutes(5), deadline - 60_000, minutes(44)])
      assert.equal(runClock(status, now, time, { cannotGoOn: true }), null, String(now));
    assert.equal(
      runClock(run("expired"), minutes(46), time, { cannotGoOn: true })?.tone,
      "fail",
      "the services stopping is still said",
    );
  });

  it("times nothing without a running run or its recorded start", () => {
    for (const state of ["none", "unknown", "stopped", "finished"] as const) {
      assert.equal(runClock(run(state), minutes(10), time), null, state);
    }
    assert.equal(
      runClock(run("incident", { expires_at: null, deadline_at: null }), minutes(10), time),
      null,
    );
  });
});
