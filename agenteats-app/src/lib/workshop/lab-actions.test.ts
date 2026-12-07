import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { journalRecordSchema, labJobSchema, postLabAction } from "./lab-actions";

const RUN = "friday-20261007T120000Z-12345678";
const REQUEST = "0f8a3c1e-0000-4000-8000-000000000001";
const record = {
  name: `20261007T120000000001Z-${REQUEST}.json`,
  request_id: REQUEST,
  argv: ["live", "friday", "terminate", "--owner", "settlement", "--expected-run", RUN],
  locked: true,
  started_at: "2026-10-07T12:00:00.000001+00:00",
  finished_at: "2026-10-07T12:00:04+00:00",
  exit_code: 2,
  outcome: "refused",
  stop: null,
  policy_refusal: "Refused by policy: DENIED: the payout job is protected work",
  summary: { live: { run_id: RUN, state: "incident" } },
  files: [{ path: `live/${RUN}/state.json`, sha256: "a".repeat(64), bytes: 812 }],
  files_omitted: 0,
  policy: [
    {
      tool: "terminate_backend",
      owner: "settlement",
      authorization_id: null,
      decision: "DENIED",
      consumed: false,
    },
  ],
  run_id: RUN,
};

describe("lab action answers", () => {
  it("accepts a journal record exactly as the backend projects it", () => {
    assert.deepEqual(journalRecordSchema.parse(record), record);
  });

  it("refuses fields and values the backend never sends", () => {
    for (const changed of [
      { ...record, stdout: "raw output" },
      { ...record, summary: { output: "Traceback" } },
      { ...record, outcome: "ok" },
      { ...record, policy: [{ ...record.policy[0], decision: "allow; drop" }] },
    ])
      assert.equal(journalRecordSchema.safeParse(changed).success, false);
  });

  it("accepts a job that carries its command's journal record", () => {
    const job = {
      request_id: REQUEST,
      action: "live-terminate-settlement",
      expected_run_id: RUN,
      status: "refused",
      message: "The command did not establish its result. Read its reason before continuing.",
      checkout: null,
      reason: null,
      started_at: "2026-10-07T12:00:00+00:00",
      finished_at: "2026-10-07T12:00:05+00:00",
      result: record,
    };
    assert.equal(labJobSchema.safeParse(job).success, true);
    assert.equal(labJobSchema.safeParse({ ...job, output: "raw" }).success, false);
  });

  it("posts the action with its parameters once and never retries a lost answer", async () => {
    let calls = 0;
    const id = "11111111-2222-4333-8444-555555555555";
    const params = { choice: "withhold", reason: "The reserved check failed; keep it visible." };
    const outcome = await postLabAction("friday", "loop-decide", null, id, params, {
      fetchImpl: async (input, init) => {
        calls++;
        assert.equal(String(input), "/api/workshop/agenteats/workspace/friday/actions");
        assert.equal(init?.method, "POST");
        assert.deepEqual(JSON.parse(String(init?.body)), {
          action: "loop-decide",
          expected_run_id: null,
          request_id: id,
          params,
        });
        throw new Error("response lost");
      },
    });
    assert.equal(calls, 1);
    assert.equal(outcome.state, "unavailable");
  });
});
