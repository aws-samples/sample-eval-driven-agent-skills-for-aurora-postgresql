import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { useCreateFilesShown } from "./create-files-shown";
import { givesWayToCreate, stepFilesMissing } from "./files-missing";
import { STEP_IDS } from "./steps";

const NONE = { skill: false, evaluator: false };

describe("a task whose own file is missing", () => {
  it("is Write skill when SKILL.md is missing and Prove recovery when evaluator.py is", () => {
    assert.equal(stepFilesMissing("skill", { ...NONE, skill: true }), true);
    assert.equal(stepFilesMissing("prove", { ...NONE, evaluator: true }), true);
  });

  it("is no other task, and no task while every file is there", () => {
    for (const step of STEP_IDS) assert.equal(stepFilesMissing(step, NONE), false, step);
    assert.equal(stepFilesMissing("prove", { ...NONE, skill: true }), false);
    assert.equal(stepFilesMissing("skill", { ...NONE, evaluator: true }), false);
    assert.equal(stepFilesMissing("operate", { skill: true, evaluator: true }), false);
  });
});

const source = (name: string) =>
  readFileSync(new URL(`../../components/ops/${name}`, import.meta.url), "utf8");

describe("the one filled action while a file is missing", () => {
  it("is Create my files, drawn filled", () => {
    const create = source("create-files.tsx");
    assert.match(create, /data-skill-create-run\s+className=\{PRIMARY\}/);
    assert.doesNotMatch(create, /\bACTION\b/);
  });

  it("leaves a task's own card buttons outlined meanwhile", () => {
    const relay = source("relay-action.tsx");
    assert.match(relay, /useStepFilesMissing\(stepOf\(card\)\)/);
    assert.match(relay, /&& !filesMissing/);
  });
});

describe("a card button gives way only to a Create my files that is on screen", () => {
  it("keeps the card filled when no Create my files shows", () => {
    assert.equal(givesWayToCreate(true, 0), false);
    assert.equal(givesWayToCreate(false, 2), false);
    assert.equal(givesWayToCreate(true, 1), true);
  });

  it("counts the buttons on screen and forgets each when it leaves", () => {
    const { show } = useCreateFilesShown.getState();
    const first = show();
    const second = show();
    assert.equal(useCreateFilesShown.getState().count, 2);
    first();
    second();
    assert.equal(useCreateFilesShown.getState().count, 0);
  });
});
