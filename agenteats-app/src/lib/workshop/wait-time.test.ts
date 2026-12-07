import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { lateAfter, namedWaitLine, usualWords, waitFill, waitLine, typicalWait } from "./wait-time";

describe("how long a command usually takes", () => {
  it("knows the long waits of each lab, measured or bounded", () => {
    assert.deepEqual(typicalWait("midweek", "live-finish"), { seconds: 70, kind: "usually" });
    assert.deepEqual(typicalWait("friday", "live-checkpoint"), { seconds: 30, kind: "up-to" });
    assert.deepEqual(typicalWait("superbowl", "live-vacuum"), { seconds: 30, kind: "up-to" });
    assert.ok(typicalWait("superbowl", "live-inject"));
  });

  it("bounds Sunday's order by the app's ticket wait, not the 30 s without progress", () => {
    // superbowl_runtime.APP_TICKET_WAIT_SECONDS: a draining backlog is not a late command.
    assert.deepEqual(typicalWait("superbowl", "live-checkout"), { seconds: 480, kind: "up-to" });
    assert.deepEqual(typicalWait("friday", "live-checkout"), { seconds: 30, kind: "up-to" });
  });

  it("bounds Start traffic by its own healthy window and says nothing where it takes seconds", () => {
    assert.deepEqual(typicalWait("superbowl", "live-start"), { seconds: 120, kind: "up-to" });
    assert.equal(typicalWait("friday", "live-start"), null);
    assert.equal(typicalWait("midweek", "live-start"), null);
  });

  it("says nothing of a command that takes a moment", () => {
    assert.equal(typicalWait("midweek", "live-recycle"), null);
    assert.equal(typicalWait("midweek", "lint"), null);
  });
});

describe("the wait line", () => {
  const finish = { seconds: 70, kind: "usually" } as const;
  const checkpoint = { seconds: 30, kind: "up-to" } as const;

  it("counts the seconds against the usual time, in plain words", () => {
    assert.equal(waitLine(45, finish), "45 s, usually about 70 s");
    assert.equal(waitLine(12, checkpoint), "12 s, up to 30 s");
    assert.equal(
      waitLine(150, { seconds: 190, kind: "usually" }),
      "2 min 30 s, usually about 3 min",
    );
  });

  it("says when it is taking longer, never a false finish", () => {
    assert.equal(waitLine(95, finish), "1 min 35 s, taking longer than usual (usually about 70 s)");
    assert.equal(waitLine(40, checkpoint), "40 s, taking longer than its 30 s limit");
  });

  it("uses no middle dot", () => {
    assert.ok(!waitLine(45, finish).includes("·"));
  });

  it("names the command when its line sits beside one of its stages", () => {
    assert.equal(
      namedWaitLine("Start incident", 50, { seconds: 190, kind: "usually" }),
      "Start incident: 50 s, usually about 3 min",
    );
  });
});

describe("the bar", () => {
  it("fills with the elapsed share and stops short of full until the command ends", () => {
    assert.equal(waitFill(0, 70), 0);
    assert.equal(waitFill(35, 70), 0.5);
    assert.equal(waitFill(70, 70), 0.95);
    assert.equal(waitFill(500, 70), 0.95);
  });
});

describe("a command with its lab's own range", () => {
  it("reads as that range on the line, and when it runs long", () => {
    const inject = typicalWait("friday", "live-inject")!;
    assert.equal(waitLine(75, inject), "1 min 15 s, usually 2 to 4 min");
    assert.equal(waitLine(200, inject), "3 min 20 s, usually 2 to 4 min");
    assert.equal(waitLine(300, inject), "5 min, taking longer than usual (usually 2 to 4 min)");
  });

  it("calls Start incident late only past the top of its lab's range", () => {
    const midweek = typicalWait("midweek", "live-inject")!;
    assert.equal(waitLine(200, midweek), "3 min 20 s, usually 3 to 4 min");
    assert.equal(lateAfter(midweek), 240);
    assert.equal(lateAfter(typicalWait("superbowl", "live-inject")!), 120);
  });

  it("gives Start incident each lab's own range, the one its card and bar say", () => {
    assert.equal(usualWords(typicalWait("midweek", "live-inject")!), "usually 3 to 4 min");
    assert.equal(usualWords(typicalWait("friday", "live-inject")!), "usually 2 to 4 min");
    assert.equal(usualWords(typicalWait("superbowl", "live-inject")!), "usually 1 to 2 min");
  });
});
