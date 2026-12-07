/**
 * The app is published in a public aws-samples repository and is served to
 * workshop participants. No page may load or execute a script from a host we
 * do not control, and no source file may carry the URL of one.
 */
import assert from "node:assert/strict";
import { mkdtempSync, readFileSync, readdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { basename, extname, join } from "node:path";
import test from "node:test";
import { injectPwaHead } from "./pwa-shared.mjs";

const ROOT = new URL("..", import.meta.url).pathname;
const SOURCE_EXTENSIONS = new Set([".html", ".mjs", ".mts", ".ts", ".tsx"]);
const SCANNED_DIRECTORIES = ["scripts", "server", "src"];
const THIS_FILE = basename(new URL(import.meta.url).pathname);
const EMPTY_WORKSPACE = mkdtempSync(join(tmpdir(), "no-third-party-scripts-"));

// The document head may reach exactly these hosts, for the workshop fonts.
const ALLOWED_HEAD_HOSTS = new Set(["fonts.googleapis.com", "fonts.gstatic.com"]);
const CROSS_ORIGIN_SCRIPT_TAG = /<script\b[^>]*\bsrc\s*=\s*["'`]((?:https?:)?\/\/[^"'`]+)["'`]/gi;
const CROSS_ORIGIN_SCRIPT_URL = /https?:\/\/[^\s"'`<>]+\.m?js\b/gi;

function sourceFiles(directory) {
  return readdirSync(directory, { withFileTypes: true }).flatMap((entry) => {
    const path = join(directory, entry.name);
    if (entry.isDirectory()) return sourceFiles(path);
    if (entry.name === THIS_FILE) return [];
    return SOURCE_EXTENSIONS.has(extname(entry.name)) ? [path] : [];
  });
}

test("injected head chrome loads no cross-origin script", () => {
  const out = injectPwaHead("<html><head><title>x</title></head><body></body></html>", {
    cwd: EMPTY_WORKSPACE,
    projectId: "proj-123",
  });

  const scriptSources = [...out.matchAll(/<script\b[^>]*\bsrc\s*=\s*"([^"]+)"/gi)].map(
    (match) => match[1],
  );
  const crossOrigin = scriptSources.filter((src) => /^(?:https?:)?\/\//i.test(src));

  assert.deepEqual(crossOrigin, []);
});

test("runtime source contains no retired preview platform dependencies", () => {
  const files = SCANNED_DIRECTORIES.flatMap((directory) =>
    sourceFiles(join(ROOT, directory)),
  ).filter((path) => !/\.test\.[cm]?[jt]sx?$/.test(path));
  const offenders = files.filter((path) =>
    /grok|better-auth|pglite/i.test(readFileSync(path, "utf8")),
  );
  assert.deepEqual(offenders, []);
});

test("no source file loads a cross-origin script by tag or URL", () => {
  const files = SCANNED_DIRECTORIES.flatMap((directory) => sourceFiles(join(ROOT, directory)));
  const offenders = files.flatMap((path) => {
    const text = readFileSync(path, "utf8");
    const tags = [...text.matchAll(CROSS_ORIGIN_SCRIPT_TAG)].map((match) => match[1]);
    const urls = /\.test\.[cm]?[jt]sx?$/.test(path)
      ? []
      : [...text.matchAll(CROSS_ORIGIN_SCRIPT_URL)].map((match) => match[0]);
    return [...tags, ...urls].map((source) => `${path}: ${source}`);
  });

  assert.deepEqual(offenders, []);
});

test("the document head reaches only the font hosts", () => {
  const head = readFileSync(join(ROOT, "src/routes/__root.tsx"), "utf8");
  const hosts = [...head.matchAll(/https?:\/\/([a-z0-9.-]+)/gi)].map((match) => match[1]);
  const offenders = hosts.filter((host) => !ALLOWED_HEAD_HOSTS.has(host));

  assert.deepEqual(offenders, []);
});
