import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";
import { AREAS, areaOf, areaSummary, momentLine, timeline } from "./investigation-timeline";
import type { TraceCall, TraceLane } from "./trace";

const START = "2026-10-06T08:00:00.000Z";
const stamp = (seconds: number) => new Date(Date.parse(START) + seconds * 1000).toISOString();
const call = (at: number | null, tool: string, status: TraceCall["status"] = "success") =>
  ({ key: `${at}:${tool}`, at, tool, status }) as TraceCall;
const lane = (arm: "baseline" | "skill", end: number | null, calls: TraceCall[]) =>
  ({
    arm,
    phase: "graded",
    refused: 0,
    calls,
    row: { invocation: { started_at: START, completed_at: end === null ? "" : stamp(end) } },
  }) as unknown as TraceLane;

const lanes = [
  lane("baseline", 60, [
    call(1, "describe_db_proxy"),
    call(3, "extract_proxy_metric"),
    call(3.5, "extract_proxy_metric", "error"),
    call(9, "extract_proxy_metric"),
    call(20, "execute_read_only_db_query"),
  ]),
  lane("skill", 90, [call(2, "describe_db_proxy"), call(40, "execute_read_only_cwli_query")]),
];

describe("both investigations on one clock", () => {
  it("draws every call once, grouping only calls too close to draw apart", () => {
    const view = timeline(lanes)!;
    assert.equal(view.end, 90);
    assert.deepEqual(view.runs[0].dots.proxy, [
      { at: 1, calls: 3, errors: 1 },
      { at: 9, calls: 1, errors: 0 },
    ]);
    for (const [index, run] of view.runs.entries()) {
      const drawn = Object.values(run.dots)
        .flat()
        .reduce((sum, dot) => sum + dot.calls, 0);
      assert.equal(drawn, lanes[index].calls.length);
    }
  });

  it("shows only the areas a run read, in one order", () => {
    assert.deepEqual(
      timeline(lanes)!.areas.map((area) => area.id),
      ["proxy", "database", "logs"],
    );
  });

  it("says what each run had done by a moment, and never why", () => {
    const view = timeline(lanes)!;
    assert.equal(
      momentLine(view, 0),
      "Without skill: 0 calls, still reading. With skill: 0 calls, still reading.",
    );
    assert.equal(
      momentLine(view, 30),
      "Without skill: 5 calls, writing its answer. With skill: 1 call, still reading.",
    );
    assert.equal(
      momentLine(view, 90),
      "Without skill: 5 calls, answered at 1:00. With skill: 2 calls, answered at 1:30.",
    );
    assert.equal(
      areaSummary(view, "proxy"),
      "Without skill: 4 calls, 1 refused or failed. With skill: 1 call",
    );
  });

  it("shows no timeline when a time is missing, so no call is dropped in silence", () => {
    assert.equal(timeline([lanes[0], lane("skill", null, [])]), null);
    assert.equal(timeline([lanes[0], lane("skill", 90, [call(null, "list_databases")])]), null);
    assert.equal(timeline([lanes[0]]), null);
  });

  it("gives every tool the agent has an area of its own kind, and any new one Other tools", () => {
    const labels = JSON.parse(
      readFileSync(join(import.meta.dirname, "../../../../workshop/labs/tool-labels.json"), "utf8"),
    ) as { tools: Record<string, string> };
    for (const tool of Object.keys(labels.tools)) assert.notEqual(areaOf(tool), "other", tool);
    assert.equal(areaOf("a_new_tool"), "other");
    assert.equal(areaOf("constructor"), "other");
    assert.equal(new Set(AREAS.map((area) => area.id)).size, AREAS.length);
  });
});
