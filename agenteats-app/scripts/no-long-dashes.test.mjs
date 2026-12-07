import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { extname, join } from "node:path";
import test from "node:test";

const ROOT = new URL("..", import.meta.url).pathname;
const SOURCE_EXTENSIONS = new Set([".css", ".json", ".ts", ".tsx"]);

function sourceFiles(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return sourceFiles(path);
    return SOURCE_EXTENSIONS.has(extname(entry.name)) ? [path] : [];
  });
}

test("app source and favicon use ASCII hyphens", () => {
  const files = [...sourceFiles(join(ROOT, "src")), join(ROOT, "public/favicon.svg")];
  const offenders = files.filter((path) => /[\u2013\u2014]/u.test(readFileSync(path, "utf8")));

  assert.deepEqual(offenders, []);
});
