import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { settledLine, settledNote, waitingNote } from "./incident-notice.ts";
import { WEEK_IDS } from "./week.ts";

describe("the incident notice's closing text", () => {
  it("is never longer than the text it replaces, in any lab", () => {
    for (const lab of WEEK_IDS)
      assert.ok(
        settledNote(lab).length <= waitingNote(lab).length,
        `${lab}: ${settledNote(lab).length} characters replace ${waitingNote(lab).length}`,
      );
  });

  it("keeps its second line to one short line", () => {
    for (const captured of [true, false])
      assert.ok(settledLine("Maya", captured).length <= 60, settledLine("Maya", captured));
  });
});
