import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { readHubFastTracks, startHubRead, type HubFastTracks } from "./fast-track-hub.ts";

const FIXTURE = JSON.parse(
  readFileSync(new URL("../../../../backend/tests/fast-track-view.json", import.meta.url), "utf8"),
) as Record<"stopped" | "complete", Record<string, unknown>>;

const job = (lab: string, status: string) => ({
  job: { ...FIXTURE.stopped, lab, status, ...(status === "running" ? { problem: null } : {}) },
});

/** A fetch that answers each lab's job route as `answers` says and records the paths it saw. */
function fakeFetch(answers: Record<string, () => Response | Promise<Response>>) {
  const seen: string[] = [];
  const fetchImpl = (async (input: RequestInfo | URL) => {
    const path = String(input);
    seen.push(path);
    const hit = Object.entries(answers).find(([lab]) => path.includes(`/workspace/${lab}/`));
    if (!hit) throw new Error(`unexpected read ${path}`);
    return hit[1]();
  }) as typeof fetch;
  return { seen, options: { baseUrl: "", fetchImpl, timeoutMs: 1000 } };
}
const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

describe("the hub's one read of each Fast track lab", () => {
  it("reads each Fast track lab once, and Midweek never", async () => {
    const { seen, options } = fakeFetch({
      friday: () => json(job("friday", "running")),
      superbowl: () => json({ job: null }),
    });
    const found = await readHubFastTracks(options);
    assert.deepEqual(found, { friday: "running" });
    assert.equal(seen.length, 2);
    assert.ok(seen.every((path) => path.endsWith("/fast-track")));
    assert.ok(!seen.some((path) => path.includes("midweek")));
  });

  it("reports a stopped job as stopped and a finished one as nothing", async () => {
    const { options } = fakeFetch({
      friday: () => json(job("friday", "stopped")),
      superbowl: () => json(job("superbowl", "complete")),
    });
    assert.deepEqual(await readHubFastTracks(options), { friday: "stopped" });
  });

  it("reads nothing when the deployment has no workspace routes", async () => {
    const { seen, options } = fakeFetch({});
    let called = false;
    const stop = startHubRead(
      false,
      () => {
        called = true;
      },
      options,
    );
    await new Promise((resolve) => setTimeout(resolve, 10));
    stop();
    assert.equal(seen.length, 0);
    assert.equal(called, false);
  });

  for (const [name, answer] of [
    ["a 401", () => json({ error: "signed out" }, 401)],
    ["a 404", () => json({ error: "no route" }, 404)],
    ["a 500", () => json({}, 500)],
    ["an unreadable body", () => new Response("not json", { status: 200 })],
    ["a rejected read", () => Promise.reject(new Error("network down"))],
  ] as const)
    it(`gives an empty answer for ${name}`, async () => {
      const { options } = fakeFetch({ friday: answer, superbowl: answer });
      assert.deepEqual(await readHubFastTracks(options), {});
    });

  it("keeps one lab's answer when the other lab's read fails", async () => {
    const { options } = fakeFetch({
      friday: () => Promise.reject(new Error("network down")),
      superbowl: () => json(job("superbowl", "running")),
    });
    assert.deepEqual(await readHubFastTracks(options), { superbowl: "running" });
  });

  it("hands over its answer, and drops it when the hub closed during the read", async () => {
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    const slow = async () => {
      await gate;
      return json(job("friday", "running"));
    };
    const { options } = fakeFetch({ friday: slow, superbowl: () => json({ job: null }) });
    const got: HubFastTracks[] = [];
    const stop = startHubRead(true, (found) => got.push(found), options);
    stop();
    release();
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.equal(got.length, 0, "an answer after unmount is dropped");

    const open = fakeFetch({
      friday: () => json(job("friday", "running")),
      superbowl: () => json({ job: null }),
    });
    startHubRead(true, (found) => got.push(found), open.options);
    await new Promise((resolve) => setTimeout(resolve, 20));
    assert.deepEqual(got, [{ friday: "running" }]);
  });
});
