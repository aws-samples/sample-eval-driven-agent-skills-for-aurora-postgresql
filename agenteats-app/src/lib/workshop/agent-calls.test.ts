import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { toolText } from "./tool-labels.ts";
import {
  keepCalls,
  keptKey,
  keptOf,
  parseKept,
  loadAgentCalls,
  parseAgentCalls,
  quietSeconds,
  thinkingLine,
  RESULT_CHARS,
  resultLine,
  unavailableNote,
  type AgentCalls,
  type InvestigatingArm,
  type KeptCalls,
  type LiveCall,
} from "./agent-calls";

const read = (path: string) =>
  JSON.parse(readFileSync(new URL(`../../../../${path}`, import.meta.url), "utf8"));
/* The cases observe.result_line runs too (backend/tests/test_workspace_agent_calls.py). */
const LINES = read("backend/tests/tool-result-lines.json") as {
  cases: { about: string; output: string; line: string }[];
};
/* The backend's own answer, pinned on both sides. */
const PINNED = read("backend/tests/agent-calls-view.json") as unknown;
const JOB = "5f3c2a1b-0000-4000-8000-00000000000a";

describe("a tool call's one-line result", () => {
  it("gives every shared case the line the backend gives", () => {
    assert.ok(LINES.cases.length >= 30);
    for (const { about, output, line } of LINES.cases) {
      assert.equal(resultLine(output), line, about);
      assert.ok(line.length <= RESULT_CHARS, about);
    }
  });

  it("never shows text the free-text rules refuse", () => {
    assert.equal(resultLine('{"error": "could not reach db.internal:5432"}'), "[withheld]");
    assert.equal(resultLine("token: abc.def.ghi"), "[withheld]");
  });
});

describe("the route's answer", () => {
  it("parses the backend's pinned answer for its own lab only", () => {
    const view = parseAgentCalls(PINNED, "midweek");
    assert.ok(view);
    assert.deepEqual(
      view.investigating.map((arm) => [arm.row, arm.calls.length]),
      [
        ["pair-1-baseline", 1],
        ["pair-1-skill", 2],
      ],
    );
    assert.equal(parseAgentCalls(PINNED, "friday"), null);
    assert.equal(parseAgentCalls({ ...(PINNED as object), schema_version: "v0" }, "midweek"), null);
  });

  it("reads unavailable when the relay cannot answer", async () => {
    const failing = async () => new Response("{}", { status: 503 });
    assert.deepEqual(await loadAgentCalls("midweek", { fetchImpl: failing }), {
      state: "unavailable",
    });
    const answering = async () => Response.json(PINNED);
    const read = await loadAgentCalls("midweek", { fetchImpl: answering });
    assert.equal(read.state, "ok");
  });
});

describe("the calls kept for the Trace", () => {
  const view = parseAgentCalls(PINNED, "midweek") as AgentCalls;
  const [, skill] = view.investigating;
  const only = (arm: InvestigatingArm, patch: Partial<InvestigatingArm> = {}): AgentCalls => ({
    ...view,
    investigating: [{ ...arm, ...patch }],
  });

  it("stores one comparison's watched calls and reads them back after a reload", () => {
    const kept = keepCalls(
      { "00000000-0000-4000-8000-000000000000:pair-1-skill": { calls: [], unavailable: null } },
      view,
    );
    const stored = keptOf(kept, JOB);
    assert.deepEqual(Object.keys(stored).sort(), [`${JOB}:pair-1-baseline`, `${JOB}:pair-1-skill`]);
    assert.deepEqual(parseKept(JSON.stringify(stored)), stored);
    assert.equal(keptKey("friday"), "agenteats-agent-calls:friday");
    assert.deepEqual(parseKept(null), {});
    assert.deepEqual(parseKept("{not json"), {});
    assert.deepEqual(
      parseKept(JSON.stringify({ "x:pair-1-skill": { calls: [], unavailable: null } })),
      {},
    );
  });

  it("keeps the calls of both arms investigating at once, each under its own run", () => {
    const kept = keepCalls({}, view);
    assert.equal(kept[`${JOB}:pair-1-baseline`].calls.length, 1);
    assert.equal(kept[`${JOB}:pair-1-skill`].calls.length, 2);
  });

  it("keeps the calls already shown when a later read fails", () => {
    const kept = keepCalls({}, view);
    const failed = only(skill, { calls: [], unavailable: "AccessDeniedException" });
    const after: KeptCalls = keepCalls(kept, failed);
    assert.equal(after[`${JOB}:pair-1-skill`].calls.length, 2);
    assert.equal(after[`${JOB}:pair-1-skill`].unavailable, "AccessDeniedException");
    assert.equal(after[`${JOB}:pair-1-baseline`].calls.length, 1, "the other run is untouched");
  });

  it("never lowers a running arm's count: a shorter read keeps the calls already observed", () => {
    const [newer, older] = skill.calls;
    const read = (calls: LiveCall[]) => only(skill, { calls });
    const key = `${JOB}:pair-1-skill`;
    const both = keepCalls({}, read([newer, older]));
    // A read that lost the older call keeps it.
    const shorter = keepCalls(both, read([newer]));
    assert.deepEqual(shorter[key].calls, [newer, older]);
    // A new call joins newest first.
    const later = { ...newer, ended_at: "2026-10-06T08:08:30+00:00", tool: "describe_db_proxy" };
    const grown = keepCalls(shorter, read([later, newer]));
    assert.deepEqual(grown[key].calls, [later, newer, older]);
    // Another run starts from its own read.
    const other = keepCalls(grown, only(skill, { row: "pair-1-baseline", calls: [newer] }));
    assert.deepEqual(other[`${JOB}:pair-1-baseline`].calls, [newer]);
  });

  it("replaces a call read without its result by the later read of it, not adding a second", () => {
    const [newer] = skill.calls;
    const key = `${JOB}:pair-1-skill`;
    const bare = { ...newer, result: null, status: null };
    const first = keepCalls({}, only(skill, { calls: [bare] }));
    const filled = { ...newer, ended_at: "2026-10-06T08:08:19.601000+00:00" };
    const second = keepCalls(first, only(skill, { calls: [filled] }));
    assert.deepEqual(second[key].calls, [filled]);
  });

  it("counts two calls of one tool a few seconds apart as two", () => {
    const [newer] = skill.calls;
    const next = { ...newer, ended_at: "2026-10-06T08:08:22.000000+00:00" };
    const kept = keepCalls({}, only(skill, { calls: [next, newer] }));
    assert.equal(kept[`${JOB}:pair-1-skill`].calls.length, 2);
  });

  it("says in one line how long the agent has been thinking, and after which call", () => {
    const kept = keepCalls({}, view);
    // The newest call ended at 0:19.6 of a run observed at 2:00.
    const quiet = quietSeconds(view, kept, "pair-1-skill")!;
    assert.equal(quiet.seconds, 100);
    assert.equal(thinkingLine(quiet), `Thinking for 100 s after ${toolText(quiet.last!)}`);
    assert.ok(quiet.last, "names the newest call's tool");
    assert.equal(quietSeconds(view, kept, "pair-1-baseline")!.calls, 1, "each run has its own");
    const none = only(skill, { calls: [] });
    assert.match(
      thinkingLine(quietSeconds(none, {}, "pair-1-skill")!),
      /^Thinking for \d+ s, no call yet$/,
    );
    assert.equal(
      thinkingLine({ seconds: 4, calls: 2, last: null }),
      "Thinking for 4 s after its last call",
    );
  });

  it("says honestly when the host cannot read the spans", () => {
    assert.match(unavailableNote({ state: "unavailable" }) ?? "", /unavailable on this host/);
    const host = only(skill, { unavailable: "unavailable on this host" });
    assert.match(unavailableNote({ state: "ok", view: host }) ?? "", /unavailable on this host/);
    const denied = only(skill, { unavailable: "AccessDeniedException" });
    assert.equal(
      unavailableNote({ state: "ok", view: denied }),
      "Live calls could not be read (AccessDeniedException). Each run's calls appear here once it answers.",
    );
    assert.equal(unavailableNote({ state: "ok", view }), null);
  });
});
