/* The version a skill shows is the version its file declares.
 *
 * Every skill under `skills/` starts at 1.0.0: that is the baseline participants evolve from. */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

import { resolveRelayTarget } from "./relay-contract.ts";

const REPO = join(import.meta.dirname, "..", "..", "..", "..");
const SKILLS_DIR = join(REPO, "skills");

function declaredVersion(path: string): string | null {
  const text = readFileSync(path, "utf8");
  const match = /^---\n([\s\S]*?)\n---/.exec(text);
  if (!match) return null;
  const line = match[1].split("\n").find((entry) => entry.startsWith("version:"));
  return line ? line.slice("version:".length).trim() : null;
}

function skillIds(): string[] {
  return readdirSync(SKILLS_DIR).filter(
    (entry) => !entry.startsWith("_") && existsSync(join(SKILLS_DIR, entry, "SKILL.md")),
  );
}

describe("skill versions", () => {
  it("start every skill at 1.0.0 in its own file", () => {
    const ids = skillIds();
    assert.ok(ids.length >= 5, `expected the skills under skills/, found ${ids.join(", ")}`);
    for (const id of ids) {
      const path = join(SKILLS_DIR, id, "SKILL.md");
      assert.equal(declaredVersion(path), "1.0.0", `${id} is not at the 1.0.0 baseline`);
    }
    assert.equal(
      declaredVersion(join(SKILLS_DIR, "connection-and-session", "SKILL.baseline.md")),
      "1.0.0",
      "the reset baseline is the same starting version",
    );
  });

  it("reach the backend catalog through the closed relay", () => {
    assert.deepEqual(resolveRelayTarget("GET", "skills"), {
      upstreamPath: "/skills",
      acceptsBody: false,
    });
  });
});
