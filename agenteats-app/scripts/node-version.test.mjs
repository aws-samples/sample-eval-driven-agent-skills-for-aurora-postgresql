// CI, a laptop and the app's checks run the one Node release the repository names in `.nvmrc`
// (CI's setup-node reads the same file), so a newer patch release cannot reach CI unannounced.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

test("this Node is the release .nvmrc names", () => {
  const pinned = readFileSync(new URL("../../.nvmrc", import.meta.url), "utf8").trim();
  assert.match(pinned, /^22\.\d+\.\d+$/, `.nvmrc names ${pinned}`);
  assert.equal(
    process.version,
    `v${pinned}`,
    `run the checks on Node ${pinned} (nvm install ${pinned}), as CI does`,
  );
});
