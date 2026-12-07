// Stable releases only (the maintainer's version rules, 3 November 2026), with every
// pre-release the app installs named here and held to how it got in.
//
// A pre-release is allowed in two ways only:
// - Pinned by a stable parent: the parent is a stable release and requires it, so the lockfile
//   takes the parent's choice (gensync through @babel/core, for example).
// - The named exception below: a direct dependency whose upstream has no usable stable release
//   of the major the app uses, held at one exact version every test event ran, with its reason
//   and exit condition. Its own dependency tree comes with it.
// A new pre-release anywhere else fails this test, so adding one is a decision, not an accident.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const root = new URL("../", import.meta.url);
const manifest = JSON.parse(readFileSync(new URL("package.json", root), "utf8"));
const lock = JSON.parse(readFileSync(new URL("package-lock.json", root), "utf8"));

const PRE_RELEASE = /\d-(alpha|beta|rc|next|canary|preview|nightly|pre|dev)\b|^0\.0\.0-/;

/** Direct dependencies allowed at a pre-release, each with why and when it ends. */
const NAMED_EXCEPTIONS = {
  nitro: {
    version: "3.0.260610-beta",
    reason:
      "Nitro 3 has no usable stable release: 3.0.0 is deprecated for 3.0.1, which exists only " +
      "as alphas, and npm's latest tag is a release candidate. TanStack Start's server build " +
      "uses Nitro 3's Vite plugin, and every test event ran this exact build.",
    exit: "The first stable Nitro 3.x, proven on a test event after re:Invent 2026.",
  },
};

const packages = lock.packages;
const nameOf = (path) => path.split("node_modules/").at(-1);
const versionOf = (name) => packages[`node_modules/${name}`]?.version;

/** The installed packages that require `name`, as [name, version] pairs. */
function requirers(name) {
  return Object.entries(packages)
    .filter(([path]) => path !== "")
    .filter(([, entry]) =>
      [entry.dependencies, entry.optionalDependencies, entry.peerDependencies].some(
        (deps) => deps && name in deps,
      ),
    )
    .map(([path, entry]) => [nameOf(path), entry.version]);
}

/** Every installed package reachable from `name` through its dependencies. */
function treeOf(name, seen = new Set()) {
  if (seen.has(name)) return seen;
  seen.add(name);
  const entry = packages[`node_modules/${name}`] ?? {};
  for (const dep of Object.keys({ ...entry.dependencies, ...entry.optionalDependencies })) {
    treeOf(dep, seen);
  }
  return seen;
}

const installedPreReleases = Object.entries(packages)
  .filter(([path, entry]) => path !== "" && PRE_RELEASE.test(entry.version ?? ""))
  .map(([path, entry]) => [nameOf(path), entry.version]);

test("no direct dependency asks for a pre-release outside the named exceptions", () => {
  const direct = { ...manifest.dependencies, ...manifest.devDependencies };
  for (const [name, spec] of Object.entries(direct)) {
    const exception = NAMED_EXCEPTIONS[name];
    if (exception) {
      assert.equal(spec, exception.version, `${name} is pinned exactly to its named exception`);
      assert.equal(versionOf(name), exception.version, `${name}: the lockfile installs it`);
      assert.ok(exception.reason && exception.exit, `${name} records its reason and exit`);
    } else {
      assert.doesNotMatch(spec, PRE_RELEASE, `${name}@${spec} is a pre-release`);
    }
  }
});

test("every installed pre-release is named or pinned by a stable parent", () => {
  const excepted = new Set(Object.keys(NAMED_EXCEPTIONS).flatMap((name) => [...treeOf(name)]));
  const stray = installedPreReleases.filter(([name]) => {
    if (excepted.has(name)) return false;
    const parents = requirers(name);
    return parents.length === 0 || parents.some(([, version]) => PRE_RELEASE.test(version));
  });
  assert.deepEqual(stray, [], "a pre-release no stable parent pins needs a named exception");
});

test("the check catches a pre-release that nothing stable pins", () => {
  assert.match("2.0.0-alpha.7", PRE_RELEASE);
  assert.match("3.0.260610-beta", PRE_RELEASE);
  assert.match("1.0.0-rc.3", PRE_RELEASE);
  assert.doesNotMatch("^1.168.60", PRE_RELEASE);
  assert.doesNotMatch("2.13.6", PRE_RELEASE);
  assert.ok(treeOf("nitro").has("unstorage"), "nitro's own tree comes with its exception");
});
