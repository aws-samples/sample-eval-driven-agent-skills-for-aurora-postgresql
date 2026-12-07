import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { resolveGrading } from "./grading-resolution.ts";

const SHOWN = "4f1c2d3e-0000-4000-8000-000000000003";
const TARGET = "4f1c2d3e-0000-4000-8000-000000000004";
const entry = (id: string, over: Record<string, unknown> = {}) => ({
  id,
  status: "COMPLETE",
  started_at: "2026-10-05T14:00:00+00:00",
  pairs: 1,
  runs_reviewed: 2,
  runs_planned: 2,
  current_run: true,
  grade_target: false,
  grade_skip: null,
  ...over,
});
const answer = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const signal = new AbortController().signal;

describe("what Save my grades may grade, read from the backend", () => {
  it("asks for the comparison on screen by ID", async () => {
    const urls: string[] = [];
    const fetchImpl = (async (url: string) => {
      urls.push(url);
      return answer([entry(SHOWN, { grade_target: true })]);
    }) as unknown as typeof fetch;
    const result = await resolveGrading("friday", SHOWN, { fetchImpl, signal });
    assert.equal(result.phase, "ready");
    assert.match(urls[0], new RegExp(`\\?include=${SHOWN}$`));
  });

  it("is failed, not allowed, when the list cannot be read", async () => {
    for (const fetchImpl of [
      (async () => answer({ error: "x" }, 500)) as unknown as typeof fetch,
      (async () => {
        throw new TypeError("network down");
      }) as unknown as typeof fetch,
    ]) {
      assert.equal((await resolveGrading("friday", SHOWN, { fetchImpl, signal })).phase, "failed");
    }
  });

  it("is blocked, with a reason, when the list does not hold the comparison on screen", async () => {
    const fetchImpl = (async () => answer([entry(TARGET)])) as unknown as typeof fetch;
    const result = await resolveGrading("friday", SHOWN, { fetchImpl, signal });
    assert.ok(result.phase === "blocked" && /not in your saved list/.test(result.reason));
  });

  it("is blocked when the backend says nothing about grading this comparison", async () => {
    const bare = { ...entry(SHOWN) } as Record<string, unknown>;
    delete bare.grade_skip;
    delete bare.grade_target;
    const fetchImpl = (async () => answer([bare])) as unknown as typeof fetch;
    assert.equal((await resolveGrading("friday", SHOWN, { fetchImpl, signal })).phase, "blocked");
  });

  it("is failed when the comparison the backend names cannot be read", async () => {
    const fetchImpl = (async (url: string) =>
      url.includes("/lab/")
        ? answer([
            entry(SHOWN, { grade_skip: "another_skill" }),
            entry(TARGET, { grade_target: true }),
          ])
        : answer({ error: "gone" }, 404)) as unknown as typeof fetch;
    assert.equal((await resolveGrading("friday", SHOWN, { fetchImpl, signal })).phase, "failed");
  });

  it("is ready on the comparison on screen when the backend has nothing against it", async () => {
    const fetchImpl = (async () =>
      answer([entry(SHOWN), entry(TARGET, { grade_target: true })])) as unknown as typeof fetch;
    const result = await resolveGrading("friday", SHOWN, { fetchImpl, signal });
    assert.ok(result.phase === "ready" && result.gradedId === SHOWN && result.report === null);
  });
});
