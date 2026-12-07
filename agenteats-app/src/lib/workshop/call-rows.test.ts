import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { callOrder, callShort, openRows, toggleRow } from "@/lib/workshop/call-rows";

describe("callShort", () => {
  it("names the metric of a metric call", () => {
    assert.equal(
      callShort({
        tool: "extract_proxy_metric",
        argument: null,
        result: "DatabaseConnectionsBorrowLatency: 3 datapoints, last value 106864",
      }),
      "DatabaseConnectionsBorrowLatency",
    );
    assert.equal(
      callShort({
        tool: "extract_cw_metric",
        argument: null,
        result: "CPUUtilization: 39 datapoints, last value 9.83333",
      }),
      "CPUUtilization",
    );
  });

  it("falls back to the tool name when a metric call has no metric line", () => {
    const base = { tool: "extract_proxy_metric", argument: null };
    assert.equal(callShort({ ...base, result: null }), "extract_proxy_metric");
    assert.equal(
      callShort({ ...base, result: "ValueError: group_by is not supported." }),
      "extract_proxy_metric",
    );
  });

  it("starts a query call with its SQL on one line", () => {
    assert.equal(
      callShort({
        tool: "execute_read_only_db_query",
        argument: "SELECT pid,\n   usename\n  FROM pg_stat_activity",
        result: "12 rows",
      }),
      "SELECT pid, usename FROM pg_stat_activity",
    );
  });

  it("shows the tool name for a call with no argument or an empty one", () => {
    assert.equal(
      callShort({ tool: "describe_db_proxy", argument: null, result: "3 fields: proxy" }),
      "describe_db_proxy",
    );
    assert.equal(
      callShort({ tool: "execute_read_only_db_query", argument: null, result: null }),
      "execute_read_only_db_query",
    );
    assert.equal(
      callShort({ tool: "execute_read_only_db_query", argument: "  \n ", result: null }),
      "execute_read_only_db_query",
    );
  });

  it("keeps the SQL of a call that errored", () => {
    assert.equal(
      callShort({
        tool: "execute_read_only_db_query",
        argument: "SELECT has_table_privilege('x', 'SELECT')",
        result: "Read-only diagnostic boundary: has_table_privilege is not allowed.",
      }),
      "SELECT has_table_privilege('x', 'SELECT')",
    );
  });
});

describe("callOrder", () => {
  it("lists a run that is investigating newest first, and a finished one in order", () => {
    assert.deepEqual(callOrder([1, 2, 3], true), [3, 2, 1]);
    assert.deepEqual(callOrder([1, 2, 3], false), [1, 2, 3]);
    assert.deepEqual(callOrder([], true), []);
  });
});

describe("openRows", () => {
  it("opens the newest call of a run that is investigating", () => {
    assert.deepEqual([...openRows("c", true, null)], ["c"]);
  });

  it("follows the newest call as another arrives", () => {
    assert.deepEqual([...openRows("d", true, null)], ["d"]);
  });

  it("folds every row of a finished run the participant has not touched", () => {
    assert.deepEqual([...openRows("c", false, null)], []);
  });

  it("opens nothing for a run with no call yet", () => {
    assert.deepEqual([...openRows(null, true, null)], []);
  });

  it("leaves the participant's choice alone as calls arrive and when the run ends", () => {
    const chosen = new Set(["a"]);
    assert.deepEqual([...openRows("d", true, chosen)], ["a"]);
    assert.deepEqual([...openRows("d", false, chosen)], ["a"]);
  });

  it("keeps a closed newest call closed once the participant closed it", () => {
    assert.deepEqual([...openRows("c", true, new Set())], []);
  });
});

describe("toggleRow", () => {
  it("takes over from the newest row: opening another keeps the newest open", () => {
    assert.deepEqual([...toggleRow("c", true, null, "a")].sort(), ["a", "c"]);
  });

  it("closes the newest row when the participant presses it", () => {
    assert.deepEqual([...toggleRow("c", true, null, "c")], []);
  });

  it("opens a row of a finished run, and a second press folds it", () => {
    const opened = toggleRow("c", false, null, "b");
    assert.deepEqual([...opened], ["b"]);
    assert.deepEqual([...toggleRow("c", false, opened, "b")], []);
  });

  it("does not change the set it was given", () => {
    const chosen = new Set(["a"]);
    toggleRow("c", false, chosen, "b");
    assert.deepEqual([...chosen], ["a"]);
  });
});
