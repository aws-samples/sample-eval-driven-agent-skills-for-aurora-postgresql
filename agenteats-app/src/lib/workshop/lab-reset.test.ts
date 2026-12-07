import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { LabJob } from "./lab-actions";
import type { JobView } from "./lab-action-job";
import {
  commandResetBlock,
  defaultChoice,
  resetButton,
  resetLab,
  runResetBlock,
  type ResetDeps,
} from "./lab-reset";
import type { LiveRun } from "./live-run";

const RUN = "friday-20261016T030000Z-0a1b2c3d";
const live = (state: LiveRun["state"]): LiveRun => ({
  lab: "friday",
  run_id: state === "none" ? null : RUN,
  state,
  started_at: null,
  expires_at: null,
  deadline_verb: "finish",
  deadline_at: null,
  incident_established: state === "incident",
  recovered: null,
  observed_at: "2026-10-16T03:00:00+00:00",
});

/** A host whose commands answer `status`, recording what was posted in order. */
function host(status: Record<string, LabJob["status"]>) {
  const posted: { action: string; run: string | null }[] = [];
  const job = (action: string, request: string): LabJob => ({
    request_id: request,
    action,
    expected_run_id: null,
    status: status[action] ?? "completed",
    message: `${action} message`,
    checkout: null,
    reason: status[action] === "refused" ? `${action} refused` : null,
    started_at: null,
    finished_at: null,
    result: null,
  });
  const deps: ResetDeps = {
    post: async (_lab, action, run, request) => {
      posted.push({ action, run });
      return { state: "ok", value: job(action, request) };
    },
    read: async (): Promise<JobView> => ({ state: "unavailable" }),
    wait: async () => {},
    now: () => 0,
  };
  return { posted, deps };
}

describe("Reset in the lab's title row", () => {
  it("opens on the run while one is live, and never on starting over", () => {
    assert.equal(defaultChoice(live("incident")), "run");
    assert.equal(defaultChoice(live("expired")), "run");
    // A finished lab's receipt, report and kits move with its files: that is always chosen.
    assert.equal(defaultChoice(live("finished")), null);
    assert.equal(defaultChoice(null), null);
  });

  it("names what its one button does", () => {
    assert.equal(resetButton("friday", null), "Choose one above");
    assert.equal(resetButton("friday", "run"), "Reset the run");
    assert.equal(resetButton("midweek", "lab"), "Start Midweek over");
    assert.equal(resetButton("superbowl", "lab"), "Start Sunday over");
  });

  it("offers Reset the run only for a run with workers", () => {
    assert.equal(runResetBlock(live("started")), null);
    assert.match(runResetBlock(live("stopped"))!, /No live run/);
    assert.match(runResetBlock(null)!, /Reading/);
  });

  it("waits for a customer command running on the lab, and names it", () => {
    assert.equal(commandResetBlock(null), null);
    assert.equal(commandResetBlock("inject"), "Waits for Start incident to finish.");
    assert.equal(commandResetBlock("start"), "Waits for Start traffic to finish.");
  });

  it("resets the run, bound to it, and keeps the files", async () => {
    const { posted, deps } = host({});
    assert.deepEqual(await resetLab("friday", "run", live("incident"), deps), { ok: true });
    assert.deepEqual(posted, [{ action: "live-stop", run: RUN }]);
  });

  it("stops fast track before it resets anything, and resets nothing when that fails", async () => {
    const order: string[] = [];
    const { posted, deps } = host({});
    const ok = await resetLab("friday", "run", live("incident"), {
      ...deps,
      stopFastTrack: async () => {
        order.push(`stop after ${posted.length} posts`);
        return true;
      },
    });
    assert.deepEqual(ok, { ok: true });
    assert.deepEqual(order, ["stop after 0 posts"]);
    const refused = host({});
    const outcome = await resetLab("friday", "lab", live("incident"), {
      ...refused.deps,
      stopFastTrack: async () => false,
    });
    assert.equal(outcome.ok, false);
    assert.match((outcome as { reason: string }).reason, /Fast track could not be stopped/);
    assert.deepEqual(refused.posted, [], "no reset was sent");
  });

  it("starts over in one press: the run first, then the files", async () => {
    const { posted, deps } = host({});
    assert.deepEqual(await resetLab("friday", "lab", live("incident"), deps), { ok: true });
    assert.deepEqual(
      posted.map((item) => item.action),
      ["live-stop", "start-over"],
    );
    const idle = host({});
    await resetLab("friday", "lab", live("finished"), idle.deps);
    assert.deepEqual(
      idle.posted.map((item) => item.action),
      ["start-over"],
      "no run to reset",
    );
  });

  it("archives nothing when the run could not be reset, and says why", async () => {
    const { posted, deps } = host({ "live-stop": "refused" });
    assert.deepEqual(await resetLab("friday", "lab", live("incident"), deps), {
      ok: false,
      reason: "live-stop refused",
    });
    assert.deepEqual(
      posted.map((item) => item.action),
      ["live-stop"],
    );
  });

  it("refuses to reset a run that has no workers", async () => {
    const { posted, deps } = host({});
    const outcome = await resetLab("friday", "run", live("stopped"), deps);
    assert.equal(outcome.ok, false);
    assert.deepEqual(posted, []);
  });
});
