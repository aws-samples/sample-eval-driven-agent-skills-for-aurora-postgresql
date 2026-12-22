import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { BROWSER_SUITES, browserJobs } from "./browser-suites.mjs";
import { dealSteps, readPart, runSteps, suiteStep } from "./suite-steps.mjs";

const quiet = async (run) => {
  const log = console.log;
  console.log = () => {};
  try {
    return await run();
  } finally {
    console.log = log;
  }
};

test("the parts of a suite together run every step once, in the suite's order", async () => {
  for (const of of [1, 2, 3, 4]) {
    const ran = [];
    for (let part = 1; part <= of; part += 1) {
      const mine = [];
      const steps = [40, 1, 98, 3, 98, 7, 12].map((seconds, index) =>
        suiteStep(`step ${index}`, async () => mine.push(index), seconds),
      );
      await quiet(() => runSteps(steps, `${part}/${of}`));
      assert.deepEqual(
        mine,
        [...mine].sort((a, b) => a - b),
      );
      ran.push(...mine);
    }
    assert.deepEqual(
      ran.sort((a, b) => a - b),
      [0, 1, 2, 3, 4, 5, 6],
      `${of} parts`,
    );
  }
});

test("a part ends on its own line, and only a whole run may use the suite's", async () => {
  const steps = [suiteStep("a", async () => {}), suiteStep("b", async () => {})];
  assert.equal(await quiet(() => runSteps(steps, "")), null);
  assert.equal(await quiet(() => runSteps(steps, "2/2")), "PASS: part 2 of 2, 1 of 2 steps.");
});

test("a failing step fails its part", async () => {
  const steps = [suiteStep("a", () => Promise.reject(new Error("broken")))];
  await assert.rejects(
    quiet(() => runSteps(steps, "")),
    /broken/,
  );
});

test("a part that cannot be right is refused, so nothing passes by running nothing", async () => {
  for (const value of ["0/3", "4/3", "3", "1/0", "a/b", "1/3/2"])
    assert.throws(() => readPart(value), /AGENTEATS_UI_PART/, value);
  await assert.rejects(runSteps([suiteStep("a", async () => {})], "2/2"), /cannot fill/);
  const twice = [suiteStep("a", async () => {}), suiteStep("a", async () => {})];
  await assert.rejects(runSteps(twice, ""), /repeat/);
});

test("steps are dealt by time, not by count", () => {
  const steps = [90, 30, 30, 30].map((seconds, index) =>
    suiteStep(String(index), async () => {}, seconds),
  );
  assert.deepEqual(
    dealSteps(steps, 2).map((part) => part.map((item) => item.name)),
    [["0"], ["1", "2", "3"]],
  );
});

test("CI runs every part of every browser suite, and only a suite with steps is shared", () => {
  const scripts = JSON.parse(readFileSync("package.json", "utf8")).scripts;
  const local = Object.keys(scripts)
    .filter((name) => name.startsWith("test:e2e:"))
    .map((name) => name.slice("test:e2e:".length))
    // `live` drives a deployed storefront, so neither CI nor this list can run it.
    .filter((name) => name !== "live");
  assert.deepEqual(local.sort(), Object.keys(BROWSER_SUITES).sort());
  const workflow = readFileSync("../.github/workflows/ci.yml", "utf8");
  const listed = [...workflow.matchAll(/- \{ suite: (\w+), part: (\d+\/\d+) \}/g)].map(
    ([, suite, part]) => `${suite} ${part}`,
  );
  assert.deepEqual(
    listed.sort(),
    browserJobs()
      .map(({ suite, part }) => `${suite} ${part}`)
      .sort(),
  );
  for (const [suite, parts] of Object.entries(BROWSER_SUITES)) {
    const file = scripts[`test:e2e:${suite}`].split(" ").at(-1);
    const shared = /await runSteps\(/.test(readFileSync(file, "utf8"));
    assert.equal(shared, parts > 1, `${suite}: a suite without steps would run whole in each part`);
  }
});
