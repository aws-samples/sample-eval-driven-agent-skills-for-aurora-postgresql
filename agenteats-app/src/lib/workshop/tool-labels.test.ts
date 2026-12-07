import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import file from "../../../../workshop/labs/tool-labels.json" with { type: "json" };
import { thinkingLine } from "./agent-calls.ts";
import { toolLabel, toolText } from "./tool-labels.ts";

const ROOT = new URL("../../../../", import.meta.url);
const MODEL_TOOL_SOURCES = [
  "agents/agenteats-dba-agent/src/environment/apg_investigation_agent.py",
  "agents/agentcore-diagnostics/proxy_tools.py",
];

/** The tools the model can call: every `@tool` function in the vendored agent and the proxy tools.
 * `describe_target` is the Runtime adapter's own and is not among them. */
function modelTools(): string[] {
  const names: string[] = [];
  for (const path of MODEL_TOOL_SOURCES) {
    const source = readFileSync(new URL(path, ROOT), "utf8");
    for (const match of source.matchAll(/@tool\s*\n\s*def (\w+)\(/g)) names.push(match[1]);
  }
  return names.sort();
}

describe("the tool labels file", () => {
  it("labels exactly the tools the model can call", () => {
    const tools = modelTools();
    assert.equal(tools.length, 9, "the model calls nine tools");
    assert.deepEqual(Object.keys(file.tools).sort(), tools);
  });

  it("keeps each label plain, short and free of Performance Insights", () => {
    for (const [tool, label] of Object.entries(file.tools)) {
      assert.ok(label.length <= 40, `${tool}: ${label}`);
      assert.doesNotMatch(label, /Performance Insights|[\u00b7\u2014\u2013]/, tool);
    }
  });
});

describe("toolText", () => {
  it("shows the label with the raw name, and a tool with no label by its raw name", () => {
    assert.equal(
      toolText("execute_read_only_db_query"),
      "Run a read-only SQL query (execute_read_only_db_query)",
    );
    assert.equal(toolLabel("describe_target"), null);
    assert.equal(toolText("describe_target"), "describe_target");
    assert.equal(toolLabel("constructor"), null);
  });

  it("names the newest call in the thinking line", () => {
    assert.equal(
      thinkingLine({ seconds: 4, calls: 2, last: "extract_cw_metric" }),
      "Thinking for 4 s after Read a CloudWatch metric (extract_cw_metric)",
    );
  });
});
