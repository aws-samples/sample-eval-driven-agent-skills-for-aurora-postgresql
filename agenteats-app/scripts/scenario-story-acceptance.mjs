import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";

const reference = JSON.parse(
  await readFile(new URL("../../experiments/scenarios/scenarios.json", import.meta.url), "utf8"),
);
const repository = (path) => readFile(new URL(`../../${path}`, import.meta.url), "utf8");
/** Each lab's folder under `labs/`, keyed by the lab its manifest names. */
export const FOLDERS = Object.fromEntries(
  readdirSync(new URL("../../labs/", import.meta.url), { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => [
      JSON.parse(
        readFileSync(new URL(`../../labs/${entry.name}/lab.json`, import.meta.url), "utf8"),
      ).lab,
      entry.name,
    ]),
);

/** A lab runs the six-task authoring flow when its manifest and scaffold ship. */
export function hasLabFlow(id) {
  return ["lab.json", "SKILL.scaffold.md"].every(
    (name) =>
      FOLDERS[id] !== undefined &&
      existsSync(new URL(`../../labs/${FOLDERS[id]}/${name}`, import.meta.url)),
  );
}

/** The live verbs a lab's operations doc runs, read independently of the app's parser. */
async function operateVerbs(id) {
  const path = `labs/${FOLDERS[id]}/live-operations.md`;
  if (!existsSync(new URL(`../../${path}`, import.meta.url))) return null;
  const verbs = [];
  let fenced = false;
  for (const line of (await repository(path)).split("\n")) {
    if (line.trim().startsWith("```")) fenced = !fenced;
    const typed = id === "superbowl" ? "sunday" : id;
    const verb = fenced && line.match(new RegExp(`workshop\\.py live ${typed} ([a-z-]+)`))?.[1];
    if (verb && !verbs.includes(verb)) verbs.push(verb);
  }
  return { path, verbs };
}

/** Each authored section's scaffold prompt, read independently of the app's parser. */
async function authoredPrompts(id) {
  const manifest = JSON.parse(await repository(`labs/${FOLDERS[id]}/lab.json`));
  const scaffold = await repository(manifest.scaffold.path);
  return manifest.authored_sections.map((title) => {
    const start = scaffold.indexOf(`\n## ${title}\n`);
    const comment = scaffold.slice(start).match(/<!-- Prompt:([\s\S]*?)-->/);
    assert.ok(start >= 0 && comment, `${manifest.scaffold.path} prompts ${title}`);
    return [title, comment[1].replace(/\s+/g, " ").trim()];
  });
}

export async function checkWeekStories(page) {
  const header = await page.evaluate(async () => {
    const response = await fetch("/api/map-archive", { headers: { Range: "bytes=0-15" } });
    return {
      status: response.status,
      bytes: (await response.arrayBuffer()).byteLength,
      range: response.headers.get("content-range"),
    };
  });
  assert.equal(header.status, 206, "Hosted map must support partial downloads");
  assert.equal(header.bytes, 16, "Header probe must not download the full map");
  assert.match(header.range, /^bytes 0-15\/\d+$/);
  await page.getByRole("heading", { name: "Your incident week", exact: true }).waitFor();
  assert.doesNotMatch(await page.locator("body").innerText(), /\b(?:SouSQL|V1|V2)\b/);
  const base = new URL(page.url()).origin;
  for (const oldPath of ["/lab?legacy=true"]) {
    await page.goto(`${base}${oldPath}`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "Every order, three promises." }).waitFor();
    assert.doesNotMatch(await page.locator("body").innerText(), /\b(?:SouSQL|V1|V2)\b/);
  }
  await page.goto(`${base}/lab/release`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Lab reference", exact: true }).waitFor();
  assert.equal(new URL(page.url()).pathname, "/lab/reference");
  for (const oldPath of ["/lab/skills/sql-plan-analysis", "/lab#skills"]) {
    await page.goto(`${base}${oldPath}`, { waitUntil: "domcontentloaded" });
    await page.getByRole("heading", { name: "Skills for the incident week" }).waitFor();
    assert.equal(new URL(page.url()).pathname.replace(/\/$/, ""), "/lab/skills");
  }
  await page.goto(`${base}/lab#reference`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Lab reference", exact: true }).waitFor();
  const sections = page.getByRole("navigation", { name: "Incident Lab sections" });
  assert.equal(
    await sections
      // "Reference" below 640 px, where the header keeps to two rows.
      .getByRole("link", { name: /^(Lab reference|Reference)$/ })
      .getAttribute("aria-current"),
    "page",
  );
  await sections.getByRole("link", { name: "Skills", exact: true }).click();
  await page.getByRole("heading", { name: "Skills for the incident week" }).waitFor();
  await checkSkills(page);
  assert.equal(
    await page.getByRole("heading", { name: "Every order, three promises." }).count(),
    0,
  );
  // The hub is the header's Incident Lab link; Skills and Lab reference are its sections.
  await page.getByRole("banner").getByRole("link", { name: "Incident Lab", exact: true }).click();
  await page.getByRole("heading", { name: "Every order, three promises." }).waitFor();
  for (const id of ["midweek", "friday", "superbowl"]) {
    await page.goto(`${base}/lab/${id}?legacy=true&step=skill`, {
      waitUntil: "domcontentloaded",
    });
    await page
      .getByRole("heading", {
        name: hasLabFlow(id) ? "Write skill" : "Take the next step in Code Editor",
        exact: true,
      })
      .waitFor();
  }
  await page.goto(`${base}/lab`, { waitUntil: "domcontentloaded" });
  await page.getByRole("heading", { name: "Your incident week", exact: true }).waitFor();
  for (const incident of reference.scenarios) {
    await page.getByText(incident.incident_trigger, { exact: true }).waitFor();
    await page.getByText(incident.customer_symptom, { exact: true }).waitFor();
    await page.getByText(incident.lab_question, { exact: true }).waitFor();
  }
}

/** Each lab's row opens to show Your SKILL.md as saved, a row per section, then the scaffold and
 * runbook; the
 * solution skill waits behind an explicit reveal, after a note that copying it makes the
 * comparison score the solution. This host offers no workspace files, so Your SKILL.md says to
 * sign in, never that it is reading, and links to Write skill, where it is edited. */
async function checkSkills(page) {
  for (const incident of reference.scenarios) {
    const lab = page.locator(`[data-lab-skills="${incident.id}"]`);
    const toggle = lab.locator(`button[aria-controls="${incident.id}-skills"]`);
    if ((await toggle.getAttribute("aria-expanded")) !== "true") await toggle.click();
    await lab.locator(`#${incident.id}-skills`).waitFor();
    const manifest = JSON.parse(await repository(`labs/${FOLDERS[incident.id]}/lab.json`));
    const saved = lab.locator(`[data-saved-skill="${incident.id}"]`);
    await saved.getByText("Sign in to read your SKILL.md here.", { exact: true }).waitFor();
    assert.equal(await saved.getByText("Reading your SKILL.md", { exact: false }).count(), 0);
    assert.equal(
      await saved
        .getByRole("link", { name: "Edit in Write skill", exact: true })
        .getAttribute("href"),
      `/lab/${incident.id}?step=skill`,
    );
    // One row per section of SKILL.md: the ones the participant writes first, then the prefilled
    // ones in the lab's order, then the scaffold and the runbook.
    assert.deepEqual(
      await lab
        .locator("[data-section-name]")
        .evaluateAll((nodes) => nodes.map((node) => node.textContent)),
      [
        ...manifest.sections.filter((name) => manifest.authored_sections.includes(name)),
        ...manifest.sections.filter((name) => !manifest.authored_sections.includes(name)),
      ],
      `${incident.id}: one row per section`,
    );
    const summaries = (await lab.locator("summary").allInnerTexts()).map((text) =>
      text.replace(/\s+/g, " ").trim(),
    );
    // A row per section, the fold that holds the prefilled ones, the scaffold and the runbook.
    assert.equal(summaries.length, manifest.sections.length + 3);
    assert.deepEqual(
      summaries.slice(-2),
      [`Your scaffold ${manifest.scaffold.path}`, `Runbook ${manifest.runbook.path}`],
      `${incident.id}: the scaffold and runbook are the files that open`,
    );
    const answer = lab.locator("[data-reference-answer]");
    const reveal = answer.getByRole("button", { name: "Show the solution skill", exact: true });
    await reveal.waitFor();
    assert.equal(
      await answer.locator("[data-reference-text]").count(),
      0,
      `${incident.id}: the solution starts hidden`,
    );
    await lab
      .getByText(
        incident.id === "midweek"
          ? "The solution is a candidate skill, not one approved for use."
          : "Copying the solution into your SKILL.md makes the live comparison score the solution, not your skill.",
        { exact: false },
      )
      .waitFor();
    assert.equal(
      await reveal.getAttribute("aria-describedby"),
      await lab.locator("p[id$='-reference-note']").getAttribute("id"),
    );
  }
  const friday = page.locator('[data-lab-skills="friday"]');
  await friday.locator("summary", { hasText: "Your scaffold" }).click();
  await friday
    .locator("details[open] .skill-markdown")
    .first()
    .getByRole("heading")
    .first()
    .waitFor();
  assert.equal(
    await friday.locator("[data-reference-answer] .skill-markdown").count(),
    0,
    "no solution text is in the page until the participant chooses to show it",
  );
  const solution = /\/SKILL(?:-[^/?]+)?\.md(?:\?|$)/;
  await page.route(solution, (route) => route.fulfill({ status: 503, body: "Unavailable" }), {
    times: 1,
  });
  await friday.getByRole("button", { name: "Show the solution skill", exact: true }).click();
  await friday.getByText("The solution skill could not load.", { exact: true }).waitFor();
  await friday.getByRole("button", { name: "Try loading the solution again" }).click();
  const shown = friday.locator("[data-reference-answer] [data-reference-text]");
  await shown.getByText("This is the solution skill, not yours.", { exact: true }).waitFor();
  const skill = shown.locator(".skill-markdown");
  await skill
    .getByRole("heading", { name: "Restore checkout without paying twice", exact: true })
    .waitFor();
  assert.ok((await skill.locator("p").count()) > 3, "Skill details render Markdown paragraphs");
  assert.equal(await skill.getByRole("checkbox").count(), 0);
  assert.equal(
    await friday.getByRole("button", { name: "Show the solution skill", exact: true }).count(),
    0,
    "once shown, the solution stays shown",
  );
  // A document's own title sits inside the page's outline, never as a second h1.
  assert.equal(await page.locator("h1").count(), 1);
}

/** Opens the open task's Help sheet from its heading row, or reuses it when it is already open,
 * and returns the sheet. */
export async function openHelp(page, step) {
  const help = page.locator(`[data-task-help="${step}"]`);
  if (await help.isVisible()) return help;
  const open = page.locator(
    `[data-step-panel="${step}"]:not([hidden]) [data-task-help-open="${step}"]`,
  );
  // The step panel is rendered on the server, so a click that lands before the page hydrates
  // opens nothing; press again until the sheet shows.
  for (let attempt = 0; attempt < 10 && !(await help.isVisible()); attempt += 1) {
    await open.click();
    await help.waitFor({ state: "visible", timeout: 1_000 }).catch(() => {});
  }
  await help.waitFor({ state: "visible" });
  return help;
}

/** Opens a fold of the Help sheet, `trace` (What you ran) or `task` (More on this task), when it
 * is closed: every row of the sheet starts folded. */
export async function openHelpFold(help, name) {
  const fold = help.locator(`details[data-help-fold="${name}"]`);
  if ((await fold.getAttribute("open")) === null) await fold.locator(":scope > summary").click();
  return fold;
}

/** Closes the Help sheet with Escape and waits until it is gone. */
export async function closeHelp(page, step) {
  await page.keyboard.press("Escape");
  await page.locator(`[data-task-help="${step}"]`).waitFor({ state: "hidden" });
}

/** The week's three labs: a segmented control in the global header, on every screen. */
export async function weekNav(page) {
  return page.getByRole("banner").getByRole("navigation", { name: "Incident week", exact: true });
}

const DAYS = { midweek: "Wednesday", friday: "Friday", superbowl: "Sunday" };
const PROMISES = {
  midweek: "The promise: the order is recorded.",
  friday: "The promise: the merchant is paid once.",
  superbowl: "The promise: the kitchen gets the order.",
};
/** The six steps in order, and the heading each opens with after step 1's customer. */
export const STEP_IDS = ["impact", "skill", "evaluate", "prove", "operate", "return"];
const STEP_HEADINGS = {
  skill: "Write skill",
  evaluate: "Evaluate",
  prove: "Prove recovery",
  operate: "Operate",
  return: "Return to customer",
};

/** Opens a step from the progress bar (the desktop link from 1024 px, the dot below it), then
 * waits until its panel is the one shown and the address names it. */
export async function openStep(page, id) {
  await page
    .locator(`[data-stepper] [data-step-link="${id}"]`)
    .locator("visible=true")
    .first()
    .click();
  const panel = page.locator(`[data-step-panel="${id}"]`);
  await panel.waitFor();
  await page.waitForFunction(
    (step) => new URL(location.href).searchParams.get("step") === step,
    id,
  );
  return panel;
}

/** Exactly one step is shown, the progress bar marks it current and the page names its place
 * once. */
async function checkOpenStep(page, id) {
  const shown = await page
    .locator("[data-step-panel]")
    .evaluateAll((nodes) =>
      nodes.filter((node) => !node.hidden).map((node) => node.dataset.stepPanel),
    );
  assert.deepEqual(shown, [id], "only the open step is shown");
  const current = await page
    .locator('[data-stepper] [aria-current="step"]')
    .evaluateAll((nodes) => nodes.map((node) => node.dataset.stepLink));
  assert.ok(current.length > 0, `${id} is marked current`);
  assert.ok(
    current.every((step) => step === id),
    `only ${id} is marked current, not ${current}`,
  );
  // "Step n of 6" shows only in the progress row below 1024 px; from 1024 px the bar's
  // aria-current carries the place, and no kicker sits above the step's heading.
  const place = page.getByText(`Step ${STEP_IDS.indexOf(id) + 1} of 6`, { exact: true });
  const wide = page.viewportSize().width >= 1024;
  if (!wide) await place.locator("visible=true").first().waitFor();
  assert.equal(
    await place.locator("visible=true").count(),
    wide ? 0 : 1,
    `${id}: its place shows ${wide ? "only in the bar" : "once"}`,
  );
}

/** Remembers the map drawn now: the basemap's instance and fit count, or the fallback element
 * itself. `sameMap` then proves a step change neither remounted nor refitted it. */
async function markMap(page) {
  return page.locator("[data-scenario-map]").evaluate((map) => {
    const instance = map.querySelector("[data-map-instance]");
    if (instance) return { id: instance.dataset.mapInstance, fits: instance.dataset.mapFits };
    window.__markedMap = map.querySelector("[data-map-fallback]");
    return { fallback: Boolean(window.__markedMap) };
  });
}
async function sameMap(page, marked, step) {
  const now = await page.locator("[data-scenario-map]").evaluate((map) => {
    const instance = map.querySelector("[data-map-instance]");
    if (instance) return { id: instance.dataset.mapInstance, fits: instance.dataset.mapFits };
    const fallback = map.querySelector("[data-map-fallback]");
    return {
      fallback: Boolean(fallback) && fallback === window.__markedMap && fallback.isConnected,
    };
  });
  assert.deepEqual(now, marked, `${step}: the map was not remounted or refitted`);
}

/** No horizontal scroll at a phone's 320 px and at 640 px, 1280 px at 200% zoom. */
async function checkNoOverflow(page, label) {
  const viewport = page.viewportSize();
  for (const [width, height] of [
    [320, 800],
    [640, 450],
  ]) {
    await page.setViewportSize({ width, height });
    assert.ok(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
      `${label}: horizontal scroll at ${width} px`,
    );
  }
  await page.setViewportSize(viewport);
}

/** Runs axe on the whole page at 1280 and 320 px in the light and the dark appearance, and
 * fails on any serious or critical finding, colour contrast included. */
export async function checkAxe(page, label) {
  const viewport = page.viewportSize();
  for (const appearance of ["light", "dark"]) {
    await page.emulateMedia({ colorScheme: appearance });
    // Colours ease for 150 ms after the appearance changes; scan the settled page.
    await page.waitForTimeout(400);
    for (const width of [1280, 320]) {
      await page.setViewportSize({ width, height: 900 });
      const { violations } = await new AxeBuilder({ page }).analyze();
      const blocking = violations
        .filter((rule) => ["serious", "critical"].includes(rule.impact))
        .map((rule) => ({
          rule: rule.id,
          targets: rule.nodes.map((node) => node.target.join(" ")),
        }))
        .filter((rule) => rule.targets.length > 0);
      assert.deepEqual(
        blocking,
        [],
        `${label}, ${appearance}, ${width} px: axe found serious issues`,
      );
    }
  }
  await page.emulateMedia({ colorScheme: "light" });
  await page.setViewportSize(viewport);
}

/** The stepper's six links follow one another in the tab order, and Enter opens one. */
async function checkStepperKeyboard(page) {
  const links = page.locator("[data-stepper] [data-step-link]").locator("visible=true");
  assert.equal(await links.count(), 6);
  await links.first().focus();
  for (let index = 1; index < 6; index += 1) {
    await page.keyboard.press("Tab");
    assert.ok(
      await links.nth(index).evaluate((node) => node === document.activeElement),
      `Tab reaches step ${index + 1}`,
    );
  }
  await page.keyboard.press("Enter");
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "return");
  await checkOpenStep(page, "return");
}

/** The lab's header: one h1, its promise, and the week with this lab current. On a phone the
 * days read Wed, Fri and Sun but keep their full names for assistive technology. */
async function checkLabHeader(page, id, incident) {
  assert.equal(await page.locator("h1").count(), 1);
  await page.getByRole("heading", { level: 1, name: incident.title, exact: true }).waitFor();
  await page.getByText(PROMISES[id], { exact: true }).waitFor();
  const week = await weekNav(page);
  assert.equal(await week.locator('[aria-current="page"]').count(), 1);
  assert.equal(
    await week.getByRole("link", { name: new RegExp(`^${DAYS[id]}`) }).getAttribute("aria-current"),
    "page",
  );
  if (page.viewportSize().width < 640)
    for (const day of Object.values(DAYS)) {
      const link = week.getByRole("link", { name: day, exact: true });
      // On a phone each lab shows its short day; the customer's name shows from 1024 px.
      assert.equal(
        (await link.locator('[aria-hidden="true"].sm\\:hidden').innerText()).trim(),
        day.slice(0, 3),
      );
    }
  await page.getByRole("navigation", { name: "Lab steps", exact: true }).waitFor();
}

/** The header says where the lab sits in the week and opens its scenario card: every field
 * from `scenarios.json`, with code spans set as code. The card opens over the page, so neither
 * the step column nor the map moves, and Escape closes it with focus back on its toggle. */
async function checkScenarioCard(page, id, incident, { axe }) {
  const order = reference.scenarios.findIndex((item) => item.id === id);
  const toggle = page.locator(`[data-scenario-card-toggle="${id}"]`);
  const summary = (await toggle.innerText()).replace(/\s+/g, " ").trim();
  const card = incident.scenario_card;
  assert.equal(
    summary.replace(/\s+/g, " ").replace(/ ,/g, ","),
    `Lab ${order + 1} of 3, Scenario card`,
  );
  assert.equal(await toggle.getAttribute("aria-expanded"), "false");
  // The map mounts only in the browser. Measure the same hydrated layout on
  // both sides of the click, including on a slower CI runner.
  await page.locator("[data-scenario-map]").waitFor({ state: "attached" });
  const layout = () =>
    page.evaluate(() =>
      ["[data-step-column]", "[data-scenario-map]"].map(
        (selector) => document.querySelector(selector)?.getBoundingClientRect().top ?? null,
      ),
    );
  // What renders above the map arrives once the page has read the run; measure only after the
  // page has recorded its task and the layout has held still for a second, or a slower load
  // moves the map between the two readings.
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") !== null);
  let before = await layout();
  for (let still = 0, reads = 0; still < 10 && reads < 100; reads += 1) {
    await page.waitForTimeout(100);
    const now = await layout();
    still = JSON.stringify(now) === JSON.stringify(before) ? still + 1 : 0;
    before = now;
  }
  await toggle.click();
  const panel = page.locator(`[data-scenario-card="${id}"]`);
  await panel.waitFor();
  assert.deepEqual(await layout(), before, `${id} card: the page does not move`);
  const text = (await panel.innerText()).replace(/\s+/g, " ");
  const plain = (value) => value.replaceAll("`", "");
  const shown = [
    card.customer,
    card.symptom,
    ...card.whats_going_on,
    card.tempting_fix,
    ...card.path.flatMap((step) => [step.task, step.action]),
    ...card.done_when,
    card.blast_radius,
    card.blast_radius_detail,
    card.carries_over,
  ];
  for (const value of shown) assert.ok(text.includes(plain(value)), `${id} card: ${value}`);
  assert.ok(text.includes(`${card.time_box_minutes} minutes, ${DAYS[id]}`), `${id} time box`);
  const headings = await panel.locator("h3").allInnerTexts();
  assert.deepEqual(
    headings,
    ["What's going on", "The tempting fix", "Your path", "Done when"],
    `${id} card headings`,
  );
  assert.equal(await panel.locator("ol > li").count(), 6, `${id} card lists the six tasks`);
  assert.ok((await panel.locator("code").count()) > 0, `${id} card sets its identifiers as code`);
  if (axe) await checkAxe(page, `${id} scenario card`);
  await page.keyboard.press("Escape");
  assert.equal(await panel.count(), 0);
  assert.equal(await toggle.evaluate((node) => node === document.activeElement), true);
}

/** Step 1 shows the lead customer's heading and one step at a time: the first card is the
 * current one with its Why, later cards are not drawn yet, and the incident's trigger, question
 * and engineering reading wait in the task's Go deeper next to Behind the scenes. Before a run
 * has checked the lead customer the heading says so; the scenario's own headline is the
 * Scenario card's, never the heading's. */
async function checkCustomerImpact(page, incident) {
  const scene = incident.map_scene;
  const lead = scene.customers.find((customer) => customer.person_id === scene.lead_person_id);
  const impact = page.locator('[data-step-panel="impact"]');
  await impact
    .getByRole("heading", { level: 2, name: /^Customer impact: .+: Not checked yet$/ })
    .waitFor();
  assert.notEqual(lead.status, "Not checked yet");
  // One step at a time: Start traffic is the one open card; the rest wait for it.
  const start = impact.locator('[data-card="start-traffic"]');
  await start.waitFor();
  assert.deepEqual(
    await impact
      .locator("[data-card]:not([data-guided])")
      .evaluateAll((nodes) => nodes.map((node) => node.dataset.card)),
    ["start-traffic"],
    "only the first step is open",
  );
  assert.equal(await impact.locator('[data-card="place-order"]').count(), 0);
  // The open step is the clean card: its step dashes, its title, one line, its button. The task
  // is named once, by the stepper and the heading; the dashes' place is read out, not shown.
  assert.equal(
    (await start.locator("[data-now-line]").innerText()).trim(),
    "Customer impact, step 1 of 3",
  );
  await start.locator('[data-card-run="start-traffic"]').waitFor();
  assert.equal(await impact.locator("[data-do-next]").count(), 0, "no Do next bar before the end");
  // The scenario's reading is not in the column: Help opens it in a sheet.
  assert.equal(await impact.locator("[data-task-folds]").count(), 0, "no folds in the column");
  const help = await openHelp(page, "impact");
  const behind = help.locator("[data-task-behind]");
  const deeper = help.locator("[data-task-deeper]");
  for (const id of ["start-traffic", "place-order"]) {
    await behind.locator(`[data-card-behind-row="${id}"] > summary`).click();
    await behind.locator(`[data-card-behind="${id}"]`).waitFor();
  }
  await openHelpFold(help, "task");
  const reading = deeper.locator("[data-engineering-reading]");
  await reading.waitFor();
  const text = (await reading.innerText()).replace(/\s+/g, " ");
  for (const heading of [
    "What changed?",
    "Your question",
    "Cause",
    "What happens in PostgreSQL?",
    "First diagnostic clues",
    "What to measure and reconcile",
    "Inspect the live incident",
    "Source files for the workers and incident controls",
  ])
    await reading.getByRole("heading", { name: heading, exact: true }).waitFor();
  for (const value of [incident.incident_trigger, incident.lab_question, incident.cause_summary])
    assert.ok(text.includes(value), `${incident.id} reading: ${value}`);
  // The repair and its proof wait for Return to customer, so the first task stays on the symptom.
  for (const heading of ["Fix and verify", "Recovery sequence and independent proof"])
    assert.equal(await reading.getByRole("heading", { name: heading, exact: true }).count(), 0);
  assert.ok(!text.includes(incident.recovery_summary), `${incident.id}: no repair in task 1`);
  // The lab's own help sits in the same sheet: the trace of commands and troubleshooting.
  await help.getByRole("link", { name: "Get help with this lab", exact: true }).waitFor();
  await openHelpFold(help, "trace");
  await help.locator("[data-run-trace]").waitFor();
  await closeHelp(page, "impact");
  // The single view has no week strip, perspective toggle, intro story, inline order, storefront
  // section or Next button; the command trace and help sit in one fold.
  for (const gone of [
    "[data-week-strip]",
    "[data-storefront-order]",
    "[data-prepared-order]",
    "[data-open-storefront]",
    "[data-step-next]",
    "[data-customer-order]",
  ])
    assert.equal(await page.locator(gone).count(), 0, `${gone} is not offered`);
  for (const name of ["Open storefront", "Refresh live result", "Customer", "Engineering"])
    assert.equal(
      await impact.getByRole("button", { name, exact: true }).count(),
      0,
      `no ${name} control`,
    );
  assert.equal(await impact.getByText(lead.story, { exact: true }).count(), 0);
  assert.equal(await page.getByText(scene.summary, { exact: true }).count(), 0);
}

/** One lab's step view from its first load: the header, the default step, the map, then
 * every step in turn with the map unchanged, no horizontal scroll and, with `axe`, no serious
 * accessibility finding. Ends on Return to customer, opened by keyboard. */
export async function checkIncidentStory(page, id, { axe = false } = {}) {
  const incident = reference.scenarios.find((item) => item.id === id);
  const authoring = hasLabFlow(id);
  await checkLabHeader(page, id, incident);
  await checkScenarioCard(page, id, incident, { axe });
  // Nothing is done in a fresh browser, so the page opens Customer impact and records it.
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "impact");
  await checkOpenStep(page, "impact");
  await checkCustomerImpact(page, incident);
  // A phone starts with the map folded to its bar; its choices show once it is open.
  await showMap(page.locator("[data-scenario-map]"));
  assert.ok(
    await page
      .locator("[data-scenario-map]")
      .getByRole("radio", { name: "Your run", exact: true })
      .isChecked(),
  );
  const mapState = await checkCustomerMap(page, id);
  const marked = await markMap(page);
  if (axe) await checkAxe(page, `${id} impact`);
  await checkNoOverflow(page, `${id} impact`);
  for (const step of STEP_IDS.slice(1)) {
    const panel = await openStep(page, step);
    await checkOpenStep(page, step);
    await sameMap(page, marked, `${id} ${step}`);
    if (step !== "skill" || authoring)
      await panel
        .getByRole("heading", { level: 2, name: STEP_HEADINGS[step], exact: true })
        .waitFor();
    await checkLearningPanel(page, step);
    if (step === "skill") await checkWriteSkill(page, id, incident, authoring);
    if (step === "evaluate") await checkEvaluate(page);
    if (step === "operate" && authoring) await checkOperate(page, id);
    if (step === "return") {
      // The receipt's snapshot is the task's left panel, before the map.
      const outcomes = page.locator("[data-receipt-snapshot]").getByRole("region", {
        name: "Customer before and after",
        exact: true,
      });
      await outcomes.waitFor();
      if (id === "superbowl")
        for (const text of ["Export transaction ended (horizon released)", "Dead tuples reclaimed"])
          await outcomes.getByText(text, { exact: true }).waitFor();
      // Return's Go deeper holds the repair and its proof, read once the repair is made.
      const help = await openHelp(page, "return");
      await openHelpFold(help, "task");
      const repair = help.locator("[data-task-deeper] [data-repair-reading]");
      for (const heading of ["Fix and verify", "Recovery sequence and independent proof"])
        await repair.getByRole("heading", { name: heading, exact: true }).waitFor();
      await closeHelp(page, "return");
    }
    if (axe) await checkAxe(page, `${id} ${step}`);
    await checkNoOverflow(page, `${id} ${step}`);
    await sameMap(page, marked, `${id} ${step} after resizing`);
  }
  await checkStepperKeyboard(page);
  await sameMap(page, marked, `${id} after the keyboard walk`);
  return mapState;
}

/** Each task shows one current step, or, once none is left, the bar that offers the next task,
 * and the rows of those done or optional; only the top navigation is numbered. Evaluate has no
 * step to take while live investigations are unavailable, as in this suite: it offers the
 * comparison's empty state, with a downloaded comparison's import in Go deeper. */
export async function checkLearningPanel(page, step) {
  const panel = page.locator(`[data-step-panel="${step}"]`);
  if (step === "evaluate") await panel.locator("#skill-comparison").waitFor();
  else
    await panel
      .locator("[data-card]:not([data-guided]), [data-do-next] [data-do-next-run]")
      .first()
      .waitFor();
  for (const heading of await panel.locator("[data-card]").getByRole("heading").allInnerTexts())
    assert.doesNotMatch(heading, /^\d+[.)]/, "only the top navigation is numbered");
  // Rows that only held a Next link are gone: the bar after the last step offers the next task.
  assert.equal(await panel.locator("[data-step-next], [data-week-strip]").count(), 0);
  // Each task has one Help button in its heading row, and no folds in its column.
  assert.equal(await panel.locator(`[data-task-help-open="${step}"]`).count(), 1, `${step}: Help`);
  assert.equal(await panel.locator("[data-task-folds]").count(), 0, `${step}: no folds`);
}

/** Write skill: the sections the lab authors and those that arrive prefilled, all on the page.
 * A lab without authoring files hands off to Code Editor with an exercise download instead. */
async function checkWriteSkill(page, id, incident, authoring) {
  const exercise = authoring
    ? page.getByRole("region", { name: "Write skill", exact: true })
    : page.getByRole("region", { name: "Your participant exercise", exact: true });
  if (authoring) {
    // Write skill is a step card beside the panel, which names the sections the participant
    // writes, from the lab's own starting file.
    await exercise.locator('[data-card^="write-"] [data-skill-fill]').waitFor();
    const panel = page.locator('[data-task-panel="skill"]');
    await panel.waitFor();
    const shownText = await panel.innerText();
    for (const [title] of await authoredPrompts(id))
      assert.ok(shownText.includes(title), `${title} is in the panel`);
    assert.equal(await page.getByText("Exercise files and commands", { exact: true }).count(), 0);
  } else {
    await page.getByText("Exercise files and commands", { exact: true }).click();
    await exercise.getByText(incident.participant_task, { exact: true }).waitFor();
  }
  if (authoring) {
    // Everything for the task is on the page: write in the panel, with the Code Editor link
    // small beside it, and no steps to download, path to copy or terminal command to run.
    assert.equal(
      await exercise.getByRole("button", { name: "Download these steps (.md)" }).count(),
      0,
    );
    assert.equal(await exercise.getByRole("button", { name: /^Copy .*path$/ }).count(), 0);
    assert.doesNotMatch(await exercise.innerText(), /scripts\/workshop\.py init/);
    return;
  }
  const downloadEvent = page.waitForEvent("download");
  await exercise.getByRole("button", { name: "Download these steps (.md)", exact: true }).click();
  const download = await downloadEvent;
  assert.equal(download.suggestedFilename(), `${id}-participant-exercise.md`);
  const worksheet = await readFile(await download.path(), "utf8");
  assert.doesNotMatch(worksheet, /\b(?:SouSQL|V1|V2)\b/);
  assert.ok(worksheet.includes(`my-work/${FOLDERS[id]}/`));
  assert.ok(
    worksheet.includes(
      `.venv/bin/python scripts/workshop.py init ${id === "superbowl" ? "sunday" : id}`,
    ),
  );
  assert.ok(worksheet.includes(incident.participant_task));
  assert.ok(worksheet.includes(incident.participant_done));
  for (const item of incident.participant_deliverables) assert.ok(worksheet.includes(item));
}

/** Evaluate before any comparison: no result at all (no headline or scorecards; the left panel
 * lists the checks with every result empty), and nothing that completes the step by hand. */
async function checkEvaluate(page) {
  const comparison = page.locator("#skill-comparison");
  await comparison.getByText("No live comparison yet.", { exact: false }).waitFor();
  assert.equal(await comparison.locator("[data-comparison-result]").count(), 0);
  assert.equal(await comparison.locator("[data-comparison-headline]").count(), 0);
  assert.equal(await page.locator('[data-delta-table="before"] [data-delta-row]').count(), 8);
  assert.equal(await page.locator("[data-delta-table] [data-check-lesson]").count(), 0);
  assert.equal(await comparison.locator("details[data-scorecards]").count(), 0);
  assert.equal(
    await page.getByRole("button", { name: "Recorded reference", exact: true }).count(),
    0,
  );
  assert.equal(await page.getByRole("checkbox").count(), 0);
}

/** Opens the folded per-arm scorecards below the headline and delta table. A closed
 * `<details>` hides its tables from role locators, so a check of them must open it first. */
export async function openScorecards(comparison) {
  // The Scorecards sit under What your skill changed, Evaluate's left panel.
  const scorecards = comparison.page().locator("details[data-scorecards]");
  if ((await scorecards.getAttribute("open")) === null)
    await scorecards.locator("summary").first().click();
  await scorecards.getByRole("region", { name: "Without skill results by run" }).waitFor();
}

/** Operate's Go deeper lists the lab's live-operations doc and each live verb it runs, in order,
 * and holds the receipt's file import as the fallback for a downloaded file: Finish's card shows
 * the receipt by itself, so no step of the main path imports it. */
async function checkOperate(page, id) {
  const operate = page.getByRole("region", { name: "Operate", exact: true });
  const doc = await operateVerbs(id);
  assert.ok(doc, `${id} has a live-operations doc`);
  const help = await openHelp(page, "operate");
  const deeper = help.locator("[data-task-deeper]");
  await openHelpFold(help, "task");
  await deeper.locator("[data-operate-file]").getByText(doc.path, { exact: true }).waitFor();
  await deeper.getByText("Full live-lane reference", { exact: true }).click();
  const typed = id === "superbowl" ? "sunday" : id;
  const shown = await deeper.locator("[data-operate-verbs] code").allInnerTexts();
  assert.deepEqual(
    shown.filter((text) => text.startsWith(`live ${typed} `)),
    doc.verbs.map((verb) => `live ${typed} ${verb}`),
  );
  await deeper.getByText("Full live-lane reference", { exact: true }).click();
  const fallback = deeper.getByRole("region", {
    name: "Working from a downloaded file?",
    exact: true,
  });
  await fallback.getByLabel("Import your live recovery receipt", { exact: true }).waitFor();
  assert.equal(
    await operate.locator('input[type="file"]').count(),
    0,
    `${id}: the receipt's file import sits only in Go deeper`,
  );
  assert.equal(await operate.locator("[data-workspace-loader]").count(), 0, "no Load button");
  await closeHelp(page, "operate");
}

/** The map fills its own frame and the actual MapLibre canvas fills the rounded tile.
 * At desktop widths the map fills the left pane beside the independently scrolling task. */
export async function assertMapFillsFrame(page) {
  await page
    .waitForFunction(
      () => {
        const frame = document.querySelector("[data-map-canvas]");
        const map = document.querySelector("[data-scenario-map]");
        const wrapper = document.querySelector("[data-map-frame]");
        const pane = document.querySelector("[data-customer-pane]");
        if (!frame || !map || !wrapper || !pane) return false;
        const box = frame.getBoundingClientRect();
        const tile = frame.parentElement.getBoundingClientRect();
        const mapBox = map.getBoundingClientRect();
        const wrapperBox = wrapper.getBoundingClientRect();
        const sameBounds = (a, b) =>
          ["top", "bottom", "left", "right"].every((edge) => Math.abs(a[edge] - b[edge]) <= 1);
        if (box.width <= 0 || box.height <= 0 || !sameBounds(box, tile)) return false;
        if (!sameBounds(mapBox, wrapperBox)) return false;
        if (innerWidth >= 1024) {
          const columnElement = document.querySelector("[data-step-column]");
          const column = columnElement?.getBoundingClientRect();
          const paneBox = pane.getBoundingClientRect();
          // The map is the pane's only view, and its frame shares every edge of the pane; in
          // Customer impact it follows Now, Your goal and the live signals, so it spans the
          // pane's width below them and the pane scrolls to it.
          const above = pane.querySelector('[data-tour="goal"]');
          const edges = above ? ["left", "right"] : ["top", "bottom", "left", "right"];
          if (
            !column ||
            edges.some((edge) => Math.abs(wrapperBox[edge] - paneBox[edge]) > 1) ||
            (above &&
              (wrapperBox.top < above.getBoundingClientRect().bottom ||
                !["auto", "scroll"].includes(getComputedStyle(pane).overflowY))) ||
            Math.abs(paneBox.top - column.top) > 1 ||
            Math.abs(paneBox.bottom - column.bottom) > 1 ||
            paneBox.right > column.left ||
            !["auto", "scroll"].includes(getComputedStyle(columnElement).overflowY)
          )
            return false;
        }
        const canvas = frame.querySelector(".maplibregl-canvas");
        if (!canvas) return true;
        const rendered = canvas.getBoundingClientRect();
        return (
          Math.abs(rendered.height - box.height) < 2 && Math.abs(rendered.width - box.width) < 2
        );
      },
      undefined,
      { timeout: 10000 },
    )
    .catch(async (error) => {
      const geometry = await page.evaluate(() => {
        const frame = document.querySelector("[data-map-canvas]");
        const canvas = frame?.querySelector(".maplibregl-canvas");
        const elements = {
          frame,
          tile: frame?.parentElement,
          canvas,
          map: document.querySelector("[data-scenario-map]"),
          wrapper: document.querySelector("[data-map-frame]"),
          pane: document.querySelector("[data-customer-pane]"),
          column: document.querySelector("[data-step-column]"),
        };
        return {
          viewport: { width: innerWidth, height: innerHeight },
          elements: Object.fromEntries(
            Object.entries(elements).map(([name, node]) => [
              name,
              node
                ? {
                    bounds: node.getBoundingClientRect().toJSON(),
                    overflowY: getComputedStyle(node).overflowY,
                  }
                : null,
            ]),
          ),
        };
      });
      throw new Error(`Map layout check failed: ${JSON.stringify(geometry)}`, { cause: error });
    });
}

/** Presses a camera control by keyboard. At 320 px MapLibre's expanded credit overlaps the
 * controls until the map is first dragged, so a pointer click there can miss. */
async function camera(map, name) {
  const button = map.getByRole("button", { name, exact: true });
  await button.focus();
  await map.page().keyboard.press("Enter");
}

/** Below 1024 px the map is a band the participant may fold to a bar of its status, for this
 * visit only; Customer impact and Return to customer open it by default. */
async function checkMapFold(page, map) {
  const canvas = map.locator("[data-map-canvas]");
  const hide = map.getByRole("button", { name: "Hide map", exact: true });
  assert.equal(await hide.getAttribute("aria-expanded"), "true");
  await hide.click();
  const show = map.getByRole("button", { name: "Show map", exact: true });
  assert.equal(await show.getAttribute("aria-expanded"), "false");
  assert.equal(await canvas.isVisible(), false, "a hidden map hides its tile");
  await map.locator("[data-map-folded-status]").waitFor();
  assert.deepEqual(
    await page.evaluate(() => Object.keys(localStorage).filter((key) => /map-fold/.test(key))),
    [],
    "the choice lasts only for this visit",
  );
  await show.click();
  await canvas.waitFor();
  assert.equal(await hide.getAttribute("aria-expanded"), "true");
}

/** Below 1024 px the map starts folded to a bar on every step; the participant opens it. */
export async function showMap(map) {
  // The map renders on the client only, so it can still be absent just after a load.
  await map.locator("[data-map-bar]").waitFor({ state: "attached" });
  const show = map.getByRole("button", { name: "Show map", exact: true });
  // A click before hydration does nothing; once the map unfolds the button says Hide map.
  for (let attempt = 0; attempt < 20 && (await show.isVisible()); attempt += 1) {
    await show.click();
    await map.page().waitForTimeout(150);
  }
  await map.locator("[data-map-strip]").waitFor();
  // The map loads its renderer only once it is on screen, so bring it into view, as a participant
  // scrolls to it: closing a sheet returns focus, and the page, to the control that opened it.
  await map.scrollIntoViewIfNeeded();
  // A map shown for the first time draws, or falls back, before its markers exist.
  await map
    .page()
    .waitForFunction(
      () => document.querySelector("[data-scenario-map]")?.dataset.mapState !== "loading",
    );
}

export async function checkCustomerMap(page, id) {
  const incident = reference.scenarios.find((item) => item.id === id);
  const map = page.getByRole("region", { name: `${incident.title} customer map`, exact: true });
  // Below 1024 px the map starts folded to its bar: open it, without waiting for it to draw, so an
  // offscreen map still defers its renderer until it is scrolled to.
  await map.locator("[data-map-bar]").waitFor({ state: "attached" });
  const show = map.getByRole("button", { name: "Show map", exact: true });
  for (let attempt = 0; attempt < 20 && (await show.isVisible()); attempt += 1) {
    await show.click();
    await page.waitForTimeout(150);
  }
  await map.locator("[data-map-strip]").waitFor();
  // Geometry and symptom checks explore the illustrated During story explicitly; the map opens on Your run.
  await map.getByRole("radio", { name: "During", exact: true }).check();
  const caption = map.getByText(
    /: Illustration of the scenario, not your run\. Example locations, not live customer tracking$/,
  );
  assert.equal(
    (await caption.innerText()).replace(/\s+/g, " ").trim(),
    "During the incident: Illustration of the scenario, not your run. Example locations, not live customer tracking",
  );
  await map.locator("[data-map-canvas]").waitFor();
  // Detailed maps load near the viewport. Exercise the participant's scroll
  // before waiting for either the rendered map or its recovery state.
  await map.scrollIntoViewIfNeeded();
  await page.waitForFunction(() =>
    ["ready", "fallback"].includes(
      document.querySelector("[data-scenario-map]")?.getAttribute("data-map-state"),
    ),
  );
  const state = await map.getAttribute("data-map-state");
  // A customer selected on an earlier visit reopens with its card over the map's lower part;
  // close it, as a participant would, before selecting on the map itself.
  const card = map.locator("[data-customer-card]");
  if (await card.count()) await card.getByRole("button", { name: "Close", exact: true }).click();
  // The map draws the day's lead customer alone; the others are not on it.
  const scene = incident.map_scene;
  const lead = scene.customers.find((customer) => customer.person_id === scene.lead_person_id);
  if (state === "ready") {
    assert.equal(await map.locator(".ae-persona").count(), 1, "one portrait: the lead customer");
    assert.equal(await map.locator(".ae-marker").count(), 0);
    await map.locator(".ae-persona").first().click();
    await map.getByText(lead.story, { exact: true }).waitFor();
    // On a narrow tile the card can cover the camera controls; close it first.
    await card.getByRole("button", { name: "Close", exact: true }).click();
    // The portrait is on the map and receives a real click, with its card closed or open.
    const portrait = map.locator(`[data-marker-person="${lead.person_id}"]`);
    await portrait.click({ trial: true, timeout: 5000 });
    await portrait.focus();
    await page.keyboard.press("Enter");
    assert.equal(await portrait.getAttribute("aria-pressed"), "true", "Enter selects the portrait");
    await map.locator(`[data-customer-card="${lead.person_id}"]`).waitFor();
    await card.getByRole("button", { name: "Close", exact: true }).click();
    await camera(map, "Fit all affected customers");
    assert.ok(
      (
        await map
          .locator(".ae-persona")
          .evaluateAll((nodes) => nodes.map((n) => n.getAttribute("aria-label")))
      ).some((label) => label.endsWith(lead.status)),
    );
    await camera(map, "Zoom in");
    await camera(map, "Zoom out");
  } else {
    await map.getByRole("img", { name: /Stylized map/ }).waitFor();
  }
  await assertMapFillsFrame(page);
  if (page.viewportSize().width < 1024) await checkMapFold(page, map);
  const strip = map.locator("[data-customer-id]");
  assert.equal(await strip.count(), 1, "the strip holds the lead customer only");
  const button = map.locator(`[data-customer-id="${lead.person_id}"]`);
  assert.ok((await button.textContent()).includes(lead.status));
  await button.focus();
  await page.keyboard.press("Enter");
  assert.equal(await button.getAttribute("aria-pressed"), "true");
  await map.getByText(lead.story, { exact: true }).waitFor();
  await assertMapFillsFrame(page);
  await checkMapPhases(map, incident);
  // Customer details at larger text sizes must not break the tile.
  const originalViewport = page.viewportSize();
  await page.setViewportSize({ width: 1280, height: 640 });
  await assertMapFillsFrame(page);
  await page.setViewportSize({ width: 1024, height: 900 });
  const enlargedText = await page.addStyleTag({ content: "html { font-size: 24px !important; }" });
  await button.click();
  await assertMapFillsFrame(page);
  await enlargedText.evaluate((node) => node.remove());
  await page.setViewportSize(originalViewport);
  await assertMapFillsFrame(page);
  if (await card.count()) await card.getByRole("button", { name: "Close", exact: true }).click();
  if (state === "ready") await camera(map, "Fit all affected customers");
  return state;
}

/** Before and during come from scenarios.json; after needs the participant's own receipt.
 * `run` is the recovered receipt's run ID when one restores the customers. The map is Customer
 * impact's and Return to customer's panel, so from another task it is read in Return, and that
 * task is opened again afterwards. */
export async function checkMapPhases(
  map,
  incident,
  after = { note: "No live recovery receipt yet.", run: null },
) {
  const page = map.page();
  const was = new URL(page.url()).searchParams.get("step");
  const away = Boolean(was) && !["impact", "return"].includes(was);
  if (away) await openStep(page, "return");
  await readMapPhases(map, incident, after);
  if (away) await openStep(page, was);
}

async function readMapPhases(map, incident, after) {
  await showMap(map);
  const phase = (name) => map.getByRole("radio", { name, exact: true });
  const scene = incident.map_scene;
  const lead = scene.customers.find((customer) => customer.person_id === scene.lead_person_id);
  // The map shows the lead customer alone, so a phase's rows are the lead's.
  const leadOnly = (rows) => rows.filter((row) => row.person_id === lead.person_id);
  const statuses = async (rows) => {
    for (const row of leadOnly(rows))
      await map.locator(`[data-customer-id="${row.person_id}"]`, { hasText: row.status }).waitFor();
  };
  // The selected customer's card is the scenario's story in every phase, with one line for
  // the phase shown. Only a recovered receipt adds the story's After scene and its run.
  const card = map.locator(`[data-customer-card="${lead.person_id}"]`);
  const leadCard = async (text) => {
    // A face toggles its customer, so select the lead only when it is not selected already.
    const face = map.locator(`[data-customer-id="${lead.person_id}"]`);
    if ((await face.getAttribute("aria-pressed")) !== "true") await face.click();
    await card.getByText("Scenario story (illustration)", { exact: true }).waitFor();
    await card.getByText(lead.story, { exact: true }).waitFor();
    await card.getByText(`Symptom: ${lead.status}`, { exact: true }).waitFor();
    if (text) await card.getByText(text, { exact: true }).waitFor();
  };
  const restoredMarkers = () =>
    map.locator(".ae-persona.is-restored, [data-restored-ring]").count();
  // Each drawn customer's colour, and each legend dot's, follows its state: green only for a
  // customer the participant's own receipt restored, grey for one the incident never touched,
  // red for the rest. Markers exist only once the map or its fallback has drawn.
  const page = map.page();
  const drawn = ["ready", "fallback"].includes(await map.getAttribute("data-map-state"));
  const token = (name) =>
    page.evaluate((variable) => {
      const probe = document.createElement("span");
      probe.style.color = `var(${variable})`;
      document.body.append(probe);
      const colour = getComputedStyle(probe).color;
      probe.remove();
      return colour;
    }, name);
  const stateToken = (row) =>
    row.resolved ? "--color-proven" : !row.affected ? "--color-ink-3" : "--color-fail";
  const markerColour = (personId) =>
    map.locator(`[data-marker-person="${personId}"]`).evaluate((node) => {
      const ring = node.matches(".ae-persona")
        ? node.querySelector(".ae-persona-avatar")
        : node.querySelectorAll("circle")[node.querySelectorAll("circle").length - 1];
      const style = getComputedStyle(ring);
      return node.matches(".ae-persona") ? style.borderTopColor : style.stroke;
    });
  const settled = async (read, want, message) => {
    let seen;
    for (let attempt = 0; attempt < 40; attempt += 1) {
      seen = await read();
      if (seen === want) return;
      await page.waitForTimeout(100);
    }
    assert.equal(seen, want, message);
  };
  const colours = async (rows) => {
    // The strip's status line says each group's state in that state's colour.
    const legend = {
      affected: "--color-fail",
      restored: "--color-proven",
      unaffected: "--color-ink-2",
    };
    for (const [name, variable] of Object.entries(legend)) {
      const words = map.locator(`[data-map-status] [data-legend="${name}"]`);
      if (await words.count())
        assert.equal(
          await words.evaluate((node) => getComputedStyle(node).color),
          await token(variable),
          `${name} status colour`,
        );
    }
    if (!drawn) return;
    for (const row of leadOnly(rows))
      await settled(
        () => markerColour(row.person_id),
        await token(stateToken(row)),
        `${row.person_id} is drawn in ${stateToken(row)}`,
      );
  };
  await phase("Before").check();
  await statuses(scene.phases.before);
  // Before the incident nobody is restored, and ordering normally is not a proof.
  await colours(scene.phases.before);
  assert.equal(await map.locator('[data-legend="restored"]').count(), 0);
  const before = scene.phases.before.find((row) => row.person_id === lead.person_id);
  await leadCard(`Before the incident: ${before.status}.`);
  assert.equal(await card.getByText("Your live run", { exact: true }).count(), 0);
  await phase("After").check();
  await map.locator("[data-map-phase-note]").getByText(after.note, { exact: true }).waitFor();
  const rows = after.run ? scene.phases.after : scene.phases.during;
  await statuses(rows);
  await colours(rows);
  const row = rows.find((item) => item.person_id === lead.person_id);
  if (after.run) {
    await leadCard(null);
    await card.getByText("After, in the story", { exact: true }).waitFor();
    await card.getByText(row.status, { exact: true }).waitFor();
    await card.getByText("Your live run", { exact: true }).waitFor();
    await card.getByText(after.run, { exact: true }).waitFor();
    assert.equal(await restoredMarkers(), leadOnly(rows).filter((item) => item.resolved).length);
    await map.locator('[data-legend="restored"]').waitFor();
  } else {
    await leadCard(`After: ${row.status}. No live recovery is proven for this customer yet.`);
    await map.getByText("After: recovery not proven", { exact: true }).waitFor();
    assert.equal(await card.getByText("Your live run", { exact: true }).count(), 0);
    assert.equal(await card.getByText("After, in the story", { exact: true }).count(), 0);
    assert.equal(await restoredMarkers(), 0);
    assert.doesNotMatch(await map.innerText(), /Restored, per your live receipt/);
  }
  await phase("During").check();
  await statuses(scene.phases.during);
  await colours(scene.phases.during);
  await map.getByText(lead.story, { exact: true }).waitFor();
}

/** The grade form in Both answers. Once the plans were judged it is open, and stays so; a
 * participant who never judged them (`judged: false`) finds it closed with its reason, and Skip to
 * the results opens it there. */
export async function openGradeForm(page, { judged = true } = {}) {
  const form = page.locator('[data-form="grade-answers"]');
  if (!judged) await page.locator("[data-answers] [data-grade-skip]").click();
  await form.waitFor();
  return form;
}

/** What would tell the participant a grade: none is on the page until they judge both plans. */
const GRADE_SURFACES =
  "[data-comparison-result], [data-check-strip], [data-delta-row] td:not([data-pending]), [data-check-chip], [data-trace-chosen], [data-trace-mark], [data-scorecards]";

/** Evaluate's own question once both runs have answered: no grade shows, both plans do, and then
 * Compare with the reviewers (or Skip to the results) opens the results. A comparison already
 * judged is left as it is. */
export async function judgePlans(page, { skip = false, timeout = 30_000 } = {}) {
  const card = page.locator("[data-plan-judgement]");
  await card.waitFor({ state: "attached", timeout });
  if ((await card.getAttribute("data-plan-judgement")) === "open") return;
  assert.equal(await page.locator(GRADE_SURFACES).count(), 0, "no grade before the judgement");
  // Nor a count in words: the progress bar's result, Run's row or a line for screen readers.
  const said = await page.locator("main").evaluate((node) => node.textContent);
  assert.doesNotMatch(
    said,
    /\d of 7 (with skill|checks)|\d with, \d without|flipped to Pass with your skill/,
    "no score in words before the judgement",
  );
  if (skip) await card.locator("[data-plan-skip]").click();
  else {
    await card.locator("[data-plan-compare]").click();
    await card.getByText("Grade both plans first.", { exact: true }).waitFor();
    assert.equal(await page.locator(GRADE_SURFACES).count(), 0, "nor when a grade is missing");
    for (const [arm, grade] of [
      ["baseline", "Partial"],
      ["skill", "Pass"],
    ])
      await card
        .locator(`[data-plan-grade="${arm}"]`)
        .getByRole("radio", { name: grade, exact: true })
        .click();
    await card.locator("[data-plan-compare]").click();
    await card.getByText("On repair order", { exact: true }).waitFor();
  }
  await page.locator('[data-plan-judgement="open"]').waitFor({ state: "attached" });
}

/** What your skill changed, once a comparison has finished: the result's sentence, the count of
 * the `flips` that flipped to Pass, and the one table of the seven checks. In the Trace, choosing
 * a check marks the sentences the reviewers quoted for it in both answers. Scorecards open under
 * the table. */
export async function checkSkillInAgent(page, flips) {
  const pane = page.locator("[data-customer-pane]");
  await judgePlans(page);
  await pane.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  const result = pane.locator("[data-comparison-result]");
  await result.waitFor({ timeout: 30_000 });
  await result
    .getByText(
      flips
        ? `${flips} of 7 checks flipped to Pass with your skill`
        : "No check flipped to Pass with your skill",
      { exact: true },
    )
    .waitFor();
  // The seven checks are the table below, once: the result carries no chip grid repeating them.
  assert.equal(await result.locator("[data-check-chip]").count(), 0, "no second list of checks");
  // The table's own last row is the overall verdict; the seven checks are the rows before it.
  assert.equal(
    await pane.locator('[data-delta-row]:not([data-delta-row="verdict"])').count(),
    7,
    "all seven checks in the table",
  );
  await pane.getByRole("radio", { name: /^Trace/ }).click();
  const trace = pane.locator('[data-trace-view="after"]');
  await trace.waitFor({ timeout: 30_000 });
  const choices = trace.locator("[data-check-chip]");
  assert.equal(await choices.count(), 7);
  for (const index of [...new Set([Math.max(flips - 1, 0), 0])]) {
    const chip = choices.nth(index);
    const id = await chip.getAttribute("data-check-chip");
    await chip.click();
    assert.equal(await chip.getAttribute("aria-pressed"), "true", id);
    await trace.locator(`[data-trace-chosen="${id}"]`).waitFor();
    for (const arm of ["baseline", "skill"])
      assert.ok(
        (await trace.locator(`[data-trace-answer="${arm}"] [data-trace-mark]`).count()) > 0,
        `${id}: the ${arm} answer marks what the reviewers quoted`,
      );
  }
  await pane.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await openScorecards(pane);
  return pane;
}

/** The room a Did you know? card holds, as the page lays it out: the wrapper's height, the live
 * aside's, each held copy's, and the fact now shown (null once folded). `scope` is a locator that
 * holds one card. */
export async function readFactRoom(scope) {
  return scope.evaluate((root) => {
    const room = root.querySelector("[data-did-you-know-room]");
    const aside = root.querySelector("[data-did-you-know]");
    return {
      room: room.getBoundingClientRect().height,
      aside: aside.getBoundingClientRect().height,
      held: [...room.querySelectorAll("[data-did-you-know-held]")].map(
        (copy) => copy.getBoundingClientRect().height,
      ),
      reserved: Number(room.getAttribute("data-did-you-know-room")),
      cards: root.querySelectorAll("[data-did-you-know]").length,
      text: aside.querySelector("[data-did-you-know-text]")?.innerText ?? null,
    };
  });
}

/** The held height of a Did you know? card: the wrapper is as tall as the tallest held copy, the
 * live aside is no taller, and folding or showing the card (Hide, Show) changes neither, so what
 * is under the card never moves. Returns the wrapper's height. */
export async function assertFactRoom(scope, where) {
  const near = (a, b) => Math.abs(a - b) <= 0.5;
  const first = await readFactRoom(scope);
  assert.ok(first.held.length >= 1, `${where}: the card holds a copy of each fact it may show`);
  assert.equal(first.held.length, first.reserved, `${where}: one held copy per reserved fact`);
  const tallest = Math.max(...first.held);
  assert.ok(
    near(first.room, tallest),
    `${where}: the room (${first.room}) is the tallest held copy (${tallest})`,
  );
  assert.ok(
    first.aside <= first.room + 0.5,
    `${where}: the card (${first.aside}) is no taller than its room`,
  );
  const toggle = scope.locator("[data-did-you-know] button");
  await toggle.click();
  const folded = await readFactRoom(scope);
  assert.equal(folded.text, null, `${where}: Hide folds the fact`);
  assert.ok(near(folded.room, first.room), `${where}: Hide keeps the room (${folded.room})`);
  assert.ok(folded.aside <= folded.room + 0.5, `${where}: the folded card fits its room`);
  await toggle.click();
  const shown = await readFactRoom(scope);
  assert.ok(near(shown.room, first.room), `${where}: Show keeps the room (${shown.room})`);
  assert.ok(shown.aside <= shown.room + 0.5, `${where}: the card fits its room after Show`);
  return first.room;
}
