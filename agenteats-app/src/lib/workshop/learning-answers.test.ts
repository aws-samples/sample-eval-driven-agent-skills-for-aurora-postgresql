import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { parseRead } from "./learning-answers";

describe("the reveals a participant has read", () => {
  it("reads back the check IDs it stored", () => {
    assert.deepEqual(
      [...parseRead('["predict-symptom","predict-finish"]')],
      ["predict-symptom", "predict-finish"],
    );
  });

  it("treats nothing stored, a damaged value or another shape as nothing read", () => {
    for (const raw of [null, "", "{", '{"predict-symptom":true}', "42"])
      assert.equal(parseRead(raw).size, 0, String(raw));
    assert.deepEqual([...parseRead('["predict-symptom",3,null]')], ["predict-symptom"]);
  });
});
