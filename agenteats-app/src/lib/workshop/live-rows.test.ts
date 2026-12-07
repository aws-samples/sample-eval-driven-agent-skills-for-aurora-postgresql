import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  clockWords,
  commandClock,
  liveLineOf,
  retryStepSince,
  pageTriedRun,
  rememberPageTried,
  setLiveLine,
  startRetryLine,
} from "./live-rows";

const line = (text: string) => ({ text, clock: null });

describe("live row lines", () => {
  it("shows the first source's line and falls back to the next", () => {
    setLiveLine("start-incident", "command", line("Starting the incident"));
    setLiveLine("start-incident", "capture", line("Capturing this incident"));
    assert.equal(liveLineOf("start-incident")?.text, "Starting the incident");
    setLiveLine("start-incident", "command", null);
    assert.equal(liveLineOf("start-incident")?.text, "Capturing this incident");
    setLiveLine("start-incident", "capture", null);
    assert.equal(liveLineOf("start-incident"), null);
  });

  it("says nothing for a card no source has spoken for", () => {
    assert.equal(liveLineOf("no-such-card"), null);
  });
});

describe("a live row's clock", () => {
  const since = "2026-11-09T20:00:00Z";
  const at = (seconds: number) => Date.parse(since) + seconds * 1000;

  it("gives the time so far against the command's usual time", () => {
    const clock = commandClock("midweek", "live-inject", since)!;
    assert.equal(clockWords(clock, at(72)), "1:12 so far, usually 3 to 4 min");
    assert.equal(
      clockWords(commandClock("friday", "live-checkpoint", since)!, at(12)),
      "0:12 so far, up to 30 s",
    );
  });

  it("says plainly when it runs longer than usual, and promises no end", () => {
    const clock = commandClock("midweek", "live-inject", since)!;
    assert.equal(clockWords(clock, at(245)), "4:05 so far, longer than usual");
  });

  it("has no clock for a command with no usual time or no readable start", () => {
    assert.equal(commandClock("midweek", "live-start", since), null);
    assert.equal(commandClock("midweek", "live-inject", null), null);
    assert.equal(commandClock("midweek", "live-inject", "not a time"), null);
  });
});

describe("the row while Start incident tries the order again", () => {
  const begun = "2026-11-22T15:00:00Z";
  const retried = "2026-11-22T15:01:06Z";
  const at = (seconds: number) => Date.parse(begun) + seconds * 1000;
  const words = (lab: "midweek" | "friday" | "superbowl", seconds: number) => {
    const row = startRetryLine(lab, { lead: "Alex", orderSince: retried, stepSince: begun });
    return `${clockWords(row.clock!, at(seconds))}, ${row.text.replace(/^T/, "t")}`;
  };

  it("counts the whole step, with the order's limit worded as the order's", () => {
    // The 22 November 2026 event read "0:29 so far, up to 8 min, trying Alex's order again" at 1:35.
    assert.equal(
      words("superbowl", 95),
      "1:35 so far, usually 1 to 2 min, trying Alex's order again, which can wait up to 8 min",
    );
  });

  it("reads the same way in Friday and Midweek, whose limit differs or is none", () => {
    assert.equal(
      words("friday", 95),
      "1:35 so far, usually 2 to 4 min, trying Alex's order again, which can wait up to 30 s",
    );
    assert.equal(
      words("midweek", 95),
      "1:35 so far, usually 3 to 4 min, trying Alex's order again",
    );
  });

  it("says plainly when the step runs longer than usual", () => {
    assert.match(words("superbowl", 130), /^2:10 so far, longer than usual, trying/);
  });

  it("falls back to the order's own clock when the run recorded no start", () => {
    const row = startRetryLine("friday", { lead: "Omar", orderSince: retried, stepSince: null });
    assert.equal(row.clock?.usual, "up to 30 s");
    assert.equal(row.text, "Trying Omar's order again");
  });

  it("gives the whole-step start only to the page's own try before any order is seen", () => {
    assert.equal(retryStepSince(true, false, begun), begun);
    assert.equal(retryStepSince(false, false, begun), null, "a try the participant presses");
    assert.equal(retryStepSince(true, true, begun), null, "an order is already seen");
    assert.equal(retryStepSince(true, false, null), null);
    // Pressed ten minutes later, the row counts the order alone.
    const later = startRetryLine("superbowl", {
      lead: "Alex",
      orderSince: "2026-11-22T15:10:05Z",
      stepSince: retryStepSince(false, false, begun),
    });
    assert.equal(later.clock?.usual, "up to 8 min");
    assert.equal(later.text, "Trying Alex's order again");
  });

  it("keeps the page's own try for its run across a reload, and for no other run", () => {
    const held = new Map<string, string>();
    const store = {
      getItem: (key: string) => held.get(key) ?? null,
      setItem: (key: string, value: string) => void held.set(key, value),
    };
    assert.equal(pageTriedRun(store, "friday"), null);
    rememberPageTried(store, "friday", "run-1");
    assert.equal(pageTriedRun(store, "friday"), "run-1", "a reload reads the same run");
    assert.equal(pageTriedRun(store, "superbowl"), null, "another lab never inherits it");
    rememberPageTried(store, "friday", "run-2");
    assert.equal(pageTriedRun(store, "friday"), "run-2", "a new run replaces the old one");
  });

  it("reads and writes without storage as no memory, never an error", () => {
    const broken = {
      getItem: () => {
        throw new Error("blocked");
      },
      setItem: () => {
        throw new Error("blocked");
      },
    };
    assert.equal(pageTriedRun(broken, "friday"), null);
    assert.doesNotThrow(() => rememberPageTried(broken, "friday", "run-1"));
    assert.equal(pageTriedRun(null, "friday"), null);
    assert.doesNotThrow(() => rememberPageTried(null, "friday", "run-1"));
  });
});
