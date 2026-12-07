import assert from "node:assert/strict";
import { readFile, access } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";
import test from "node:test";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (name) => readFile(path.join(root, name), "utf8");

async function documents() {
  const paths = {
    exercises: "docs/workshop-exercises.md",
    incident: "docs/incident-lab.md",
    ui: "docs/participant-ui-contract.md",
    comparison: "docs/skill-comparison.md",
    maintenance: "docs/storefront-mechanisms.md",
    runtime: "docs/runtime-truth-contract.md",
    spec: "contentspec.yaml",
  };
  return Object.fromEntries(await Promise.all(Object.entries(paths).map(async ([key, value]) => [key, await read(value)])));
}

test("the preview manifest and navigation select current participant guides", async () => {
  const docs = await documents();
  assert.match(docs.spec, /path: docs\/workshop-exercises\.md/);
  assert.doesNotMatch(docs.spec, /workshop-labs|workshop-facilitator-runbook/);
  for (const name of ["docs/README.md", "docs/workshop-setup.md", "docs/participant-ui-contract.md"]) {
    const text = await read(name);
    assert.match(text, /workshop-exercises\.md/);
    assert.doesNotMatch(text, /\]\([^)]*(?:workshop-labs|workshop-facilitator-runbook)\.md/);
  }
  for (const retired of ["docs/workshop-labs.md", "docs/workshop-facilitator-runbook.md"]) {
    await assert.rejects(access(path.join(root, retired)), { code: "ENOENT" });
  }
});

test("all three canonical incidents have current skills and separate customer recovery proof", async () => {
  const contract = JSON.parse(await read("experiments/scenarios/scenarios.json"));
  assert.deepEqual(contract.scenarios.map(({ id }) => id), ["midweek", "friday", "superbowl"]);
  const { exercises, incident } = await documents();
  for (const { title } of contract.scenarios) assert.ok(incident.includes(title), title);
  for (const skill of [
    "experiments/scenarios/live-midweek/comparison/skill/SKILL.md",
    "experiments/scenarios/skills/friday/SKILL.md",
    "experiments/scenarios/skills/superbowl/SKILL.md",
  ]) await access(path.join(root, skill));
  assert.match(exercises, /Midweek[\s\S]*configuration[\s\S]*Friday[\s\S]*settlement[\s\S]*Super Bowl[\s\S]*kitchen/);
  assert.match(incident, /accepted requests against committed Aurora orders/);
  assert.match(incident, /Two effective payments fail/);
  assert.match(incident, /issuing a second effective ticket fails/);
});

test("the documented authoring loop freezes real files and refuses stale evidence", async () => {
  const { exercises } = await documents();
  for (const command of ["init", "inspect", "check", "solution", "submit"]) {
    assert.ok(exercises.includes(`scripts/workshop.py ${command} midweek`), command);
  }
  assert.match(exercises, /submit SCENARIO/);
  assert.match(exercises, /Regression rejects[\s\S]{0,80}changed files/);
  assert.match(exercises, /keeps the worksheet/);
  assert.match(exercises, /unfinished participant[\s\S]{0,30}code, not an agent's answer/);
  assert.match(exercises, /no AWS\/model calls or database changes/);
  assert.match(exercises, /evaluates no skill semantics/);
});

test("Midweek documents live comparisons and separate recovery-gate practice", async () => {
  const { exercises } = await documents();
  for (const command of ["lint", "check", "submit"]) {
    assert.ok(exercises.includes(`scripts/workshop.py ${command} midweek`), command);
  }
  assert.match(exercises, /labs\/01-midweek-munch\/runbook\.md/);
  assert.match(exercises, /Tags name controls; they grant no permission/);
  assert.match(exercises, /Cognito authorizes AgentCore/);
  assert.match(exercises, /Explain ties, failures and disputes/);
  assert.match(exercises, /retired frozen-evidence[\s\S]{0,100}commands[\s\S]{0,30}refuse/);
  assert.match(exercises, /no completion[\s\S]{0,30}checkbox/);
});

test("model comparison and illustrative scenes never become execution proof", async () => {
  const { comparison, incident, ui } = await documents();
  assert.match(comparison, /same source revision, model, tools and configured Aurora target/);
  assert.match(comparison, /fresh AgentCore session/);
  assert.match(comparison, /Reviewers assess recommendations,[\s\S]{0,30}not execution/);
  assert.match(comparison, /tie, regression, disagreement or unavailable[\s\S]{0,30}observation is a result/);
  assert.match(incident, /seven|Seven/);
  assert.match(incident, /read-only `\/agenteats\/week`/);
  assert.match(incident, /accepts no browser uploads or execution/);
  assert.match(incident, /never changes to recovered/);
  assert.match(ui, /Reject stale, malformed and cross-scenario/);
  assert.match(ui, /stored[\s\S]{0,30}in this browser/);
  assert.match(ui, /never credentials/);
});

test("storefront persistence, isolation and accessibility are explicit", async () => {
  const { ui } = await documents();
  assert.match(ui, /one real storefront[\s\S]{0,15}order during the Introduction/);
  assert.match(ui, /no scenario selector, event selector, Reset or Replay control in checkout/);
  assert.match(ui, /lost response does[\s\S]{0,20}not prove rollback/);
  assert.match(ui, /keep the bag and request ID/);
  assert.match(ui, /database clock/);
  assert.match(ui, /scheduled workshop stages/);
  assert.match(ui, /visible keyboard focus/);
  assert.match(ui, /reduced motion/i);
  assert.match(ui, /client bundles never receive/);
});

test("retained tooling keeps its safety, calibration and rehearsal boundaries", async () => {
  const { maintenance, runtime } = await documents();
  assert.match(maintenance, /280,000 orders/);
  assert.match(maintenance, /2,598,378 generated[\s\S]{0,10}rows/);
  assert.match(maintenance, /2\.55M-row[\s\S]{0,100}not orders/);
  assert.match(maintenance, /Never open or change[\s\S]{0,10}a security group/);
  assert.match(maintenance, /expired lease becomes inconclusive/);
  assert.match(maintenance, /PID is retrieval evidence/);
  assert.match(maintenance, /checkpoint_loaded[\s\S]{0,50}conditional/);
  assert.match(maintenance, /human fresh-event rehearsal/);
  assert.match(maintenance, /Automated startup/);
  assert.match(maintenance, /INCONCLUSIVE[\s\S]{0,100}contract violation is `FAIL`/);
  assert.doesNotMatch(maintenance, /2[.,]55\s*(?:M|million)[ -]?orders/i);
  assert.match(maintenance, /participant's order[\s\S]{0,70}excludes it from deterministic/);
  assert.match(runtime, /Reset and Replay are idempotent/);
  assert.match(runtime, /artifact fingerprint is the intended variable/);
  assert.match(runtime, /INCONCLUSIVE[\s\S]{0,40}never an evaluator `FAIL`/);
  assert.match(runtime, /known-good recovery command/);
  for (const boundary of ["Aurora", "AgentCore", "Cedar", "publication", "managed invocation"]) {
    assert.ok(runtime.split("## Retained hosted-proof requirements")[1].includes(boundary), boundary);
  }
});

test("the current facilitator schedule covers the complete 120-minute guided week", async () => {
  const brief = await read("workshop.md");
  const rows = [...brief.matchAll(/^\| (\d+)[–-](\d+)(?: minutes)? \| ([^|]+) \|/gm)];
  assert.deepEqual(rows.map((row) => [Number(row[1]), Number(row[2])]), [
    [0, 15], [15, 25], [25, 60], [60, 80], [80, 115], [115, 120],
  ]);
  assert.deepEqual(rows.slice(2, 4).map((row) => row[3].trim()), ["Midweek Munch", "Friday Frenzy"]);
  assert.equal(rows[4][3].trim(), "Super Bowl Sunday");
  assert.match(brief, /planning budgets[\s\S]{0,100}human fresh-event rehearsal/);
  assert.match(brief, /no participant comparison completed/);
});
