import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { toastDock } from "./order-toast.ts";

describe("where the storefront's order note docks from 1024 px", () => {
  it("covers a view, never an editor's Save or the step column's Next", () => {
    for (const step of ["impact", "operate", "return"] as const)
      assert.equal(toastDock(step), "left", step);
    for (const step of ["skill", "evaluate", "prove"] as const)
      assert.equal(toastDock(step), "right", step);
    assert.equal(toastDock(null), "left");
  });
});
