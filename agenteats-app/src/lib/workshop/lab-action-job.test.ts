import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  forgetRequest,
  recallRequest,
  rememberRequest,
  requestKey,
  bindsRun,
  jobForRun,
  jobPollMs,
  mayStart,
  nextStall,
  STALL_LIMIT,
  RETRY_REASON,
  runBlock,
  runDisabled,
  sentJob,
  startStates,
} from "./lab-action-job";
import type { LiveRun } from "./live-run";

const REQUEST = "0f8a3c1e-0000-4000-8000-000000000001";
const RUN = "midweek-20261007T120000Z-0a1b2c3d";
const live = (state: LiveRun["state"]): LiveRun => ({
  lab: "midweek",
  run_id: state === "none" ? null : RUN,
  state,
  started_at: null,
  expires_at: null,
  deadline_verb: "finish",
  deadline_at: null,
  incident_established: state === "incident",
  recovered: null,
  observed_at: "2026-10-07T12:00:00+00:00",
});
const job = (fields: Record<string, unknown> = {}) => ({
  request_id: REQUEST,
  action: "loop-freeze",
  expected_run_id: null,
  status: "completed",
  message: "Command finished. Read the recorded result.",
  checkout: null,
  reason: null,
  started_at: "2026-10-07T12:00:00+00:00",
  finished_at: "2026-10-07T12:00:02+00:00",
  result: null,
  ...fields,
});

describe("running a relay action", () => {
  it("binds the live run only for live actions, as the relay requires", () => {
    assert.equal(bindsRun("live-recycle"), true);
    assert.equal(bindsRun("loop-freeze"), false);
    assert.equal(bindsRun("lint"), false);
  });

  it("starts each live action only from the states the relay accepts", () => {
    assert.deepEqual(startStates("live-start"), ["none", "stopped", "finished"]);
    assert.deepEqual(startStates("live-configure"), ["incident"]);
    assert.deepEqual(startStates("loop-capture"), ["incident"]);
    assert.equal(startStates("loop-freeze"), null);
  });

  it("says why an action cannot start from the run as read", () => {
    assert.equal(runBlock("live-recycle", live("incident")), null);
    assert.equal(
      runBlock("live-recycle", live("started")),
      "Start the incident in 1 Customer impact first.",
    );
    // While Start incident runs, its record has no outcome yet: the step waits, not repeats.
    const starting = (outcome: "established" | "not_established" | null) =>
      ({ ...live("started"), start: { outcome } }) as unknown as LiveRun;
    assert.equal(
      runBlock("live-recycle", starting(null)),
      "The incident is still starting: this opens once Start incident verifies it.",
    );
    assert.equal(
      runBlock("live-recycle", starting("not_established")),
      "Start the incident in 1 Customer impact first.",
    );
    assert.equal(
      runBlock("live-recycle", live("none")),
      "Start traffic, then the incident, in 1 Customer impact first.",
    );
    assert.equal(runBlock("live-inject-eta", live("incident")), "This run's incident has started.");
    assert.equal(
      runBlock("live-finish", live("expired")),
      "This run's services expired. Reset the run first.",
    );
    assert.equal(runBlock("live-stop", live("none")), "No live run to reset.");
    // A finished or stopped run never claims a missing incident: it is over, and Start traffic
    // begins the next one.
    for (const state of ["finished", "stopped"] as const) {
      for (const action of ["live-finish", "live-recycle", "live-checkout"])
        assert.equal(
          runBlock(action, live(state)),
          `This run is ${state}. Start traffic in 1 Customer impact for a new run.`,
          `${action} on a ${state} run`,
        );
      assert.equal(runBlock("live-stop", live(state)), "This run's services have already stopped.");
      assert.equal(runBlock("live-start", live(state)), null);
    }
    assert.equal(runBlock("loop-freeze", null), null);
    assert.equal(runBlock("live-recycle", null), "Reading your live run…");
  });

  it("accepts only the job this request asked for", () => {
    assert.equal(
      sentJob({ state: "ok", value: job() }, REQUEST, "loop-freeze").job?.status,
      "completed",
    );
    const other = sentJob(
      { state: "ok", value: job({ action: "loop-capture" }) },
      REQUEST,
      "loop-freeze",
    );
    assert.equal(other.job, null);
    assert.equal(other.rejected, false, "an unverifiable answer keeps the request to retry");
  });

  it("forgets a request the relay refused, and keeps one whose answer was lost", () => {
    assert.equal(
      sentJob(
        { state: "unavailable", reason: "Another command for this lab is running", status: 409 },
        REQUEST,
        "loop-freeze",
      ).rejected,
      true,
    );
    assert.equal(
      sentJob(
        { state: "unavailable", reason: "The workshop service could not be reached." },
        REQUEST,
        "loop-freeze",
      ).rejected,
      false,
    );
  });

  it("starts a press only when nothing runs and no retry waits", () => {
    assert.equal(mayStart({ running: false, retryPending: false }), true);
    assert.equal(mayStart({ running: true, retryPending: false }), false);
    assert.equal(mayStart({ running: false, retryPending: true }), false);
  });

  it("disables a card's run button while it runs, is blocked or a retry waits", () => {
    const idle = { reason: null, running: false, retryPending: false };
    assert.equal(runDisabled(idle), false);
    assert.equal(runDisabled({ ...idle, reason: "Start traffic first." }), true);
    assert.equal(runDisabled({ ...idle, running: true }), true);
    assert.equal(runDisabled({ ...idle, retryPending: true }), true);
  });

  it("gives a lost answer its own reason, so Retry is the only way on", () => {
    assert.match(RETRY_REASON, /Select Retry same request below/);
    assert.match(RETRY_REASON, /never runs twice/);
  });
});

describe("a job from another run", () => {
  const OTHER = "midweek-20261007T130000Z-ffffffff";
  it("is not shown for a live action once the run has changed", () => {
    const old = job({ action: "live-recycle", expected_run_id: RUN });
    assert.equal(jobForRun("live-recycle", old, OTHER), null);
    assert.equal(jobForRun("live-recycle", old, null), null);
    assert.equal(jobForRun("live-recycle", old, RUN), old);
  });

  it("is kept for an action that does not bind a run", () => {
    const freeze = job({ expected_run_id: null });
    assert.equal(jobForRun("loop-freeze", freeze, OTHER), freeze);
    assert.equal(jobForRun("loop-freeze", null, OTHER), null);
  });
});

describe("a job whose status cannot be read", () => {
  it("counts consecutive unreadable views and resets on an answer", () => {
    const ok = { state: "ok", job: {} } as unknown as Parameters<typeof nextStall>[1];
    let count = 0;
    for (let i = 0; i < STALL_LIMIT; i += 1) count = nextStall(count, { state: "unavailable" });
    assert.equal(count, STALL_LIMIT);
    assert.equal(nextStall(count, { state: "reading" }), STALL_LIMIT);
    assert.equal(nextStall(count, ok), 0);
  });
});

describe("a running request kept across a reload", () => {
  function fakeStorage() {
    const items = new Map<string, string>();
    return {
      getItem: (key: string) => items.get(key) ?? null,
      setItem: (key: string, value: string) => void items.set(key, value),
      removeItem: (key: string) => void items.delete(key),
      items,
    };
  }
  const request = { id: "1ab2fddf-ee04-4381-b902-b6156e435faa", run: "midweek-run", params: {} };

  it("is recalled for the same lab and action, and no other", () => {
    const storage = fakeStorage();
    rememberRequest(storage, "midweek", "live-finish", request);
    assert.deepEqual(recallRequest(storage, "midweek", "live-finish"), request);
    assert.equal(recallRequest(storage, "midweek", "live-recycle"), null);
    assert.equal(recallRequest(storage, "friday", "live-finish"), null);
  });

  it("is forgotten once it settles, and unreadable storage recalls nothing", () => {
    const storage = fakeStorage();
    rememberRequest(storage, "midweek", "live-finish", request);
    forgetRequest(storage, "midweek", "live-finish");
    assert.equal(recallRequest(storage, "midweek", "live-finish"), null);
    storage.setItem(requestKey("midweek", "live-finish"), "{not json");
    assert.equal(recallRequest(storage, "midweek", "live-finish"), null);
    const broken = {
      getItem: () => {
        throw new Error("storage disabled");
      },
      setItem: () => {
        throw new Error("storage disabled");
      },
      removeItem: () => {
        throw new Error("storage disabled");
      },
    };
    rememberRequest(broken, "midweek", "live-finish", request);
    assert.equal(recallRequest(broken, "midweek", "live-finish"), null);
  });
});

describe("jobPollMs", () => {
  it("reads a job every 500 ms for its first 10 s, then every 2 s", () => {
    assert.equal(jobPollMs(0), 500);
    assert.equal(jobPollMs(9_999), 500);
    assert.equal(jobPollMs(10_000), 2_000);
    assert.equal(jobPollMs(120_000), 2_000);
  });
});
