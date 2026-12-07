// Advisories the app answers with an npm override, held here (the maintainer's version rules, 3
// November 2026): no installed copy of the package may fall in the advisory's vulnerable range,
// and every override names one exact version. Each entry records why an override was needed and
// when it can go.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const root = new URL("../", import.meta.url);
const manifest = JSON.parse(readFileSync(new URL("package.json", root), "utf8"));
const lock = JSON.parse(readFileSync(new URL("package-lock.json", root), "utf8"));

/** Each advisory with the range GitHub lists as vulnerable: at least `from`, below `fixed`. */
const ADVISORIES = [
  {
    id: "GHSA-g3hv-75wg-m249",
    name: "minimatch",
    from: "7.0.0",
    fixed: "11.0.1",
    reason:
      "A glob denial of service in a development-only copy. typescript-eslint 8.72.1, the newest " +
      "on 6 November 2026, still requires ^10.2.2, so the override is scoped to " +
      "@typescript-eslint/typescript-estree. ESLint's own 3.x copy is outside the range.",
    exit: "A typescript-eslint release that requires minimatch 11.0.1 or later; then drop it.",
  },
];

const parts = (version) => version.split(/[-+]/)[0].split(".").map(Number);

function compare(a, b) {
  const [left, right] = [parts(a), parts(b)];
  for (let index = 0; index < 3; index += 1) {
    if (left[index] !== right[index]) return left[index] - right[index];
  }
  return 0;
}

const vulnerable = (version, { from, fixed }) =>
  compare(version, from) >= 0 && compare(version, fixed) < 0;

/** Every installed copy of `name`, as [lock path, version] pairs. */
const copiesOf = (name) =>
  Object.entries(lock.packages)
    .filter(([path]) => path.endsWith(`node_modules/${name}`))
    .map(([path, entry]) => [path, entry.version]);

/** Every version string an override sets, however deeply it is scoped. */
function overrideVersions(overrides, scope = []) {
  return Object.entries(overrides).flatMap(([name, value]) =>
    typeof value === "string"
      ? [[[...scope, name].join(" > "), value]]
      : overrideVersions(value, [...scope, name]),
  );
}

test("no installed copy falls in an answered advisory's vulnerable range", () => {
  for (const advisory of ADVISORIES) {
    const copies = copiesOf(advisory.name);
    assert.ok(
      copies.length > 0,
      `${advisory.name} is installed, so the check has something to read`,
    );
    const exposed = copies.filter(([, version]) => vulnerable(version, advisory));
    assert.deepEqual(
      exposed,
      [],
      `${advisory.id}: ${advisory.name} copies in the vulnerable range`,
    );
    assert.ok(advisory.reason && advisory.exit, `${advisory.id} records its reason and exit`);
  }
});

test("every override names one exact version", () => {
  const versions = overrideVersions(manifest.overrides ?? {});
  assert.ok(versions.length > 0, "the manifest has overrides to check");
  for (const [scope, version] of versions) {
    assert.match(version, /^\d+\.\d+\.\d+$/, `override ${scope} is ${version}, not one version`);
  }
});

test("the range check catches the copy the advisory was raised on and nothing outside it", () => {
  const [minimatch] = ADVISORIES;
  assert.ok(vulnerable("10.2.6", minimatch));
  assert.ok(vulnerable("7.0.0", minimatch));
  assert.ok(!vulnerable("11.0.1", minimatch));
  assert.ok(!vulnerable("11.0.5", minimatch));
  assert.ok(!vulnerable("3.1.5", minimatch));
});
