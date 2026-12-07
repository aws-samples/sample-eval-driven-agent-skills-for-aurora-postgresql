import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { countLine, trackLine, trackSummary } from "./progress-tracker.ts";

const T0 = "2026-10-25T12:00:00Z";
const at = (seconds: number) => Date.parse(T0) + seconds * 1000;
const stamp = (seconds: number) => new Date(at(seconds)).toISOString();

describe("a tracker step's line", () => {
  it("says how long a finished step took, and nothing when its times are unknown", () => {
    const done = { state: "done" as const, startedAt: T0, finishedAt: stamp(42) };
    assert.deepEqual(trackLine(done, at(100)), { time: "0:42", fill: null, long: false });
    assert.equal(trackLine({ state: "done" }, at(100)).time, "");
    const quick = { state: "done" as const, startedAt: T0, finishedAt: stamp(0.4) };
    assert.equal(trackLine(quick, at(100)).time, "under 1 s", "a step that ran is never 0:00");
  });

  it("measures a running step against its usual time, held short of full", () => {
    const running = { state: "running" as const, startedAt: T0, usual: 180 };
    assert.deepEqual(trackLine(running, at(72)), {
      time: "1:12 of usually 3:00",
      fill: 0.4,
      long: false,
    });
    assert.equal(trackLine(running, at(179)).fill, 0.95, "never full before it ends");
  });

  it("says a step runs long past its usual time, and never counts backward", () => {
    const line = trackLine({ state: "running", startedAt: T0, usual: 180 }, at(262));
    assert.equal(line.time, "4:22 of usually 3:00");
    assert.equal(line.long, true);
    assert.equal(
      trackLine({ state: "running", startedAt: T0, usual: 60 }, at(-5)).time.startsWith("0:00"),
      true,
    );
  });

  it("reads long only past its own threshold when one is later than the usual time", () => {
    const step = { state: "running" as const, startedAt: T0, usual: 240, longAfter: 360 };
    assert.equal(trackLine(step, at(300)).long, false);
    assert.equal(trackLine(step, at(300)).fill, 0.95);
    assert.equal(trackLine(step, at(361)).long, true);
  });

  it("uses the limit when no usual time is known, and only the clock when neither is", () => {
    assert.equal(
      trackLine({ state: "running", startedAt: T0, limit: 75 }, at(30)).time,
      "0:30 of up to 1:15",
    );
    assert.deepEqual(trackLine({ state: "running", startedAt: T0 }, at(9)), {
      time: "0:09 so far",
      fill: null,
      long: false,
    });
  });

  it("gives a step still to come its usual time", () => {
    assert.equal(trackLine({ state: "waiting", usual: 20 }, at(0)).time, "usually 0:20");
    assert.equal(trackLine({ state: "waiting" }, at(0)).time, "");
  });
});

describe("work counted rather than timed", () => {
  it("says what is left and how long it takes at the current rate", () => {
    assert.deepEqual(countLine(2558, 29390, 410, "orders"), {
      text: "26,832 orders behind, about 1:05 left at 410 a second",
      fill: 2558 / 29390,
    });
  });

  it("gives no estimate without a rate, and says when it caught up", () => {
    assert.equal(countLine(10, 50, null, "orders").text, "40 orders behind");
    assert.equal(countLine(10, 50, 0, "orders").text, "40 orders behind");
    assert.deepEqual(countLine(50, 50, 400, "orders"), { text: "50 orders caught up", fill: 1 });
  });
});

describe("the tracker's summary", () => {
  const steps = [
    { state: "done" as const, startedAt: T0, finishedAt: stamp(10), usual: 10 },
    { state: "running" as const, startedAt: stamp(10), usual: 180 },
    { state: "waiting" as const, usual: 60 },
  ];

  it("says how long so far and about how long is left", () => {
    assert.equal(trackSummary(steps, at(70), T0), "1:10 so far, about 3 min left");
  });

  it("keeps 15 s for a step that runs long, so it never promises the end", () => {
    const late = trackSummary(steps, at(400), T0);
    assert.equal(late, "6:40 so far, about a minute left");
  });

  it("gives a range when a step allows a margin past its usual time", () => {
    const agent = [steps[0], { ...steps[1], longAfter: 360 }, steps[2]];
    assert.equal(trackSummary(agent, at(70), T0), "1:10 so far, about 3 to 6 min left");
  });

  it("gives only the clock when a step still to come has no usual time", () => {
    assert.equal(
      trackSummary([...steps, { state: "waiting" as const }], at(70), T0),
      "1:10 so far",
    );
  });

  it("says nothing once every step ended", () => {
    assert.equal(trackSummary([steps[0]], at(70), T0), null);
  });
});
