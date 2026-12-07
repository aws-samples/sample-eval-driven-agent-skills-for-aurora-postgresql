import assert from "node:assert/strict";
import { afterEach, describe, it } from "node:test";
import { COMMANDS_OPEN_EVENT, requestCommands } from "./commands-open";

const scope = globalThis as unknown as { window?: EventTarget };

describe("a request to see a command", () => {
  afterEach(() => {
    delete scope.window;
  });

  it("does nothing without a window", () => {
    assert.doesNotThrow(() => requestCommands({ record: "r1" }));
  });

  it("tells the task's Help which record to show", () => {
    scope.window = new EventTarget();
    const seen: unknown[] = [];
    scope.window.addEventListener(COMMANDS_OPEN_EVENT, (event) =>
      seen.push((event as CustomEvent).detail),
    );
    requestCommands({ record: "20261022-live-start" });
    assert.deepEqual(seen, [{ record: "20261022-live-start" }]);
  });
});
