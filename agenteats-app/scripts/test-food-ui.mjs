// Storefront acceptance against the built app. The menu checks are read-only: adding to the
// local bag never submits an order or runs an incident. The order checks answer every
// storefront API call from labelled fixtures in their own context, so nothing reaches a backend.
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { resolve } from "node:path";
import { chromium } from "playwright";
import {
  cards,
  checkAxe,
  checkCards,
  checkConfirmation,
  checkHeaderSearch,
  checkKeyboardCheckout,
  checkNarrow,
  checkPhones,
  checkRoutes,
  checkSearch,
  checkStoreTour,
  checkTrack,
  checkTrackerReads,
  checkWorkshopSteps,
  noOverflow,
} from "./storefront-acceptance.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
const captures = resolve(process.env.AGENTEATS_UI_CAPTURES || "../.local/controller-apply/food-ui");
const catalog = JSON.parse(
  await readFile(
    new URL("../../backend/workshop_backend/storefront_catalog.json", import.meta.url),
    "utf8",
  ),
);
const report = { base, assets: [], views: [], errors: [] };
const hash = (bytes) => createHash("sha256").update(bytes).digest("hex");
await mkdir(captures, { recursive: true });
const browser = await chromium.launch({ headless: true });

/* Every food photograph arrives as AVIF, at least as wide as it renders unless the largest
   copy is already the one shown. */
async function loadedImages(page) {
  const images = page.locator('img[src^="/food/"]');
  assert.ok(await images.count(), `No food images: ${page.url()}`);
  for (const img of await images.all()) {
    if (!(await img.isVisible())) continue;
    await img.scrollIntoViewIfNeeded();
    await img.evaluate((el) => el.decode());
    const shown = await img.evaluate((el) => ({
      source: el.currentSrc,
      natural: el.naturalWidth,
      rendered: el.clientWidth * devicePixelRatio,
    }));
    assert.match(shown.source, /\/food\/[a-z-]+-\d+\.avif$/, `${page.url()} ${shown.source}`);
    assert.ok(
      shown.natural >= Math.min(shown.rendered, 1440),
      `${shown.source} is ${shown.natural} px for a ${shown.rendered} px slot`,
    );
  }
}

async function capture(page, options) {
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  await page.evaluate(
    () => new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done))),
  );
  await page.screenshot(options);
}

try {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    reducedMotion: "reduce",
  });
  const page = await context.newPage();
  page.on("pageerror", (error) => report.errors.push(error.message));
  const writes = [];
  page.on("request", (request) => {
    if (!["GET", "HEAD", "OPTIONS"].includes(request.method()))
      writes.push(`${request.method()} ${request.url()}`);
  });

  // Verify actual delivered bytes, including the vegetarian banner, independently
  // of whether the browser happens to have a previously cached menu image.
  const photos = new Set([...catalog.dishes, ...catalog.kitchens].map((item) => item.image));
  photos.add("/food/cauliflower-gochujang-hero.jpg");
  const assets = [...photos].flatMap((photo) => [
    [photo, /image\/jpeg/],
    ...[480, 800, 1440].map((width) => [photo.replace(/\.jpg$/, `-${width}.avif`), /image\/avif/]),
  ]);
  for (const [asset, type] of assets) {
    const response = await context.request.get(`${base}${asset}`);
    assert.equal(response.status(), 200, asset);
    assert.match(response.headers()["content-type"], type, asset);
    const bytes = await response.body();
    const source = await readFile(new URL(`../public${asset}`, import.meta.url));
    assert.equal(hash(bytes), hash(source), `Stale image: ${asset}`);
    assert.ok(bytes.length < 400 * 1024, asset);
    report.assets.push({ asset, bytes: bytes.length, sha256: hash(bytes) });
  }

  // Hold startup scripts, without replacing any response, to reproduce a slow
  // connection. A visible control must not silently discard an early click.
  let resumeScripts;
  const scriptsReady = new Promise((resolve) => {
    resumeScripts = resolve;
  });
  const delayScripts = async (route) => {
    if (route.request().resourceType() === "script") await scriptsReady;
    await route.continue();
  };
  await page.route("**/*", delayScripts);
  await page.goto(base, { waitUntil: "commit" });
  await page.getByRole("button", { name: "See all 15 dishes", exact: true }).waitFor();
  assert.ok(
    await page.getByRole("button", { name: "See all 15 dishes", exact: true }).isDisabled(),
  );
  assert.ok(await page.getByRole("button", { name: "Wings", exact: true }).isDisabled());
  assert.ok(await page.getByRole("textbox", { name: "Search the menu" }).isDisabled());
  resumeScripts();
  await page.waitForLoadState("load");
  await page.unroute("**/*", delayScripts);
  // The load event can precede React hydration. Verify the held controls become
  // actionable before sending keyboard input, which does not auto-wait for hydration.
  await page
    .getByRole("button", { name: "See all 15 dishes", exact: true })
    .and(page.locator(":enabled"))
    .waitFor();
  report.views.push("Menu controls wait for startup scripts on a slow connection");
  // Delivery areas are a keyboard-operable disclosure of ordinary buttons.
  // Escape and tabbing away both close it, and selection restores the trigger.
  const delivery = page.getByRole("button", { name: /^Delivery area:/ });
  await delivery.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("list", { name: "Delivery areas" }).waitFor();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Escape");
  assert.equal(await delivery.getAttribute("aria-expanded"), "false");
  assert.ok(await delivery.evaluate((el) => document.activeElement === el));
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: "Chelsea", exact: true }).click();
  assert.equal(await delivery.getAttribute("aria-label"), "Delivery area: Chelsea");
  assert.ok(await delivery.evaluate((el) => document.activeElement === el));
  await page.keyboard.press("Enter");
  await page.getByRole("textbox", { name: "Search the menu" }).focus();
  assert.equal(await delivery.getAttribute("aria-expanded"), "false");
  const skip = page.getByRole("link", { name: "Skip to main content", exact: true });
  await skip.focus();
  await page.keyboard.press("Enter");
  assert.equal(await page.evaluate(() => document.activeElement?.id), "main-content");
  report.views.push(
    "Keyboard delivery selection, Escape, focus return, tab dismissal and skip link",
  );
  await page.getByRole("button", { name: "See all 15 dishes", exact: true }).waitFor();
  await cards(
    page,
    catalog.dishes.filter((dish) => dish.featured),
  );
  await page.getByRole("button", { name: "See all 15 dishes", exact: true }).click();
  await cards(page, catalog.dishes);
  await loadedImages(page);
  await noOverflow(page);
  await capture(page, { path: resolve(captures, "all-dishes-desktop.png"), fullPage: true });
  report.views.push("Desktop: all 15 dishes, images loaded");

  for (const category of catalog.categories) {
    await page.getByRole("button", { name: category.label, exact: true }).click();
    await cards(
      page,
      catalog.dishes.filter((dish) => dish.category === category.id),
    );
  }
  await page.getByRole("button", { name: "Explore vegetarian dishes", exact: true }).click();
  await cards(
    page,
    catalog.dishes.filter((dish) => dish.dietary),
  );
  await page.getByRole("button", { name: "Show popular", exact: true }).click();
  await page.getByRole("button", { name: "See all 15 dishes", exact: true }).click();
  await cards(page, catalog.dishes);
  await page.getByRole("button", { name: "Show popular", exact: true }).click();
  await page.getByRole("textbox", { name: "Search the menu" }).fill("tofu");
  await cards(
    page,
    catalog.dishes.filter((dish) => /tofu/i.test(dish.name + dish.description)),
  );
  await page.getByRole("textbox", { name: "Search the menu" }).fill("");
  report.views.push(
    "Every cuisine, vegetarian filter, all-dishes reset, and search beyond featured picks",
  );

  // One storefront every day: an old ?shift= bookmark shows the same heading and Popular set,
  // and there is no workshop selector.
  const heroes = new Set();
  for (const search of ["", "?shift=midweek", "?shift=friday", "?shift=superbowl"]) {
    await page.goto(`${base}/${search}`);
    await page.getByRole("button", { name: "See all 15 dishes", exact: true }).waitFor();
    await cards(
      page,
      catalog.dishes.filter((dish) => dish.featured),
    );
    heroes.add(await page.getByRole("heading", { level: 1 }).innerText());
    heroes.add(await page.locator("main img").first().getAttribute("src"));
    assert.equal(await page.getByRole("navigation", { name: "Workshop labs" }).count(), 0);
    await loadedImages(page);
    await noOverflow(page);
  }
  assert.equal(heroes.size, 2, "one heading and one first picture on every day");
  report.views.push("One day-neutral home and Popular set, whatever the ?shift= bookmark");

  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({ width, height: 1000 });
    for (const dish of catalog.dishes) {
      await page.goto(`${base}/dish/${dish.id}`);
      await page.getByRole("heading", { name: dish.name, exact: true, level: 1 }).waitFor();
      await loadedImages(page);
      await noOverflow(page);
      if (
        ["smash-stack", "dumpling-steamer", "seafood-ramen", "wings-40", "carnitas"].includes(
          dish.id,
        ) &&
        width !== 320
      ) {
        await capture(page, {
          path: resolve(captures, `${dish.id}-${width}.png`),
          fullPage: true,
        });
      }
    }
    await page.goto(base);
    await page.getByRole("button", { name: "See all 15 dishes", exact: true }).click();
    await cards(page, catalog.dishes);
    await loadedImages(page);
    await noOverflow(page);
    if (width === 390)
      await capture(page, { path: resolve(captures, "all-dishes-mobile.png"), fullPage: true });
    report.views.push(`All 15 dish pages and full menu at ${width}px`);
  }

  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto(`${base}/kitchens`);
  await page.getByRole("heading", { name: "Kitchens", exact: true }).waitFor();
  await loadedImages(page);
  await noOverflow(page);
  await capture(page, { path: resolve(captures, "kitchens-desktop.png"), fullPage: true });
  for (const kitchen of catalog.kitchens) {
    await page.goto(`${base}/kitchens/${kitchen.id}`);
    await page.getByRole("heading", { name: kitchen.name, exact: true, level: 1 }).waitFor();
    await loadedImages(page);
    await noOverflow(page);
  }
  report.views.push("All eight kitchens and their dish photos");

  await page.goto(base);
  await page.getByRole("button", { name: "See all 15 dishes", exact: true }).click();
  await cards(page, catalog.dishes);
  await page.getByRole("link", { name: "Smash stack", exact: true }).first().click();
  await page.getByRole("button", { name: "Add to bag", exact: true }).click();
  await page.getByRole("link", { name: "Bag, 1 item", exact: true }).click();
  await page.getByRole("heading", { name: "Your bag", exact: true }).waitFor();
  await loadedImages(page);
  await noOverflow(page);
  report.views.push("Dish-to-bag navigation and thumbnail; no order submitted");
  // An empty address is an instruction, not a warning: it reads in the secondary ink.
  await page.getByRole("textbox", { name: "Delivery area", exact: true }).fill("");
  const hint = page.getByText("Enter a delivery area to place your order.", { exact: true });
  await hint.waitFor();
  const tokenColour = (token) =>
    page.evaluate((name) => {
      const probe = document.createElement("span");
      probe.style.color = `var(${name})`;
      document.body.append(probe);
      const colour = getComputedStyle(probe).color;
      probe.remove();
      return colour;
    }, token);
  assert.equal(
    await hint.evaluate((node) => getComputedStyle(node).color),
    await tokenColour("--color-ink-2"),
  );
  report.views.push("Empty delivery area shows its instruction in ink, not a warning");
  assert.deepEqual(writes, [], "Read-only menu acceptance must not submit network writes");
  const description = await page.locator('meta[name="description"]').getAttribute("content");
  assert.doesNotMatch(description, /lab|workshop|incident|skill/i);
  await context.close();

  for (const check of [
    () => checkRoutes(browser, base),
    () => checkConfirmation(browser, base),
    () => checkTrack(browser, base),
    () => checkTrackerReads(browser, base),
    () => checkKeyboardCheckout(browser, base),
    () => checkSearch(browser, base, catalog),
    () => checkHeaderSearch(browser, base),
    () => checkWorkshopSteps(browser, base),
    () => checkStoreTour(browser, base),
    () => checkPhones(browser, base),
    () => checkNarrow(browser, base),
    () => checkCards(browser, base, loadedImages),
    () => checkAxe(browser, base),
  ])
    report.views.push(await check());

  assert.deepEqual(report.errors, [], "Browser errors");
  report.status = "PASS";
} catch (error) {
  report.status = "FAIL";
  report.failure = String(error.stack || error);
  throw error;
} finally {
  await writeFile(resolve(captures, "verification.json"), `${JSON.stringify(report, null, 2)}\n`);
  await browser.close();
  console.log(JSON.stringify(report, null, 2));
}
