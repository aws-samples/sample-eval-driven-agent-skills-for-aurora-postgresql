import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  comparisonBlock,
  comparisonFix,
  comparisonReady,
  jobsWake,
  liveRunAnnouncement,
  liveRunLine,
  liveRunWake,
  minutesLeft,
  parseLiveRun,
  type LiveRun,
  type LiveRunView,
} from "./live-run";

const RUN = "midweek-20260930T021550Z-0393b4bc";
const clock = (iso: string) => iso.slice(11, 16);

function status(overrides: Partial<LiveRun> = {}): LiveRun {
  return {
    lab: "midweek",
    run_id: RUN,
    state: "incident",
    started_at: "2026-09-30T02:15:50+00:00",
    expires_at: "2026-09-30T03:00:50+00:00",
    deadline_verb: "finish",
    deadline_at: "2026-09-30T02:59:00+00:00",
    incident_established: true,
    recovered: null,
    observed_at: "2026-09-30T02:33:00+00:00",
    ...overrides,
  };
}

const ok = (overrides: Partial<LiveRun> = {}): LiveRunView => ({
  state: "ok",
  status: status(overrides),
});

describe("the live run's status", () => {
  it("parses the backend's answer, microseconds included, and refuses another shape", () => {
    const answer = { ...status(), observed_at: "2026-09-30T02:33:00.123456+00:00" };
    assert.deepEqual(parseLiveRun(answer, "midweek"), answer);
    assert.equal(parseLiveRun({ ...answer, lab: "friday" }, "midweek"), null);
    assert.equal(
      parseLiveRun({ ...answer, run_id: "friday-20260930T021550Z-0393b4bc" }, "midweek"),
      null,
    );
    assert.equal(parseLiveRun({ ...answer, state: "running" }, "midweek"), null);
    assert.equal(parseLiveRun({ ...answer, secret: "x" }, "midweek"), null);
  });

  it("counts the minutes to the finish deadline on the server's clock, never below zero", () => {
    assert.equal(minutesLeft(status()), 26);
    assert.equal(minutesLeft(status({ observed_at: "2026-09-30T02:59:30+00:00" })), 0);
    assert.equal(minutesLeft(status({ deadline_at: null })), null);
  });

  it("offers the comparison only on a verified incident", () => {
    assert.equal(comparisonReady(ok()), true);
    for (const state of ["none", "unknown", "started", "stopped", "expired", "finished"] as const)
      assert.equal(comparisonReady(ok({ state })), false, state);
    assert.equal(comparisonReady({ state: "unavailable" }), false);
    assert.equal(comparisonReady({ state: "reading" }), false);
  });

  it("says why the comparison cannot start yet: the diagnosis first, then the incident", () => {
    const sentence = "pinned sessions use up the Proxy";
    assert.equal(comparisonBlock(ok(), sentence, "midweek"), null);
    assert.equal(comparisonBlock(ok(), " ", "midweek"), "Write your one-sentence diagnosis first.");
    assert.equal(
      comparisonBlock(ok({ state: "started" }), "", "midweek"),
      "Write your one-sentence diagnosis first.",
    );
    assert.equal(
      comparisonBlock(ok({ state: "started" }), sentence, "midweek"),
      "Starts once 1 Customer impact verifies the incident.",
    );
    for (const state of ["none", "unknown", "stopped", "expired", "finished"] as const)
      assert.equal(
        comparisonBlock(ok({ state }), sentence, "midweek"),
        "Needs a live run with a verified incident.",
        state,
      );
    assert.equal(
      comparisonBlock({ state: "unavailable" }, sentence, "friday"),
      "Your live run cannot be read. In Code Editor, run status friday.",
    );
    assert.equal(
      comparisonBlock({ state: "reading" }, sentence, "midweek"),
      "Reading your live run…",
    );
  });

  it("warns, and says what to run next, when there is no run", () => {
    const line = liveRunLine(status({ state: "none", run_id: null }), clock);
    assert.equal(line.tone, "warning");
    assert.equal(
      line.text,
      "No live run yet. To start one, in 1 Customer impact, select Start traffic, then Start incident.",
    );
  });

  it("names the run and the incident, and the finish deadline only in its last ten minutes", () => {
    const line = liveRunLine(status(), clock);
    assert.equal(line.tone, "done");
    assert.equal(
      line.text,
      "The live run from 02:15: incident verified.",
      "26 minutes left: no clause",
    );
    assert.equal(
      liveRunLine(status({ observed_at: "2026-09-30T02:49:00+00:00" }), clock).text,
      "The live run from 02:15: incident verified, run `finish` before 02:59 (10 min left).",
    );
    assert.equal(
      liveRunLine(status({ observed_at: "2026-09-30T02:48:59+00:00" }), clock).text,
      "The live run from 02:15: incident verified.",
      "a second over ten minutes says nothing yet",
    );
  });

  it("names the run by its start time, the ID only when no start time is known", () => {
    const line = (fields: Partial<LiveRun>) => liveRunLine(status(fields), clock).text;
    assert.doesNotMatch(line({}), /…/);
    assert.equal(line({ started_at: null }), "The live run …0393b4bc: incident verified.");
    assert.match(line({ state: "stopped" }), /^The live run from 02:15 is stopped\./);
    assert.match(line({ state: "expired" }), /^The live run from 02:15 has expired\./);
    assert.match(
      line({ state: "unknown" }),
      /^The live run from 02:15: its state cannot be read\./,
    );
  });

  it("warns while inject has not established the incident", () => {
    const line = liveRunLine(status({ state: "started", incident_established: false }), clock);
    assert.equal(line.tone, "warning");
    assert.match(line.text, /^The live run from 02:15 is waiting for Start incident/);
  });

  it("warns when the time to start finish has passed", () => {
    const line = liveRunLine(status({ observed_at: "2026-09-30T02:59:30+00:00" }), clock);
    assert.equal(line.tone, "warning");
    assert.match(line.text, /the latest start for `finish`, 02:59, has passed\./);
    assert.match(line.text, /select Reset the run, then start a new run\.$/);
  });

  it("warns that a stopped or expired run records no live run", () => {
    for (const state of ["stopped", "expired"] as const) {
      const line = liveRunLine(status({ state }), clock);
      assert.equal(line.tone, "warning", state);
      assert.match(line.text, /A comparison started now records no live run/, state);
      assert.match(
        line.text,
        state === "stopped" ? /select Start traffic/ : /select Reset the run/,
        state,
      );
    }
  });

  it("states a finished run's verdict in its own colour", () => {
    assert.deepEqual(liveRunLine(status({ state: "finished", recovered: true }), clock), {
      tone: "proven",
      text: "The live run from 02:15 finished: RECOVERED.",
      rich: true,
    });
    assert.equal(liveRunLine(status({ state: "finished", recovered: false }), clock).tone, "fail");
  });

  it("sends an unreadable run to inspect without blocking anything", () => {
    const line = liveRunLine(status({ state: "unknown" }), clock);
    assert.equal(line.tone, "warning");
    assert.match(line.text, /`live midweek inspect`/);
  });

  it("names Sunday's checkout as the verb that must run before the deadline", () => {
    const line = liveRunLine(
      status({
        lab: "superbowl",
        run_id: RUN.replace("midweek", "superbowl"),
        deadline_verb: "checkout",
        observed_at: "2026-09-30T02:53:00+00:00",
      }),
      clock,
    );
    assert.match(line.text, /run `checkout` before 02:59 \(6 min left\)\.$/);
  });

  it("says only what holds when the deadline is unknown", () => {
    assert.equal(
      liveRunLine(status({ deadline_at: null }), clock).text,
      "The live run from 02:15: incident verified.",
    );
  });

  it("announces the state and never the countdown", () => {
    assert.equal(
      liveRunAnnouncement(status(), clock),
      "The live run from 02:15: incident verified.",
    );
    assert.equal(
      liveRunAnnouncement(status({ observed_at: "2026-09-30T02:40:00+00:00" }), clock),
      liveRunAnnouncement(status(), clock),
    );
    assert.equal(
      liveRunAnnouncement(status({ state: "none", run_id: null }), clock),
      "No live run.",
    );
    assert.equal(
      liveRunAnnouncement(status({ state: "finished", recovered: false }), clock),
      "The live run from 02:15 finished: NOT PROVEN.",
    );
  });
});

describe("when the page rereads the live run", () => {
  const live = (state: "started" | "incident", established: boolean, run = "a") => ({
    live: { run_id: run, state, incident_established: established },
  });
  const wake = (
    observed: ReturnType<typeof live> | null,
    command: { action: string; since: string } | null = null,
  ) => liveRunWake(command, observed);

  it("rereads when the recorded results name a different run, state or incident", () => {
    const started = wake(live("started", false));
    assert.notEqual(wake(live("incident", true)), started, "an incident was verified");
    assert.notEqual(wake(live("started", false, "b")), started, "a new run began");
    assert.notEqual(wake(null), started, "the results were lost");
  });

  it("rereads when a customer command starts or ends", () => {
    const idle = wake(live("started", false));
    const running = wake(live("started", false), { action: "inject", since: "t" });
    assert.notEqual(running, idle);
  });

  it("does not reread when only unrelated results change", () => {
    assert.equal(wake(live("incident", true)), wake(live("incident", true)));
  });

  it("rereads when a fast track command is sent or settles, Finish included", () => {
    const observed = live("incident", true);
    const at = (jobs: Record<string, { status: string }>) =>
      liveRunWake(null, observed, jobsWake(jobs));
    const none = at({});
    const finishing = at({ finish: { status: "running" } });
    const finished = at({ finish: { status: "completed" } });
    assert.notEqual(finishing, none, "Finish was sent");
    assert.notEqual(finished, finishing, "Finish settled");
    assert.equal(at({ finish: { status: "completed" } }), finished, "an unchanged job is quiet");
  });

  it("names the same jobs in any order", () => {
    assert.equal(
      jobsWake({ a: { status: "running" }, b: { status: "completed" } }),
      jobsWake({ b: { status: "completed" }, a: { status: "running" } }),
    );
  });
});

describe("where to clear what holds Run live comparison back", () => {
  const sentence = "pinned sessions starve the checkout service";
  const at = (state: LiveRun["state"]) => ok({ state });
  it("names Customer impact for the live run, then Write skill for the rubric", () => {
    for (const state of ["none", "started", "stopped", "expired", "finished"] as const)
      assert.equal(comparisonFix(at(state), sentence, false), "impact", state);
    assert.equal(comparisonFix(at("incident"), sentence, false), "skill");
    assert.equal(comparisonFix(at("incident"), sentence, true), null);
    assert.equal(comparisonFix(at("incident"), sentence, null), null, "no freeze offered");
  });
  it("names no task for the diagnosis or a run it cannot read here", () => {
    assert.equal(comparisonFix(at("started"), "", false), null);
    assert.equal(comparisonFix({ state: "unavailable" }, sentence, false), null);
    assert.equal(comparisonFix({ state: "reading" }, sentence, false), null);
  });
});
