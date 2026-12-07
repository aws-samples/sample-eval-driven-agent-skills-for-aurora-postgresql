import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { glob } from "node:fs/promises";
import { test } from "node:test";

const FORBIDDEN = [
  "Order #48-2117",
  "arriving 6:41 PM",
  "Orders tonight",
  "applied tonight",
  "Workshop simulation",
  "Demo data",
  "Math.random",
  "Try WHISTLE",
  "Try REDHOOK",
  "Try KICKOFF",
  "What people are saying",
  "routed by an agent",
  "Follow your courier on the map",
];

test("participant storefront contains no invented runtime claims", async () => {
  for await (const path of glob("src/**/*.{ts,tsx}", { cwd: new URL("..", import.meta.url) })) {
    const source = await readFile(new URL(`../${path}`, import.meta.url), "utf8");
    for (const text of FORBIDDEN) {
      assert.equal(source.includes(text), false, `${path} contains ${text}`);
    }
  }
});

test("participant routes do not import the simulator application", async () => {
  for await (const path of glob("src/routes/**/*.{ts,tsx}", {
    cwd: new URL("..", import.meta.url),
  })) {
    const source = await readFile(new URL(`../${path}`, import.meta.url), "utf8");
    assert.equal(source.includes("@/lib/sim"), false, `${path} imports simulator state`);
    assert.equal(
      source.includes("@/components/app"),
      false,
      `${path} imports the replay application`,
    );
  }
});
