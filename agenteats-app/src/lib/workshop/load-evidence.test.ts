import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  arrivalSkill,
  forgetEvidence,
  keepEvidence,
  readEvidence,
  restoredSkill,
} from "./load-evidence.ts";
import type { SkillFile, WorkspaceResult } from "./workspace-files.ts";

function memory() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => void values.set(key, value),
    removeItem: (key: string) => void values.delete(key),
  };
}
const refusing = {
  getItem: () => {
    throw new Error("SecurityError");
  },
  setItem: () => {
    throw new Error("QuotaExceededError");
  },
  removeItem: () => {
    throw new Error("SecurityError");
  },
};
const A = "a".repeat(64);
const B = "b".repeat(64);
const LINT = { passed: true, problems: [] };
const kept = { sha256: A, loadedAt: "2026-09-28T14:14:00.000Z", lint: LINT };
const skill = (sha256: string): WorkspaceResult<"skill"> => ({
  state: "ok",
  value: {
    lab: "friday",
    file: "SKILL.md",
    sha256,
    modified_at: "2026-09-28T14:10:00Z",
    text: "# Skill\n",
    lint: LINT,
  } as SkillFile,
});

describe("the evidence of the last explicit load", () => {
  it("is kept per lab and read back, and anything else stored is ignored", () => {
    const store = memory();
    assert.equal(readEvidence(store, "skill", "friday"), null);
    keepEvidence(store, "skill", "friday", kept);
    assert.deepEqual(readEvidence(store, "skill", "friday"), kept);
    assert.equal(readEvidence(store, "skill", "midweek"), null, "each lab keeps its own");
    store.setItem("agenteats-skill-evidence:midweek", '{"sha256":"not a hash"}');
    assert.equal(readEvidence(store, "skill", "midweek"), null);
    forgetEvidence(store, "skill", "friday");
    assert.equal(readEvidence(store, "skill", "friday"), null);
  });

  it("survives a browser that refuses storage", () => {
    assert.doesNotThrow(() => keepEvidence(refusing, "skill", "friday", kept));
    assert.doesNotThrow(() => forgetEvidence(refusing, "skill", "friday"));
    assert.equal(readEvidence(refusing, "skill", "friday"), null);
    assert.equal(readEvidence(undefined, "skill", "friday"), null);
  });
});

describe("a fresh read on arrival", () => {
  it("restores the skill with the lint the fresh read returned, never the stored verdict", () => {
    const failing = {
      passed: false,
      problems: [{ level: "error" as const, line: 1, message: "Missing: Validation" }],
    };
    const read = (lint: typeof failing | null) => {
      const fresh = skill(A);
      assert.equal(fresh.state, "ok");
      return { ...fresh.value, lint };
    };
    assert.deepEqual(restoredSkill(kept, read(failing)), { ...kept, lint: failing });
    assert.deepEqual(restoredSkill({ ...kept, lint: null }, read(LINT)), kept);
    assert.deepEqual(restoredSkill(kept, read(null)), { ...kept, lint: null });
  });

  it("takes the saved file with its fresh lint on arrival, whatever this browser kept", () => {
    const now = "2026-10-30T13:40:00.000Z";
    assert.deepEqual(arrivalSkill(null, skill(B), now), { sha256: B, loadedAt: now, lint: LINT });
    assert.deepEqual(arrivalSkill(kept, skill(A), now), kept, "the same file keeps its load time");
    assert.deepEqual(
      arrivalSkill(kept, skill(B), now),
      { sha256: B, loadedAt: now, lint: LINT },
      "a file changed elsewhere is taken as saved, not left as the older load",
    );
    assert.equal(arrivalSkill(kept, { state: "missing" }, now), null);
    for (const state of ["signed-out", "refused", "unavailable"] as const)
      assert.equal(arrivalSkill(kept, { state }, now), null, state);
  });
});
