import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  START_WORDS,
  WAITING_STAGE,
  startLine,
  startProgressSchema,
  startView,
  type StartProgress,
} from "./start-progress";
import { startClock, startSummary } from "./start-progress-text";
import { WEEK_IDS } from "./week";

const SHAPES = JSON.parse(
  readFileSync(
    new URL("../../../../experiments/scenarios/tests/start-progress-shapes.json", import.meta.url),
    "utf8",
  ),
) as Record<string, { stages: string[]; conditions: string[] }>;

const T = (seconds: number) => new Date(Date.UTC(2026, 9, 8, 10, 0, seconds)).toISOString();

function midweekWaiting(changes: Partial<StartProgress> = {}): StartProgress {
  return {
    stages: [
      {
        id: "healthy",
        started_at: T(0),
        finished_at: T(60),
        limit_seconds: 60,
        observed: { a_checkouts: 1210, a_committed: 1210, b_checkouts: 1198, b_committed: 1197 },
        conditions: [],
      },
      {
        id: "release",
        started_at: T(60),
        finished_at: T(70),
        limit_seconds: null,
        observed: { version: 1 },
        conditions: [],
      },
      {
        id: WAITING_STAGE,
        started_at: T(70),
        finished_at: null,
        limit_seconds: 240,
        observed: {},
        conditions: [
          { id: "duration", met: false, observed: { seconds: 45 } },
          { id: "pinning", met: null, observed: { samples: 0, pinned: null } },
          { id: "failures", met: false, observed: { checkouts: 30, failed: 12 } },
          { id: "test_order", met: true, observed: { outcome: "ERROR" } },
        ],
      },
    ],
    observed_at: T(115),
    outcome: null,
    ...changes,
  };
}

describe("Start incident progress", () => {
  it("words exactly the stages and conditions each lab's inject records", () => {
    for (const lab of WEEK_IDS) {
      const words = START_WORDS[lab];
      assert.deepEqual(
        words.stages.map(([id]) => id),
        SHAPES[lab].stages,
        `${lab} stages`,
      );
      assert.deepEqual(
        words.conditions.map(([id]) => id),
        SHAPES[lab].conditions,
        `${lab} conditions`,
      );
    }
  });

  it("gives each stage its own recorded times for the progress tracker, none before it began", () => {
    const view = startView("midweek", midweekWaiting());
    const { startedAt, finishedAt, limitSeconds } = view.stages[2];
    assert.deepEqual(
      { startedAt, finishedAt, limitSeconds },
      {
        startedAt: T(70),
        finishedAt: null,
        limitSeconds: 240,
      },
    );
    assert.notEqual(view.stages[0].finishedAt, null);
    const fresh = startView("superbowl", {
      stages: [],
      observed_at: null,
      outcome: null,
    }).stages[0];
    assert.deepEqual([fresh.startedAt, fresh.finishedAt, fresh.limitSeconds], [null, null, null]);
  });

  it("shows the finished stages with what they saw and what the wait still lacks", () => {
    const view = startView("midweek", midweekWaiting());
    assert.deepEqual(
      view.stages.map(({ id, state }) => [id, state]),
      [
        ["healthy", "done"],
        ["release", "done"],
        ["symptoms", "active"],
      ],
    );
    assert.equal(
      view.stages[0].detail,
      "Menu app service: 1,210 of 1,210 orders committed. Checkout service: 1,197 of 1,198.",
    );
    assert.deepEqual(
      view.conditions.map(({ id, state }) => [id, state]),
      [
        ["duration", "waiting"],
        ["pinning", "unchecked"],
        ["failures", "waiting"],
        ["test_order", "met"],
      ],
    );
    assert.equal(
      view.conditions[1].detail,
      "No CloudWatch sample yet; one arrives about every minute.",
    );
    assert.equal(view.conditions[2].detail, "12 of 30 failed since the application release.");
    const zero = midweekWaiting();
    zero.stages[2].conditions[1] = {
      id: "pinning",
      met: false,
      observed: { samples: 1, pinned: 0 },
    };
    assert.equal(startView("midweek", zero).conditions[1].detail, "1 sample, none pinned yet.");
    assert.deepEqual(view.waitingFor, [
      "The application release runs for a minute",
      "CloudWatch counts pinned RDS Proxy connections (held by one session, not shared)",
      "The checkout service's orders fail",
    ]);
    assert.deepEqual(view.active, { since: T(70), limitSeconds: 240 });
  });

  it("marks what never held as missed, and the stage where it stopped, when not established", () => {
    const record = midweekWaiting({ outcome: "not_established" });
    record.stages[2].finished_at = T(310);
    const view = startView("midweek", record);
    assert.equal(view.stages[2].state, "stopped");
    assert.deepEqual(
      view.conditions.map(({ state }) => state),
      ["missed", "missed", "missed", "met"],
    );
    assert.deepEqual(view.waitingFor, []);
    assert.equal(view.active, null);
  });

  it("names the stage still running before the wait, and the stages not reached", () => {
    const view = startView("friday", {
      stages: [
        {
          id: "healthy",
          started_at: T(0),
          finished_at: T(0),
          limit_seconds: 60,
          observed: {},
          conditions: [],
        },
        {
          id: "blocker",
          started_at: T(0),
          finished_at: null,
          limit_seconds: null,
          observed: {},
          conditions: [],
        },
      ],
      observed_at: T(0),
      outcome: null,
    });
    assert.deepEqual(
      view.stages.map(({ state }) => state),
      ["done", "active", "pending"],
    );
    assert.deepEqual(view.conditions, []);
    assert.deepEqual(view.active, { since: T(0), limitSeconds: null });
  });

  it("says which job held the row, or that none did", () => {
    const blocker = (observed: Record<string, string>) =>
      startView("friday", {
        stages: [
          {
            id: "healthy",
            started_at: T(0),
            finished_at: T(0),
            limit_seconds: 60,
            observed: {},
            conditions: [],
          },
          {
            id: "blocker",
            started_at: T(0),
            finished_at: T(5),
            limit_seconds: null,
            observed,
            conditions: [],
          },
        ],
        observed_at: T(5),
        outcome: null,
      }).stages[1].detail;
    assert.equal(
      blocker({ owner: "settlement", state: "HOLDING" }),
      "The payout job holds the row.",
    );
    assert.equal(blocker({ owner: "eta", state: "HOLDING" }), "The ETA recompute holds the row.");
    assert.equal(
      blocker({ owner: "settlement", state: "COMPLETED" }),
      "The payout job reached completed, so no lock formed.",
    );
  });

  it("accepts the backend's record and refuses one outside its shape", () => {
    assert.ok(startProgressSchema.safeParse(midweekWaiting()).success);
    const bad = midweekWaiting();
    bad.stages[0].id = "Healthy";
    assert.equal(startProgressSchema.safeParse(bad).success, false);
  });

  it("names the stage it is on, not the conditions its list shows, with one clock", () => {
    const view = startView("midweek", midweekWaiting());
    assert.equal(startSummary(view), "Now: wait for the incident's evidence.");
    assert.equal(startClock(view, Date.parse(T(130))), "1:00 of up to 4:00");
  });

  it("names the running stage before the wait, and how the record ended", () => {
    const blocker = startView("friday", {
      stages: [
        {
          id: "blocker",
          started_at: T(0),
          finished_at: null,
          limit_seconds: null,
          observed: {},
          conditions: [],
        },
      ],
      observed_at: T(0),
      outcome: null,
    });
    assert.equal(
      startSummary(blocker),
      "Now: start the weekly payout job, which holds Red Hook Wings' row in an open transaction.",
    );
    assert.equal(startClock(blocker, Date.parse(T(9))), "0:09 so far");
    const ended = midweekWaiting({ outcome: "not_established" });
    ended.stages[2].finished_at = T(310);
    assert.equal(
      startSummary(startView("midweek", ended)),
      "Not established in time. Missing: The application release runs for a minute; CloudWatch counts pinned RDS Proxy connections (held by one session, not shared); The checkout service's orders fail.",
    );
    assert.equal(startClock(startView("midweek", ended), Date.parse(T(320))), null);
    const done = midweekWaiting({ outcome: "established" });
    done.stages[2].finished_at = T(200);
    assert.equal(
      startSummary(startView("midweek", done)),
      "Incident verified: every condition held.",
    );
  });
});

describe("Friday's lock queue, in plain words", () => {
  it("names no single wait event: the first waiter waits on the transaction ID, the rest on the tuple", () => {
    const queue = new Map(START_WORDS.friday.conditions).get("lock_queue")!;
    assert.equal(queue.label, "Checkouts wait for the held row's lock for 30 seconds");
    assert.doesNotMatch(queue.label, /Lock:|Transactionid|Tuple/i);
  });
});

describe("Sunday's horizon holder, in plain words", () => {
  it("never says '0 as old or older', and claims nothing the run did not count", async () => {
    const { START_WORDS } = await import("./start-progress.ts");
    const holder = new Map(START_WORDS.superbowl.conditions).get("holder")!;
    assert.equal(
      holder.detail!({ kind: "idle_backend", older: 0 }),
      "The idle export is the oldest; no other session holds one as old.",
    );
    assert.equal(
      holder.detail!({ kind: "idle_backend", older: 1 }),
      "The idle export is the oldest; 1 other session holds one as old.",
    );
    assert.equal(
      holder.detail!({ kind: "idle_backend", older: 3 }),
      "The idle export is the oldest; 3 other sessions hold one as old.",
    );
    assert.equal(holder.detail!({ kind: "idle_backend" }), "The idle export is the oldest.");
    assert.equal(holder.detail!({ kind: "prepared" }), "The oldest holder is prepared.");
  });
});

describe("Start incident's live line", () => {
  it("names the stage now running by its place", () => {
    assert.equal(
      startLine("midweek", midweekWaiting()),
      "Step 3 of 3: Wait for the incident's evidence",
    );
  });

  it("counts the stages done once none is running", () => {
    const record = midweekWaiting({ outcome: "established" });
    record.stages[2].finished_at = T(120);
    assert.equal(startLine("midweek", record), "3 of 3 steps done");
  });
});
