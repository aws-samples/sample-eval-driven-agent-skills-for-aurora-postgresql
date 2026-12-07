import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { LiveRun, LiveRunView } from "./live-run";
import {
  createLiveRunPoller,
  LIVE_RUN_POLL_MS,
  LIVE_RUN_STARTING_MS,
  POLL_BACKOFF_CAP_MS,
} from "./live-run-poller";

const status = { lab: "midweek", state: "incident" } as LiveRun;
const ok: LiveRunView = { state: "ok", status };
const unavailable: LiveRunView = { state: "unavailable" };

/** A poller on a fake clock: each `load` waits until the test answers it. */
function harness(visible = true) {
  const timers = new Map<number, () => void>();
  let next = 1;
  const pending: ((view: LiveRunView) => void)[] = [];
  const views: LiveRunView[] = [];
  const delays: number[] = [];
  const page = { visible };
  const poller = createLiveRunPoller({
    load: () => new Promise((resolve) => pending.push(resolve)),
    onView: (view) => views.push(view),
    visible: () => page.visible,
    schedule: (run, ms) => {
      delays.push(ms);
      timers.set(next, run);
      return next++;
    },
    cancel: (handle) => timers.delete(handle as number),
  });
  const settle = () => new Promise((resolve) => setImmediate(resolve));
  const answer = async (view: LiveRunView) => {
    pending.shift()!(view);
    await settle();
  };
  const tick = async () => {
    const [[handle, run]] = [...timers];
    timers.delete(handle);
    run();
    await settle();
  };
  return { poller, timers, pending, views, delays, page, answer, tick, settle };
}

describe("the live run's poller", () => {
  it("rereads faster while a Start incident is still recording, and slows once it decides", async () => {
    const record = (outcome: "established" | null) =>
      ({
        state: "ok",
        status: {
          ...status,
          state: "started",
          start: { stages: [], observed_at: null, outcome },
        },
      }) as LiveRunView;
    const h = harness();
    h.poller.start();
    await h.answer(record(null));
    assert.equal(h.delays.at(-1), LIVE_RUN_STARTING_MS);
    await h.tick();
    await h.answer(record("established"));
    assert.equal(h.delays.at(-1), LIVE_RUN_POLL_MS);
    await h.tick();
    await h.answer(ok);
    assert.equal(h.delays.at(-1), LIVE_RUN_POLL_MS);
  });

  it("reads once, then waits for one timer at a time", async () => {
    const h = harness();
    h.poller.start();
    assert.equal(h.pending.length, 1);
    assert.equal(h.timers.size, 0, "no timer while a read is in flight");
    await h.answer(ok);
    assert.deepEqual(h.views, [ok]);
    assert.equal(h.timers.size, 1);
    await h.tick();
    assert.equal(h.pending.length, 1);
    assert.equal(h.timers.size, 0);
  });

  it("never starts a second read, or a second chain, when the page is shown mid-read", async () => {
    const h = harness();
    h.poller.start();
    h.poller.wake();
    h.poller.wake();
    assert.equal(h.pending.length, 1);
    await h.answer(ok);
    assert.equal(h.pending.length, 1, "the wakes during the read cost exactly one more read");
    assert.equal(h.timers.size, 0);
    await h.answer(ok);
    assert.equal(h.pending.length, 0);
    assert.equal(h.timers.size, 1);
    h.poller.wake();
    assert.equal(h.pending.length, 1, "a wake between reads reads now");
    assert.equal(h.timers.size, 0, "and cancels the waiting timer");
    await h.answer(ok);
    assert.equal(h.timers.size, 1);
  });

  it("rereads right after the read in flight when woken during it", async () => {
    const h = harness();
    h.poller.start();
    h.poller.wake();
    await h.answer(ok);
    assert.equal(h.pending.length, 1, "one extra read starts at once, not after the interval");
    await h.answer(ok);
    assert.equal(h.pending.length, 0, "and no more than one");
    assert.deepEqual(h.views, [ok, ok]);
    assert.equal(h.timers.size, 1);
  });

  it("drops a wake queued while hidden or stopped", async () => {
    const h = harness();
    h.poller.start();
    h.poller.wake();
    h.poller.stop();
    await h.answer(ok);
    assert.equal(h.pending.length, 0);
    assert.equal(h.timers.size, 0);
  });

  it("waits instead of reading while the page is hidden", async () => {
    const h = harness(false);
    h.poller.start();
    assert.equal(h.pending.length, 0);
    assert.equal(h.timers.size, 1);
    h.poller.wake();
    assert.equal(h.pending.length, 0);
    h.page.visible = true;
    h.poller.wake();
    assert.equal(h.pending.length, 1);
  });

  it("drops an answer that arrives after stop, and schedules nothing more", async () => {
    const h = harness();
    h.poller.start();
    h.poller.stop();
    await h.answer(ok);
    assert.deepEqual(h.views, []);
    assert.equal(h.timers.size, 0);
  });

  it("keeps a readable status through one failed read, not two", async () => {
    const h = harness();
    h.poller.start();
    await h.answer(ok);
    await h.tick();
    await h.answer(unavailable);
    assert.deepEqual(h.views, [ok]);
    await h.tick();
    await h.answer(unavailable);
    assert.deepEqual(h.views, [ok, unavailable]);
  });

  it("reports an unreadable status at once when nothing readable came before", async () => {
    const h = harness();
    h.poller.start();
    await h.answer(unavailable);
    assert.deepEqual(h.views, [unavailable]);
  });

  it("doubles the wait per failed read up to a cap, and restores it after a readable one", async () => {
    const h = harness();
    h.poller.start();
    await h.answer(ok);
    for (let i = 0; i < 4; i++) {
      await h.tick();
      await h.answer(unavailable);
    }
    await h.tick();
    await h.answer(ok);
    assert.deepEqual(h.delays, [
      LIVE_RUN_POLL_MS,
      LIVE_RUN_POLL_MS * 2,
      POLL_BACKOFF_CAP_MS,
      POLL_BACKOFF_CAP_MS,
      POLL_BACKOFF_CAP_MS,
      LIVE_RUN_POLL_MS,
    ]);
  });

  it("never overlaps reads through a run of failures and wakes", async () => {
    const h = harness();
    let inFlight = 0;
    let peak = 0;
    h.poller.start();
    for (let i = 0; i < 5; i++) {
      h.poller.wake();
      inFlight = h.pending.length;
      peak = Math.max(peak, inFlight);
      await h.answer(unavailable);
    }
    assert.equal(peak, 1);
    assert.equal(h.pending.length + h.timers.size, 1, "one read or one timer, never both");
  });

  it("stops re-arming after stop, even through a failure", async () => {
    const h = harness();
    h.poller.start();
    await h.answer(unavailable);
    assert.equal(h.timers.size, 1);
    h.poller.stop();
    assert.equal(h.timers.size, 0);
    h.poller.wake();
    assert.equal(h.pending.length, 0, "a stopped chain reads nothing");
  });
});
