import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { EvalLearningRecord } from "./eval-loop";
import { staleFreezeAlert } from "./learning-alerts";

const ENDED = "2026-10-05T12:31:07Z";
const freeze = (created_at: string) => ({ records: { freeze: { created_at } } });
const learning = (fields: Record<string, unknown>) =>
  ({ stale: false, records: {}, ...fields }) as unknown as EvalLearningRecord;

describe("The warning about an earlier freeze", () => {
  it("tells a hands-on lab to freeze again", () => {
    assert.match(
      staleFreezeAlert(learning({ stale: true, freeze_stale: true }), null) ?? "",
      /^Your freeze is for earlier files or an earlier run\./,
    );
    assert.match(
      staleFreezeAlert(learning({ stale: true, freeze_stale: false }), null) ?? "",
      /^Your graded answers or decision are from an earlier freeze\./,
    );
  });

  it("says nothing when the freeze is current", () => {
    assert.equal(staleFreezeAlert(learning({ stale: false }), null), null);
  });

  it("warns about a freeze made by hand after fast track ended, and only that one", () => {
    const stale = { stale: true, freeze_stale: true };
    assert.match(
      staleFreezeAlert(learning({ ...stale, ...freeze("2026-10-05T12:40:00Z") }), ENDED) ?? "",
      /^Your freeze is for earlier files or an earlier run\./,
    );
    assert.equal(
      staleFreezeAlert(learning({ ...stale, ...freeze("2026-10-05T12:10:00Z") }), ENDED),
      null,
      "a freeze from before the end",
    );
    assert.equal(
      staleFreezeAlert(learning({ ...stale, ...freeze("2026-10-05T12:40:00Z") }), "not a time"),
      null,
      "an end time that cannot be read keeps the old answer",
    );
  });

  it("goes once fast track has finished the lab, whose earlier hands-on freeze asks for nothing", () => {
    assert.equal(staleFreezeAlert(learning({ stale: true, freeze_stale: true }), ENDED), null);
    assert.equal(staleFreezeAlert(learning({ stale: true, freeze_stale: false }), ENDED), null);
  });
});
