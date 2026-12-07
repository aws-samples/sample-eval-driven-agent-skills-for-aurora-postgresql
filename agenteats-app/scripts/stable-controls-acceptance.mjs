// Shared browser checks that no clickable control moves under the participant's pointer. A real
// participant clicks where a control was a moment ago; when content appears, collapses or reflows
// just before or after that click, the click lands on something else. Two kinds of check:
//
//  - `startWatch` / `readWatch` / `assertStill` follow a control's box in every painted frame, in
//    viewport coordinates (a scroll counts as a move, since the pointer does not scroll), and fail
//    when it drifts more than STILL_PX once it is fully visible.
//  - `clickAt` presses a point taken from an earlier snapshot, as a participant's second click
//    does, so a reflow after the first click makes the second one miss.
import assert from "node:assert/strict";

/** How far a control may drift, in pixels. A button is at least 44 px tall. */
export const STILL_PX = 4;

/** Every failure, when `STABLE_COLLECT=1` asks for all of them instead of the first: a way to
 * read how far a build is from holding still. A normal run throws at the first. */
const collected = [];
export function expect(condition, message) {
  if (condition) return;
  if (process.env.STABLE_COLLECT === "1") {
    collected.push(message);
    console.log(`MOVED: ${message}`);
  } else assert.fail(message);
}
/** Fails a collecting run at its end, with every failure. */
export function finish() {
  assert.equal(
    collected.length,
    0,
    `${collected.length} control(s) moved:\n${collected.join("\n")}`,
  );
}

/** Samples the box of each named selector in every painted frame until `readWatch`. A frame
 * counts once the control and everything above it is at least 10% opaque: from then on a
 * participant can see it, and aim at it. */
export function startWatch(page, targets) {
  return page.evaluate((targets) => {
    window.__watch = { samples: Object.fromEntries(Object.keys(targets).map((n) => [n, []])) };
    const t0 = performance.now();
    const tick = () => {
      for (const [name, selector] of Object.entries(targets)) {
        const node = document.querySelector(selector);
        if (!node) continue;
        const box = node.getBoundingClientRect();
        if (box.width === 0 || box.height === 0) continue;
        let opacity = 1;
        for (let up = node; up && up !== document.body; up = up.parentElement)
          opacity *= Number(getComputedStyle(up).opacity);
        if (opacity < 0.1) continue;
        window.__watch.samples[name].push({
          t: Math.round(performance.now() - t0),
          top: box.top,
          left: box.left,
        });
      }
      window.__watch.frame = requestAnimationFrame(tick);
    };
    window.__watch.frame = requestAnimationFrame(tick);
  }, targets);
}

/** Stops sampling and returns each target's samples. */
export function readWatch(page) {
  return page.evaluate(() => {
    cancelAnimationFrame(window.__watch.frame);
    return window.__watch.samples;
  });
}

/** The most a sampled control strayed from where it first showed, fully opaque. */
export function drift(samples) {
  if (samples.length === 0) return { seen: false, max: 0, from: 0, at: 0 };
  const [first] = samples;
  let max = 0;
  let at = first.t;
  for (const sample of samples) {
    const away = Math.max(Math.abs(sample.top - first.top), Math.abs(sample.left - first.left));
    if (away > max) {
      max = away;
      at = sample.t;
    }
  }
  return { seen: true, max, from: first.top, at };
}

/** Fails when the named control was never shown or drifted more than STILL_PX. */
export function assertStill(name, samples, what) {
  const result = drift(samples ?? []);
  expect(result.seen, `${what}: ${name} was never shown`);
  expect(
    result.max <= STILL_PX,
    `${what}: ${name} moved ${result.max.toFixed(1)} px (from ${result.from.toFixed(0)}) ` +
      `${result.at} ms in, over ${STILL_PX} px`,
  );
}

/** Runs `check` with a window tall enough to show a whole card, then puts the window back: a
 * point aimed at below the fold cannot be clicked, which says nothing about the page. */
export async function inTallWindow(page, check) {
  const size = page.viewportSize();
  await page.setViewportSize({ width: size.width, height: 1400 });
  await page.waitForTimeout(300);
  try {
    return await check();
  } finally {
    await page.setViewportSize(size);
    await page.waitForTimeout(300);
  }
}

/** `assertStill` for a control that may never show, such as a bar the page moves past by itself:
 * when it showed, it held still. */
export function assertStillIfShown(name, samples, what) {
  if ((samples ?? []).length > 0) assertStill(name, samples, what);
}

/** A locator's centre, from its box now. */
export async function centreOf(locator) {
  const box = await locator.boundingBox();
  assert.ok(box, "the control has a box to aim at");
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

/** Presses a point taken earlier, the way a participant's next click lands where a control was. */
export async function clickAt(page, point) {
  await page.mouse.click(point.x, point.y);
}

/** Every box of a locator's matches, in document order. */
export async function boxesOf(locator) {
  const nodes = await locator.all();
  return Promise.all(nodes.map((node) => node.boundingBox()));
}

/** Fails when two lists of boxes differ by more than STILL_PX in any place. */
export function assertSameBoxes(before, after, what) {
  assert.equal(after.length, before.length, `${what}: the same controls are there`);
  before.forEach((box, at) => {
    for (const key of ["x", "y", "width", "height"])
      expect(
        Math.abs(box[key] - after[at][key]) <= STILL_PX,
        `${what}: control ${at} ${key} went ${Math.round(box[key])} -> ${Math.round(after[at][key])}`,
      );
  });
}

/** Lab 101: Back and Next sit in one place on every slide, and a second click in place never
 * lands on another control. `open` shows the dialog. */
export async function checkLab101(page, open) {
  await open();
  const dialog = page.locator('[data-guide-modal="lab101"]');
  await dialog.waitFor();
  await page.waitForTimeout(400);
  const next = dialog.locator("[data-lab101-next]");
  const back = dialog.getByRole("button", { name: "Back", exact: true });
  const dialogBox = await dialog.boundingBox();
  const nextBox = await next.boundingBox();
  assert.ok(nextBox, "Next is shown on the first slide");
  const slides = 5;
  for (let slide = 1; slide < slides; slide += 1) {
    const pressed = await centreOf(next);
    await clickAt(page, pressed);
    await page.waitForTimeout(150);
    assert.equal(
      await dialog.locator("[data-lab101-slide]").getAttribute("data-lab101-slide"),
      String(slide + 1),
      "a click moves one slide on",
    );
    assertSameBoxes([dialogBox], [await dialog.boundingBox()], `slide ${slide + 1}: dialog`);
    if (slide + 1 < slides)
      assertSameBoxes([nextBox], [await next.boundingBox()], `Next on slide ${slide + 1}`);
  }
  const start = dialog.locator("[data-lab101-start]");
  assertSameBoxes([nextBox], [await start.boundingBox()], "Start the lab takes Next's place");
  const backBox = await back.boundingBox();
  for (let slide = slides; slide > 1; slide -= 1) {
    assertSameBoxes([backBox], [await back.boundingBox()], `Back on slide ${slide}`);
    await clickAt(page, await centreOf(back));
    await page.waitForTimeout(150);
    assert.equal(
      await dialog.locator("[data-lab101-slide]").getAttribute("data-lab101-slide"),
      String(slide - 1),
      "Back moves one slide back",
    );
  }
}
