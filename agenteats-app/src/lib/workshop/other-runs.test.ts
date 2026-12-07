import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import type { LiveRun } from "./live-run";
import { endOtherRun, otherRunBlock, readOtherRuns, type OtherRun } from "./other-runs";

function live(lab: OtherRun["lab"], state: LiveRun["state"]): LiveRun {
  return {
    lab,
    run_id: state === "none" ? null : `${lab}-20261023T100000Z-0a1b2c3d`,
    state,
    started_at: null,
    expires_at: null,
    deadline_verb: "finish",
    deadline_at: null,
    incident_established: state === "incident",
    recovered: state === "finished" ? true : null,
    observed_at: "2026-10-23T10:05:00Z",
    start: null,
  } as LiveRun;
}

const other = (state: LiveRun["state"], comparing = false): OtherRun => ({
  lab: "midweek",
  live: live("midweek", state),
  activity: comparing ? "comparison" : "idle",
});

describe("another lab's run before Start traffic", () => {
  it("holds the start while it is live and unfinished, and says what ending it costs", () => {
    for (const state of ["started", "incident"] as const) {
      const block = otherRunBlock("friday", [other(state)]);
      assert.ok(block, state);
      assert.equal(block.lab, "midweek");
      assert.equal(block.reason, "Waits for your Midweek run to end.");
      assert.match(block.text, /^Your Midweek run is still live and not finished/);
      assert.match(block.text, /Ending it keeps your Midweek files/);
      assert.match(block.text, /To finish Midweek later, you start its incident again\.$/);
    }
  });

  it("asks to wait, never to end it, while that lab's comparison runs", () => {
    const block = otherRunBlock("superbowl", [other("incident", true)]);
    assert.equal(block?.reason, "Waits for your Midweek comparison to finish.");
    assert.match(block?.text ?? "", /Return to Midweek to follow its progress\.$/);
  });

  it("holds nothing for a finished, stopped, expired or absent run, or for the lab itself", () => {
    for (const state of ["finished", "stopped", "expired", "none", "unknown"] as const)
      assert.equal(otherRunBlock("friday", [other(state)]), null, state);
    assert.equal(otherRunBlock("midweek", [other("incident")]), null, "its own run");
    assert.equal(otherRunBlock("friday", []), null);
  });

  it("uses no middle dot or dash", () => {
    const text = `${otherRunBlock("friday", [other("started")])?.text}`;
    assert.doesNotMatch(text, /[\u00b7\u2013\u2014]/);
  });
});

const fixture = JSON.parse(
  readFileSync(new URL("../../../../backend/tests/fast-track-view.json", import.meta.url), "utf8"),
).complete;

function fridayRead(lane: LiveRun, host: unknown, agents: unknown = [], comparisons: unknown = []) {
  const posted: unknown[] = [];
  const fetchImpl: typeof fetch = async (input, init) => {
    const path = String(input);
    if (init?.method === "POST") {
      posted.push(JSON.parse(String(init.body)));
      return Response.json({ error: "Host declined the request." }, { status: 409 });
    }
    if (path.includes("midweek"))
      return Response.json(path.endsWith("/live") ? live("midweek", "none") : []);
    if (path.endsWith("/live")) return Response.json(lane);
    if (path.endsWith("/fast-track")) return Response.json(host);
    if (path.includes("/fast-track/lab/")) return Response.json(agents);
    return Response.json(comparisons);
  };
  return { posted, options: { fetchImpl } };
}

describe("protect work across labs", () => {
  for (const phase of ["setup", "finish"]) {
    it(`protects the full Friday host job during ${phase} even while its agent is idle`, async () => {
      const state = phase === "setup" ? "none" : "incident";
      const { options } = fridayRead(live("friday", state), {
        job: { ...fixture, phase, status: "running" },
      });
      const block = otherRunBlock("superbowl", await readOtherRuns("superbowl", options));
      assert.equal(block?.activity, "fast-track");
      assert.match(block.text, /Return to Friday/);
    });
  }

  it("protects an agent still running after the host job ended", async () => {
    const { options } = fridayRead(live("friday", "incident"), { job: null }, [
      {
        id: fixture.id,
        status: "RUNNING",
        started_at: fixture.started_at,
        lane_run_id: null,
      },
    ]);
    assert.equal(
      otherRunBlock("superbowl", await readOtherRuns("superbowl", options))?.activity,
      "fast-track",
    );
  });

  it("never treats an unreadable or misidentified activity record as permission to end", async () => {
    const before = otherRunBlock("superbowl", [
      { lab: "friday", live: live("friday", "incident"), activity: "idle" },
    ])!;
    for (const [host, agents, comparisons] of [
      [{ error: "unavailable" }, [], []],
      [{ job: { ...fixture, lab: "superbowl" } }, [], []],
      [{ job: null }, [null], []],
      [{ job: null }, [], [{ status: "UNKNOWN" }]],
    ]) {
      const { options, posted } = fridayRead(before.live!, host, agents, comparisons);
      const block = otherRunBlock("superbowl", await readOtherRuns("superbowl", options));
      assert.equal(block?.activity, "unknown");
      assert.equal((await endOtherRun(before, options)).ok, false);
      assert.deepEqual(posted, []);
    }
  });

  it("rechecks a stale End button, binds a permitted stop to its original run and requires host protection", async () => {
    const lane = live("friday", "incident");
    const before = otherRunBlock("superbowl", [{ lab: "friday", live: lane, activity: "idle" }])!;
    const changed = { ...lane, run_id: "friday-20261023T111111Z-0a1b2c3d" };
    for (const sample of [
      fridayRead(lane, { job: { ...fixture, status: "running" } }),
      fridayRead(changed, { job: null }),
      fridayRead(live("friday", "finished"), { job: null }),
    ]) {
      assert.equal((await endOtherRun(before, sample.options)).ok, false);
      assert.deepEqual(sample.posted, []);
    }
    const idle = fridayRead(lane, { job: null });
    await endOtherRun(before, idle.options);
    assert.equal(idle.posted.length, 1);
    assert.deepEqual(idle.posted[0], {
      action: "live-stop",
      expected_run_id: lane.run_id,
      request_id: (idle.posted[0] as { request_id: string }).request_id,
      params: {},
      require_idle: true,
    });
  });
});
