// Advisories the app has answered, held here (the maintainer's version rules, 3 November 2026):
// no installed copy of the package may fall in the advisory's vulnerable range, and every
// override names one exact version. Each entry records how it was answered and when that answer
// can go.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const root = new URL("../", import.meta.url);
const manifest = JSON.parse(readFileSync(new URL("package.json", root), "utf8"));
const lock = JSON.parse(readFileSync(new URL("package-lock.json", root), "utf8"));

const KEEP_OUT = "None needed: the entry keeps a vulnerable copy from coming back.";
const MINIMATCH_EXIT =
  "Upgrading typescript-eslint to a release that requires minimatch 11.0.1 or later, then " +
  "dropping the override. 8.74.0, the newest on 7 December 2026, requires ^11.0.1; that upgrade " +
  "is its own change.";
const MINIMATCH_DECEMBER =
  "Development only, in the copy the typescript-estree override installs. The override moved " +
  "from 11.0.5 to 11.0.10, the newest 11.0.x on 7 December 2026, which has the same dependencies.";
const CROSS_SPAWN =
  "Development only, under ESLint, and Windows only. ESLint 9.39.5 asks for ^7.0.6, so the " +
  "lockfile takes 7.1.2, the newest 7.x on 7 December 2026, with no override.";
const CROSS_SPAWN_EXIT = KEEP_OUT;

const VITE =
  "The build tool. The flaw needs its development server on a network; events serve the built app " +
  "and vite.config.ts binds that server to this machine. 8.2.5 was never released, so the " +
  "lockfile takes 8.2.6, the newest 8.2.x on 22 December 2026.";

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
    exit: MINIMATCH_EXIT,
  },
  {
    id: "GHSA-cf2h-pxjq-68xw",
    name: "minimatch",
    from: "11.0.0",
    fixed: "11.0.7",
    reason: `Quadratic compile time for long wildcard patterns. ${MINIMATCH_DECEMBER}`,
    exit: MINIMATCH_EXIT,
  },
  {
    id: "GHSA-hqmv-qgp3-jx75",
    name: "minimatch",
    from: "11.0.3",
    fixed: "11.0.8",
    reason: `A global pattern cache that keeps large expansions. ${MINIMATCH_DECEMBER}`,
    exit: MINIMATCH_EXIT,
  },
  {
    id: "GHSA-c859-jr93-m5j4",
    name: "minimatch",
    from: "7.4.0",
    fixed: "11.0.8",
    reason: `minimatch.escape() output that matches more or less than the literal. ${MINIMATCH_DECEMBER}`,
    exit: MINIMATCH_EXIT,
  },
  {
    id: "GHSA-ghv9-86vm-4v8m",
    name: "cross-spawn",
    from: "7.0.0",
    fixed: "7.1.0",
    reason: `Command injection when spawning batch files. ${CROSS_SPAWN}`,
    exit: CROSS_SPAWN_EXIT,
  },
  {
    id: "GHSA-m6qr-m48x-3xhh",
    name: "cross-spawn",
    from: "7.0.4",
    fixed: "7.1.0",
    reason: `Argument injection through backslashes before a double quote. ${CROSS_SPAWN}`,
    exit: CROSS_SPAWN_EXIT,
  },
  {
    id: "GHSA-w3gc-668g-rf8f",
    name: "cross-spawn",
    from: "7.0.0",
    fixed: "7.1.1",
    reason: `Command injection when the command is not a plain executable. ${CROSS_SPAWN}`,
    exit: CROSS_SPAWN_EXIT,
  },
  {
    id: "GHSA-p4f5-76q4-ffq7",
    name: "vite",
    from: "8.2.0",
    fixed: "8.2.5",
    reason: `Remote code execution through a networked development server. ${VITE}`,
    exit: KEEP_OUT,
  },
  {
    id: "GHSA-rfgr-cjwv-66j6",
    name: "semver",
    from: "6.0.0",
    fixed: "6.3.2",
    reason: "Slow parsing of a long crafted version range, in build and lint tools that read none.",
    exit: KEEP_OUT,
  },
  {
    id: "GHSA-rfgr-cjwv-66j6",
    name: "semver",
    from: "7.0.0",
    fixed: "7.8.6",
    reason: "The same advisory's 7.x range.",
    exit: KEEP_OUT,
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

test("the December ranges catch the copies they were raised on and pass the fixed ones", () => {
  const exposed = (name, version) =>
    ADVISORIES.filter((advisory) => advisory.name === name && vulnerable(version, advisory)).map(
      ({ id }) => id,
    );
  assert.deepEqual(exposed("minimatch", "11.0.5"), [
    "GHSA-cf2h-pxjq-68xw",
    "GHSA-hqmv-qgp3-jx75",
    "GHSA-c859-jr93-m5j4",
  ]);
  assert.deepEqual(exposed("minimatch", "11.0.7"), ["GHSA-hqmv-qgp3-jx75", "GHSA-c859-jr93-m5j4"]);
  assert.deepEqual(exposed("minimatch", "11.0.8"), []);
  assert.deepEqual(exposed("minimatch", "11.0.10"), []);
  assert.deepEqual(exposed("minimatch", "3.1.5"), []);
  assert.deepEqual(exposed("cross-spawn", "7.0.6"), [
    "GHSA-ghv9-86vm-4v8m",
    "GHSA-m6qr-m48x-3xhh",
    "GHSA-w3gc-668g-rf8f",
  ]);
  assert.deepEqual(exposed("cross-spawn", "7.1.0"), ["GHSA-w3gc-668g-rf8f"]);
  assert.deepEqual(exposed("cross-spawn", "7.1.2"), []);
});

test("the development server answers this machine only, unless someone passes --host", () => {
  const config = readFileSync(new URL("vite.config.ts", root), "utf8");
  const hosts = [...config.matchAll(/\bhost: "([^"]*)"/g)].map((match) => match[1]);
  assert.deepEqual(hosts, ["127.0.0.1", "127.0.0.1"], "the server and preview binds");
});
