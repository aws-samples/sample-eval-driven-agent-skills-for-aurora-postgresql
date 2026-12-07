import assert from "node:assert/strict";
import { it } from "node:test";
import { parseAgentCalls, resultLine } from "./agent-calls.ts";
import { armProgress, parseLiveSkillComparison } from "./skill-comparison.ts";

/* The host is plain JavaScript; a computed path keeps it out of the type check. */
const HOST = "../../../scripts/fake-lab-relay.mjs";
const ID = "00000000-0000-4000-8000-000000000001";

/** The fake host's running comparison is a report the app's own parser accepts, in each state the
 * table fills from, so the browser suites exercise the arm phases the real backend writes. */
for (const [gradedAfterMs, baseline, skill] of [
  [60_000, "investigating", "investigating"],
  [0, "graded", "investigating"],
] as const)
  it(`serves a running report the parser reads (baseline ${baseline}, skill ${skill})`, async () => {
    const { labHost } = await import(HOST);
    const relay = labHost("midweek", { comparison: true, gradedAfterMs });
    let job: { report: unknown } | undefined;
    await relay.route({
      request: () => ({
        url: () => "http://localhost/api/workshop/agenteats/agent/comparisons",
        method: () => "POST",
        postDataJSON: () => ({ request_id: ID }),
      }),
      fulfill: async (response: { json: { report: unknown } }) => {
        job = response.json;
      },
    });
    const report = parseLiveSkillComparison(JSON.stringify(job?.report), "midweek", ID);
    assert.equal(armProgress(report, "baseline", true).phase, baseline);
    assert.equal(armProgress(report, "skill", true).phase, skill);
  });

const RUNS = "../../../scripts/fake-agent-run.mjs";
const LABS = ["midweek", "friday", "superbowl"] as const;

type Relay = { route: (intercepted: unknown) => Promise<void> };
/** Sends one request through the host's Playwright-shaped route handler. */
async function send(relay: Relay, method: string, path: string, body: unknown = null) {
  let answer: { json: any; status: number } | undefined;
  await relay.route({
    request: () => ({
      url: () => `http://localhost/api/workshop${path}`,
      method: () => method,
      postDataJSON: () => body,
    }),
    fulfill: async (response: { json: any; status: number }) => {
      answer = response;
    },
  });
  return answer!;
}

it("writes each labelled call's result line as the app's resultLine reads its output", async () => {
  const { CALLS } = await import(RUNS);
  for (const lab of LABS)
    for (const arm of ["baseline", "skill"] as const)
      for (const call of CALLS[lab][arm])
        assert.equal(resultLine(call.output), call.line, `${lab} ${arm} ${call.tool}`);
});

it("serves the investigating run's calls as each reaches the feed, newest first", async () => {
  const { labHost } = await import(HOST);
  const { SPAN_LAG_S } = await import(RUNS);
  const relay = labHost("friday", { comparison: true, gradedAfterMs: 600_000 });
  const empty = await send(relay, "GET", "/agenteats/workspace/friday/agent-calls");
  assert.deepEqual(parseAgentCalls(empty.json, "friday")?.investigating, []);
  await send(relay, "POST", "/agenteats/agent/comparisons", { request_id: ID });
  const real = Date.now;
  try {
    Date.now = () => real() + (4 + SPAN_LAG_S) * 1000;
    const later = parseAgentCalls(
      (await send(relay, "GET", "/agenteats/workspace/friday/agent-calls")).json,
      "friday",
    );
    assert.equal(later?.comparison_id, ID);
    // Both arms investigate at once, each with its own labelled calls.
    assert.deepEqual(
      later?.investigating.map((arm) => arm.arm),
      ["baseline", "skill"],
    );
    const skill = later?.investigating.find((arm) => arm.arm === "skill");
    assert.deepEqual(
      skill?.calls.map((call) => call.elapsed_s),
      [4, 2.5, 1],
    );
    assert.ok(later?.investigating.every((arm) => arm.calls.length > 0));
  } finally {
    Date.now = real;
  }
});

for (const lab of LABS)
  it(`finishes ${lab} with labelled answers whose quotes are their own sentences`, async () => {
    const { labHost } = await import(HOST);
    const relay = labHost(lab, { comparison: true, finishAfterMs: 0 });
    const started = await send(relay, "POST", "/agenteats/agent/comparisons", { request_id: ID });
    const report = parseLiveSkillComparison(JSON.stringify(started.json.report), lab, ID);
    for (const row of report.rows) {
      assert.equal(row.status, "COMPLETED");
      assert.ok(row.answer.includes("\n## "), `${lab} ${row.arm}: a Markdown answer`);
      assert.ok((row.invocation?.observations.length ?? 0) >= 5);
    }
  });
