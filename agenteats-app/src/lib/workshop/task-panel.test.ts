import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { DEFAULT_EVALUATE_VIEW, EVALUATE_VIEWS, isRememberedView, taskPanel } from "./task-panel";

describe("taskPanel", () => {
  it("gives the map to Customer impact and Return, and every other task its own panel", () => {
    assert.equal(taskPanel("impact"), "map");
    assert.equal(taskPanel("skill"), "skill");
    assert.equal(taskPanel("evaluate"), "evaluate");
    assert.equal(taskPanel("prove"), "recovery");
    assert.equal(taskPanel("operate"), "mechanism");
    assert.equal(taskPanel("return"), "map");
    assert.equal(taskPanel(null), "map");
  });
});

describe("Evaluate's views", () => {
  it("opens on the table and keeps the Trace and How it breaks one view away", () => {
    assert.equal(DEFAULT_EVALUATE_VIEW, "changes");
    assert.deepEqual(
      EVALUATE_VIEWS.map(([view]) => view),
      ["changes", "trace", "mechanism", "grader"],
    );
  });

  it("remembers only the views the participant picks", () => {
    assert.equal(isRememberedView("mechanism"), true);
    assert.equal(isRememberedView("trace"), true);
    assert.equal(isRememberedView("grader"), false);
    assert.equal(isRememberedView(null), false);
  });
});
