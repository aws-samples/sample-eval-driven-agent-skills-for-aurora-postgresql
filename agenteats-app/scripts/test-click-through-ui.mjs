// Browser acceptance for the click-through lab (design section 9, phase 4): Midweek from Start
// traffic to Export and download Midweek kit, one guided step at a time, every action a button or a form,
// every result line the card's own `expected` line filled from the fake host's records where the
// step still shows one. The host is a labelled fixture (fake-lab-relay.mjs): no AWS, Aurora,
// agent or live run. Its comparison starts and stays running (its baseline is graded after three seconds, the
// skill's run still going), and its graded answers are seeded.
import assert from "node:assert/strict";
import { createHash, randomUUID } from "node:crypto";
import { mkdtempSync, rmSync } from "node:fs";
import { readFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { chromium } from "playwright";
import { KIT, SOLUTION, labHost, labHosts, relayed, solutionReports } from "./fake-lab-relay.mjs";
import {
  assertFactRoom,
  checkAxe,
  checkSkillInAgent,
  openGradeForm,
  closeHelp,
  openHelp,
  openHelpFold,
  openStep,
  readFactRoom,
} from "./scenario-story-acceptance.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
const labs = new URL("../../labs/01-midweek-munch/", import.meta.url);
const cards = JSON.parse(await readFile(new URL("actions.json", labs), "utf8")).cards;
const expected = (id) => cards.find((card) => card.id === id).expected;
/** A card's expected line with the run values the fake host recorded. */
const filled = (id, values) =>
  expected(id).replace(/<([a-z]+)>/g, (_, name) => values[name] ?? `<${name}>`);
const LINE =
  "Recovered only when every accepted order ID commits exactly once and survives a restart.";
const errors = [];
const { host, route, run, files } = labHost("midweek", {
  comparison: true,
  receipt: true,
  strictLint: true,
  strictCheck: true,
  gradedAfterMs: 3_000,
  // The order Start incident tries again holds the lab for six seconds after its failed attempt
  // shows, as on an event, so the capture's first send meets the backend's busy 409.
  retryOrderHoldMs: 6_000,
});
const studyRubric = JSON.parse(
  await readFile(
    new URL("../../workshop/skill-study/midweek-rubric.json", import.meta.url),
    "utf8",
  ),
);

/** Evaluate's left panel before any comparison: the table of the lab's seven checks by name with
 * empty columns, no lessons, and How it breaks one switch away with the title row as tall. */
async function checkEvaluateTable(page) {
  const table = page.locator("[data-delta-table]");
  await table.waitFor();
  assert.equal(await table.getAttribute("data-delta-table"), "before");
  const rows = table.locator("[data-delta-row]");
  assert.equal(await rows.count(), 8, "the seven checks and the result over all seven");
  for (const [index, criterion] of studyRubric.criteria.entries()) {
    const text = await rows.nth(index).innerText();
    assert.ok(text.includes(criterion.label), `${criterion.id}: the lab's own sentence stays`);
    assert.match(
      text,
      /^[A-Z][a-z]+(?: [a-z]+){0,2}\n/,
      `${criterion.id}: a short title comes first`,
    );
  }
  assert.equal(await table.locator("[data-pending]").count(), 8 * 3, "every result is empty");
  assert.equal(await table.locator("[data-check-lesson]").count(), 0, "no lesson before a result");
  assert.match(await table.locator("caption").innerText(), /Run live comparison/);
  const pane = page.locator("[data-customer-pane]");
  assert.equal(await pane.getAttribute("data-evaluate-view"), "changes");
  const head = async () =>
    (await pane.locator("#skill-changes > div").first().boundingBox()).height;
  const tall = await head();
  await pane.getByRole("radio", { name: "How it breaks", exact: true }).click();
  await pane.locator("[data-waterfall]").waitFor();
  assert.equal(await table.count(), 0, "the table gives way to How it breaks");
  assert.equal(await pane.getAttribute("data-evaluate-view"), "mechanism");
  assert.ok(await pane.locator("[data-console-trigger]").isVisible(), "Observability stays");
  const mechanismHead = (await pane.locator("[data-waterfall] > div").first().boundingBox()).height;
  assert.equal(mechanismHead, tall, "both views keep one title row height");
  await pane.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await table.waitFor();
  assert.equal(await pane.getAttribute("data-evaluate-view"), "changes");
  assert.equal(await head(), tall);
}

/** The comparison just started: the table is running, each arm's phase is told, no result is
 * invented, and once the baseline is graded its column fills while the skill's stays empty. */
async function checkRunningTable(page) {
  // While it runs, the panel turns to the Trace by itself; the table is one choice away.
  const pane = page.locator("[data-customer-pane]");
  await page.locator('[data-customer-pane][data-evaluate-view="trace"]').waitFor();
  await pane.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  const table = page.locator("[data-delta-table]");
  await table.waitFor();
  assert.equal(await table.getAttribute("data-delta-table"), "running");
  assert.equal(await table.locator("[data-check-lesson]").count(), 0);
  const phases = page.locator("[data-arm-phases]");
  await phases.waitFor();
  assert.equal(await table.locator("td:not([data-pending])").count(), 0, "nothing is graded yet");
  await page.waitForFunction(
    () =>
      document.querySelector('[data-arm-phase="baseline"]')?.getAttribute("data-phase") ===
      "graded",
    null,
    { timeout: 30_000 },
  );
  assert.equal(
    await phases.locator('[data-arm-phase="skill"]').getAttribute("data-phase"),
    "investigating",
  );
  const restraint = table.locator('[data-delta-row="restraint"]');
  assert.match(await restraint.locator("td").first().innerText(), /Graded$/, "no grade yet");
  assert.equal(await restraint.locator("[data-pending]").count(), 3, "every result waits");
  assert.equal(await table.locator("[data-check-lesson]").count(), 0, "lessons follow a result");
  assert.equal(await table.locator("[data-significance]").count(), 0);
  assert.equal(await table.getAttribute("data-delta-table"), "running");
}

/** The Trace view while the comparison runs: both runs in the order they ran, the graded one's
 * calls from its report with the SQL this browser read live, the one investigating filling from
 * the spans and ending on the thinking mark, and a line saying why a run shows tool errors. The
 * view switch goes back to the table after. */
async function checkLiveTrace(page) {
  const pane = page.locator("[data-customer-pane]");
  await pane.getByRole("radio", { name: /^Trace/ }).click();
  const trace = pane.locator('[data-trace-view="live"]');
  await trace.waitFor();
  assert.equal(await pane.getAttribute("data-evaluate-view"), "trace");
  assert.equal(
    await trace.locator("[data-trace-lane]").first().getAttribute("data-trace-lane"),
    "baseline",
    "Without skill is the first lane",
  );
  const baseline = trace.locator('[data-trace-lane="baseline"]');
  const skill = trace.locator('[data-trace-lane="skill"]');
  assert.equal(await baseline.getAttribute("data-phase"), "graded");
  assert.equal(await baseline.locator("[data-trace-call]").count(), 7, "its report's calls");
  // A graded run's calls are one folded row each: a short line, the plain label, no card.
  const firstCall = baseline.locator("[data-trace-call]").first();
  const firstRow = firstCall.getByRole("button");
  assert.equal(
    await firstRow.getAttribute("aria-expanded"),
    "false",
    "a graded run folds its calls",
  );
  assert.equal(await firstCall.locator("[data-tool-name]").count(), 0, "the card is not shown");
  assert.ok(
    ((await firstCall.locator("[data-call-short]").textContent()) ?? "").length > 0,
    "each row carries a short line that tells the call from its neighbours",
  );
  assert.ok((await firstRow.boundingBox())?.height >= 44, "a row is at least 44 px tall");
  await firstRow.click();
  assert.equal(await firstRow.getAttribute("aria-expanded"), "true", "selecting a row opens it");
  assert.ok(
    (await firstCall.getByRole("region").locator("code").count()) >= 1 &&
      (await firstCall.locator("[data-tool-name] code").count()) === 1 &&
      ((await firstCall.locator("[data-tool-name] .font-semibold").textContent()) ?? "").length > 0,
    "the opened card shows the plain label with the raw tool name beside it",
  );
  const sqlRow = baseline
    .locator('[data-trace-call]:has([data-call-short]:text-matches("^SELECT", "i"))')
    .first();
  await sqlRow.getByRole("button").click();
  assert.ok(
    (await sqlRow.locator("p.font-mono").count()) > 0,
    "the calls read live keep their SQL, shown when the row opens",
  );
  await firstRow.click();
  assert.equal(
    await firstRow.getAttribute("aria-expanded"),
    "false",
    "selecting it again folds it",
  );
  await skill.locator("[data-trace-call]").first().waitFor({ timeout: 20_000 });
  assert.equal(await skill.getAttribute("data-phase"), "investigating");
  assert.equal(
    await skill
      .locator("[data-trace-call]")
      .first()
      .getByRole("button")
      .getAttribute("aria-expanded"),
    "true",
    "the newest call of a run that investigates is open by itself, at the top",
  );
  assert.match(
    await trace.locator("[data-pair-status] [role=status]").innerText(),
    /^The run with your skill is investigating(?:; the run without it (?:is starting|did not finish))?\. Keep the incident running\.$/,
  );
  assert.equal(await skill.locator("[data-lane-phase]").innerText(), "Investigating…");
  assert.match(
    await trace.locator("[data-tool-error-note]").innerText(),
    /^Open the call marked Error and read its result\. A policy refusal/,
    "a run with a tool error directs the participant to its recorded result",
  );
  const fact = trace.locator("[data-did-you-know]");
  assert.equal(await fact.count(), 1, "one Did you know? card while the comparison runs");
  assert.match(await fact.innerText(), /^Did you know\?\n/);
  assert.equal(
    await fact.evaluate((node) => node.closest("[aria-live], [role=status]") === null),
    true,
    "the fact sits outside any live region, so it is never announced",
  );
  assert.equal(await fact.locator("[aria-live], [role=status]").count(), 0);
  const factText = fact.locator("[data-did-you-know-text]");
  const box = await fact.boundingBox();
  const textBox = await factText.boundingBox();
  assert.ok(
    textBox && box && textBox.width > box.width * 0.85,
    "the fact uses the card's full width, not a narrow measure",
  );
  const colours = await factText.evaluate((node) => [
    getComputedStyle(node).color,
    getComputedStyle(node.querySelector("a")).color,
  ]);
  assert.notEqual(colours[0], colours[1], "the fact is in the main text colour, the link muted");
  // The card holds the room of its tallest fact, so Hide, Show and a new fact move nothing below.
  const room = await assertFactRoom(trace, "the live Trace");
  await fact.getByRole("button", { name: "Hide" }).click();
  assert.equal(await factText.count(), 0, "Hide folds the fact to its label");
  assert.equal(
    await page.evaluate(() => localStorage.getItem("agenteats-did-you-know-hidden")),
    "1",
    "the choice is remembered in this browser",
  );
  await fact.getByRole("button", { name: "Show" }).click();
  await factText.waitFor();
  assert.equal(
    await page.evaluate(() => localStorage.getItem("agenteats-did-you-know-hidden")),
    null,
  );
  assert.match(await skill.locator("[data-lane-elapsed]").innerText(), /^\d+:\d\d elapsed$/);
  await skill.locator("[data-thinking] [data-thinking-mark]").waitFor({ timeout: 20_000 });
  const dots = await page.evaluate(() => {
    const probe = document.createElement("i");
    probe.className = "live-dot";
    document.body.append(probe);
    const want = getComputedStyle(probe).backgroundColor;
    probe.remove();
    return [...document.querySelectorAll("[data-live-dot]")].map((dot) => ({
      colour: getComputedStyle(dot).backgroundColor === want,
      round: dot.getBoundingClientRect().width === dot.getBoundingClientRect().height,
      animation: getComputedStyle(dot).animationName,
    }));
  });
  assert.ok(dots.length >= 2, "the Trace tab, the status line and the running lane show live dots");
  for (const dot of dots) {
    assert.equal(dot.colour, true, "every live dot is the one muted live colour");
    assert.equal(dot.round, true, "every live dot stays round beside long text");
    assert.equal(
      dot.animation,
      "none",
      "and stays still under reduced motion, which this suite sets",
    );
  }
  assert.match(
    await skill.locator("[data-thinking] p").innerText(),
    /^Thinking for \d+ s(?: after .+|, no call yet)$/,
  );
  const later = await readFactRoom(trace);
  assert.equal(later.room, room, "the Trace's fact room is the same as the run goes on");
  assert.ok(later.aside <= later.room + 0.5, "and the card still fits it");
  await pane.getByRole("radio", { name: "What your skill changed", exact: true }).click();
  await pane.locator("[data-delta-table]").waitFor();
}

/** The Trace view once both runs answered: the seven checks, the chosen one's results without
 * and with the skill in its folded row, both final answers shown whole below them with green and
 * red marks that name their checks on focus, then the investigation and the answer's shape, both
 * folded until opened. */
async function checkAnsweredTrace(page) {
  const pane = page.locator("[data-customer-pane]");
  await pane.getByRole("radio", { name: /^Trace/ }).click();
  const trace = pane.locator('[data-trace-view="after"]');
  await trace.waitFor({ timeout: 30_000 });
  assert.equal(await trace.locator("[data-did-you-know]").count(), 0, "the fact is gone after");
  assert.match(
    await trace.locator("[data-tool-error-note]").innerText(),
    /^Open the call marked Error and read its result\. A policy refusal/,
    "a run with a tool error directs the participant to its recorded result",
  );
  const investigation = trace.locator("[data-trace-investigation]");
  assert.equal(await investigation.getAttribute("open"), null, "the investigation is folded");
  assert.equal(await trace.locator("[data-trace-shape]").getAttribute("open"), null);
  assert.equal(await trace.locator("[data-check-chip]").count(), 7);
  const chosen = trace.locator("[data-trace-chosen]");
  assert.equal(await chosen.getAttribute("open"), null, "the chosen check's reasons are folded");
  assert.match(
    await chosen.locator('[data-trace-grade="baseline"]').innerText(),
    /^Without skill\s+\S/,
  );
  assert.match(await chosen.locator('[data-trace-grade="skill"]').innerText(), /^With skill\s+\S/);
  for (const arm of ["baseline", "skill"]) {
    const text = trace.locator(`[data-trace-answer="${arm}"] [data-answer-text]`);
    const [scroll, client] = await text.evaluate((node) => [node.scrollHeight, node.clientHeight]);
    assert.equal(scroll, client, `${arm}: the answer shows whole, with no box to scroll`);
  }
  const ordered = await trace.evaluate((root) => {
    const at = (selector) => root.querySelector(selector);
    const before = (a, b) =>
      Boolean(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
    return (
      before(at("[data-check-chip]"), at("[data-trace-chosen]")) &&
      before(at("[data-trace-chosen]"), at("[data-trace-answer]")) &&
      before(at("[data-trace-answer]"), at("[data-trace-investigation]"))
    );
  });
  assert.ok(ordered, "checks, the chosen check, the answers, then the investigation");
  assert.ok((await trace.locator('[data-trace-mark="pass"]').count()) > 0, "green marks");
  assert.ok((await trace.locator('[data-trace-mark="miss"]').count()) > 0, "red marks");
  await trace.locator('[data-trace-answer="baseline"] mark[tabindex="0"]').first().focus();
  assert.match(
    await trace.getByRole("tooltip").first().innerText(),
    /^Quoted for .+, (Pass|Partial|Fail|Reviewers disagree)/,
  );
  await chosen.locator("summary").click();
  assert.equal(await chosen.locator("[data-trace-reasons]").count(), 2);
  await investigation.locator("summary").click();
  assert.match(
    await investigation.locator("summary").innerText(),
    /Without skill \d+ calls?, \d+ refused; With skill \d+ calls?, \d+ refused/,
  );
  assert.equal(await investigation.locator("[data-trace-lane]").count(), 2);
  const every = await investigation.locator("[data-trace-call]").count();
  await trace.getByLabel("Only calls the other run did not make").check();
  const differ = await investigation.locator("[data-trace-call]").count();
  assert.ok(differ > 0 && differ < every, `${differ} of ${every} calls differ`);
  await trace.getByLabel("Only calls the other run did not make").uncheck();
  await checkAxe(page, "the Trace view");
  await pane.getByRole("radio", { name: "What your skill changed", exact: true }).click();
}

/** Every Observability link can be reached on a laptop screen: the sign-in notice made the
 * popover taller, and on 30 October its last link sat below the clip of Customer impact's
 * column. At a 14-inch laptop's 1440x900 and at the smallest supported 1280x600, each link,
 * scrolled into view inside the popover, is inside the window and the click target at its centre
 * (a trial click checks that without opening the console). Expects the sign-in tick kept. */
async function checkConsoleReach(page, consoleRoot, where) {
  const trigger = consoleRoot.locator("[data-console-trigger]");
  if ((await trigger.getAttribute("aria-expanded")) !== "true") await trigger.click();
  const links = consoleRoot.locator("a[data-console-link]");
  assert.equal(await links.count(), 3, `${where}: three live links`);
  const popover = consoleRoot.locator('[role="group"][aria-label^="Observability"]');
  for (const [width, height] of [
    [1440, 900],
    [1280, 600],
  ]) {
    await page.setViewportSize({ width, height });
    await page.waitForTimeout(150);
    // The whole popover sits inside the window and every container that clips it, so nothing of
    // it is cut off before the participant scrolls anything; its links scroll inside it.
    const fit = await popover.evaluate((node) => {
      let top = 0;
      let bottom = window.innerHeight;
      for (let parent = node.parentElement; parent; parent = parent.parentElement) {
        if (getComputedStyle(parent).overflowY === "visible") continue;
        const rect = parent.getBoundingClientRect();
        top = Math.max(top, rect.top);
        bottom = Math.min(bottom, rect.bottom);
      }
      const box = node.getBoundingClientRect();
      return {
        top: Math.round(box.top),
        bottom: Math.round(box.bottom),
        clip: [top, bottom].map(Math.round),
      };
    });
    assert.ok(
      fit.top >= fit.clip[0] - 1 && fit.bottom <= fit.clip[1] + 1,
      `${where} at ${width}x${height}: the popover spans ${fit.top} to ${fit.bottom}, outside the clip ${fit.clip}`,
    );
    for (const link of await links.all()) {
      const name = (await link.innerText()).split("\n")[0];
      await link.scrollIntoViewIfNeeded();
      const box = await link.boundingBox();
      assert.ok(box, `${where} at ${width}x${height}: ${name} has a box`);
      assert.ok(
        box.y >= 0 && box.y + box.height <= height,
        `${where} at ${width}x${height}: ${name} inside the window (${JSON.stringify(box)})`,
      );
      await link.click({ trial: true, timeout: 5000 });
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
}

const browser = await chromium.launch({ headless: true });
const context = await browser.newContext({
  viewport: { width: 1280, height: 900 },
  reducedMotion: "reduce",
  acceptDownloads: true,
});
const page = await context.newPage();
page.on("pageerror", (error) => errors.push(error.message));
await page.route(
  (url) => url.pathname === "/lab/midweek",
  async (intercepted) => {
    if (intercepted.request().resourceType() !== "document") return intercepted.continue();
    const response = await intercepted.fetch({ maxRetries: 2 });
    const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
    return intercepted.fulfill({ response, body });
  },
);
await page.route("**/api/workshop/**", route);
await page.route("**/api/map-archive", (intercepted) => intercepted.abort());

const card = (id) => page.locator(`[data-card="${id}"]`);
/** A step's card while it is the current step: the whole card, with no `data-guided` mark. */
const current = (id) => page.locator(`[data-card="${id}"]:not([data-guided])`);
/** A finished step's one-line row. */
const finished = (id) => page.locator(`[data-card="${id}"][data-guided="done"]`);
const result = (id) => card(id).locator("[data-card-result]");
const button = (id) => current(id).locator(`[data-card-run="${id}"]`);
const bar = () => page.locator("[data-step-panel]:not([hidden]) [data-do-next]");
const idOf = (name) => /-([0-9a-f]{12})\.(?:json|zip)$/.exec(name)[1];

/** Waits for a card's result line to match `pattern`, then returns its whole text. The line is
 * read from the card as it finishes, or from its row once it has folded. */
async function resultText(id, pattern) {
  // Start incident's card holds several lines: its own, the order tried again and the capture.
  const line = result(id).filter({ hasText: pattern }).first();
  await line.waitFor({ state: "attached" });
  return (await line.textContent()).trim();
}
/** Opens a finished step's row and returns the result it shows. */
async function openedResult(id) {
  const row = finished(id);
  await row.waitFor();
  const details = row.locator(":scope > details");
  if (!(await details.evaluate((node) => node.open)))
    await row.locator(":scope > details > summary").click();
  await result(id).waitFor();
  return (await result(id).innerText()).trim();
}
/** The controls filled with the action colour, bar the AWS console links (an exception the
 * maintainer asked for, marked `data-console-links`): on a lab page, the current step's alone. */
async function filledActions() {
  return page.evaluate(() => {
    const probe = document.createElement("span");
    probe.style.color = "var(--color-accent)";
    document.body.append(probe);
    const fill = getComputedStyle(probe).color;
    probe.remove();
    return [...document.querySelectorAll("a, button")]
      .filter((node) => !node.closest("[data-console-links], [data-console-link]"))
      .filter((node) => node.getBoundingClientRect().width > 0)
      .filter((node) => getComputedStyle(node).backgroundColor === fill)
      .map((node) => node.innerText.trim());
  });
}
/** Waits until `label` alone is filled. */
async function filledIs(label, message) {
  await page.mouse.move(0, 0);
  // The fill follows a colour transition, so give it a moment to settle.
  let fills = await filledActions();
  for (let attempt = 0; attempt < 20 && fills.join() !== label; attempt += 1) {
    await page.waitForTimeout(100);
    fills = await filledActions();
  }
  assert.deepEqual(fills, [label], message);
}
/** Answers a card's Predict first or Choose the fix the way a participant does: an answer, then,
 * while the button stays held, the next one, until the step may run. */
async function answerCheck(id) {
  const options = current(id).locator("[data-learning-option]");
  const run = current(id).locator(`[data-card-run="${id}"]`);
  for (let index = 0; index < (await options.count()); index += 1) {
    await options.nth(index).click();
    if (await run.isEnabled()) return;
  }
}
/** Presses the current step's button once it is drawn and its check is answered. A relay card's
 * button is the page's one fill; the comparison's own controls and the forms are outlined. */
async function press(id, { filled = true } = {}) {
  await current(id).waitFor();
  await answerCheck(id);
  await button(id).and(page.locator(":enabled")).waitFor();
  if (filled) await filledIs(cards.find((item) => item.id === id).button, `${id}: the one fill`);
  await button(id).click();
}
/** Presses the Do next bar once it names `label`: after a task's last step it holds the one fill. */
async function barRuns(label) {
  await bar().locator("[data-do-next-run]").filter({ hasText: label }).waitFor();
  await filledIs(label, `${label}: the bar holds the one fill`);
  await bar().locator("[data-do-next-run]").click();
}

/** Evaluate's grader.py editor, end to end against the fake host: the card opens it beside How
 * it breaks, Tab indents, Save keeps the previous file, the panel switches back and forth with
 * its draft kept, a Code Editor save under an unsaved draft offers Keep mine and Take Code
 * Editor's, and Keep mine saves onto Code Editor's version. */
async function editGraderInThePanel() {
  const original = files["grader.py"];
  await current("fix-grader").locator("[data-grader-edit]").click();
  const panel = page.locator('[data-py-file="grader.py"]');
  await panel.waitFor();
  const state = () => panel.locator("[data-py-state]").getAttribute("data-py-state");
  const box = panel.locator('[data-py-editor="grader.py"]');
  assert.equal(await state(), "matches");
  assert.equal(await box.inputValue(), original, "the panel shows the file as saved");
  await checkAxe(page, "grader.py editor");
  // The accessibility scan returns from 320px to desktop. Let that column swap restore
  // focus and selection before placing the caret for the typing check.
  await page.locator("[data-lab-grid] > [data-step-column]:last-child").waitFor();
  await box.evaluate((node) => node.setSelectionRange(0, 0));
  // Tab, with the caret read once React has applied it (a microtask later) and before the next
  // frame: it sits after the indent as soon as the text is in, so a quick Shift+Tab undoes it (a
  // caret set a frame later left it at the end, and Shift+Tab outdented the last line).
  const tabbed = await box.evaluate(async (node) => {
    node.focus();
    const tab = { key: "Tab", bubbles: true, cancelable: true };
    node.dispatchEvent(new KeyboardEvent("keydown", tab));
    for (let turn = 0; turn < 3; turn += 1) await Promise.resolve();
    return [node.value.slice(0, 4), node.selectionStart, node.selectionEnd];
  });
  assert.deepEqual(tabbed, ["    ", 4, 4], "Tab indents and leaves the caret after it at once");
  await box.press("Shift+Tab");
  assert.equal(await box.inputValue(), original, "Shift+Tab takes the indent back");
  const edited = `${original}# Compare the identities, not the counts.\n`;
  await box.fill(edited);
  assert.equal(await state(), "unsaved");
  // How it breaks is one click away, and the draft waits for the participant.
  const views = page.locator("[data-evaluate-view-switch]");
  await views.getByRole("radio", { name: "How it breaks", exact: true }).click();
  await panel.waitFor({ state: "detached" });
  await views.getByRole("radio", { name: /^grader\.py/ }).click();
  assert.equal(await box.inputValue(), edited, "the draft survives the switch");
  await panel.locator("[data-py-save]").click();
  await panel.locator('[data-py-state="saved"]').waitFor();
  assert.deepEqual(
    [host.pySaves.at(-1).file, host.pySaves.at(-1).before, files["grader.py"]],
    ["grader.py", original, edited],
    "the previous file is kept and the host holds the draft",
  );
  // A deliberate revert in Code Editor is a new read, even though these bytes were seen before.
  files["grader.py"] = original;
  await page.waitForFunction(
    (text) => document.querySelector('[data-py-editor="grader.py"]')?.value === text,
    original,
    { timeout: 10_000 },
  );
  files["grader.py"] = edited;
  await page.waitForFunction(
    (text) => document.querySelector('[data-py-editor="grader.py"]')?.value === text,
    edited,
    { timeout: 10_000 },
  );
  // Code Editor saves under an unsaved draft: nothing is overwritten until the participant chooses.
  const mine = `${edited}# My second thought.\n`;
  await box.fill(mine);
  const theirs = `${edited}# Saved in Code Editor.\n`;
  files["grader.py"] = theirs;
  await panel.locator("[data-py-conflict]").waitFor({ timeout: 10_000 });
  assert.equal(await state(), "changed");
  assert.equal(await box.inputValue(), mine, "the draft stays");
  await panel.locator("[data-py-keep]").click();
  await panel.locator('[data-py-state="saved"]').waitFor();
  assert.deepEqual(
    [host.pySaves.at(-1).before, files["grader.py"]],
    [theirs, mine],
    "Keep mine saves onto Code Editor's version and keeps it beside",
  );
  return mine;
}

/** The grader card's choices over a grader.py edited by hand: a wrong condition shows the
 * example it misgrades by its place, never its key, and leaves the file alone; the right one is
 * offered, not written, because the participant's edits would be dropped, and Keep my code keeps
 * them. The card has no Add to grader.py: Check my grader saves the draft. */
async function chooseOverAnEditedGrader(mine) {
  const card = current("fix-grader").locator("[data-grader-todos]");
  assert.equal(await card.locator('[data-card-run="fix-grader"]').count(), 0, "no Add button");
  await card.locator('[data-grader-choice="wrong"]').first().click();
  const trap = card.locator("[data-grader-trap]");
  await trap.waitFor();
  assert.match(await trap.innerText(), /Example [1-4]/);
  assert.doesNotMatch(await trap.innerText(), /matching_counts|duplicate|complete|unknown/);
  assert.match(await trap.innerText(), /Your grader says: (not )?recovered/);
  await card.locator('[data-grader-choice="right"]').click();
  await card.locator("[data-grader-todos-offer]").waitFor();
  await card.getByRole("button", { name: "Keep my code" }).click();
  await card.locator("[data-grader-todos-offer]").waitFor({ state: "detached" });
  assert.equal(files["grader.py"], mine, "Keep my code changes nothing");
  assert.equal(
    await page.locator('[data-py-file="grader.py"] [data-py-editor="grader.py"]').inputValue(),
    mine,
    "the draft stays the participant's",
  );
}

/** After the grader's first check: which example it gets wrong and the hint in plain words. */
async function readGraderHint() {
  const checks = page.locator('[data-py-file="grader.py"] [data-grader-checks="result"]');
  await checks.waitFor();
  assert.match(await checks.innerText(), /agrees on 3 of 4 examples/);
  const wrong = checks.locator('[data-grader-example="disagrees"]');
  assert.equal(await wrong.count(), 1);
  assert.match(await wrong.innerText(), /Example 2/);
  assert.match(await wrong.locator("[data-grader-hint]").innerText(), /^False pass: three orders/);
  assert.match(
    await wrong.locator("[data-grader-hint]").innerText(),
    /checkout_proof already compares the exact order identities/,
  );
}

/** Prove recovery's evaluator.py view, end to end: the switch opens it, the rest of the file is
 * folded and read only, a marker typed into the block is refused here, the practice cases open as
 * the records `inspect` prints, and the requirements name the evidence each reads. */
async function writeEvaluatorInThePanel() {
  const original = files["evaluator.py"];
  const show = (name) =>
    page.locator("[data-prove-switch]").getByRole("radio", { name, exact: true }).click();
  assert.equal(await page.locator("[data-prove-split]").getAttribute("data-prove-view"), "code");
  await show("Your recovery check");
  // The requirements, in Your recovery check, name the evidence each reads and where it is
  // written, with no mark before a check.
  const reads = page.locator('[data-prove-split] [data-recovery-read="accepts"]');
  assert.equal(await reads.count(), 3);
  assert.match(
    await reads.first().textContent(),
    /evidence\["configuration"\]\["acknowledged_services"\]/,
  );
  assert.match(await reads.first().textContent(), /yours to write: TODO 1/);
  assert.equal(
    await page.locator('[data-recovery-status="none"]').count(),
    5,
    "no mark before a check",
  );
  await page.locator('[data-reject-open="accepted_order_missing"]').click();
  const refusal = page.locator('[data-recovery-read="rejects"] [data-case-record] pre');
  await refusal.waitFor();
  assert.match(await refusal.textContent(), /"committed_order_ids": \[\s+"order-1"\s+\]/);
  await show("evaluator.py");
  const panel = page.locator('[data-py-file="evaluator.py"]');
  await panel.waitFor();
  const box = panel.locator('[data-py-editor="evaluator.py"]');
  const state = () => panel.locator("[data-py-state]").getAttribute("data-py-state");
  const block = await box.inputValue();
  assert.doesNotMatch(block, /# TODO \d:/, "the cards filled every TODO");
  assert.ok(!block.includes("WORKSHOP START"), "the markers are not in the editable text");
  // The rest of the file is one read-only fold under the editor, so the editor starts at the top.
  const rest = panel.locator('[data-py-readonly="rest"]');
  assert.equal(await rest.evaluate((node) => node.open), false, "the rest starts folded");
  assert.equal(await rest.locator("textarea").count(), 0, "the rest is not editable");
  assert.match(
    await rest.locator('[data-py-readonly-part="above"]').textContent(),
    /WORKSHOP START/,
  );
  assert.match(await rest.locator('[data-py-readonly-part="below"]').textContent(), /WORKSHOP END/);
  const [editorTop, restTop] = await Promise.all([
    box.evaluate((node) => node.getBoundingClientRect().top),
    rest.evaluate((node) => node.getBoundingClientRect().top),
  ]);
  assert.ok(editorTop < restTop, `the editor comes before the rest (${editorTop}, ${restTop})`);
  await checkAxe(page, "evaluator.py editor");
  // A marker typed into the block would move the markers: refused here, nothing is sent.
  const saves = host.pySaves.length;
  await box.fill(`${block}\n        # WORKSHOP END`);
  await panel
    .getByRole("alert")
    .filter({ hasText: "Keep the WORKSHOP START and WORKSHOP END" })
    .waitFor();
  await panel.locator("[data-py-save]").click();
  await panel.getByRole("alert").filter({ hasText: "Keep the WORKSHOP START" }).waitFor();
  assert.equal(host.pySaves.length, saves, "a refused draft is never sent");
  assert.equal(files["evaluator.py"], original);
  await panel.locator("[data-py-discard]").click();
  assert.equal(await box.inputValue(), block);
  // Widen the editor sets the task aside and brings it back, keeping the draft, its selection and
  // its unsaved state; the toggle keeps focus, so the way back is where the participant is.
  const draft = `${block}\n        # a draft line`;
  await box.fill(draft);
  await box.evaluate((node) => node.setSelectionRange(4, 9));
  const stepColumn = page.locator("[data-step-column]");
  const narrow = await box.evaluate((node) => node.getBoundingClientRect().width);
  await panel.locator('[data-widen-editor="beside"]').click();
  await stepColumn.waitFor({ state: "hidden" });
  const wide = await box.evaluate((node) => node.getBoundingClientRect().width);
  assert.ok(wide > narrow * 1.5, `the editor widens (${narrow} to ${wide})`);
  assert.equal(await box.inputValue(), draft, "the draft stays while the editor is wide");
  assert.deepEqual(
    await box.evaluate((node) => [node.selectionStart, node.selectionEnd]),
    [4, 9],
    "the selection stays",
  );
  assert.equal(await state(), "unsaved");
  const back = panel.locator('[data-widen-editor="wide"]');
  assert.equal(await back.textContent(), "Show the task");
  assert.ok(await back.evaluate((node) => node === document.activeElement), "focus stays put");
  await back.click();
  await stepColumn.waitFor({ state: "visible" });
  assert.equal(await box.inputValue(), draft, "the draft stays once the task is back");
  await panel.locator("[data-py-discard]").click();
  assert.equal(await box.inputValue(), block);
  // The practice cases are the records `inspect` prints.
  const cases = panel.locator("[data-practice-cases]");
  assert.equal((await cases.locator("[data-case]").count()) >= 7, true);
  await cases.locator('[data-case-open="only_one_service_acknowledged"]').click();
  const record = cases.locator(
    '[data-case="only_one_service_acknowledged"] [data-case-record] pre',
  );
  await record.waitFor();
  assert.match(await record.textContent(), /"acknowledged_services": \[\s+"menu-app-service"\s+\]/);
  // The record's box is as tall as the whole record, or half the window, whichever is less: a
  // laptop screen shows a useful part of it, not a few lines in a small scroll box.
  for (const [width, height] of [
    [1280, 720],
    [1536, 740],
    [1440, 900],
    [1280, 900],
  ]) {
    await page.setViewportSize({ width, height });
    const sized = await record.evaluate((node) => ({
      shown: node.clientHeight,
      whole: node.scrollHeight,
      window: window.innerHeight,
    }));
    assert.ok(
      sized.shown >= Math.min(sized.whole, sized.window / 2) - 1,
      `${width}x${height}: the record shows ${sized.shown} px of ${sized.whole}`,
    );
  }
  assert.equal(
    (await cases.locator('[data-case-result="unchecked"]').count()) > 0,
    true,
    "no verdict before a check",
  );
  return { panel, box, state, block };
}

/** Write skill's editor, end to end against the fake host: edit both sections through their
 * tabs, save, the lint word on each tab, a Code Editor save under an unsaved draft (Keep mine, Take Code
 * Editor's), a save that waits for a running command, Check my skill saving first, and the
 * solution arriving as an unsaved draft. Ends with Check my skill passing on the saved file. */
async function writeSkillInThePanel() {
  const panel = page.locator('[data-task-panel="skill"]');
  const state = () => panel.locator("[data-skill-state]").getAttribute("data-skill-state");
  const inState = (name, timeout = 15_000) =>
    panel.locator(`[data-skill-state="${name}"]`).waitFor({ timeout });
  const area = (heading) => panel.locator(`[data-skill-section="${heading}"] textarea`);
  const tab = (heading) => panel.locator(`[data-skill-tab="${heading}"]`);
  const wordOf = (heading) => tab(heading).locator("[data-skill-result]");
  const word = (heading) => wordOf(heading).innerText();
  const sha = (text) => createHash("sha256").update(text).digest("hex");
  const original = files["SKILL.md"];
  const swap = (text, heading, next) =>
    text.replace(new RegExp(`(## ${heading}\\n[\\s\\S]*?-->\\n)[^]*?(\\n\\n## )`), `$1${next}$2`);
  const TWO =
    "- [persist_corrected_config] Ask each service owner to save the fixed setting.\n- [collect_acknowledgements] Wait until both services acknowledge it. Never evict the proxy.";
  const EXEC = `${TWO}\n- [evict_pool] Only after every service acknowledged, ask each owner to soft-evict its pool.`;
  const hint = (heading, id) =>
    panel.locator(`[data-skill-section="${heading}"] [data-skill-hint="${id}"]`);
  /** Your SKILL.md, then Edit text on one of the parts the participant writes. */
  const editText = async (heading = "Execution sequence") => {
    await panel.locator('[data-skill-view="skill"]').click();
    await panel.locator(`[data-skill-part="${heading}"]`).waitFor();
    const edit = panel.locator(`[data-skill-edit="${heading}"]`);
    // A part already written folds to its row; it opens to Edit text.
    if (!(await edit.isVisible())) await panel.locator(`[data-skill-fold="${heading}"]`).click();
    await edit.click();
    await area(heading).waitFor();
  };
  const shaShown = () => panel.locator("[data-skill-sha]").getAttribute("data-skill-sha");

  // Your SKILL.md opens on the skill's parts, the two the participant writes marked; the step card
  // is the one step shown, and Edit text opens a part's text to write by hand.
  await panel.locator('[data-skill-part="Execution sequence"][data-skill-mine]').waitFor();
  await panel.locator('[data-skill-part="Validation"][data-skill-mine]').waitFor();
  await current("write-skill").locator('[data-skill-fill="collect_acknowledgements"]').waitFor();
  assert.equal(await current("check-skill").count(), 0, "Check my skill follows the steps");
  await editText();
  assert.equal(await state(), "matches");
  // One section shows at a time; a tab carries each section's word, and arrow keys move along.
  assert.equal(await panel.locator("[data-skill-section]").count(), 1);
  assert.equal(await tab("Execution sequence").getAttribute("aria-selected"), "true");
  assert.equal(
    await panel.locator("[data-skill-section] [data-skill-result]").count(),
    0,
    "the word is on the tab, not repeated in the section",
  );
  await tab("Execution sequence").focus();
  await page.keyboard.press("ArrowRight");
  await area("Validation").waitFor();
  assert.equal(await tab("Validation").evaluate((node) => node === document.activeElement), true);
  assert.match(await panel.locator("[data-skill-asks]").innerText(), /\.$/);
  await page.keyboard.press("ArrowLeft");
  await area("Execution sequence").waitFor();
  assert.equal(await panel.getByRole("heading", { name: "Your SKILL.md" }).count(), 1);
  assert.equal(await shaShown(), sha(original).slice(0, 6));
  assert.equal(
    await panel.locator("[data-skill-folded]").count(),
    1,
    "prefilled sections fold together",
  );
  // Step 1 arrives written, as the worked example; a TODO stands for the two the participant writes.
  const startingExecution = await area("Execution sequence").inputValue();
  assert.match(startingExecution, /^For demonstrated pinning, propose these steps/);
  assert.match(startingExecution, /\n- \[persist_corrected_config\] Persist the corrected/);
  assert.match(startingExecution, /\nTODO$/);
  assert.equal(await word("Validation"), "Still TODO");
  assert.equal(await word("Execution sequence"), "Still TODO");
  assert.equal(await panel.locator("[data-skill-save]").isDisabled(), true);
  const ready = panel.locator("[data-skill-ready]");
  assert.equal(await ready.getAttribute("data-skill-ready"), "fix");
  assert.match(await ready.innerText(), /^2 things to fix first/);
  assert.match(
    await hint("Execution sequence", "todo:Execution sequence").innerText(),
    /Write a list item for each of \[collect_acknowledgements\] and \[evict_pool\], in that order\./,
  );

  // The runbook is one view away, read-only, and a hint's link opens it at the heading it names.
  await panel.locator('[data-skill-view="runbook"]').click();
  const runbook = panel.locator('[data-runbook-view="midweek"]');
  await runbook.getByRole("heading", { name: "Supported actions", exact: true }).waitFor();
  assert.equal(await panel.locator("[data-skill-section]").count(), 0, "the editor is not shown");
  assert.equal(await panel.locator("[data-skill-save]").count(), 0, "nothing to save here");
  const [runbookFile] = await Promise.all([
    page.waitForEvent("download"),
    runbook.locator("[data-runbook-download]").click(),
  ]);
  assert.equal(runbookFile.suggestedFilename(), "01-midweek-munch-runbook.md");
  assert.match(await readFile(await runbookFile.path(), "utf8"), /## Supported actions/);
  await editText();
  await hint("Execution sequence", "todo:Execution sequence")
    .locator('[data-hint-runbook="Supported actions"]')
    .click();
  await runbook.waitFor();
  await page.waitForFunction(
    () => document.activeElement?.getAttribute("data-runbook-heading") === "Supported actions",
  );
  assert.equal(
    await runbook.locator("[data-runbook-target]").innerText(),
    "Supported actions",
    "the heading is marked",
  );
  await editText();
  // Show me a hint opens the help with a TODO at that section, beside the cards.
  await hint("Execution sequence", "todo:Execution sequence").locator("[data-hint-help]").click();
  await page.locator("#todo-help").waitFor({ state: "visible" });
  await page.locator('[data-todo-section="Execution sequence"][aria-pressed="true"]').waitFor();
  await page.locator('[data-todo-hint="1"]').waitFor();
  // Its hint that names the runbook opens the panel's Runbook view, not a file in Code Editor.
  await page.locator('[data-todo-runbook="Supported actions"]').click();
  await runbook.waitFor();
  await page.locator("[data-todo-help-close]").click();
  await editText();

  // Hints follow the draft: a missing step is named, and the hint clears once it is written.
  // Nothing is saved while the participant types; the host lints the unsaved text meanwhile.
  await area("Execution sequence").fill(TWO);
  assert.equal(await state(), "unsaved");
  const missing = hint("Execution sequence", "tag:Execution sequence:evict_pool");
  await missing.waitFor();
  assert.equal(
    (await missing.innerText()).split("\n")[0],
    "Fix: No step starts with [evict_pool] yet. Write it as a list item that begins with the tag.",
  );
  assert.equal(await word("Execution sequence"), "Needs a fix");
  await area("Execution sequence").fill(`${TWO}\n- [do_it] Ask the owner.`);
  await hint("Execution sequence", "unknown:do_it").waitFor();
  assert.match(
    await hint("Execution sequence", "unknown:do_it").innerText(),
    /\[do_it\] is not a control in this lab\./,
  );
  assert.ok(host.drafts.at(-1).includes("[do_it]"), "the host linted the unsaved text");
  assert.equal(files["SKILL.md"], original, "typing saved nothing");
  await area("Execution sequence").fill(EXEC);
  await missing.waitFor({ state: "detached" });
  await hint("Execution sequence", "unknown:do_it").waitFor({ state: "detached" });
  await wordOf("Execution sequence").filter({ hasText: "Ready to check" }).waitFor();
  assert.equal(await state(), "unsaved");
  assert.equal(files["SKILL.md"], original, "still nothing saved");
  await panel.locator("[data-skill-save]").click();
  await inState("saved");
  assert.equal(files["SKILL.md"], swap(original, "Execution sequence", EXEC));
  assert.equal(host.skillSaves.at(-1).before, original, "the previous file is kept");
  assert.match(
    await panel.locator("[data-skill-subline]").innerText(),
    /Code Editor shows the same file/,
  );
  const savedSkill = files["SKILL.md"];
  files["SKILL.md"] = original;
  await page.waitForFunction(
    (hash) => document.querySelector("[data-skill-sha]")?.dataset.skillSha === hash,
    sha(original).slice(0, 6),
    { timeout: 10_000 },
  );
  files["SKILL.md"] = savedSkill;
  await page.waitForFunction(
    (hash) => document.querySelector("[data-skill-sha]")?.dataset.skillSha === hash,
    sha(savedSkill).slice(0, 6),
    { timeout: 10_000 },
  );
  assert.equal(await shaShown(), sha(files["SKILL.md"]).slice(0, 6));

  // While Validation still has its TODO, Check my skill waits behind the step card, and the TODO
  // is named under the section as the participant writes.
  assert.equal(await current("check-skill").count(), 0, "Check my skill follows the writing");
  await wordOf("Validation").filter({ hasText: "Still TODO" }).waitFor();
  await wordOf("Execution sequence").filter({ hasText: "Ready to check" }).waitFor();
  assert.equal(await word("Execution sequence"), "Ready to check");
  await tab("Validation").click();
  await panel
    .locator('[data-skill-section="Validation"]')
    .getByText("Validation still has the TODO", { exact: false })
    .waitFor();

  // Code Editor saves under an unsaved draft: nothing is overwritten until a choice is made.
  const V1 =
    "- Reconcile every accepted order from both services against Aurora over the same window.";
  await area("Validation").fill(V1);
  const beforeCodeEditor = files["SKILL.md"];
  files["SKILL.md"] = beforeCodeEditor.replace(
    "Return a concise diagnosis",
    "Return a short diagnosis",
  );
  const codeEditorVersion = files["SKILL.md"];
  await inState("changed");
  await panel.locator("[data-skill-conflict]").waitFor();
  assert.equal(await panel.locator("[data-skill-save]").isDisabled(), true);
  assert.match(await card("check-skill").locator("[data-card-reason]").innerText(), /Keep mine/);
  await panel.locator("[data-skill-conflict] summary").click();
  assert.equal(files["SKILL.md"].includes(V1), false, "nothing was written");
  await panel.locator("[data-skill-keep]").click();
  await inState("saved");
  assert.equal(
    host.skillSaves.at(-1).before,
    codeEditorVersion,
    "the Code Editor version is kept beside it",
  );
  assert.equal(
    files["SKILL.md"].includes("Return a short diagnosis"),
    true,
    "Code Editor's edit stays",
  );
  assert.equal(files["SKILL.md"].includes(V1), true, "and so does mine");

  // Take Code Editor's drops the draft; Discard drops it without a conflict.
  await tab("Execution sequence").click();
  await area("Execution sequence").fill("- [persist_corrected_config] Draft that will be dropped.");
  files["SKILL.md"] = files["SKILL.md"].replace(
    "Return a short diagnosis",
    "Return a plain diagnosis",
  );
  await inState("changed");
  await panel.locator("[data-skill-take]").click();
  await inState("matches");
  assert.equal(await area("Execution sequence").inputValue(), EXEC);
  await panel.locator("[data-skill-note]").filter({ hasText: "dropped" }).waitFor();
  await area("Execution sequence").fill("x");
  await panel.locator("[data-skill-discard]").click();
  assert.equal(await area("Execution sequence").inputValue(), EXEC);
  assert.equal(await state(), "matches");

  // The solution arrives as a draft, unsaved until Save, and opens its section's tab.
  await page.evaluate(() =>
    window.dispatchEvent(
      new CustomEvent("workshop:skill-insert", {
        detail: { lab: "midweek", section: "Validation", text: "\n- Inserted step.\n\n" },
      }),
    ),
  );
  await page.waitForFunction(
    () =>
      document.querySelector('[data-skill-section="Validation"] textarea')?.value ===
      "- Inserted step.",
  );
  await inState("unsaved");
  await panel
    .locator("[data-skill-note]")
    .filter({ hasText: "unsaved until you select Save" })
    .waitFor();
  await panel.locator("[data-skill-discard]").click();

  // An unsaved draft survives a reload when the file is still the one it was written against.
  const V3 = `${V1}\n- Draft kept across a reload.`;
  await area("Validation").fill(V3);
  await page.reload();
  // Both sections are written now: the parts fold to rows, and Edit text opens the first.
  await editText();
  await tab("Validation").click();
  assert.equal(await area("Validation").inputValue(), V3);
  assert.equal(await state(), "unsaved");
  await panel
    .locator("[data-skill-note]")
    .filter({ hasText: "Restored your unsaved changes" })
    .waitFor();
  // A file that moved on meanwhile makes it a choice, as a save in Code Editor does.
  files["SKILL.md"] = files["SKILL.md"].replace(
    "Return a plain diagnosis",
    "Return a quiet diagnosis",
  );
  await page.reload();
  await editText();
  await panel.locator("[data-skill-conflict]").waitFor();
  assert.equal(await state(), "changed");
  await panel.locator("[data-skill-keep]").click();
  await inState("saved");
  assert.equal(files["SKILL.md"].includes("Return a quiet diagnosis"), true);
  assert.equal(files["SKILL.md"].includes(V3), true);
  // A TODO left in the saved Validation, as Code Editor might leave it: on arrival the page takes
  // the saved file, whose lint fails, so Check my skill is still the step to take.
  files["SKILL.md"] = files["SKILL.md"].replace(V3, `${V3}\n- TODO: one more proof.`);
  await page.reload();
  await editText("Validation");
  assert.equal(await state(), "matches", "a saved draft is not kept");
  assert.equal(
    await page.evaluate(() => localStorage.getItem("agenteats-skill-draft:midweek")),
    null,
  );

  // A running command holds the lab: Check my skill queues the save, then checks the saved file.
  const V2 = `${V1}\n- Prove the correction survives a restart.`;
  await area("Validation").fill(V2);
  host.locked = true;
  const saves = host.skillSaves.length;
  await button("check-skill").click();
  await inState("waiting");
  await panel.locator("[data-skill-waiting]").waitFor();
  assert.equal(host.skillSaves.length, saves, "nothing is written while the lock is held");
  assert.equal(await panel.locator("[data-skill-save]").isDisabled(), true);
  host.locked = false;
  await inState("saved");
  assert.equal(files["SKILL.md"].includes(V2), true);
  await resultText("check-skill", /^PASS lint/);
  assert.equal(await word("Validation"), "Ready to check");
  assert.equal(await ready.getAttribute("data-skill-ready"), "ready");
  assert.match(await ready.innerText(), /^Ready to check/);
  assert.equal(host.posted.at(-1), "lint");
  await checkAxe(page, "Write skill editor");

  // Download saves what the editor shows; Upload replaces the saved file whole, through the same
  // guarded save, and refuses another file or a file over unsaved changes.
  const [download] = await Promise.all([
    page.waitForEvent("download"),
    panel.locator("[data-skill-download]").click(),
  ]);
  assert.equal(download.suggestedFilename(), "SKILL.md");
  assert.equal(await readFile(await download.path(), "utf8"), files["SKILL.md"]);
  const chooser = panel.locator("[data-skill-save-bar] input[type=file]");
  const uploads = host.skillSaves.length;
  const asFile = (name, text) => ({ name, mimeType: "text/markdown", buffer: Buffer.from(text) });
  await chooser.setInputFiles(asFile("runbook.md", "# Runbook\n\n## Supported actions\n"));
  await panel
    .locator("[data-skill-upload-problem]")
    .filter({ hasText: /not this lab's SKILL\.md/ })
    .waitFor();
  assert.equal(host.skillSaves.length, uploads, "another file is never saved");
  const edited = files["SKILL.md"].replace(V2, `${V2}\n- Uploaded from my laptop.`);
  await chooser.setInputFiles(asFile("SKILL.md", edited.replaceAll("\n", "\r\n")));
  await panel.locator("[data-skill-note]").filter({ hasText: "Uploaded your file" }).waitFor();
  assert.equal(files["SKILL.md"], edited, "saved whole, with Unix line ends");
  assert.equal(host.skillSaves.length, uploads + 1);
  await tab("Validation").click();
  assert.match(await area("Validation").inputValue(), /Uploaded from my laptop\.$/);
  assert.equal(await panel.locator("[data-skill-upload-problem]").count(), 0);
  await area("Validation").fill(`${V2}\n- Typed, not saved.`);
  await chooser.setInputFiles(asFile("SKILL.md", edited));
  await panel
    .locator("[data-skill-upload-problem]")
    .filter({ hasText: "Save or discard your changes here first" })
    .waitFor();
  assert.equal(host.skillSaves.length, uploads + 1, "nothing is uploaded over unsaved changes");
  await panel.locator("[data-skill-discard]").click();
  // Left unsaved for Evaluate: Run live comparison saves it first.
  await area("Validation").fill(`${V2}\n- Unsaved when Run is pressed.`);
}

// 1 Customer impact: each step in turn, then the bar offers Write skill.
await page.goto(`${base}/lab/midweek?step=impact`);
await openStep(page, "impact");
await press("start-traffic");
assert.equal(await resultText("start-traffic", /./), expected("start-traffic"));
await press("place-order");
assert.equal(await resultText("place-order", /^Healthy/), expected("place-order"));
await press("start-incident");
// The order is tried again by itself, on Start incident's card, and then captured: no press.
// Once that order shows the symptom, its line is Start incident's result: the card's own
// "Incident verified" line, shown while the order is tried, steps aside, and the capture is one
// line without its file name.
assert.equal(await resultText("start-incident", /^Symptom/), expected("try-order-again"));
assert.equal(
  await result("start-incident")
    .filter({ hasText: /^Incident verified/ })
    .count(),
  0,
  "the symptom line replaces the verified line",
);
// The capture is sent while that order still holds the lab and is refused as busy. The page waits
// and sends it again: no "The capture did not finish." appears, and no press is needed.
for (let waited = 0; !host.busyRefused.includes("loop-capture"); waited += 100) {
  assert.ok(waited < 20_000, "the capture reached the host while the order still held the lab");
  await new Promise((resolve) => setTimeout(resolve, 100));
}
await page.waitForTimeout(500);
assert.equal(
  await page.locator("[data-capture-status]").count(),
  0,
  "a capture refused only because the lab is busy says nothing and waits",
);
// A saved capture says nothing: it needs nothing from the participant. Its status line is also
// absent before the capture starts, so wait for the host's record first.
for (let waited = 0; !host.records.capture?.file; waited += 100) {
  assert.ok(waited < 20_000, "the capture was written on the host");
  await new Promise((resolve) => setTimeout(resolve, 100));
}
await page.waitForFunction(() => !document.querySelector("[data-capture-status]"));
assert.ok(
  host.posted.filter((action) => action === "loop-capture").length >= 2,
  "the refused capture was sent again by itself",
);
assert.equal(
  await result("start-incident")
    .filter({ hasText: /eval-capture-/ })
    .count(),
  0,
);
assert.equal(
  host.posted.filter((action) => action === "live-checkout").length,
  2,
  "the healthy order and the order tried again, each once",
);
// A finished step folds to a row that opens to its result.
assert.equal(await openedResult("place-order"), expected("place-order"));
await page.mouse.move(0, 0);
await checkAxe(page, "Customer impact as steps");
await barRuns("Next: Write skill");

// 2 Write skill: writing the skill and its check come together, then one form holds expected
// behavior and the rubric line, and its button saves both and freezes them.
await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "skill");
await current("write-skill").waitFor();
await writeSkillInThePanel();
assert.equal(await resultText("check-skill", /^PASS lint\./), expected("check-skill"));
await current("freeze").waitFor();
// The three explanations arrive prefilled from the runbook, folded to one row: the participant
// writes the rubric line and ticks the review, and may open them to change one.
const behavior = current("freeze").locator('[data-form="expected-behavior"]');
const prefilled = behavior.locator("details[data-expected-prefilled]");
assert.equal(await prefilled.getAttribute("open"), null, "the prefilled answers start folded");
await prefilled.locator("summary").click();
const answers = await behavior.locator("textarea").all();
assert.equal(answers.length, 3);
for (const field of answers) {
  assert.ok((await field.inputValue()).trim(), "each answer is prefilled");
  assert.doesNotMatch(await field.inputValue(), /TODO/);
}
await answers[0].fill(
  "Read the run's Proxy, both pools and the release, from current evidence only.",
);
for (const box of await behavior.getByRole("checkbox").all()) await box.check();
// What strong rubric lines include stays locked, in the task's Help sheet, before the freeze.
const locked = (kind) => page.locator(`[data-task-help="evaluate"] [data-card-locked="${kind}"]`);
await current("freeze").locator('[data-form="rubric-line"] textarea').fill(LINE);
await press("freeze");
assert.equal(
  await resultText("freeze", /^Rubric frozen: /),
  filled("freeze", { id: idOf(host.records.freeze.file) }),
);
// On the host, the form saved both files before the freeze, and changed the lab's criterion
// line and nothing else of the rubric.
assert.deepEqual(host.posted.slice(-2), ["lint", "loop-freeze"]);
const rubric = JSON.parse(files["rubric.json"]);
const starter = JSON.parse(await readFile(new URL("eval/rubric.json", labs), "utf8"));
const criterion = rubric.criteria.find((item) => item.id === "recovery_standard");
assert.equal(criterion.pass, LINE);
criterion.pass = starter.criteria.find((item) => item.id === "recovery_standard").pass;
assert.deepEqual(rubric, starter, "the form changed only recovery_standard.pass");
assert.match(files["expected-behavior.json"], /from current evidence only/);
await openHelp(page, "skill");
await page.waitForFunction(
  () => !document.querySelector('[data-task-help="skill"] [data-card-locked="after_freeze"]'),
);
await closeHelp(page, "skill");
await barRuns("Next: Evaluate");

// 3 Evaluate: the diagnosis, then Run, which reads SKILL.md as saved; while it runs, label the
// four examples, check the grader twice, then the playground.
await current("diagnosis").waitFor();
await current("diagnosis")
  .locator("input")
  .fill("I think checkout fails because both services pin connections on the shared Proxy.");
// Run sits in the next card, which stays hidden until the guess is saved.
await current("diagnosis").locator("[data-guess-save]").click();
await current("run-comparison").waitFor();
await answerCheck("run-comparison");
// The draft left unsaved in Write skill is saved before anything is compared.
await current("run-comparison").locator("[data-run-unsaved]").waitFor();
const UNSAVED = "- Unsaved when Run is pressed.";
// Code Editor changed the file meanwhile: nothing is compared, and the choice is in Write skill.
files["SKILL.md"] = files["SKILL.md"].replace(
  "Return a quiet diagnosis",
  "Return a calm diagnosis",
);
await button("run-comparison").click();
await current("run-comparison")
  .getByText("Choose Keep mine or Take Code Editor's", { exact: false })
  .waitFor();
assert.equal(host.comparisons.length, 0, "a moved file starts no comparison");
await openStep(page, "skill");
await page.locator('[data-task-panel="skill"] [data-skill-conflict]').waitFor();
await page.locator("[data-skill-keep]").click();
await page.locator('[data-skill-state="saved"]').waitFor();
await openStep(page, "evaluate");
// A running command holds the lab: Run waits for the save, then compares the saved file.
await openStep(page, "skill");
// Your SKILL.md shows the skill's parts; Edit text opens Validation's text (its row first, once
// written, folds).
const skillPanel = page.locator('[data-task-panel="skill"]');
await skillPanel.locator('[data-skill-view="skill"]').click();
const validationEdit = skillPanel.locator('[data-skill-edit="Validation"]');
if (!(await validationEdit.isVisible()))
  await skillPanel.locator('[data-skill-fold="Validation"]').click();
await validationEdit.click();
await page
  .locator('[data-skill-section="Validation"] textarea')
  .fill(`- Reconcile every accepted order.\n${UNSAVED} Again.`);
await openStep(page, "evaluate");
await current("run-comparison").waitFor();
await checkEvaluateTable(page);
host.locked = true;
await button("run-comparison").click();
await page.waitForTimeout(4000);
assert.equal(host.comparisons.length, 0, "nothing is compared while the save waits");
host.locked = false;
// The participant can go on to the grader beside the run, so its card folds at once to a live row
// that says how it stands; the tracker is inside it, opened by the participant's own click.
const runRow = page.locator('[data-card="run-comparison"][data-guided="live"]');
await runRow.waitFor({ timeout: 20_000 });
await runRow
  .locator("[data-live-line]")
  .filter({ hasText: /^\d+:\d{2} so far, .*investigating, \d of 2 answers graded/ })
  .waitFor();
assert.equal(
  await runRow.locator("[data-comparison-track]:visible").count(),
  0,
  "the tracker stays in the closed row until the participant opens it",
);
// Run's button went with the card: focus is on the row, not on the page body.
await page.waitForFunction(
  () =>
    document.activeElement?.closest('[data-card="run-comparison"]') !== null &&
    document.activeElement?.hasAttribute("data-row-summary"),
);
await runRow.locator("[data-row-summary]").click();
await runRow.locator("[data-comparison-track]").waitFor({ timeout: 20_000 });
await runRow.locator('[data-wait-state="running"]').waitFor();
await runRow.locator("[data-row-summary]").click();
// The row and tracker are the one place Evaluate shows the running comparison: no disabled Run
// button and no status line under the heading repeat it.
assert.equal(await page.locator('[data-card-run="run-comparison"]').count(), 0, "no second status");
assert.equal(
  await page.locator("[data-task-status]", { hasText: "Comparison running" }).count(),
  0,
  "the status line steps aside",
);
await checkRunningTable(page);
await checkLiveTrace(page);
assert.deepEqual(host.comparisons.length, 1, "the comparison was posted once");
assert.equal(host.comparisonSkills[0], files["SKILL.md"], "it compared the file as saved");
assert.equal(
  files["SKILL.md"].includes(`${UNSAVED} Again.`),
  true,
  "and that file holds the draft",
);

// A fresh page load reads the saved comparison while Run is already pressable. When that read is
// slow, a comparison started meanwhile is the one the page shows and the next visit reopens.
{
  const savedId = host.comparisons[0];
  const second = await context.newPage();
  second.on("pageerror", (error) => errors.push(error.message));
  await second.route(
    (url) => url.pathname === "/lab/midweek",
    async (intercepted) => {
      if (intercepted.request().resourceType() !== "document") return intercepted.continue();
      const response = await intercepted.fetch({ maxRetries: 2 });
      const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
      return intercepted.fulfill({ response, body });
    },
  );
  await second.route("**/api/workshop/**", route);
  await second.route("**/api/map-archive", (intercepted) => intercepted.abort());
  let slowRead = null;
  await second.route(
    `**/api/workshop/agenteats/agent/comparisons/${savedId}`,
    async (intercepted) => {
      slowRead = (async () => {
        await new Promise((resolve) => setTimeout(resolve, 3500));
        await route(intercepted);
      })();
      await slowRead;
    },
  );
  await second.goto(`${base}/lab/midweek?step=evaluate`);
  const run = second.locator('[data-card-run="run-comparison"]:visible');
  await run.waitFor();
  await run.click();
  await second.waitForFunction(() => document.querySelector("[data-comparison-controls]"));
  while (host.comparisons.length < 2) await second.waitForTimeout(100);
  await slowRead;
  await second.waitForTimeout(1000);
  const newId = host.comparisons[1];
  assert.notEqual(newId, savedId, "the second Run is a new comparison");
  assert.equal(
    await second.locator("[data-comparison-controls]").getAttribute("data-job-id"),
    newId,
    "the page shows the comparison just started, not the one saved before",
  );
  assert.equal(
    await second.evaluate(() => localStorage.getItem("agenteats-live-run:midweek")),
    newId,
    "the next visit reopens the comparison just started",
  );
  await second.close();
}

// Text typed into the Lab reference's find box before the page hydrates is applied once it does.
{
  const early = await context.newPage();
  early.on("pageerror", (error) => errors.push(error.message));
  await early.route("**/api/map-archive", (intercepted) => intercepted.abort());
  await early.route(/\.m?js(\?.*)?$/, async (intercepted) => {
    await new Promise((resolve) => setTimeout(resolve, 1000));
    await intercepted.continue();
  });
  await early.goto(`${base}/lab/reference?lab=midweek`, { waitUntil: "commit" });
  const find = early.locator("#reference-find");
  await find.waitFor();
  await find.fill("receipt");
  await early
    .locator("[data-reference-find-status]")
    .getByText('"receipt"', { exact: false })
    .waitFor({ timeout: 60_000 });
  await early.close();
}

// After Start over typed in the terminal the browser still holds the earlier files' comparison ID.
// The list marks it as another run's, so the page leaves it under Reopen and forgets the ID; when
// the list cannot be read the page still tries the saved ID.
{
  const earlier = "5f3c2a1b-0000-4000-8000-0000000000e1";
  for (const listReadable of [true, false]) {
    const stale = await context.newPage();
    stale.on("pageerror", (error) => errors.push(error.message));
    await stale.route("**/api/workshop/**", route);
    await stale.route("**/api/map-archive", (intercepted) => intercepted.abort());
    await stale.route("**/api/workshop/agenteats/agent/comparisons/lab/midweek", (intercepted) =>
      listReadable
        ? intercepted.fulfill({
            json: [
              {
                id: earlier,
                status: "COMPLETE",
                started_at: "2026-11-16T10:00:00+00:00",
                pairs: 1,
                runs_reviewed: 2,
                runs_planned: 2,
                lane_run_id: "midweek-20261116T100000Z-aaaaaaaa",
                current_run: false,
              },
            ],
          })
        : intercepted.fulfill({ status: 500, json: { error: "Unavailable." } }),
    );
    const asked = [];
    stale.on("request", (request) => {
      if (request.url().endsWith(`/agent/comparisons/${earlier}`)) asked.push(request.url());
    });
    await stale.addInitScript((id) => {
      if (!sessionStorage.getItem("seeded")) {
        sessionStorage.setItem("seeded", "1");
        localStorage.setItem("agenteats-live-run:midweek", id);
      }
    }, earlier);
    await stale.goto(`${base}/lab/midweek?step=evaluate`);
    await stale.waitForResponse("**/api/workshop/agenteats/agent/comparisons/lab/midweek");
    await stale.waitForTimeout(1500);
    assert.equal(
      asked.length > 0,
      !listReadable,
      listReadable
        ? "a comparison the list marks as an earlier run's is not opened by itself"
        : "with the list unreadable the saved comparison is still tried",
    );
    if (listReadable)
      assert.equal(
        await stale.evaluate(() => localStorage.getItem("agenteats-live-run:midweek")),
        null,
        "the earlier run's ID is forgotten",
      );
    await stale.close();
  }
}
const graderDraft = await editGraderInThePanel();
await chooseOverAnEditedGrader(graderDraft);
// The workshop's labels come filled in, so no card asks for them: Check my grader names them.
assert.equal(await page.locator('[data-card="label-examples"]').count(), 0, "no answer key card");
assert.match(
  await page.locator('[data-step-panel="evaluate"] [data-card="check-grader"]').innerText(),
  /agree with the workshop's label on all four/,
);
// The examples' names stay locked before the first check, in both Help sections that hold them.
await openHelp(page, "evaluate");
assert.equal(
  await locked("after_first_calibration").count(),
  2,
  "the examples' names stay locked before the first check, in both sections that hold them",
);
await closeHelp(page, "evaluate");
await current("check-grader").waitFor();
await press("check-grader");
assert.equal(
  await resultText("check-grader", /agrees with 3 of 4 examples/),
  "Your grader agrees with 3 of 4 examples. Fix grader.py, then check again.",
);
await readGraderHint();
await openHelp(page, "evaluate");
await page.waitForFunction(
  () =>
    !document.querySelector(
      '[data-task-help="evaluate"] [data-card-locked="after_first_calibration"]',
    ),
);
await closeHelp(page, "evaluate");
await current("check-grader").getByRole("button", { name: "Open the grader playground" }).click();
const playground = page.locator("[data-grader-playground]");
await playground.locator('[data-playground-row="Example 2"]').getByText("FALSE PASS").waitFor();
await playground.locator('[data-chip="missing"]').filter({ hasText: "order-103" }).waitFor();
await playground.locator('[data-chip="unexpected"]').filter({ hasText: "order-104" }).waitFor();
assert.equal(await playground.locator("[data-solution]").count(), 0, "no solution before a pass");
await playground.getByRole("button", { name: "Close the grader playground" }).click();
// The participant fixes grader.py in the panel; Check my grader saves the unsaved draft first,
// and the fake host's second check passes.
const saves = host.pySaves.length;
const fixed = `${graderDraft}# Use checkout_proof.\n`;
await page.locator('[data-py-file="grader.py"] [data-py-editor="grader.py"]').fill(fixed);
await button("check-grader").click();
await page.locator('[data-py-file="grader.py"] [data-py-state="saved"]').waitFor();
assert.equal(host.pySaves.length, saves + 1, "the draft was saved before the check ran");
assert.equal(files["grader.py"], fixed);
await result("check-grader").filter({ hasNotText: "agrees with 3 of 4" }).waitFor();
assert.match(
  await resultText("check-grader", /^Your grader agrees with /),
  /^Your grader agrees with (all 4|every) examples\.$/,
);
await page
  .locator('[data-py-file="grader.py"] [data-grader-checks="result"]')
  .filter({ hasText: "Your grader agrees on all 4 examples." })
  .waitFor();
// The passed grader finishes the card and the grader edit; the playground opens from the row.
await finished("check-grader").waitFor();
// Its folded row keeps the result, as Check the practice cases' row does (12 November walk: the
// result folded away 0.6 s after it showed, and the row said nothing).
assert.match(
  await finished("check-grader").innerText(),
  /Your grader agrees with (all 4|every) examples\./,
  "the folded row keeps the grader's result",
);
await finished("fix-grader").waitFor();
// An edit card's row says what was done, and no folded row is left without words.
assert.match(await finished("fix-grader").innerText(), /TODO filled/, "Fix grader.py's row");
await finished("check-grader").locator(":scope > details > summary").click();
await finished("check-grader").getByRole("button", { name: "Open the grader playground" }).click();
await playground.locator("[data-solution] summary").click();
await playground.getByText(SOLUTION.split("\n")[0], { exact: false }).waitFor();
await checkAxe(page, "grader playground");
await playground.getByRole("button", { name: "Close the grader playground" }).click();
// With the grader work done, only the running comparison is left, so the bar moves on.
await bar().locator("[data-do-next-run]").filter({ hasText: "Next: Prove recovery" }).waitFor();
assert.match(await bar().innerText(), /Run live comparison is still running/);

// 4 Prove recovery: the practice check and Submit.
await barRuns("Next: Prove recovery");
await current("write-evaluator").waitFor();
// The TODOs, one card at a time: a wrong condition shows its trap, the recorded repair it lets
// through; the right one goes into the draft, and Add to evaluator.py saves it. Check my recovery
// check waits until none is left.
{
  const todos = current("write-evaluator");
  // 23 December walk: a condition written by hand and saved under its # TODO comment kept the
  // check closed, and nothing said why. The card names the comment; the starter says nothing.
  const comment = todos.locator("[data-recovery-todo-comment]");
  assert.equal(await comment.count(), 0, "the starter is not the participant's code");
  const file = page.locator('[data-py-file="evaluator.py"]');
  const code = file.locator('[data-py-editor="evaluator.py"]');
  const starter = await code.inputValue();
  const write = async (text) => {
    await code.fill(text);
    await file.locator("[data-py-save]").click();
    await file.locator('[data-py-state="saved"]').waitFor();
  };
  await write(starter.replace("return False", 'return evidence["checkout"] is not None'));
  await comment.waitFor();
  assert.match(await comment.innerText(), /# TODO comment is still in it/);
  assert.equal(await current("check-recovery").count(), 0, "the comment holds the check");
  // Deleted in the editor and not yet saved: the card no longer says a comment is still there.
  await code.fill((await code.inputValue()).replace(/^\s*#.*\n/gm, ""));
  await comment.waitFor({ state: "detached" });
  await write(starter);
  await comment.waitFor({ state: "detached" });
  await todos.locator("[data-recovery-assistance] summary").click();
  const saved = host.pySaves.length;
  for (let n = 1; n <= 3; n += 1) {
    assert.equal(await current("check-recovery").count(), 0, "the check waits for the TODOs");
    await todos.locator('[data-recovery-choice="wrong"]').first().click();
    const trap = todos.locator("[data-recovery-trap]");
    await trap.waitFor();
    assert.match(await trap.innerText(), /Your check says: recovered\s+Truth: not recovered/);
    await todos.locator('[data-recovery-choice="right"]').click();
    await todos.locator('[data-recovery-todo-state="filled"]').waitFor();
    await button("write-evaluator").click();
    await page.waitForFunction(
      () => !document.querySelector('[data-recovery-todo-state="filled"]'),
      null,
      { timeout: 10_000 },
    );
    assert.equal(await comment.count(), 0, "the choices delete their own comments");
  }
  await page.locator("[data-recovery-todos-left]").waitFor();
  assert.equal(host.pySaves.length, saved + 3, "Add to evaluator.py saved each TODO");
  assert.doesNotMatch(files["evaluator.py"], /# TODO \d:/);
}
const { panel: evaluatorPanel } = await writeEvaluatorInThePanel();
await press("check-recovery");
assert.equal(
  await resultText("check-recovery", /^Your recovery check passed all 7 practice cases\./),
  "Your recovery check passed all 7 practice cases.",
);
await evaluatorPanel.locator('[data-check-summary="pass"]').waitFor();
assert.equal(await evaluatorPanel.locator('[data-case-result="failed"]').count(), 0);
// 22 November walk: after a pass, a changed and saved evaluator.py left the folded row saying
// "passed all 7 practice cases" for a file never checked, with no button to check it again.
{
  await finished("check-recovery").waitFor();
  const editBox = evaluatorPanel.locator('[data-py-editor="evaluator.py"]');
  const checked = files["evaluator.py"];
  await editBox.fill(`${await editBox.inputValue()}\n# edited after the check\n`);
  await evaluatorPanel.locator("[data-py-save]").click();
  await evaluatorPanel.locator('[data-py-state="saved"]').waitFor();
  assert.notEqual(files["evaluator.py"], checked, "the changed file was saved");
  await current("check-recovery").waitFor();
  assert.equal(await finished("check-recovery").count(), 0, "the row no longer says passed");
  assert.equal(await card("check-recovery").getByText("passed all 7 practice cases").count(), 0);
  await current("check-recovery").locator("[data-practice-unchecked]").waitFor();
  assert.match(
    await current("check-recovery").locator("[data-practice-unchecked]").innerText(),
    /^The practice cases have not been checked for the evaluator\.py you saved\./,
  );
  await button("check-recovery").and(page.locator(":visible")).waitFor();
  await button("check-recovery").click();
  await finished("check-recovery").waitFor();
  assert.equal(
    await resultText("check-recovery", /^Your recovery check passed all 7 practice cases\./),
    "Your recovery check passed all 7 practice cases.",
  );
}
// Code Editor loses a marker: the panel says so and offers no save over it.
const withMarkers = files["evaluator.py"];
files["evaluator.py"] = withMarkers.replace("        # WORKSHOP END", "");
await evaluatorPanel
  .locator("[data-py-reason]")
  .filter({ hasText: "no longer has exactly one" })
  .waitFor({ timeout: 10_000 });
assert.equal(await evaluatorPanel.locator("textarea").count(), 0);
files["evaluator.py"] = withMarkers;
await evaluatorPanel.locator("textarea").waitFor({ timeout: 10_000 });
// The optional solution asks first, saves the participant's files, then replaces the block.
const mineBefore = files["evaluator.py"];
const skillBefore = files["SKILL.md"];
const graderBefore = files["grader.py"];
await page.locator('[data-card="solution"] summary').click();
await page.locator('[data-card-run="solution"]').click();
const confirm = page.locator('[data-confirm="Use the solution now"]');
await confirm.waitFor();
assert.equal(host.solutionSaves.length, 0, "nothing runs before the confirmation");
await confirm.getByRole("button", { name: "Use the solution now" }).click();
await result("solution")
  .filter({ hasText: expected("solution") })
  .waitFor();
assert.deepEqual(host.solutionSaves, [
  { skill: skillBefore, evaluator: mineBefore, grader: graderBefore },
]);
await page.waitForFunction(
  () =>
    document
      .querySelector('[data-py-editor="evaluator.py"]')
      ?.value.includes("redundant_setting_removed"),
  null,
  { timeout: 10_000 },
);
// The solution replaced evaluator.py, so the practice cases are unchecked for it: Check my
// recovery check is the current step again before Submit.
await press("check-recovery");
await finished("check-recovery").waitFor();
await press("submit");
assert.equal(
  await resultText("submit", /passed all 9 new cases/),
  "Your recovery check passed all 9 new cases.",
);

// 5 Operate: the three repairs, then Finish behind its confirmation.
await openStep(page, "operate");
// Observability: in How it breaks' title row, three links to new tabs built from the
// host's names, closed again by Escape; only the trigger is filled, and it is not the step's one action.
{
  const console_ = page.locator("[data-console-links]:visible");
  const trigger = console_.locator("[data-console-trigger]");
  await trigger.waitFor();
  assert.equal((await trigger.innerText()).trim(), "Observability");
  assert.equal(await trigger.getAttribute("aria-expanded"), "false");
  await trigger.click();
  // The notice gates the links: until the participant ticks that they signed in to the console
  // from the Event Dashboard, the three pills are inert, with no href to land on a sign-in page.
  const notice = console_.locator("[data-console-notice]");
  await notice.waitFor();
  assert.match(await notice.innerText(), /^Sign in to the AWS console first\./);
  const dashboard = console_.locator("[data-console-dashboard]");
  assert.equal(await dashboard.getAttribute("target"), "_blank");
  assert.match((await dashboard.getAttribute("href")) ?? "", /workshops\.aws\/event\/dashboard/);
  const waiting = console_.locator("[data-console-link-waiting]");
  assert.equal(await waiting.count(), 3, "three inert pills before the tick");
  assert.equal(await console_.locator("a[data-console-link]").count(), 0);
  const signedIn = console_.locator("[data-console-signed-in]");
  assert.equal(await signedIn.isChecked(), false);
  await signedIn.check();
  assert.equal(await waiting.count(), 0, "the tick brings the links alive");
  assert.equal(
    await page.evaluate(() => localStorage.getItem("agenteats-console-signed-in")),
    "1",
    "the tick is kept in this browser",
  );
  const links = console_.locator("[data-console-link]");
  assert.deepEqual(
    await links.evaluateAll((nodes) => nodes.map((node) => node.textContent.trim())),
    [
      "CloudWatch metrics (opens in a new tab)",
      "Database Insights (Advanced) (opens in a new tab)",
      "GenAI Observability (opens in a new tab)",
    ],
  );
  for (const link of await links.all()) {
    assert.equal(await link.getAttribute("target"), "_blank");
    assert.equal(await link.getAttribute("rel"), "noopener noreferrer");
    assert.match(
      (await link.getAttribute("href")) ?? "",
      /^https:\/\/us-east-1\.console\.aws\.amazon\.com\/cloudwatch\/home\?region=us-east-1#/,
    );
  }
  await checkConsoleReach(page, console_, "How it breaks");
  assert.match(
    decodeURIComponent((await links.first().getAttribute("href")) ?? ""),
    /DatabaseConnectionsCurrentlySessionPinned.*fake-midweek-proxy/,
  );
  // The sign-in notice leads the popover, before any link.
  const popover = await console_.innerText();
  const signIn = popover.indexOf("Sign in to the AWS console first.");
  assert.ok(signIn >= 0 && signIn < popover.indexOf("CloudWatch metrics"), popover);
  // It ends on how to tell the right console session from another account's, for the
  // participant whose view came up empty, in an event or in their own account.
  const accountNote = console_.locator("[data-console-account-note]");
  const accountText = await accountNote.innerText();
  assert.match(accountText, /in a Workshop Studio event it reads WSParticipantRole\/Participant/);
  assert.match(accountText, /in your own account it names the account you deployed to/);
  assert.ok(
    popover.indexOf("WSParticipantRole/Participant") > popover.indexOf("GenAI Observability"),
    popover,
  );
  await page.keyboard.press("Escape");
  await links.first().waitFor({ state: "detached" });
  assert.equal(await trigger.getAttribute("aria-expanded"), "false");
}
// The comparison is still running, so even the right fix opens no repair: the button waits with
// the reason, because a repair now changes the incident both runs must see (and the host would
// refuse it). Once the comparison finishes, the repair opens.
{
  const fix = current("fix-services");
  const options = fix.locator("[data-learning-option]");
  for (let index = 0; index < (await options.count()); index += 1) {
    await options.nth(index).click();
    if ((await fix.locator("[data-learning-why]").getAttribute("data-learning-why")) === "right")
      break;
  }
  assert.equal(await button("fix-services").isDisabled(), true, "held while the comparison runs");
  assert.match(
    await fix.locator("[data-card-reason]").innerText(),
    /^Wait until your live comparison finishes/,
  );
  assert.match(
    await page.getByRole("complementary", { name: "Live comparison in progress" }).innerText(),
    /Your repairs wait until it finishes/,
  );
  host.finishComparisons = true;
  await button("fix-services").and(page.locator(":enabled")).waitFor({ timeout: 20_000 });
}
await press("fix-services");
assert.equal(await resultText("fix-services", expected("fix-services")), expected("fix-services"));
// See the command: a real (trusted) mouse click opens the Help sheet at that command's record.
// Radix defers a primary click's outside-pointer dismissal to the document's click, which runs
// after the link's own handler, so the sheet used to open and close in the same click.
{
  const see = page.locator("[data-card-see-command]:visible").first();
  await see.scrollIntoViewIfNeeded();
  const box = await see.boundingBox();
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
  const sheet = page.locator('[data-task-help="operate"]');
  await sheet.waitFor({ state: "visible" });
  await page.waitForTimeout(500);
  assert.equal(await sheet.isVisible(), true, "the sheet stays open after the click settles");
  const record = sheet.locator("[data-record]:focus");
  await record.waitFor();
  assert.equal(await record.isVisible(), true);
  assert.ok(
    await record.evaluate((node) => {
      const { top, bottom } = node.getBoundingClientRect();
      return top >= 0 && bottom <= window.innerHeight;
    }),
    "the command's record is in view",
  );
  await closeHelp(page, "operate");
  assert.equal(
    await see.evaluate((node) => node === document.activeElement),
    true,
    "Esc gives focus back to the See the command link that opened the sheet",
  );
}
// Help by keyboard. The sheet stays mounted while it is closed, so Radix never moves focus for it:
// Enter on Help used to leave focus on the page, and the first Tab then closed the sheet.
{
  const help = page.locator(
    '[data-step-panel="operate"]:not([hidden]) [data-task-help-open="operate"]',
  );
  const sheet = page.locator('[data-task-help="operate"]');
  const inside = () => sheet.evaluate((node) => node.contains(document.activeElement));
  const onHelp = () => help.evaluate((node) => node === document.activeElement);
  await help.focus();
  await page.keyboard.press("Enter");
  await sheet.waitFor({ state: "visible" });
  assert.equal(await inside(), true, "Enter on Help moves focus into the sheet");
  assert.equal(
    await sheet
      .getByRole("button", { name: /^Close help for / })
      .evaluate((node) => node === document.activeElement),
    true,
    "focus lands on the sheet's first control, so Shift+Tab has somewhere inside to go",
  );
  await page.keyboard.press("Shift+Tab");
  assert.equal(await sheet.isVisible(), true, "Shift+Tab as the first key keeps the sheet open");
  assert.equal(await inside(), true, "Shift+Tab as the first key keeps focus in the sheet");
  let onFold = false;
  for (let presses = 0; presses < 40 && !onFold; presses += 1) {
    await page.keyboard.press("Tab");
    assert.equal(await sheet.isVisible(), true, `Tab ${presses + 1} keeps the sheet open`);
    assert.equal(await inside(), true, `Tab ${presses + 1} keeps focus in the sheet`);
    onFold = await page.evaluate(() => {
      const fold = document.activeElement?.closest("details");
      return document.activeElement?.tagName === "SUMMARY" && fold !== null && !fold.open;
    });
  }
  assert.equal(onFold, true, "Tab reaches a closed fold in the sheet");
  await page.keyboard.press("Enter");
  assert.equal(
    await page.evaluate(() => document.activeElement?.closest("details")?.open),
    true,
    "Enter opens the fold that has focus",
  );
  await page.keyboard.press("Escape");
  await sheet.waitFor({ state: "hidden" });
  assert.equal(await onHelp(), true, "Esc gives focus back to Help");
  await page.keyboard.press("Enter");
  await sheet.waitFor({ state: "visible" });
  await sheet.getByRole("button", { name: /^Close help for / }).click();
  await sheet.waitFor({ state: "hidden" });
  assert.equal(await onHelp(), true, "the sheet's Close button gives focus back to Help");
}
assert.equal(await result("fix-services").getAttribute("data-card-result"), "done");
await press("recycle");
assert.equal(await resultText("recycle", expected("recycle")), expected("recycle"));
assert.equal(await result("recycle").getAttribute("data-card-result"), "done");
// After Midweek's recycle the host records `recycled_at` and, as RDS Proxy does, sends no pinned
// sample from after it, so the Pinned sessions tile under Operate's How it breaks keeps its last
// count out of the headline and names it.
{
  const pinnedTile = page.locator('[data-signals]:visible [data-signal-tile="pinned"]');
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
  // The last count is timestamped before the recycle, even when its minute spans the recycle.
  await pinnedTile.getByText("No reading since the recycle", { exact: true }).waitFor({
    timeout: 20_000,
  });
  assert.match(
    await pinnedTile.locator("[data-signal-before-recycle]").innerText(),
    /^Last reading 24 at .*?, before connections were recycled\.$/,
    "the second line locates the last reading before the recycle",
  );
  assert.equal(await pinnedTile.locator("[data-signal-as-of]").count(), 0, "one note, not two");
}
// A command's own answer folds its card at once: the journal read that follows may predate the
// command's record (here it is held at what it read before), and the button must not be offered
// again meanwhile.
const staleJournal = {
  lab: "midweek",
  records: structuredClone(host.journal),
  unreadable: 0,
  omitted: 0,
};
const holdJournal = (intercepted) => intercepted.fulfill(relayed(staleJournal, 200));
await page.route("**/api/workshop/agenteats/workspace/midweek/journal*", holdJournal);
await press("restart");
await finished("restart").waitFor({ timeout: 5_000 });
assert.equal(await button("restart").count(), 0, "a step that ran is no longer offered");
assert.equal(
  host.journal.filter((record) => record.argv.includes("restart")).length,
  1,
  "the restart ran once",
);
await page.unroute("**/api/workshop/agenteats/workspace/midweek/journal*", holdJournal);
assert.equal(
  await resultText("restart", /^Live checkout /),
  filled("restart", { order: host.attempts.at(-1).order_id }),
);
// Its folded row keeps the result, read from the run's own record.
assert.match(
  await finished("restart").locator("[data-done-line]").innerText(),
  /^Live checkout .+: COMMITTED/,
  "the restart's folded row keeps its result",
);
assert.match(
  await finished("recycle").locator("[data-done-line]").innerText(),
  /^Both pools recycled after both acknowledgements\.$/,
  "the recycle's folded row keeps its first sentence",
);
await press("finish");
await page
  .locator('[data-confirm="Finish now"]')
  .getByRole("button", { name: "Finish now" })
  .click();
assert.equal(await resultText("finish", /^RECOVERED$/), "RECOVERED");
// Customer impact after the receipt: Start traffic is a row to open for a new run, and it carries
// nothing from the finished run (that run's "next action" is over).
await openStep(page, "impact");
{
  const again = page.locator('[data-card="start-traffic"][data-guided="optional"]');
  await again.waitFor();
  await again.locator(":scope > details > summary").click();
  await again.locator('[data-card-run="start-traffic"]:enabled').waitFor();
  assert.doesNotMatch(
    await again.innerText(),
    /Your next action/,
    "no next action from a finished run",
  );
  // Live signals carries Observability too, in a column that clips rather than scrolls.
  const signalsConsole = page.locator("[data-signals] [data-console-links]:visible");
  await signalsConsole.waitFor();
  await checkConsoleReach(page, signalsConsole, "Live signals");
  await page.keyboard.press("Escape");

  const signals = page.locator("[data-signals]:visible");
  const pinned = signals.locator('[data-signal-tile="pinned"]');
  // The run recycled its connections, so its pinned samples stop there.
  await pinned.getByText("No reading since the recycle", { exact: true }).waitFor();
  await signals.getByText("Open proxy database connections", { exact: true }).waitFor();

  const path = "/agenteats/workspace/midweek/signals";
  const match = `**/api/workshop${path}`;
  let reply = relayed({ error: "unavailable" }, 503);
  const refreshSignals = async () => {
    const received = page.waitForResponse(
      (response) =>
        new URL(response.url()).pathname === `/api/workshop${path}` &&
        response.status() === reply.status,
    );
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await (await received).finished();
  };
  const signalResponse = (request) => request.fulfill(reply);
  await page.route(match, signalResponse);
  try {
    // After a successful read the poller keeps it through one transient failure.
    // Wake the actual polling chain for its second failure instead of racing its 30-second retry.
    await refreshSignals();
    await refreshSignals();
    await signals
      .getByRole("status")
      .filter({ hasText: "The live signals are unavailable on this host." })
      .waitFor();
    assert.doesNotMatch(await signals.innerText(), /Healthy now|baseline/);
    assert.equal(await signals.locator("[data-signal-tile]").count(), 0);

    const [observed] = labHost("midweek").answer("GET", path);
    const missing = structuredClone(observed);
    Object.assign(missing.tiles[0], {
      state: "no_data",
      points: [],
      latest: null,
      latest_at: null,
    });
    reply = relayed(missing, 200);
    await refreshSignals();
    await pinned.getByText("No data yet", { exact: true }).waitFor();
    assert.equal(await pinned.locator("[data-signal-dot]").count(), 0);

    reply = relayed(observed, 200);
    await refreshSignals();
    await pinned.getByText("0", { exact: true }).waitFor();
    assert.ok((await pinned.locator("[data-signal-dot]").count()) > 0, "the measured zero is plotted");
  } finally {
    await page.unroute(match, signalResponse);
  }
}
// Prove recovery's Both answers read without Markdown markers, and a quote copied from them is
// saved as the retained answer's own text, which is what the host checks.
await openStep(page, "prove");
{
  const row = page.locator('[data-card="grade-answers"][data-guided="optional"]');
  await row.waitFor();
  await row.locator(":scope > details > summary").click();
  await row.locator('[data-card-run="grade-answers"]:enabled').click();
  const shown = page.locator('[data-answers] [data-answer="skill"] [data-answer-text]');
  await shown.waitFor();
  assert.doesNotMatch(await shown.innerText(), /\*\*|`|^#|\|/m, "the answer shows no Markdown");
  const proof = shown
    .locator("p")
    .filter({ hasText: /Proof:/ })
    .first();
  const asShown = (await proof.locator("span").last().innerText()).trim();
  assert.match(asShown, /^Proof: \S/, "the Proof line as shown, without its markers");
  const form = await openGradeForm(page, { judged: false });
  const group = form.getByRole("group", { name: "With skill: your grade" });
  await group.getByRole("combobox").selectOption("PASS");
  await group.getByRole("textbox").first().fill(asShown);
  await group.getByRole("textbox").last().fill("The answer proves every order committed once.");
  const baseline = form.getByRole("group", { name: "Without skill: your grade" });
  await baseline.getByRole("textbox").last().fill("The answer never proves any order committed.");
  assert.equal(
    await form.getByText("Quote the answer exactly").count(),
    0,
    "a quote copied from the answer as shown is accepted",
  );
  let posted = null;
  const catcher = async (intercepted) => {
    if (intercepted.request().method() !== "POST") return route(intercepted);
    posted = intercepted.request().postDataJSON();
    return intercepted.fulfill(relayed({ error: "changed" }, 409));
  };
  await page.route("**/api/workshop/agenteats/workspace/midweek/eval-artifacts", catcher);
  await form.locator("[data-grade-save]").click();
  while (posted === null) await page.waitForTimeout(100);
  await page.unroute("**/api/workshop/agenteats/workspace/midweek/eval-artifacts", catcher);
  const quote = JSON.parse(posted.text).skill.quote;
  assert.match(quote, /^Proof:\*\* \S/, "the saved quote is the retained answer's own text");
  await page.getByRole("button", { name: "Close both answers" }).click();
}
await openStep(page, "return");
// 6 Return to customer: the receipt loads first, then the kit is the step left. Try the reserved
// case and Record my decision are optional rows, as in Friday and Sunday: the reserved case tests
// the grader the participant already checked, and the decision needs graded answers. The fake
// host runs no finished comparison, so the graded answers are seeded on the host: a labelled
// fixture of the record "Grade the answers" writes.
await openStep(page, "return");
// Finish loaded the run's receipt: on the first visit after it the answer to Maya arrives open,
// beside the kit, so it is read; a later visit folds it to a finished row.
await current("answer-customer").locator("[data-tell-customer]").waitFor();
await current("export-kit").waitFor();
await openStep(page, "operate");
await openStep(page, "return");
await finished("answer-customer").waitFor();
assert.match(
  await finished("answer-customer").locator("[data-done-line]").innerText(),
  /^RECOVERED, \d+ of \d+ checks$/,
  "the answer's row keeps the receipt's result",
);
await current("export-kit").waitFor();
const optionalRow = async (id) => {
  const row = page.locator(`[data-card="${id}"][data-guided="optional"]`);
  await row.waitFor();
  const fold = row.locator(":scope > details");
  if ((await fold.getAttribute("open")) === null) await fold.locator("> summary").click();
  return row;
};
const reserved = await optionalRow("reserved-case");
await reserved.locator('[data-card-run="reserved-case"]').click();
assert.equal(
  await resultText("reserved-case", /^Your grader ran on the reserved case/),
  filled("reserved-case", { id: idOf(host.records["held-out"].file) }),
);
// The finding in plain words: whether the grader handled the case, and the record's explanation.
assert.equal(
  (await reserved.locator("[data-reserved-result]").innerText()).trim(),
  `Your grader handled the reserved case correctly: it rejected it. ${host.records["held-out"].explanation}`,
);
// The decision waits, shown with what it needs and where.
const decide = await optionalRow("decide");
assert.equal(await decide.locator('[data-card-run="decide"]').isDisabled(), true);
assert.match(
  await decide.innerText(),
  /Needs your graded answers first: Grade the answers, in 4 Prove recovery\./,
);
const answer = (arm) => ({
  arm,
  attempt: "Browser fixture attempt.",
  criterion: "recovery_standard",
  grader_type: "human",
  provider: "browser fixture",
  grade: arm === "skill" ? "PASS" : "FAIL",
  model_grade: arm === "skill" ? "PASS" : "FAIL",
  reason: "Browser fixture reason.",
  quote: "Browser fixture quote.",
  answer: "Browser fixture answer.",
  proposed: "",
  executed: "",
  confirmed: "",
  execution_mode: "recommend only",
  evidence_captured: "",
});
host.records.compare = {
  file: "eval-compare-0123456789ab.json",
  created_at: new Date().toISOString(),
  regression: false,
  new_agent_run: true,
  comparison_id: crypto.randomUUID(),
  live_run_id: run,
  skill_effect_demonstrated: false,
  boundary: "Browser fixture grades, not a measured skill effect.",
  rows: ["baseline", "skill"].map(answer),
};
// The page reads the learning record again when a task opens.
await openStep(page, "operate");
await openStep(page, "return");
const decision = (await optionalRow("decide")).locator('[data-form="decide"]');
await decision.getByRole("radio", { name: "Revise the skill" }).check();
await decision
  .getByRole("textbox")
  .fill("The skill passed the recovery standard; the examples still need an expert's review.");
await card("decide").locator('[data-card-run="decide"]').and(page.locator(":enabled")).click();
assert.equal(
  await resultText("decide", /^Your decision is recorded/),
  filled("decide", { id: idOf(host.records.decide.file) }),
);
await current("export-kit").waitFor();
const download = page.waitForEvent("download");
await press("export-kit");
const kit = await download;
assert.equal(kit.suggestedFilename(), "agent-testing-kit-midweek.zip");
assert.notEqual(
  kit.suggestedFilename(),
  host.kit.filename,
  "the download is not the host's id name",
);
const bytes = await readFile(await kit.path());
assert.deepEqual(bytes, KIT, "the kit's bytes are the host's");
assert.equal(
  createHash("sha256").update(bytes).digest("hex"),
  createHash("sha256").update(KIT).digest("hex"),
);
assert.equal(
  await resultText("export-kit", /^Your kit is ready: /),
  filled("export-kit", { id: idOf(host.kit.filename) }),
);

// Midweek so far, on Return to customer's left panel: Midweek's own row alone, Maya's, with its
// receipt and its comparison, and none of the week's downloads, which the hub keeps.
{
  const week = page.locator('[data-customer-pane] [data-week-recap="return"]');
  await week.waitFor();
  await page
    .locator("[data-receipt-snapshot]")
    .getByRole("heading", { name: "Midweek Munch so far", exact: true })
    .waitFor();
  assert.equal(await week.locator("[data-week-row]").count(), 1, "this lab's customer only");
  const midweek = week.locator('[data-week-row="midweek"]');
  await midweek.locator('[data-week-part="receipt"]').filter({ hasText: "RECOVERED" }).waitFor();
  assert.equal(await midweek.getAttribute("data-week-state"), "started");
  assert.match(
    await midweek.locator('[data-week-part="lift"]').innerText(),
    /Without skill\n2 of 7\nWith skill\n7 of 7\nOne run without and one with the skill\. Agent answers vary, so this is not proof of a skill effect\./,
  );
  // 22 November walk: a "Reference run" panel named Inspect the recovery receipt opened beside
  // the participant's own receipt with "Not run" and build words. With no reference published,
  // none is drawn.
  const snapshot = page.locator("[data-receipt-snapshot]");
  assert.equal(await snapshot.getByText("Inspect the recovery receipt").count(), 0);
  assert.equal(await snapshot.getByText("Compare with a reference run").count(), 0);
  assert.equal(await snapshot.getByText("decision contract", { exact: false }).count(), 0);
  assert.equal(await snapshot.getByText("controlled run", { exact: false }).count(), 0);
  assert.equal(await week.locator("[data-week-tile]").count(), 0, "no week totals");
  assert.equal(await week.getByRole("button").count(), 0, "no downloads or copy");
  assert.equal(
    await page.locator('[data-step-panel="return"] [data-week-recap]').count(),
    0,
    "nothing of the week follows Return's steps",
  );
}

// The journal lists every command, and saves journal.json. It opens from the trace in Help,
// which closes the sheet first.
await openHelpFold(await openHelp(page, "return"), "trace");
await page.locator('[data-task-help="return"] [data-open="journal"]').click();
await page.locator('[data-task-help="return"]').waitFor({ state: "hidden" });
const journal = page.locator("[data-run-journal]");
await journal.getByRole("radio", { name: "Policy", exact: true }).click();
await journal.locator("[data-policy-local]").waitFor();
await journal.getByRole("radio", { name: "All", exact: true }).click();
const journalDownload = page.waitForEvent("download");
await journal.getByRole("button", { name: "Download journal" }).click();
const savedJournal = await journalDownload;
assert.equal(savedJournal.suggestedFilename(), "journal.json");
const written = JSON.parse(await readFile(await savedJournal.path(), "utf8"));
assert.deepEqual(
  written.records.map((record) => record.name),
  host.journal.map((record) => record.name),
  "journal.json lists every command",
);
await checkAxe(page, "run journal");

// The relay saw exactly the click path, with the run bound only on live actions. The capture sent
// again while the order held the lab is the one exception: each of those sends was refused as busy
// before the host recorded a job, so they leave the path, and nothing else may meet a busy lab.
assert.ok(host.busyRefused.length > 0, "the capture met the busy lab at least once");
// One send every 2 s across the order's 6 s hold: a resend loop that ran away would send more.
const busySends = host.busyRefused.length;
assert.ok(busySends <= 4, `${busySends} capture sends met the busy lab`);
assert.deepEqual(
  [...new Set(host.busyRefused)],
  ["loop-capture"],
  "only the capture was sent while the lab was busy",
);
const accepted = [...host.posted];
for (const name of host.busyRefused) {
  assert.ok(accepted.includes(name), `the busy-refused ${name} was posted`);
  accepted.splice(accepted.indexOf(name), 1);
}
assert.deepEqual(accepted, [
  "live-start",
  "live-checkout",
  "live-inject",
  "live-checkout",
  "loop-capture",
  "lint",
  "loop-freeze",
  "loop-calibrate",
  "loop-calibrate",
  "check",
  "check", // again, after evaluator.py changed (22 November walk)
  "solution",
  "check", // again, after the solution replaced evaluator.py
  "submit",
  "live-configure",
  "live-recycle",
  "live-restart",
  "live-finish",
  "loop-held-out",
  "loop-decide",
  "loop-export",
]);
for (const text of await page.locator("[data-card-result]").allInnerTexts())
  assert.doesNotMatch(text, /<[a-z]+>/, `no result line keeps a placeholder: ${text}`);

// A page holding no running comparison adopts one the lab is running within seconds, wherever it
// was started, so Run never offers a second while one runs (a test event on 1 November 2026 once
// showed Run as the step to take while the backend's comparison ran). On a host of its own, with
// the incident live and no comparison yet: one started on the host behind the page is adopted.
{
  const net = labHost("midweek", { comparison: true, receipt: true });
  const netContext = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    reducedMotion: "reduce",
  });
  const idle = await netContext.newPage();
  idle.on("pageerror", (error) => errors.push(error.message));
  await idle.route(
    (url) => url.pathname === "/lab/midweek",
    async (intercepted) => {
      if (intercepted.request().resourceType() !== "document") return intercepted.continue();
      const response = await intercepted.fetch({ maxRetries: 2 });
      const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
      return intercepted.fulfill({ response, body });
    },
  );
  await idle.route("**/api/workshop/**", net.route);
  await idle.route("**/api/map-archive", (intercepted) => intercepted.abort());
  await idle.goto(`${base}/lab/midweek?step=impact`);
  for (const id of ["start-traffic", "place-order", "start-incident"]) {
    const control = idle.locator(`[data-card-run="${id}"]`);
    await control.and(idle.locator(":enabled")).waitFor({ timeout: 20_000 });
    await control.click();
    const confirm = idle.locator("[data-confirm] button").filter({ hasNotText: /Cancel/ });
    if (
      await confirm
        .first()
        .isVisible()
        .catch(() => false)
    )
      await confirm.first().click();
    await idle.locator(`[data-card="${id}"][data-guided="done"]`).waitFor({ timeout: 20_000 });
  }
  await idle.locator('[data-step-link="evaluate"]').first().click();
  await idle.locator('[data-step-panel="evaluate"]:not([hidden])').waitFor();
  await idle.locator("[data-comparison-controls]").waitFor();
  assert.equal(
    await idle.locator("[data-comparison-controls]").getAttribute("data-job-id"),
    null,
    "no comparison yet",
  );
  const elsewhere = crypto.randomUUID();
  const [started, code] = net.answer("POST", "/agenteats/agent/comparisons", {
    request_id: elsewhere,
    lab: "midweek",
    skill: net.files["SKILL.md"],
    pairs: 1,
  });
  assert.equal(code, 200);
  assert.equal(started.status, "RUNNING", "the host runs the comparison started elsewhere");
  await idle.waitForFunction(
    (id) =>
      document.querySelector("[data-comparison-controls]")?.getAttribute("data-job-id") === id,
    elsewhere,
    { timeout: 15_000 },
  );
  assert.equal(
    await idle.locator('[data-card-run="run-comparison"]:visible:enabled').count(),
    0,
    "Run is not pressable while the lab's comparison runs",
  );
  assert.equal(
    await idle.evaluate(() => localStorage.getItem("agenteats-live-run:midweek")),
    elsewhere,
    "the adopted comparison is the one the next visit reopens",
  );
  await netContext.close();
}

// Save my grades follows the backend's grading fields, which hold the rule `loop <lab> grade`
// follows. A comparison the rule rejects (a missing review, or every review but another SKILL.md)
// is never graded: Both answers switches to the one the backend names and says which, or says in
// plain words why none can be graded. The request Save sends names the comparison shown.
{
  const pick = labHost("midweek", { comparison: true, receipt: true });
  pick.host.live = "incident";
  pick.host.finishComparisons = true;
  const post = (skill = pick.files["SKILL.md"]) => {
    const id = crypto.randomUUID();
    const [, code] = pick.answer("POST", "/agenteats/agent/comparisons", {
      request_id: id,
      lab: "midweek",
      skill,
      pairs: 1,
    });
    assert.equal(code, 200);
    return id;
  };
  const pause = () => new Promise((resolve) => setTimeout(resolve, 20));
  const earlier = post();
  await pause();
  const newer = post();
  pick.host.shortReviews.add(newer);
  await pause();
  // Complete and fully reviewed, but made with another SKILL.md: `loop grade` skips it.
  const another = post("An earlier SKILL.md, since edited.");
  const plain = /[\u00b7\u2013\u2014]|\b(left|right|above|below)\b/i;
  const withAnswers = async (saved, check, setup = async () => {}) => {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 900 },
      reducedMotion: "reduce",
    });
    const page = await context.newPage();
    page.on("pageerror", (error) => errors.push(error.message));
    await page.route(
      (url) => url.pathname === "/lab/midweek",
      async (intercepted) => {
        if (intercepted.request().resourceType() !== "document") return intercepted.continue();
        const response = await intercepted.fetch({ maxRetries: 2 });
        const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
        return intercepted.fulfill({ response, body });
      },
    );
    await page.route("**/api/workshop/**", pick.route);
    await page.route("**/api/map-archive", (intercepted) => intercepted.abort());
    await page.addInitScript((id) => localStorage.setItem("agenteats-live-run:midweek", id), saved);
    // The plans of all three were judged in Evaluate, so only the rule decides about the form.
    await page.addInitScript(
      (ids) =>
        localStorage.setItem(
          "agenteats-plan-judgement:midweek",
          JSON.stringify(Object.fromEntries(ids.map((id) => [id, "skipped"]))),
        ),
      [earlier, newer, another],
    );
    await setup(page);
    const asked = [];
    page.on("request", (request) => {
      const read = /\/comparisons\/([0-9a-f-]{36})$/.exec(new URL(request.url()).pathname);
      if (read) asked.push(read[1]);
    });
    await page.goto(`${base}/lab/midweek?step=evaluate`);
    await page.locator('[data-step-panel="evaluate"]:not([hidden])').waitFor();
    await openHelpFold(await openHelp(page, "evaluate"), "trace");
    await page.locator('[data-task-help="evaluate"] [data-open="answers"]').click();
    await page.locator("[data-answers] [data-answer]").first().waitFor();
    try {
      await check(page, asked);
    } finally {
      await context.close();
    }
  };
  const sentComparison = async (page) => {
    const form = page.locator('[data-answers] [data-form="grade-answers"]');
    await form.waitFor();
    const proof = form.page().locator('[data-answers] [data-answer="skill"] [data-answer-text] p');
    const quote = (
      await proof
        .filter({ hasText: /Proof:/ })
        .first()
        .locator("span")
        .last()
        .innerText()
    ).trim();
    const skill = form.getByRole("group", { name: "With skill: your grade" });
    await skill.getByRole("combobox").selectOption("PASS");
    await skill.getByRole("textbox").first().fill(quote);
    await skill.getByRole("textbox").last().fill("The answer proves every order committed once.");
    const baseline = form.getByRole("group", { name: "Without skill: your grade" });
    await baseline.getByRole("textbox").last().fill("The answer never proves any order committed.");
    const sent = page.waitForRequest(
      (request) => request.method() === "POST" && request.url().endsWith("/midweek/actions"),
      { timeout: 20_000 },
    );
    await form.locator("[data-grade-save]").click();
    return (await sent).postDataJSON();
  };
  const fillGrades = async (page) => {
    const form = page.locator('[data-answers] [data-form="grade-answers"]');
    await form.waitFor();
    const proof = page.locator('[data-answers] [data-answer="skill"] [data-answer-text] p');
    const quote = (
      await proof
        .filter({ hasText: /Proof:/ })
        .first()
        .locator("span")
        .last()
        .innerText()
    ).trim();
    const skill = form.getByRole("group", { name: "With skill: your grade" });
    await skill.getByRole("combobox").selectOption("PASS");
    await skill.getByRole("textbox").first().fill(quote);
    await skill.getByRole("textbox").last().fill("The answer proves every order committed once.");
    const baseline = form.getByRole("group", { name: "Without skill: your grade" });
    await baseline.getByRole("textbox").last().fill("The answer never proves any order committed.");
    return form;
  };
  let release = () => {};
  const held = new Promise((resolve) => {
    release = resolve;
  });
  const listRoute = "**/api/workshop/agenteats/agent/comparisons/lab/midweek**";
  // The dialog reads the list with the comparison on screen in it (`?include=`); the page's own
  // read of its saved comparison does not, and goes through untouched.
  const dialogRead = (intercepted) =>
    new URL(intercepted.request().url()).searchParams.has("include");
  // 1. The page opens on a fully reviewed comparison of another SKILL.md: it switches to the one
  // the backend names, says why, and sends that one.
  await withAnswers(another, async (page, asked) => {
    const note = page.locator("[data-answers] [data-grading-note]");
    await note.waitFor({ timeout: 15_000 });
    const text = await note.innerText();
    assert.match(
      text,
      /^Grading the comparison from .+\. The comparison from .+ cannot be graded: it used a different SKILL\.md\.$/,
    );
    assert.doesNotMatch(text, plain);
    assert.equal(await page.locator("[data-answers] [data-grade-blocked]").count(), 0);
    assert.ok(asked.includes(earlier), "the comparison grade takes is the one read");
    const sent = await sentComparison(page);
    assert.equal(sent.action, "loop-compare");
    assert.equal(sent.params.comparison, earlier, "Save names the comparison grade takes");
    assert.notEqual(sent.params.comparison, another, "never the one the rule rejects");
  });
  // 2. The page opens on a comparison with a missing review: the same switch, with its reason.
  await withAnswers(newer, async (page, asked) => {
    const note = page.locator("[data-answers] [data-grading-note]");
    await note.waitFor({ timeout: 15_000 });
    const text = await note.innerText();
    assert.match(text, /cannot be graded: it has a missing review\.$/);
    assert.doesNotMatch(text, plain);
    assert.ok(asked.includes(earlier) && !asked.includes(another));
    await page.locator('[data-answers] [data-form="grade-answers"]').waitFor();
  });
  // 3. Fail closed. Until the list is read, Save is off and the page says it is checking.
  await withAnswers(
    earlier,
    async (page) => {
      assert.equal(await page.locator("[data-answers] [data-grade-blocked]").count(), 1);
      assert.match(
        await page.locator("[data-answers] [data-grade-blocked]").innerText(),
        /^Checking which comparison can be graded\.$/,
      );
      assert.equal(await page.locator('[data-answers] [data-form="grade-answers"]').count(), 0);
      release();
      await page.locator('[data-answers] [data-form="grade-answers"]').waitFor();
    },
    async (page) => {
      await page.route(listRoute, async (intercepted) => {
        if (dialogRead(intercepted)) await held;
        return pick.route(intercepted);
      });
    },
  );
  // The pending message and every final reason share this status element.
  const blockedWith = (page, hasText) =>
    page.locator("[data-answers] [data-grade-blocked]").filter({ hasText });
  // 4. A failed read blocks with a retry; the retry reads again.
  let fail = true;
  await withAnswers(
    earlier,
    async (page) => {
      const blocked = blockedWith(page, /could not be read, so grades cannot be saved yet/);
      const retry = blocked.locator("[data-grade-retry]");
      await retry.waitFor();
      assert.equal(await page.locator('[data-answers] [data-form="grade-answers"]').count(), 0);
      fail = false;
      await retry.click();
      await page.locator('[data-answers] [data-form="grade-answers"]').waitFor();
    },
    async (page) => {
      await page.route(listRoute, (intercepted) =>
        fail && dialogRead(intercepted)
          ? intercepted.fulfill({ status: 500, contentType: "application/json", body: "{}" })
          : pick.route(intercepted),
      );
    },
  );
  // 5. A list that does not hold the comparison on screen blocks with a reason.
  await withAnswers(
    earlier,
    async (page) => {
      await blockedWith(page, /not in your saved list/).waitFor();
      assert.equal(await page.locator('[data-answers] [data-form="grade-answers"]').count(), 0);
    },
    async (page) => {
      await page.route(listRoute, (intercepted) =>
        dialogRead(intercepted)
          ? intercepted.fulfill({ status: 200, contentType: "application/json", body: "[]" })
          : pick.route(intercepted),
      );
    },
  );
  // 6. Pressing Save reads the list again: after the SKILL.md changed, nothing is written or run.
  await withAnswers(earlier, async (page) => {
    const form = await fillGrades(page);
    const writes = [];
    page.on("request", (request) => {
      if (request.method() === "POST") writes.push(request.url());
    });
    const original = pick.files["SKILL.md"];
    pick.files["SKILL.md"] = `${original}\nEdited while the answers were open.\n`;
    try {
      await form.locator("[data-grade-save]").click();
      await blockedWith(page, /different SKILL\.md than your saved one/).waitFor({
        timeout: 15_000,
      });
      assert.deepEqual(writes, [], "no grade was saved and no command ran");
    } finally {
      pick.files["SKILL.md"] = original;
    }
  });
  // 7. With no comparison the rule accepts, Both answers says why in plain words, offers no
  // grade form, and reads nothing else.
  pick.host.shortReviews.add(earlier);
  await withAnswers(another, async (page, asked) => {
    const blocked = blockedWith(page, /different SKILL\.md than your saved one/);
    await blocked.waitFor({ timeout: 15_000 });
    assert.doesNotMatch(await blocked.innerText(), plain);
    assert.equal(await page.locator('[data-answers] [data-form="grade-answers"]').count(), 0);
    assert.equal(await page.locator("[data-answers] [data-grading-note]").count(), 0);
    assert.ok(!asked.includes(earlier) && !asked.includes(newer));
  });
}

// What your skill changed: the comparison finished before Operate; the left panel shows its result
// with the flipped checks first, and in the Trace a flipped check marks its quotes in both answers.
await page.goto(`${base}/lab/midweek?step=evaluate`);
await checkSkillInAgent(page, 5);
assert.equal(
  await page.locator('[data-step-panel="evaluate"] [data-comparison-result]').count(),
  0,
  "the result is the left panel's, never repeated in the steps",
);
await checkAnsweredTrace(page);
await checkAxe(page, "what your skill changed");
await checkConsoleReach(
  page,
  page.locator("[data-customer-pane] [data-console-links]:visible").first(),
  "What your skill changed",
);
await page.keyboard.press("Escape");
await context.close();

// Your week across the three labs, on one fake host for all of them: each lab is finished on the
// host in turn, and the card on the hub and at the end of a lab's Return to customer fills as it
// does. Midweek and Sunday finish with a comparison, a report and a RECOVERED receipt; Friday
// only with a NOT PROVEN receipt.
const weekWorkspace = mkdtempSync(join(tmpdir(), "week-recap-"));
const weekReports = solutionReports(weekWorkspace);
rmSync(weekWorkspace, { recursive: true, force: true });
assert.deepEqual(Object.keys(weekReports).sort(), ["friday", "midweek", "superbowl"]);
const week = labHosts({ comparison: true, receipt: true, finishAfterMs: 0 }, weekReports);
const weekContext = await browser.newContext({
  viewport: { width: 1280, height: 900 },
  reducedMotion: "reduce",
  acceptDownloads: true,
});
// The page copies through this stand-in, so the test reads exactly what Copy summary sent.
await weekContext.addInitScript(() => {
  window.__copied = [];
  Object.defineProperty(navigator, "clipboard", {
    configurable: true,
    value: { writeText: async (text) => void window.__copied.push(text) },
  });
});
const weekPage = await weekContext.newPage();
weekPage.on("pageerror", (error) => errors.push(error.message));
await weekPage.route(
  (url) => /^\/lab(\/(midweek|friday|superbowl))?\/?$/.test(url.pathname),
  async (intercepted) => {
    if (intercepted.request().resourceType() !== "document") return intercepted.continue();
    const response = await intercepted.fetch({ maxRetries: 2 });
    const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
    return intercepted.fulfill({ response, body });
  },
);
await weekPage.route("**/api/workshop/**", week.route);
await weekPage.route("**/api/map-archive", (intercepted) => intercepted.abort());

const actOn = (hosts, lab, action, run = null) => {
  const [job, status] = hosts.answer("POST", `/agenteats/workspace/${lab}/actions`, {
    request_id: randomUUID(),
    action,
    expected_run_id: run,
    params: {},
  });
  assert.equal([status, job.status].join(), "200,completed", `${lab} ${action}`);
};
const act = (lab, action, run = null) => actOn(week, lab, action, run);
/** Finishes a lab on the hosts: a live run with its receipt, then, unless left out, a finished
 * comparison and a submitted report. */
function finishOn(hosts, lab, { receipt = null, compare = true, submit = true } = {}) {
  const relay = hosts.hosts[lab];
  if (receipt) relay.host.receipt = receipt;
  actOn(hosts, lab, "live-start");
  actOn(hosts, lab, "live-finish", relay.run);
  if (submit) actOn(hosts, lab, "submit");
  if (compare) {
    // The lab's SKILL.md as saved, as Run live comparison sends it: Your week so far counts a
    // comparison only while SKILL.md is the skill it ran with.
    const [artifacts] = hosts.answer("GET", `/agenteats/workspace/${lab}/eval-artifacts`);
    hosts.answer("POST", "/agenteats/agent/comparisons", {
      request_id: randomUUID(),
      scenario: lab,
      skill: artifacts.files["SKILL.md"].text,
      pairs: 1,
    });
  }
}
const finishOnHost = (lab, options) => finishOn(week, lab, options);
const hub = weekPage.locator('[data-week-recap="hub"]');
const row = (lab) => hub.locator(`[data-week-row="${lab}"]`);
const part = (lab, name) => row(lab).locator(`[data-week-part="${name}"]`);
const tiles = () =>
  hub.locator("[data-week-tile]").evaluateAll((nodes) => nodes.map((node) => node.innerText));

// Nothing yet: the hub reads the week and shows no card.
await weekPage.goto(`${base}/lab`);
await weekPage.locator('[data-week-recap="none"]').waitFor({ state: "attached" });
assert.equal(await hub.count(), 0, "no card before any lab has a result");

// Midweek finished: its row fills, the others are Not yet done.
finishOnHost("midweek");
await weekPage.reload();
await hub.waitFor();
assert.equal(await row("midweek").getAttribute("data-week-state"), "started");
assert.deepEqual((await part("midweek", "lift").innerText()).split("\n").filter(Boolean), [
  "Agent checks passed",
  "Without skill",
  "2 of 7",
  "With skill",
  "7 of 7",
  "One run without and one with the skill. Agent answers vary, so this is not proof of a skill effect.",
]);
assert.match(
  await part("midweek", "lift").innerText(),
  /One run without and one with the skill\. .*not proof of a skill effect\./,
  "the lift says it rests on one run each",
);
assert.match(
  await part("midweek", "receipt").innerText(),
  /RECOVERED\s+15 of 15 checks on your own run/,
);
assert.match(
  await part("midweek", "check").innerText(),
  /Rejected 15 incomplete fixes\s+6 practice, 9 new cases, for example: The same service listed twice/,
);
for (const lab of ["friday", "superbowl"]) {
  assert.equal(await row(lab).getAttribute("data-week-state"), "empty");
  assert.match(await row(lab).innerText(), /Not yet done/);
  assert.doesNotMatch(await row(lab).innerText(), /\d+ of \d+/, `${lab}: no numbers`);
}
assert.deepEqual(await tiles(), [
  "1 of 3\nincidents recovered on your own runs",
  "7 of 7\nagent checks passed with your skills (without: 2; one run each per lab)",
  "15 of 15\nincomplete fixes your recovery checks rejected",
]);

// Friday with only a NOT PROVEN receipt: not proven, and nothing else counted.
finishOnHost("friday", { receipt: "friday-psql-bypass", compare: false, submit: false });
await weekPage.reload();
await row("friday").and(weekPage.locator('[data-week-state="started"]')).waitFor();
assert.match(
  await part("friday", "receipt").innerText(),
  /NOT PROVEN\s+10 of 14 checks passed on your own run/,
);
assert.match(await part("friday", "lift").innerText(), /No finished comparison yet/);
assert.match(await part("friday", "check").innerText(), /No recovery check report yet/);
assert.equal((await tiles())[0], "1 of 3\nincidents recovered on your own runs");

// The receipt read reached the host just before a terminal Finish wrote its file. The next
// live poll sees the finished run. Its NOT PROVEN receipt must appear without a reload or click.
const fridayReceiptRoute = (url) => url.pathname.endsWith("/agenteats/workspace/friday/receipt");
let fridayReceiptReads = 0;
const missingFirstReceipt = (route) => {
  if (++fridayReceiptReads === 1) {
    return route.fulfill({
      status: 404,
      json: { error: "missing", current_run_id: week.hosts.friday.run },
    });
  }
  return route.fallback();
};
await weekPage.route(fridayReceiptRoute, missingFirstReceipt);
await weekPage.goto(`${base}/lab/friday?step=return`);
await weekPage
  .locator("[data-receipt-pill]")
  .filter({ hasText: "NOT PROVEN, 10 of 14 checks" })
  .waitFor();
assert.ok(fridayReceiptReads >= 2, "a recent missing receipt is read again after Finish");
await weekPage.unroute(fridayReceiptRoute, missingFirstReceipt);

// Sunday finished, and its kit exported: the card at the end of Sunday's Return to customer.
finishOnHost("superbowl");
act("superbowl", "loop-export");
// The receipt read answers after the live run's poll has named the run, as on a slow host: the
// receipt it brings still counts, because it names that same run.
const slowReceipt = async (route) => {
  await new Promise((resolve) => setTimeout(resolve, 2_500));
  await route.fallback();
};
const receiptRoute = (url) => url.pathname.endsWith("/agenteats/workspace/superbowl/receipt");
await weekPage.route(receiptRoute, slowReceipt);
await weekPage.goto(`${base}/lab/superbowl?step=return`);
const sunday = weekPage.locator('[data-customer-pane] [data-week-recap="return"]');
await sunday.locator('[data-week-row="superbowl"] [data-week-part="check"]').waitFor();
await sunday
  .locator('[data-week-row="superbowl"] [data-week-part="receipt"]')
  .filter({ hasText: "20 of 20 checks on your own run" })
  .waitFor();
await weekPage.unroute(receiptRoute, slowReceipt);
assert.equal(await sunday.locator("[data-week-row]").count(), 1, "Alex's row alone");
// The whole week, its copy and its downloads, are the hub's card.
await weekPage.goto(`${base}/lab`);
const weekCard = hub;
await weekCard.locator('[data-week-row="superbowl"] [data-week-part="check"]').waitFor();
const filledInCard = await weekCard.evaluate((node) => {
  const probe = document.createElement("span");
  probe.style.color = "var(--color-accent)";
  document.body.append(probe);
  const fill = getComputedStyle(probe).color;
  probe.remove();
  return [...node.querySelectorAll("a, button")].filter(
    (control) => getComputedStyle(control).backgroundColor === fill,
  ).length;
});
assert.equal(filledInCard, 0, "the card holds no filled action");
const weekSummaryText = [
  "My AgentEats week",
  "Midweek Munch, Maya R: with my skill the agent passed 7 of 7 checks (without it, 2; one run each); live recovery RECOVERED, 15 of 15 checks; my recovery check rejected 15 incomplete fixes.",
  "Friday Frenzy, Omar F: no finished agent comparison yet; live recovery NOT PROVEN, 10 of 14 checks passed; no recovery check report yet.",
  "Super Bowl Sunday, Alex K: with my skill the agent passed 7 of 7 checks (without it, 2; one run each); live recovery RECOVERED, 20 of 20 checks; my recovery check rejected 23 incomplete fixes.",
  "Testing kit: one ZIP per lab, with your skill, rubric, cases, evidence and the standalone Python harness. Its check runs without AWS.",
  "Each lab's agent result comes from its comparison's runs without and with the skill (one run each by default). Agent answers vary from run to run, so these numbers are not proof of a skill effect. The customers are fictional.",
].join("\n");
await weekCard.getByRole("button", { name: "Copy summary", exact: true }).click();
await weekCard.getByRole("status").filter({ hasText: "Copied" }).waitFor();
const copied = await weekPage.evaluate(() => window.__copied.at(-1));
assert.equal(copied, weekSummaryText, "Copy summary copies the three rows and the kit line");
assert.doesNotMatch(copied, /(midweek|friday|superbowl)-\d{8}T\d{6}Z|\d{12}|@/);
assert.equal(await weekCard.locator("[data-week-summary]").textContent(), weekSummaryText);
const savedSummary = weekPage.waitForEvent("download");
await weekCard.locator("[data-week-download-summary]").click();
const markdown = await savedSummary;
assert.equal(markdown.suggestedFilename(), "agenteats-week.md");
const markdownText = await readFile(await markdown.path(), "utf8");
assert.match(markdownText, /^# My AgentEats week\n/);
assert.match(
  markdownText,
  /\| Friday \| Friday Frenzy \| Omar F \| No finished comparison yet \| NOT PROVEN, 10 of 14 checks passed on your own run \|/,
);
// Download available kits saves the kit Sunday exported and names the started labs with none.
const savedKit = weekPage.waitForEvent("download");
await weekCard.locator("[data-week-download-kit]").click();
const zip = await savedKit;
assert.equal(zip.suggestedFilename(), "agent-testing-kit-sunday.zip");
assert.deepEqual(await readFile(await zip.path()), KIT);
assert.match(
  await weekCard.locator("[data-week-kit-status]").innerText(),
  /^Download requested for agent-testing-kit-sunday\.zip\..* Midweek Munch and Friday Frenzy have no testing kit yet: select Export and download in their Return to customer\.$/,
);
// An unreadable host cannot establish whether a lab has exported a kit.
const kitRoute = "**/api/workshop/agenteats/workspace/*/kit";
await weekPage.route(kitRoute, (intercepted) => intercepted.fulfill({ status: 503, body: "" }));
await weekCard.locator("[data-week-download-kit]").click();
const unreadableKits = weekCard
  .locator("[data-week-kit-status]")
  .filter({ hasText: "Could not read or verify" });
await unreadableKits.waitFor();
assert.doesNotMatch(await unreadableKits.innerText(), /No lab has exported|Download requested/);
await weekPage.unroute(kitRoute);
await checkAxe(weekPage, "Your week so far");
await weekPage.setViewportSize({ width: 320, height: 900 });
assert.ok(
  await weekCard.evaluate((node) => node.scrollWidth <= node.clientWidth + 1),
  "the card fits a 320 px phone",
);

// A Start over typed in the terminal while Midweek's Return to customer is open (found on the
// 17 November event walk): the host's next listing has a fresh journal and no report, and within
// one read of the lab's work the page lets go of the archived report, so Prove recovery is not
// done and nothing on the page still counts its rejected fixes. A reload agrees.
await weekPage.setViewportSize({ width: 1280, height: 900 });
await weekPage.goto(`${base}/lab/midweek?step=return`);
const archived = () => {
  const prove = document.querySelectorAll("[data-stepper] [data-step-link]")[3];
  return {
    done: /Done/.test(prove?.getAttribute("aria-label") ?? prove?.textContent ?? ""),
    rejected: /Rejected 15 incomplete fixes/.test(document.body.innerText),
  };
};
await weekPage
  .locator('[data-week-recap="return"] [data-week-part="check"]')
  .filter({ hasText: /Rejected 15 incomplete fixes/ })
  .waitFor({ timeout: 30_000 });
assert.deepEqual(await weekPage.evaluate(archived), { done: true, rejected: true }, "before");
act("midweek", "start-over");
// Drawn and let go, not merely not drawn: the stepper's steps and Midweek's own row are on
// the page, Prove recovery is not done, and the row says the lab has no report.
const reportGone = () => {
  const links = document.querySelectorAll("[data-stepper] [data-step-link]");
  const prove = links[3];
  const row = document.querySelector('[data-week-recap="return"] [data-week-row="midweek"]');
  return (
    links.length >= 6 &&
    !/Done/.test(prove.getAttribute("aria-label") ?? prove.textContent) &&
    row !== null &&
    !/Rejected \d+ incomplete fixes/.test(row.innerText) &&
    /No comparison, receipt or report from this lab yet|No recovery check report yet/.test(
      row.innerText,
    )
  );
};
await weekPage.waitForFunction(reportGone, null, { timeout: 45_000 });
await weekPage.reload();
await weekPage.waitForFunction(reportGone, null, { timeout: 30_000 });
await weekContext.close();

// One lab, two runs, on a host that names a new run at every start. Run A of Friday was graded;
// run B, started after it with the same SKILL.md, was fast-tracked and recovered. The week's card
// and its Markdown name run B's receipt and Fast-tracked, and nothing of run A's grades: the
// comparison belongs to run A, so it is history. Then Start over lands while the card is still
// reading Friday: the read of run B is dropped and the row read again, so no receipt of the
// superseded run is on the page or in the download.
const runs = labHosts(
  { comparison: true, receipt: true, finishAfterMs: 0, freshRunPerStart: true },
  weekReports,
);
const runsContext = await browser.newContext({
  viewport: { width: 1280, height: 900 },
  reducedMotion: "reduce",
  acceptDownloads: true,
});
const runsPage = await runsContext.newPage();
runsPage.on("pageerror", (error) => errors.push(error.message));
await runsPage.route(
  (url) => /^\/lab(\/(midweek|friday|superbowl))?\/?$/.test(url.pathname),
  async (intercepted) => {
    if (intercepted.request().resourceType() !== "document") return intercepted.continue();
    const response = await intercepted.fetch({ maxRetries: 2 });
    const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
    return intercepted.fulfill({ response, body });
  },
);
await runsPage.route("**/api/workshop/**", runs.route);
await runsPage.route("**/api/map-archive", (intercepted) => intercepted.abort());
const runsHub = runsPage.locator('[data-week-recap="hub"]');
const fridayPart = (name) => runsHub.locator(`[data-week-row="friday"] [data-week-part="${name}"]`);
const fridayLine = (markdown) => markdown.split("\n").find((line) => line.startsWith("| Friday |"));
const downloadWeek = async () => {
  const saved = runsPage.waitForEvent("download");
  await runsHub.locator("[data-week-download-summary]").click();
  return readFile(await (await saved).path(), "utf8");
};

const friday = runs.hosts.friday;
const recoveredName = friday.host.receipt;
finishOn(runs, "midweek");
finishOn(runs, "friday", { receipt: "friday-psql-bypass", submit: false });
const runA = friday.run;
await runsPage.goto(`${base}/lab`);
await fridayPart("receipt")
  .filter({ hasText: /NOT PROVEN\s*10 of 14/ })
  .waitFor();
const gradedLift = await fridayPart("lift").innerText();
assert.match(gradedLift, /With skill/, "run A's graded comparison is counted while A is current");

actOn(runs, "friday", "live-start", runA);
assert.notEqual(friday.run, runA, "the second start is a new run");
friday.host.receipt = recoveredName;
const [fridayFiles] = runs.answer("GET", "/agenteats/workspace/friday/eval-artifacts");
const fastTrackId = randomUUID();
runs.answer("POST", "/agenteats/agent/comparisons", {
  request_id: fastTrackId,
  scenario: "friday",
  mode: "fast_track",
  skill: fridayFiles.files["SKILL.md"].text,
});
friday.host.fastTracks.get(fastTrackId).startedAt = new Date(Date.now() - 120_000).toISOString();
actOn(runs, "friday", "live-finish", friday.run);
// As Fast track does after the agent's run: the workshop's solution writes evaluator.py and its
// submit reports on it, so the journal holds the solution command for the file as saved now.
actOn(runs, "friday", "solution");
actOn(runs, "friday", "submit");
await runsPage.reload();
await fridayPart("receipt")
  .filter({ hasText: /RECOVERED\s*14 of 14/ })
  .waitFor();
const trackedLift = await fridayPart("lift").innerText();
assert.match(trackedLift, /Fast-tracked: the agent ran once with the skill, not graded/);
assert.notEqual(trackedLift, gradedLift, "run A's grades are not run B's");
assert.doesNotMatch(trackedLift, /With skill|\d+ of \d+/, "no grade of run A under run B");
assert.match(await runsHub.locator("[data-week-tile]").nth(1).innerText(), /^7 of 7\n/);
const trackedMarkdown = fridayLine(await downloadWeek());
assert.match(trackedMarkdown, /Fast-tracked/, "the download says Fast-tracked");
assert.match(trackedMarkdown, /RECOVERED, 14 of 14/, "the download names run B's receipt");
assert.doesNotMatch(trackedMarkdown, /NOT PROVEN|With skill/, "and nothing of run A");
// The recovery check on that row is the solution's: the card, the download and the headline total
// say so, and none credits Friday's rejections to the participant.
const trackedCheck = fridayPart("check");
await trackedCheck
  .filter({ hasText: /Fast-tracked: the solution's recovery check was used/ })
  .waitFor();
assert.doesNotMatch(await trackedCheck.innerText(), /Rejected \d+ incomplete/);
assert.match(await trackedCheck.locator("dt").innerText(), /^Recovery check$/, "not Your");
assert.match(
  trackedMarkdown,
  /\| Fast-tracked: the solution's recovery check was used\. This does not show that your own recovery check rejects an incomplete fix\. \|$/,
);
assert.doesNotMatch(trackedMarkdown, /Rejected \d+ incomplete/);
assert.match(
  await runsHub.locator("[data-week-tile]").nth(2).innerText(),
  /^\d+ of \d+\nincomplete fixes your recovery checks rejected \(fast-tracked labs not counted\)$/,
);
// The same row at the end of Friday's own Return to customer, which holds run B's receipt itself.
await runsPage.goto(`${base}/lab/friday?step=return`);
const fridayReturn = runsPage.locator('[data-customer-pane] [data-week-recap="return"]');
await fridayReturn
  .locator('[data-week-row="friday"] [data-week-part="lift"]')
  .filter({ hasText: "Fast-tracked" })
  .waitFor({ timeout: 30_000 });
assert.doesNotMatch(await fridayReturn.innerText(), /NOT PROVEN|With skill/, "Return: only run B");

// Start over while the card reads Friday: the fast-track read is held, the lab begins again from
// nothing, and the held read is delivered late with run B's answer (Fast-tracked), which the
// page must drop because the lab's run changed while it read.
let reached;
const holding = new Promise((resolve) => (reached = resolve));
let release;
const gate = new Promise((resolve) => (release = resolve));
const holdRead = async (intercepted) => {
  // The host answers now, from run B; the answer reaches the page only after the lab began again.
  const path = new URL(intercepted.request().url()).pathname.replace(/^\/api\/workshop/, "");
  const stale = relayed(...runs.answer("GET", path, null));
  reached();
  await gate;
  await intercepted.fulfill(stale);
};
await runsPage.route("**/api/workshop/agenteats/agent/fast-track/lab/friday", holdRead);
await runsPage.goto(`${base}/lab`);
await holding;
actOn(runs, "friday", "start-over");
release();
await runsPage.waitForFunction(
  () =>
    document.querySelector('[data-week-recap="hub"] [data-week-row="friday"]')?.dataset
      .weekState === "empty",
  null,
  { timeout: 30_000 },
);
await runsPage.unroute("**/api/workshop/agenteats/agent/fast-track/lab/friday", holdRead);
const emptied = await runsHub.locator('[data-week-row="friday"]').innerText();
assert.match(emptied, /Not yet done/);
assert.doesNotMatch(emptied, /RECOVERED|Fast-tracked|14 of 14/, "no receipt of the run it left");
assert.doesNotMatch(
  fridayLine(await downloadWeek()),
  /RECOVERED|Fast-tracked|14 of 14/,
  "the download has no receipt of the run it left",
);
await runsContext.close();
await browser.close();
// This page rewrites the server's `workspaceFiles` flag after it rendered, so a hydration text
// mismatch (React #418) is expected here; test-participant-loop.mjs checks unmodified pages.
const unexpected = errors.filter(
  (message) =>
    !/^(Minified React error #418\b|Hydration failed because the server rendered (HTML|text) didn't match)/.test(
      message,
    ),
);
assert.deepEqual(unexpected, [], `Page errors: ${unexpected.join("; ")}`);
console.log(
  `PASS: click-through: Midweek ${run} from Start traffic to Export and download Midweek kit against a labelled fake relay, one step at a time: each relay step's button is the one fill, finished steps fold to rows that open to their result, Predict first and Choose the fix are answered, locked content sits in Behind the scenes and opens only on the participant's own records, the comparison starts once and the grader work follows it, the playground and its solution open only after the checks, forms save through the digest guard and the rubric form changes one line, grader.py and the evaluator's marked block are written in the panel and saved before their checks run, a failing case shows its hint and its record, the solution asks first and saves the participant's files, Finish confirms first, the decision and the kit follow the graded answers, the kit's bytes and SHA-256 match, journal.json lists every command, the agent feed fills beside the table while the comparison runs and the finished pair's flipped checks mark their quotes in both answers; Your week so far follows Return's steps with no filled action and fills on the hub and in Return as each lab finishes, NOT PROVEN shown as not proven, Copy summary copying the three rows and the kit line; and, on a host that names a new run at every start, Friday's graded run A gave way to its fast-tracked run B in the card, the Markdown and Return's row, with B's receipt and none of A's grades, and a Start over during the read dropped the superseded run's row.`,
);
