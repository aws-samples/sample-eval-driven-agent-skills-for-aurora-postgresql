// Browser acceptance for the guided view's motion (guided-motion.ts): Midweek's Customer impact
// and Write skill against the labelled fake relay (fake-lab-relay.mjs; no AWS,
// Aurora, agent or live run). Every painted frame is sampled after it paints. A tile never snaps
// between two frames, starts easing a change of height in the frame after it, never blinks out
// and back in, and the next step unfolds once the finished one has settled, in the place it
// keeps. No control moves under the pointer: Lab 101's buttons, the control to press next after a
// fold, Write skill's answers and proofs clicked quickly at the points first seen, the rubric's
// review box, and Evaluate's panel and worked example (`stable-controls-acceptance.mjs`). Every press reaches
// the host, also once the column scrolls.
// Start incident presses once: its order is tried again and captured by itself on its card. Writing the skill shows
// Check my skill beside it, since only the check finishes it. With reduced motion the same steps
// fold at once, with no animation.
import assert from "node:assert/strict";
import { chromium } from "playwright";
import { labHost } from "./fake-lab-relay.mjs";
import { openStep } from "./scenario-story-acceptance.mjs";
import {
  assertSameBoxes,
  assertStill,
  boxesOf,
  centreOf,
  checkLab101,
  clickAt,
  expect,
  finish,
  inTallWindow,
  readWatch,
  startWatch,
} from "./stable-controls-acceptance.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
const IMPACT = ["start-traffic", "place-order", "start-incident"];
const SKILL = ["check-skill", "freeze"];
/** Steps the page runs by itself once they are current: no press. None of Customer impact's three
 * is one: Start incident's order and capture follow its press on the same card. */
const AUTOMATIC = new Set([]);
const ACTIONS = {
  "start-traffic": "live-start",
  "place-order": "live-checkout",
  "start-incident": "live-inject",
  "check-skill": "lint",
  freeze: "loop-freeze",
};
const LINE =
  "Recovered only when every accepted order ID commits exactly once and survives a restart.";
/** A snap is a tile at rest that moves more than SNAP_PX in one painted frame and is at rest
 * again on the next: the snaps this guards against moved 49 to 253 px so. An eased fold of a tall
 * card can move further in one frame, but never alone, and never more than JUMP_PX. Frames more
 * than MAX_GAP_MS apart (a slow machine) are not judged, and a move is alone only when the frames
 * on both sides of it are that close: after a longer gap an ease may have run its course unseen. */
const SNAP_PX = 24;
const JUMP_PX = 160;
const MAX_GAP_MS = 50;
/** The longest the column may stand with the folded step and no next one drawn yet. */
const NEXT_GAP_MS = 400;
/** A frame lasts at least 4 ms, even at 240 Hz. */
const SAME_PAINT_MS = 2;
const errors = [];
const browser = await chromium.launch({ headless: true });

async function openGuided(reducedMotion, { viewport = { width: 1280, height: 720 }, ...lab } = {}) {
  // This suite watches folds, not authoring: Check my skill runs on the scaffold as it arrives.
  // Strict lint, as the real host: the scaffold's TODO lines fail lint until the steps are
  // written, so Write skill is the open card on arrival rather than a folded one.
  const { host, route } = labHost("midweek", { strictLint: true, ...lab });
  // Short enough that the step column scrolls by the third step: a press that scrolled the column
  // on focus once missed its own button there.
  const context = await browser.newContext({ viewport, reducedMotion });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(error.message));
  // The relay's buttons need a signed-in participant; the fake host stands in for one, as in
  // test-click-through-ui.mjs.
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
  await page.goto(`${base}/lab/midweek?step=impact`);
  // Measuring starts once the first step's tile is in.
  await page.locator('.guided-shell [data-card-run="start-traffic"]').waitFor();
  await page.waitForTimeout(500);
  return { context, page, host };
}

/** Does a step: fills its form, or presses its button or,
 * for a step the page runs by itself, presses nothing; then checks the action reached the host
 * once and waits for the step to fold. */
async function run(page, host, id) {
  const card = page.locator(`[data-card="${id}"]`);
  const sent = host.posted.length;
  if (id === "freeze") {
    // Starting the line from Validation, ticking the review and writing the line leave the
    // review box and Freeze my rubric where they were: a click aimed at them still lands.
    const form = card.locator('[data-form="expected-behavior"]');
    const still = card.locator("[data-review-box], [data-card-run]");
    await sampledTall(page, async () => {
      await card.locator("[data-rubric-from-validation]").scrollIntoViewIfNeeded();
      const before = await boxesOf(still);
      await card.locator("[data-rubric-from-validation]:enabled").click();
      await page.waitForTimeout(700);
      assertSameBoxes(before, await boxesOf(still), "freeze: Start from my Validation");
      // The explanations arrive prefilled and folded; the participant ticks the review.
      for (const box of await form.getByRole("checkbox").all()) await box.check();
      await card.locator('[data-form="rubric-line"] textarea').fill(LINE);
      await page.waitForTimeout(300);
      assertSameBoxes(before, await boxesOf(still), "freeze: ticking and writing the line");
    });
  }
  if (!AUTOMATIC.has(id)) {
    await answerCheck(card, id);
    await card.locator(`[data-card-run="${id}"]`).evaluate((node) => {
      window.__stepControl = node;
    });
    await card.locator(`[data-card-run="${id}"]`).click();
  }
  if (AUTOMATIC.has(id)) {
    // It may have run before this step was reached: it reaches the host once in all.
    const runs = () => host.posted.filter((action) => action === ACTIONS[id]).length;
    for (let attempt = 0; attempt < 80 && runs() === 0; attempt += 1)
      await page.waitForTimeout(100);
    assert.equal(runs(), 1, `${id} reached the host once, by itself`);
  } else if (ACTIONS[id]) {
    for (let attempt = 0; attempt < 80 && host.posted.length === sent; attempt += 1)
      await page.waitForTimeout(100);
    if (id !== "start-incident")
      assert.deepEqual(host.posted.slice(sent), [ACTIONS[id]], `pressing ${id} reached the host`);
  }
  await page.locator(`[data-card="${id}"][data-guided="done"]`).waitFor({ timeout: 15_000 });
  if (!AUTOMATIC.has(id))
    assert.equal(
      await card
        .locator(`[data-card-run="${id}"]`)
        .evaluate((node) => node === window.__stepControl),
      true,
      `${id} keeps its controls and their state when the card folds`,
    );
  if (id === "start-incident") {
    // The row that was live says in a few words that it holds the prediction's reveal, on the
    // row and in its one status; opening it stays the participant's own click.
    expect(
      COMPARE.test(await card.locator("[data-row-summary]").innerText()),
      "Start incident's finished row points at the reveal on the row",
    );
    expect(
      /Start incident finished\..*Open the row to compare it with your prediction/.test(
        (await card.locator("[data-row-status]").allInnerTexts()).join(" "),
      ),
      "and in its one status",
    );
    // One press: the order is tried again, then captured, each once and by itself.
    for (let attempt = 0; attempt < 80 && host.posted.length < sent + 3; attempt += 1)
      await page.waitForTimeout(100);
    assert.deepEqual(host.posted.slice(sent), ["live-inject", "live-checkout", "loop-capture"]);
  }
}

/** What a finished row says while its prediction's reveal is still to read. */
const COMPARE = /compare (it )?with your prediction/i;

/** The prediction's reveal stays pointed at until it is read, however the participant left: they
 * follow the bar to the next task while Start incident runs, come back, and the row still says
 * so. Opening it reads it, and a reload does not point at it again. */
async function checkRevealPointer(page) {
  const panel = await openStep(page, "impact");
  const row = panel.locator('[data-card="start-incident"][data-guided="done"]');
  await row.waitFor();
  expect(
    COMPARE.test(await row.locator("[data-row-summary]").innerText()),
    "back from another task, Start incident's row still points at the prediction's reveal",
  );
  await row.locator("[data-row-summary]").click();
  await row.locator("[data-learning-reveal]").waitFor();
  await page.waitForTimeout(300);
  expect(
    !COMPARE.test(await row.locator("[data-row-summary]").innerText()),
    "opening the row reads the reveal, and the row stops pointing at it",
  );
  expect(
    !/finished\..*finished\./.test(await row.locator("[data-row-status]").innerText()),
    "reading it says nothing more aloud",
  );
  await page.reload();
  const again = page.locator('[data-card="start-incident"][data-guided="done"]');
  await again.waitFor();
  expect(
    !COMPARE.test(await again.locator("[data-row-summary]").innerText()),
    "after a reload, a reveal already read is not pointed at again",
  );
}

/** Answers a card's Predict first or Choose the fix the way a participant does: an answer, then,
 * while the button stays held, the next one, until the step may run. */
async function answerCheck(card, id) {
  const options = card.locator("[data-learning-option]");
  const run = card.locator(`[data-card-run="${id}"]`);
  for (let index = 0; index < (await options.count()); index += 1) {
    await options.nth(index).click();
    if (await run.isEnabled()) return;
  }
}

/** Does each step in turn, waiting for the next one to unfold. The control the participant
 * presses next (the next card's button, or the bar's Next after the last) holds still from the
 * moment it shows: a click aimed at it, a moment after the step above folded, must land. */
async function walk(page, host, steps) {
  for (const [index, id] of steps.entries()) {
    const last = !steps[index + 1];
    const nextControl = last
      ? "[data-step-panel]:not([hidden]) [data-do-next-run]"
      : `[data-step-panel]:not([hidden]) [data-card-run="${steps[index + 1]}"]`;
    await startWatch(page, { next: nextControl });
    await run(page, host, id);
    if (!last) await page.locator(`[data-card="${steps[index + 1]}"]`).waitFor();
    else await page.locator(nextControl).waitFor();
    await page.waitForTimeout(1_500);
    assertStill("next", (await readWatch(page)).next, `after ${id} folds`);
  }
}

/** Aims at each question's wrong answer, then its right one, at the points first seen, 300 ms
 * apart, the way a participant clicks one answer after another without looking back. Every pick
 * must be the one aimed at, and no control of the card may have moved. The one move allowed is
 * the worked example folding by itself at the first pick on a step that opened with it: the points
 * are taken again once it has folded, and held from there. */
async function checkQuestionClicks(page, card, what) {
  const questions = card.locator("[data-fill-question]");
  const count = await questions.count();
  assert.ok(count >= 1, `${what}: the step asks its questions`);
  await questions.first().evaluate((node) => node.scrollIntoView({ block: "center" }));
  const controls = card.locator("[data-fill-option], [data-fill-solve], [data-card-run]");
  const wrong = (at) => questions.nth(at).locator('[data-fill-option="wrong"]').first();
  const right = (at) => questions.nth(at).locator('[data-fill-option="right"]');
  const aimsNow = async () => {
    const taken = [];
    for (let at = 0; at < count; at += 1)
      taken.push({ wrong: await centreOf(wrong(at)), right: await centreOf(right(at)) });
    return taken;
  };
  let aims = await aimsNow();
  let before = await boxesOf(controls);
  let from = 0;
  if (await card.locator("[data-fill-example]").evaluate((node) => node.open)) {
    await clickAt(page, aims[0].wrong);
    await page.waitForTimeout(500);
    expect(
      !(await card.locator("[data-fill-example]").evaluate((node) => node.open)),
      `${what}: the example folds by itself at the first pick`,
    );
    aims = await aimsNow();
    before = await boxesOf(controls);
    from = 1;
  }
  for (const aim of aims.slice(from)) {
    await clickAt(page, aim.wrong);
    await page.waitForTimeout(300);
  }
  for (let at = 0; at < count; at += 1)
    expect(
      (await wrong(at).getAttribute("aria-pressed")) === "true",
      `${what}: question ${at + 1}'s wrong answer was the one pressed`,
    );
  for (const aim of aims) {
    await clickAt(page, aim.right);
    await page.waitForTimeout(300);
  }
  for (let at = 0; at < count; at += 1)
    expect(
      (await right(at).getAttribute("aria-pressed")) === "true",
      `${what}: question ${at + 1}'s right answer was the one pressed`,
    );
  assertSameBoxes(before, await boxesOf(controls), `${what}: the card's controls`);
}

/** The same for Validation's proofs: the four right ones, then a wrong one pressed and pressed
 * again, each at the point first seen. */
async function checkProofClicks(page, card, what) {
  const proofs = card.locator("[data-fill-proof]");
  await proofs.first().evaluate((node) => node.scrollIntoView({ block: "center" }));
  const controls = card.locator("[data-fill-proof], [data-fill-solve], [data-fill-proofs-add]");
  const before = await boxesOf(controls);
  const nodes = await proofs.all();
  const kinds = await Promise.all(nodes.map((node) => node.getAttribute("data-fill-proof")));
  const points = await Promise.all(nodes.map((node) => centreOf(node)));
  const order = [
    ...kinds.flatMap((kind, at) => (kind === "right" ? [at] : [])),
    kinds.indexOf("wrong"),
    kinds.indexOf("wrong"),
  ];
  for (const at of order) {
    await clickAt(page, points[at]);
    await page.waitForTimeout(300);
  }
  for (const [at, node] of nodes.entries())
    expect(
      (await node.getAttribute("aria-pressed")) === String(kinds[at] === "right"),
      `${what}: proof ${at + 1} (${kinds[at]}) ends as aimed`,
    );
  assertSameBoxes(before, await boxesOf(controls), `${what}: the proofs`);
}

/** `check` in a tall window, with the frame sampler paused: resizing is not a move. */
async function sampledTall(page, check) {
  await page.evaluate(() => (window.__paused = true));
  try {
    return await inTallWindow(page, check);
  } finally {
    await page.evaluate(() => (window.__paused = false));
  }
}

/** Writes the skill through the step card, each step by its solution line, then Midweek's
 * proofs, as a participant in a hurry does. Each step's answers are first clicked quickly at the
 * points first seen (`checkQuestionClicks`), which leaves it right. */
async function writeSteps(page) {
  const card = page.locator("[data-skill-fill]");
  for (let at = await card.getAttribute("data-skill-fill"); at !== "done";) {
    if (at === "proofs") await sampledTall(page, () => checkProofClicks(page, card, "Validation"));
    else await sampledTall(page, () => checkQuestionClicks(page, card, `step [${at}]`));
    const solve = card.locator("[data-fill-solve]");
    if (await solve.isVisible()) await solve.click();
    await card
      .locator(at === "proofs" ? "[data-fill-proofs-add]:enabled" : "[data-card-run]:enabled")
      .click();
    await page.waitForFunction(
      (was) => document.querySelector("[data-skill-fill]")?.dataset.skillFill !== was,
      at,
    );
    at = await card.getAttribute("data-skill-fill");
    await page.waitForTimeout(1_200);
  }
}

/** Records every card tile's height, place in the column and opacity after each frame paints.
 * The place is measured from the column's top edge of content, so scrolling, the participant's or
 * the test's, is not motion. */
function startSampling(page) {
  return page.evaluate(() => {
    window.__frames = [];
    const t0 = performance.now();
    const column = document.querySelector("[data-step-column]");
    const sample = () => {
      // Paused while the test resizes the window to click a whole card: a resize is not motion.
      if (window.__paused) return requestAnimationFrame(afterPaint);
      const scrolled = column ? column.scrollTop : 0;
      // Only the open task's cards are drawn; a hidden task's have no box to measure.
      const open = "[data-step-panel]:not([hidden]) [data-card]";
      const cards = [...document.querySelectorAll(open)].map((card) => {
        const tile = card.closest(".guided-shell") ?? card;
        const box = tile.getBoundingClientRect();
        let opacity = 1;
        for (let node = tile; node && node !== document.body; node = node.parentElement)
          opacity *= Number(getComputedStyle(node).opacity);
        // A change of height whose ease has not started yet: the tile holds its old height.
        const held = tile.getAnimations().some((animation) => {
          const from = animation.effect?.getKeyframes()[0]?.height;
          return animation.pending && from !== undefined && from !== "0px";
        });
        return { id: card.dataset.card, h: box.height, top: box.top + scrolled, opacity, held };
      });
      // The animation frame this sample saw: two samples of one frame saw the same paint.
      window.__frames.push({
        t: performance.now() - t0,
        frame: document.timeline.currentTime,
        cards,
      });
      requestAnimationFrame(afterPaint);
    };
    // A task queued from a frame callback runs once that frame has painted.
    const afterPaint = () => setTimeout(sample, 0);
    requestAnimationFrame(afterPaint);
  });
}

/** Each card's painted samples. Of two samples taken in one animation frame (a slow machine can
 * run the sampler twice between paints), only the first, read right after the paint, is kept, so a
 * frame never counts as its own neighbour at rest. Their frame times can differ by a fraction of a
 * millisecond, because the page's animation clock moves on a little when read between frames, so
 * reads less than SAME_PAINT_MS apart are one frame. A height or place that springs straight back
 * was read between a commit and the observer that eases it (the card's own, or one above it), so
 * it was never painted and is dropped. */
function seriesOf(frames) {
  const series = new Map();
  const painted = frames.filter(
    (frame, i) =>
      frame.frame === null ||
      frames[i - 1]?.frame == null ||
      frame.frame - frames[i - 1].frame >= SAME_PAINT_MS,
  );
  for (const frame of painted)
    for (const card of frame.cards) {
      if (!series.has(card.id)) series.set(card.id, []);
      series.get(card.id).push({ t: frame.t, ...card });
    }
  for (const list of series.values())
    for (let i = 1; i + 1 < list.length; i += 1)
      for (const key of ["h", "top"]) {
        const [a, b, c] = [list[i - 1], list[i], list[i + 1]];
        const out = Math.abs(b[key] - a[key]);
        if (out > SNAP_PX && Math.abs(c[key] - a[key]) < out / 2) list[i] = { ...b, [key]: a[key] };
      }
  return series;
}

/** Evaluate once the comparison has finished: the worked example sits one card gap below the card
 * above it, as every card does, and Check my grader, scrolled to, stays where it was seen across
 * the polls that follow, so a click aimed at it still lands. */
async function checkEvaluatePanel(page) {
  await page.locator("[data-do-next-run]").filter({ hasText: "Next: Evaluate" }).click();
  const diagnosis = page.locator('[data-card="diagnosis"]:not([data-guided])');
  await diagnosis
    .locator("input")
    .fill("I think checkout fails because both services pin connections on the shared Proxy.");
  await diagnosis.locator("[data-guess-save]").click();
  await page.locator('[data-card-run="run-comparison"]:enabled').click();
  const grader = page.locator('[data-card="fix-grader"]:not([data-guided])');
  await grader.waitFor({ timeout: 40_000 });
  await page.waitForTimeout(1_500);
  // The run goes on while the participant moves to the grader: its card has folded at once to a
  // live row, so nothing above the grader card folds later. With the panel scrolled only a
  // little (the case where a fold above clamps the scroll to the top and moves everything), the
  // grader's controls hold still while the run finishes, and the live row becomes the finished
  // row at the same height.
  const runCard = page.locator('[data-card="run-comparison"]');
  expect(
    (await runCard.getAttribute("data-guided")) === "live",
    "the running comparison is a live row once the grader exercise is there beside it",
  );
  expect(
    (await page.locator("[data-row-status]").allInnerTexts()).every((text) => text === ""),
    "no row says anything aloud while it runs",
  );
  const rowHeight = () =>
    runCard.evaluate((node) => node.closest(".guided-shell").getBoundingClientRect().height);
  const liveHeight = await rowHeight();
  // The row says how long the run has gone, against its usual time, ahead of what it is doing.
  const line = await runCard.locator("[data-live-line]").innerText();
  expect(
    /^\d+:\d{2} so far, usually 3 to 4 min, (both runs are|the agent is) investigating, \d of 2 answers graded/.test(
      line,
    ),
    `the live row gives the run's time first ("${line}")`,
  );
  // The participant opens the row to watch the tracker. Open, it never grows shorter, so when the
  // tracker gives way to the result the grader below still holds still.
  await runCard.locator("[data-row-summary]").click();
  await runCard.locator("[data-comparison-track]").waitFor();
  await page.waitForTimeout(400);
  await page.locator("[data-step-column]").evaluate((node) => {
    node.scrollTop = 100;
  });
  await page.waitForTimeout(300);
  await startWatch(page, { choice: '[data-grader-choice="right"]' });
  await page.locator('[data-card="run-comparison"][data-guided="done"]').waitFor({
    timeout: 40_000,
  });
  await page.waitForTimeout(2_500);
  assertStill(
    "choice",
    (await readWatch(page)).choice,
    "Evaluate while the run above finishes in its open row",
  );
  await runCard.locator("[data-row-summary]").click();
  await page.waitForTimeout(600);
  expect(
    Math.abs((await rowHeight()) - liveHeight) <= 1,
    `the live row (${Math.round(liveHeight)} px) is the finished row's height`,
  );
  expect(
    (await page.locator("[data-row-status]").allInnerTexts()).filter((text) =>
      /Run live comparison finished/.test(text),
    ).length === 1,
    "the row says once that the run finished",
  );
  const gaps = await page.evaluate(() => {
    const tile = (card) => document.querySelector(`[data-card="${card}"]`).closest(".guided-shell");
    const example = document
      .querySelector('[data-worked-example="grader"]')
      .getBoundingClientRect();
    return {
      above: example.top - tile("run-comparison").getBoundingClientRect().bottom,
      below: tile("fix-grader").getBoundingClientRect().top - example.bottom,
    };
  });
  expect(gaps.above >= 8, `the worked example sits ${gaps.above} px under the card above it`);
  expect(
    Math.abs(gaps.above - gaps.below) <= 1,
    `the worked example's gap above (${gaps.above}) is the card gap below it (${gaps.below})`,
  );
  // The grader choices: a wrong one, which shows its trap, then the right one.
  const wrong = grader.locator('[data-grader-choice="wrong"]').first();
  const right = grader.locator('[data-grader-choice="right"]');
  await wrong.click();
  await page.waitForTimeout(1_200);
  await right.click();
  await grader.locator('[data-grader-todo-state="filled"]').waitFor();
  // The pick folds the trap away and the card settles; then the participant scrolls down.
  await page.waitForTimeout(2_000);
  const check = page.locator('[data-card-run="check-grader"]');
  await check.scrollIntoViewIfNeeded();
  // Across the polls and the folds of the comparison's own card above: the control being aimed
  // at stays where the participant saw it (the browser keeps a scrolled view in place while a
  // tile above it shrinks; the panel's scroll position alone is not what a click lands on).
  await startWatch(page, { check: '[data-card-run="check-grader"]' });
  await page.waitForTimeout(6_000);
  assertStill("check", (await readWatch(page)).check, "Evaluate left alone for 6 s");
}

// Lab 101: Back and Next stay where they were on every slide, at three window sizes.
for (const viewport of [
  { width: 1568, height: 776 },
  { width: 1280, height: 720 },
  { width: 390, height: 844 },
]) {
  const { context, page } = await openGuided("no-preference", { viewport });
  try {
    await checkLab101(page, async () => {
      // The menu opens once the page has hydrated: press its trigger until it does.
      const item = page.locator("[data-lab101-open]");
      for (let attempt = 0; attempt < 20 && !(await item.isVisible()); attempt += 1) {
        await page.locator("[data-guide-menu]").click();
        await page.waitForTimeout(250);
      }
      await item.click();
    });
  } catch (error) {
    if (process.env.STABLE_COLLECT !== "1") throw error;
    expect(
      false,
      `Lab 101 at ${viewport.width}x${viewport.height}: ${error.message.split("\n")[0]}`,
    );
  }
  await context.close();
}

// Smooth: Customer impact's three steps and Write skill's, every frame sampled.
{
  const { context, page, host } = await openGuided("no-preference", {
    comparison: true,
    finishAfterMs: 6_000,
    gradedAfterMs: 2_000,
  });
  await startSampling(page);
  await walk(page, host, IMPACT);
  const order = await page.evaluate(() =>
    [...document.querySelectorAll("[data-card], [data-reset-control]")].map(
      (node) => node.dataset.card ?? "reset",
    ),
  );
  assert.deepEqual(
    order.filter((name) => IMPACT.includes(name) || name === "reset"),
    IMPACT,
    "Customer impact has three steps and, once the symptom is confirmed, no Reset row; the capture has no row of its own",
  );
  await page.locator("[data-do-next-run]").filter({ hasText: "Next: Write skill" }).click();
  await page.waitForFunction(() => new URL(location.href).searchParams.get("step") === "skill");
  const skill = page.locator('[data-step-panel="skill"]');
  await skill.locator('[data-card="write-skill"]:not([data-guided])').waitFor();
  assert.equal(
    await skill.locator("[data-card]:not([data-guided])").count(),
    1,
    "writing the skill shows the step card alone",
  );
  await writeSteps(page);
  await skill.locator('[data-card="check-skill"]:not([data-guided])').waitFor();
  await walk(page, host, SKILL);
  await page.locator('[data-card="write-skill"][data-guided="done"]').waitFor();
  const frames = await page.evaluate(() => window.__frames);
  const series = seriesOf(frames);
  for (const id of [...IMPACT, "write-skill", ...SKILL])
    assert.ok(series.has(id), `${id} was shown`);
  for (const [id, list] of series) {
    let shown = false;
    for (let i = 1; i < list.length; i += 1) {
      const [before, a, b, after] = [list[i - 2], list[i - 1], list[i], list[i + 1]];
      if (b.t - a.t < MAX_GAP_MS)
        for (const key of ["h", "top"]) {
          const step = Math.abs(b[key] - a[key]);
          const still = (x, y) => y.t - x.t < MAX_GAP_MS && Math.abs(y[key] - x[key]) < 0.5;
          const alone = (!before || still(before, a)) && (!after || still(b, after));
          assert.ok(
            step <= JUMP_PX && !(alone && step > SNAP_PX),
            `${id} ${key === "h" ? "height" : "position"} snapped ${Math.round(a[key])}→${Math.round(b[key])} px at ${Math.round(b.t)} ms`,
          );
        }
      assert.ok(
        !shown || b.opacity >= a.opacity - 0.05,
        `${id} blinked out after it was shown (${a.opacity.toFixed(2)}→${b.opacity.toFixed(2)} at ${Math.round(b.t)} ms)`,
      );
      if (b.opacity >= 0.99) shown = true;
      assert.ok(
        !(a.held && b.held),
        `${id} held its height for two frames before easing at ${Math.round(b.t)} ms`,
      );
    }
  }
  // The next step opens once the finished one has settled, where it stays (its button never moves
  // while it shows), and without a long empty moment: within a task, each next step appears after
  // the one before it finished folding, and within NEXT_GAP_MS of it. Opening the next task shows
  // its first step at once.
  for (const steps of [IMPACT, SKILL])
    for (let i = 0; i + 1 < steps.length; i += 1) {
      const finished = series.get(steps[i]);
      const next = series.get(steps[i + 1]);
      const final = finished.at(-1).h;
      const settled = finished.findLast((sample) => Math.abs(sample.h - final) > 0.5)?.t ?? 0;
      assert.ok(
        next[0].t >= settled - 20 && next[0].t <= settled + NEXT_GAP_MS,
        `${steps[i + 1]} appeared at ${Math.round(next[0].t)} ms; ${steps[i]} finished folding at ${Math.round(settled)} ms`,
      );
    }
  await checkEvaluatePanel(page);
  await checkRevealPointer(page);
  await context.close();
}

// Start traffic's response arrives after the status poll has already reported the run started, as
// on an event. The order's card waits for Start traffic's card to finish and fold, and its button
// holds still from the moment it first shows until it is pressed.
{
  const { context, page, host } = await openGuided("no-preference", {
    settleAfterMs: { "live-start": 3_000 },
  });
  const next = '[data-step-panel]:not([hidden]) [data-card-run="place-order"]';
  await startWatch(page, { next });
  await run(page, host, "start-traffic");
  await page.locator(next).waitFor();
  await page.waitForTimeout(1_500);
  assertStill(
    "next",
    (await readWatch(page)).next,
    "Place the order's button, with Start traffic's response after the status poll's",
  );
  await run(page, host, "place-order");
  await context.close();
}

// A run's row opened while it runs: the participant opens Start incident's live row to watch its
// stages. When the incident is in, the result and the prediction's reveal arrive inside the open
// row, in room it held, so the bar below it holds still. The fake host takes a few seconds over
// the incident, stage by stage, as a real start does.
{
  const { context, page, host } = await openGuided("no-preference", { startAfterMs: 6_000 });
  await run(page, host, "start-traffic");
  await page.locator('[data-card="place-order"]:not([data-guided])').waitFor({ timeout: 10_000 });
  await run(page, host, "place-order");
  const card = page.locator('[data-card="start-incident"]');
  await page
    .locator('[data-card="start-incident"]:not([data-guided])')
    .waitFor({ timeout: 10_000 });
  await answerCheck(card, "start-incident");
  await card.locator('[data-card-run="start-incident"]').click();
  const live = page.locator('[data-card="start-incident"][data-guided="live"]');
  await live.waitFor({ timeout: 10_000 });
  // The row says the command is running until its first progress arrives, then gives the time.
  await live.locator("[data-row-clock]").waitFor({ timeout: 10_000 });
  const line = await live.locator("[data-live-line]").innerText();
  expect(
    /^\d+:\d{2} so far, usually (?:3 to 4|2 to 4|1 to 2) min, /.test(line),
    `Start incident's live row gives its time first ("${line}")`,
  );
  // Reset the run left at the press: nothing between the steps and the bar is left to go later.
  expect(
    (await page.locator("[data-reset-control]").count()) === 0,
    "Reset the run leaves when Start incident is pressed",
  );
  await live.locator("[data-row-summary]").click();
  await live.locator("[data-reveal-room]").waitFor({ state: "attached" });
  // The stages arrive with the run's first reading and the row grows to show them; from there
  // on it is watched.
  await live.locator('[data-start-progress="running"]').waitFor({ timeout: 10_000 });
  await page.waitForTimeout(1_000);
  await startWatch(page, { next: "[data-step-panel]:not([hidden]) [data-do-next-run]" });
  await page.locator('[data-card="start-incident"][data-guided="done"]').waitFor({
    timeout: 15_000,
  });
  await card.locator("[data-learning-reveal]").waitFor();
  await page.waitForTimeout(2_500);
  assertStill(
    "next",
    (await readWatch(page)).next,
    "the bar, while Start incident finishes in its open row",
  );
  expect(
    !COMPARE.test(await card.locator("[data-row-summary]").innerText()),
    "a reveal that arrived in the open row is read: the row does not point at it",
  );
  await context.close();
}

// A Start incident that fails: Reset the run is under the steps before the press and comes back
// when the start fails, since the failure tells the participant to reset the run.
{
  const { context, page, host } = await openGuided("no-preference", {
    failOnce: ["live-inject"],
  });
  await run(page, host, "start-traffic");
  await page.locator('[data-card="place-order"]:not([data-guided])').waitFor({ timeout: 10_000 });
  await run(page, host, "place-order");
  const card = page.locator('[data-card="start-incident"]');
  await page
    .locator('[data-card="start-incident"]:not([data-guided])')
    .waitFor({ timeout: 10_000 });
  await page.locator("[data-reset-run]:enabled").waitFor({ timeout: 10_000 });
  await answerCheck(card, "start-incident");
  await card.locator('[data-card-run="start-incident"]').click();
  await page
    .locator("[data-step-panel]:not([hidden])")
    .filter({ hasText: /Reset the run, then start a new run/ })
    .waitFor({ timeout: 15_000 });
  await page.locator("[data-reset-run]:enabled").waitFor({ timeout: 10_000 });
  await context.close();
}

// Write skill while Start incident runs: the participant is picking answers when the incident is
// confirmed minutes later. The incident's notice above the steps changes then, and the answers
// under the pointer hold still.
{
  const { context, page, host } = await openGuided("no-preference", { startAfterMs: 6_000 });
  await run(page, host, "start-traffic");
  await page.locator('[data-card="place-order"]:not([data-guided])').waitFor({ timeout: 10_000 });
  await run(page, host, "place-order");
  const card = page.locator('[data-card="start-incident"]');
  await page
    .locator('[data-card="start-incident"]:not([data-guided])')
    .waitFor({ timeout: 10_000 });
  await answerCheck(card, "start-incident");
  await card.locator('[data-card-run="start-incident"]').click();
  await page.locator("[data-do-next-run]").filter({ hasText: "Next: Write skill" }).click();
  const answer = '[data-step-panel="skill"]:not([hidden]) [data-skill-fill] button';
  await page.locator(answer).first().waitFor();
  await page.locator('[data-incident-status="waiting"]').waitFor({ timeout: 10_000 });
  await page.waitForTimeout(1_000);
  await startWatch(page, { answer });
  await page.locator('[data-incident-status="waiting"]').waitFor({
    state: "detached",
    timeout: 20_000,
  });
  await page.waitForTimeout(3_000);
  assertStill(
    "answer",
    (await readWatch(page)).answer,
    "Write skill, when the incident is confirmed above its steps",
  );
  await context.close();
}

// The same, from the notice's first second, with Start incident's record arriving late as on an
// event (12 November walk: the notice grew from two lines to three and a bar, then to four at
// the capture, and two choices on Write skill were missed). The notice keeps one height from the
// moment it shows, through the record, the confirmation and the capture.
{
  const { context, page, host } = await openGuided("no-preference", {
    startAfterMs: 16_000,
    recordAfterMs: 6_000,
  });
  await run(page, host, "start-traffic");
  await page.locator('[data-card="place-order"]:not([data-guided])').waitFor({ timeout: 10_000 });
  await run(page, host, "place-order");
  const card = page.locator('[data-card="start-incident"]');
  await page
    .locator('[data-card="start-incident"]:not([data-guided])')
    .waitFor({ timeout: 10_000 });
  await answerCheck(card, "start-incident");
  await card.locator('[data-card-run="start-incident"]').click();
  await page.locator("[data-do-next-run]").filter({ hasText: "Next: Write skill" }).click();
  const answer = '[data-step-panel="skill"]:not([hidden]) [data-skill-fill] button';
  await page.locator(answer).first().waitFor();
  await page
    .locator('[data-incident-status="waiting"]')
    .filter({ hasText: "Waiting for incident verification" })
    .waitFor({ timeout: 10_000 });
  await startWatch(page, { answer });
  await page.locator('[data-incident-status="waiting"] [data-start-summary]').waitFor({
    timeout: 20_000,
  });
  await page.locator('[data-incident-status="settled"]').waitFor({ timeout: 30_000 });
  await page.waitForTimeout(2_000);
  assertStill(
    "answer",
    (await readWatch(page)).answer,
    "Write skill, from the notice's first second to the capture",
  );
  await context.close();
}

// Reduced motion: the same fold happens at once and nothing animates its height.
{
  const { context, page, host } = await openGuided("reduce");
  await run(page, host, "start-traffic");
  await page.locator('[data-card="place-order"]').waitFor({ timeout: 10_000 });
  const moving = await page.evaluate(
    () =>
      [...document.querySelectorAll(".guided-shell")].flatMap((tile) => tile.getAnimations())
        .length,
  );
  assert.equal(moving, 0, "reduced motion animates no tile");
  await context.close();
}

await browser.close();
finish();
// This page rewrites the server's `workspaceFiles` flag after it rendered, so a hydration
// mismatch (React #418) is expected here, as in test-click-through-ui.mjs; any other error fails.
const unexpected = errors.filter(
  (message) =>
    !/^(Minified React error #418\b|Hydration failed because the server rendered (HTML|text) didn't match)/.test(
      message,
    ),
);
assert.deepEqual(unexpected, [], `Page errors: ${unexpected.join("; ")}`);
console.log(
  `PASS: guided motion: Midweek's Customer impact and Write skill steps fold and unfold with no painted snap, no held ease and no blink, each next step opening after the one above settled and where it stays; Lab 101's buttons, the next control after each fold, Write skill's answers and proofs clicked quickly at the points first seen, the rubric's review box and Evaluate's worked example and Check my grader hold still; every press reaches the host with the column scrolled; Check my skill shows beside writing the skill; reduced motion folds at once with no animation.`,
);
