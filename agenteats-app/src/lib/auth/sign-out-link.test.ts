/* The Sign out control exists only where /logout ends a session.
 *
 * With the gate off, /logout answers 404 by design, so a link shown there would be a
 * dead control. The gate mode is server-only; the root loader carries the one fact. */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, it } from "node:test";

const SRC = join(import.meta.dirname, "..", "..");
const read = (...parts: string[]) => readFileSync(join(SRC, ...parts), "utf8");

describe("the sign-out link", () => {
  it("renders only when the Cognito gate can end a session", () => {
    const link = read("components", "sign-out-link.tsx");
    assert.match(link, /if \(!gate\.signOut\) return null/);
    assert.match(link, /action="\/logout"/);
    assert.match(link, /method="post"/);
    const mode = read("lib", "auth", "gate-mode.ts");
    assert.match(mode, /const gate = readAuthGate\(\);\s+const hosted = gate\.mode === "cognito";/);
    assert.match(mode, /import\("\.\/cognito\.server"\)/, "server-only module stays server-only");
  });

  it("is loaded once per page load by the root route", () => {
    const root = read("routes", "__root.tsx");
    assert.match(root, /loader: async \(\) => \(\{ gate: await getGateMode\(\) \}\)/);
    assert.match(root, /staleTime: Infinity/);
  });

  it("appears in both the storefront footer and the Incident Lab header", () => {
    assert.match(read("components", "site", "site-footer.tsx"), /<SignOutLink/);
    assert.match(read("components", "ops", "ops-chrome.tsx"), /<SignOutLink/);
  });
});
