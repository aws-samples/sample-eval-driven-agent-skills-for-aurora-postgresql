// The storefront's behaviour in a real browser, answered by labelled fixtures: nothing here
// reaches a backend. `test-food-ui.mjs` runs these checks against the built app.
import assert from "node:assert/strict";
import AxeBuilder from "@axe-core/playwright";

/* Labelled fixtures: the storefront API as a backend with one placed order would answer it. */
export const FIXTURE_ORDER = {
  id: "AE-000042",
  placed_at: new Date(Date.now() - 4 * 60_000).toISOString(),
  address: "Long Island City",
  promo_code: null,
  lead_dish_id: "smash-stack",
  lines: [{ dish_id: "smash-stack", qty: 2, unit_price: 14, line_total: 28 }],
  subtotal: 28,
  discount: 0,
  total: 28,
};
const stageAt = (minutes) =>
  new Date(Date.now() + minutes * 60_000).toISOString().replace("T", " ").replace("Z", "+00:00");
export const FIXTURE_TRACKER = {
  order_reference: FIXTURE_ORDER.id,
  customer: "Fixture customer",
  endpoint: "reader",
  staleness_observable: true,
  endpoint_note: null,
  status_id: 3,
  state: "cooking",
  noted_at: null,
  writer_status_id: 3,
  writer_state: "cooking",
  behind_by: 0,
  writer_error: null,
  cohort_order_id: null,
  stages: ["checkout", "confirmed", "cooking", "courier", "delivered"].map((state, index) => ({
    stage: index + 1,
    state,
    noted_at: stageAt(index * 4 - 8),
    reached: index < 3,
  })),
  current_state: "cooking",
  order: FIXTURE_ORDER,
};
const FIXTURE_CHECKOUT = {
  succeeded: true,
  database_ms: 212,
  transport: "fixture",
  with_promo: false,
  promo_code: null,
  customer: null,
  order_reference: FIXTURE_ORDER.id,
  description: null,
  stages: [],
  slowest_stage: "read-order",
  failed_stage: null,
  error: null,
  sequence: 1,
  captured_baseline: true,
  order: FIXTURE_ORDER,
};
const BAG = (lines) =>
  JSON.stringify({
    state: {
      lines,
      address: "Lower East Side",
      promo: null,
      newOrderDraft: false,
      checkoutAttempt: null,
    },
    version: 0,
  });

export const STOREFRONT = [
  ["/", /^AgentEats · /],
  ["/cart", "Your bag · AgentEats"],
  ["/track", "Your order · AgentEats"],
  ["/offers", "Offers · AgentEats"],
  ["/kitchens", "Kitchens · AgentEats"],
  ["/kitchens/red-hook", "Red Hook Wings · AgentEats"],
  ["/dish/wings-40", "Game Day pan · AgentEats"],
];
const WORKSHOP_COPY =
  /Workshop labs|For this shift|How it works|Continue to Wednesday|Your workshop starts here|Open Lab 0|investigation|Checkout measurement|baseline captured|Incident Lab reads|live workshop backend|participant/i;
const STRIP = 'aside[aria-label="Workshop"]';
const STEP_TEXT = [
  "Use Maya's prepared order",
  "Place your order, then return to the Incident Lab",
];

/** A context whose storefront calls are answered by the fixtures. `latest` is "order", "empty",
 *  "unavailable" or "slow" (an order that arrives after `release()`). `bag` fills the bag;
 *  `storage: "throws"` makes every localStorage call throw. */
export async function fixtureContext(browser, options) {
  const { latest, width = 1440, theme = "light", bag = null, storage = "works" } = options;
  const context = await browser.newContext({
    viewport: { width, height: width >= 1024 ? 900 : 844 },
    colorScheme: theme,
    reducedMotion: "reduce",
  });
  await context.addInitScript(
    ({ choice, lines, refuse }) => {
      if (lines) sessionStorage.setItem("agenteats-bag", lines);
      if (!refuse) {
        localStorage.setItem("agenteats-theme", choice);
        return;
      }
      for (const method of ["getItem", "setItem", "removeItem"]) {
        const original = Storage.prototype[method];
        Storage.prototype[method] = function (...args) {
          if (this === window.localStorage) throw new DOMException("denied", "SecurityError");
          return original.apply(this, args);
        };
      }
    },
    { choice: theme, lines: bag ? BAG(bag) : null, refuse: storage === "throws" },
  );
  let release = () => {};
  const held = new Promise((resolve) => (release = resolve));
  await context.route("**/api/workshop/**", async (route) => {
    const url = route.request().url();
    if (url.endsWith("/storefront/orders/latest")) {
      if (latest === "slow") await held;
      if (latest === "order" || latest === "slow") return route.fulfill({ json: FIXTURE_ORDER });
      if (latest === "empty") return route.fulfill({ status: 404, json: { error: "No order." } });
      return route.fulfill({
        status: 503,
        json: { error: "The workshop service is unavailable." },
      });
    }
    if (url.includes("/tracker")) return route.fulfill({ json: FIXTURE_TRACKER });
    if (url.endsWith("/storefront/checkout")) return route.fulfill({ json: FIXTURE_CHECKOUT });
    return route.fulfill({ status: 503, json: { error: "Fixture: unavailable." } });
  });
  context.release = () => release();
  return context;
}

export async function noOverflow(page) {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  assert.ok(overflow <= 1, `${page.url()} scrolls sideways by ${overflow} px`);
}

export async function cards(page, expected) {
  await page.waitForFunction(
    (ids) => {
      const actual = [...document.querySelectorAll("#favorites article > a")]
        .map((el) => el.getAttribute("href").split("/").pop())
        .sort();
      return JSON.stringify(actual) === JSON.stringify(ids);
    },
    expected.map((d) => d.id).sort(),
  );
}

/** Quiet header navigation, plus a direct lab handoff beside the cart and tracker while the
 *  workshop strip, which carries the same link, is hidden. */
export async function customerOnly(page) {
  // One snapshot: the tracker polls, so its handoff can appear between two separate counts.
  const [handoffCount, labLinks, preparedLinks, returnLinks, stripShown, noticeLinks] =
    await page.evaluate(() => [
      document.querySelectorAll('[data-workshop-handoff] a[href="/lab/midweek?step=impact"]')
        .length,
      document.querySelectorAll('a[href^="/lab"]').length,
      document.querySelectorAll('[data-workshop-strip] a[href^="/lab"]').length,
      [...document.querySelectorAll("a[data-return-to-lab]")]
        .filter((link) => !link.closest("[data-workshop-strip]"))
        .map((link) => ({ href: link.getAttribute("href"), text: link.textContent.trim() })),
      document.querySelector("[data-workshop-strip]") !== null,
      document.querySelectorAll("a[data-order-notice-lab]").length,
    ]);
  assert.ok(handoffCount <= 1);
  if (handoffCount) assert.equal(new URL(page.url()).pathname, "/track");
  const directHandoff = !stripShown && ["/cart", "/track"].includes(new URL(page.url()).pathname);
  assert.equal(returnLinks.length, directHandoff ? 1 : 0, `${page.url()}: direct lab handoff`);
  for (const link of returnLinks) {
    assert.match(link.href, /^\/lab(?:\/(?:midweek|friday|superbowl))?$/);
    assert.equal(link.text, "Open Incident Lab", "the lab has not been visited in a fresh context");
  }
  assert.equal(
    labLinks,
    1 + handoffCount + preparedLinks + returnLinks.length + noticeLinks,
    `${page.url()}: lab links`,
  );
  const link = page.locator("header").getByRole("link", { name: "Incident Lab", exact: true });
  assert.ok(await link.isVisible(), `${page.url()}: Incident Lab is not visible in the header`);
  const look = await link.evaluate((el) => {
    const row = el.parentElement;
    const inner =
      row.getBoundingClientRect().right - parseFloat(getComputedStyle(row).paddingRight);
    return {
      background: getComputedStyle(el).backgroundColor,
      right: Math.round(inner - el.getBoundingClientRect().right),
      text: el.innerText,
      last: el === [...el.closest("header").querySelectorAll("a, button")].at(-1),
    };
  });
  assert.equal(look.background, "rgba(0, 0, 0, 0)", "the Incident Lab link has no fill");
  assert.equal(look.text, "Incident Lab");
  assert.ok(look.last && look.right === 0, `Incident Lab ends ${look.right} px from the edge`);
  const shop = await page.evaluate(
    (strip) =>
      [...document.body.children]
        .flatMap((child) => [...child.children])
        .filter((element) => !element.matches(strip))
        .map((element) => element.innerText)
        .join("\n"),
    STRIP,
  );
  assert.doesNotMatch(shop, WORKSHOP_COPY, `${page.url()} shows workshop copy`);
  assert.equal(
    await page.locator(`${STRIP} a`).count(),
    preparedLinks,
    "the strip's only link is the way to the lab",
  );
}

/** Every visible target in the header, the workshop steps, the menu, the order band, the bag,
 *  the tracker and the footer is 44 px or more. */
export async function touchTargets(page) {
  const small = await page.evaluate(() =>
    [
      ...document.querySelectorAll(
        [
          "header a, header button, header input",
          'aside[aria-label="Workshop"] button, aside[aria-label="Workshop"] a',
          '[aria-label="Your order"] a',
          "a[data-return-to-lab]",
          "#favorites button, #craving button",
          'aside[aria-label="Checkout"] button, aside[aria-label="Checkout"] input',
          "main li button",
          "footer a, footer button",
        ].join(", "),
      ),
    ]
      .filter((el) => el.offsetParent !== null && !el.closest(".sr-only"))
      .map((el) => ({ el, box: el.getBoundingClientRect() }))
      .filter(({ box }) => box.height < 44 || (box.width < 44 && box.width > 0))
      .map(
        ({ el, box }) =>
          `${el.innerText || el.getAttribute("aria-label")} ${box.width}x${box.height}`,
      ),
  );
  assert.deepEqual(small, [], `${page.url()}: targets under 44 px`);
}

/** Tab (or Shift+Tab) until `match` holds for the focused element, checking that every stop on
 *  the way shows a focus ring. */
export async function tabTo(page, match, { back = false, limit = 120 } = {}) {
  for (let step = 0; step < limit; step += 1) {
    await page.keyboard.press(back ? "Shift+Tab" : "Tab");
    const focused = await page.evaluate(() => {
      const el = document.activeElement;
      /* A search field's ring is drawn on its pill. */
      const ringed = el.matches('[role="search"] input') ? el.closest("form") : el;
      const style = getComputedStyle(ringed);
      return {
        name: el.getAttribute("aria-label") || el.innerText?.trim() || el.tagName,
        ring: style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2,
      };
    });
    assert.ok(focused.ring, `No visible focus on ${focused.name}`);
    if (match(focused.name)) return focused.name;
  }
  throw new Error(`Keyboard never reached the target from ${page.url()}`);
}

/** axe; fails on any serious or critical finding, colour contrast included. */
export async function axeClean(page, label) {
  const result = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"])
    .analyze();
  const found = result.violations
    .map((violation) => ({
      id: violation.id,
      impact: violation.impact,
      nodes: violation.nodes,
    }))
    .filter((violation) => violation.nodes.length > 0);
  const blocking = found
    .filter((v) => v.nodes.length > 0 && ["serious", "critical"].includes(v.impact))
    .map((v) => `${v.id}: ${v.nodes.map((node) => node.target.join(" ")).join(" | ")}`);
  assert.deepEqual(blocking, [], `${label}: axe`);
  return { other: found.reduce((sum, v) => sum + v.nodes.length, 0) };
}

async function open(browser, base, path, options) {
  const context = await fixtureContext(browser, options);
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(`${base}${path}`);
  await page.getByRole("heading", { level: 1 }).first().waitFor();
  return { context, page, errors };
}

/** Titles, the order band and lab navigation without engineering copy on storefront routes. */
export async function checkRoutes(browser, base) {
  for (const [path, title] of STOREFRONT) {
    const { context, page, errors } = await open(browser, base, path, { latest: "order" });
    if (path !== "/cart" && path !== "/track") {
      const band = page.getByRole("region", { name: "Your order", exact: true });
      assert.match(await band.innerText(), new RegExp(`Your order ${FIXTURE_ORDER.id}`));
      const track = band.getByRole("link", { name: "Track this order", exact: true });
      assert.equal(await track.getAttribute("href"), "/track");
    }
    if (typeof title === "string") assert.equal(await page.title(), title);
    else assert.match(await page.title(), title);
    await customerOnly(page);
    assert.deepEqual(errors, [], path);
    await context.close();
  }
  return "Every storefront route: its own title, quiet lab navigation and direct cart/tracker handoff";
}

/** The confirmation is announced, takes focus and the tab's title, and offers only the
 *  customer's next step. */
export async function checkConfirmation(browser, base) {
  const { context, page } = await open(browser, base, "/cart", {
    latest: "empty",
    bag: [{ dishId: "smash-stack", qty: 1 }],
  });
  const status = page.locator('main [role="status"]').first();
  assert.equal(await status.innerText(), "");
  await page.getByRole("button", { name: "Place order", exact: true }).click();
  const heading = page.getByRole("heading", { name: "Order confirmed", level: 1 });
  await heading.waitFor();
  assert.ok(await heading.evaluate((el) => document.activeElement === el), "focus on heading");
  assert.match(await status.innerText(), /Order confirmed\. Your order number is AE-000042\./);
  assert.equal(await page.title(), "Order confirmed · AgentEats");
  await page.getByText(FIXTURE_ORDER.id, { exact: true }).waitFor();
  await customerOnly(page);
  await axeClean(page, "confirmation");
  await page.getByRole("link", { name: "Track this order", exact: true }).click();
  await page.getByRole("heading", { name: "Your order", level: 1 }).waitFor();
  assert.equal(await page.title(), "Your order · AgentEats");
  await context.close();
  return "Order confirmed: announced, focused, titled, Track this order and Incident Lab available";
}

/** /track: loading, the order with its live stage, an empty state with lab navigation, honest
 *  failure; the tracker shows the customer's stages and none of the replica evidence, and only
 *  /track reads the tracker. */
export async function checkTrack(browser, base) {
  const slow = await fixtureContext(browser, { latest: "slow" });
  const waiting = await slow.newPage();
  await waiting.goto(`${base}/track`);
  await waiting.getByText("Looking for your latest order…", { exact: true }).waitFor();
  slow.release();
  await waiting.getByRole("heading", { name: "Preparing your order" }).waitFor();
  await slow.close();
  for (const [latest, expect] of [
    ["order", "Preparing your order"],
    ["empty", "No orders yet"],
    ["unavailable", "We couldn’t load your order"],
  ]) {
    const { context, page } = await open(browser, base, "/track", { latest });
    await page.getByRole("heading", { name: expect }).waitFor();
    await customerOnly(page);
    const main = page.locator("main");
    if (latest === "order") await checkTracker(page);
    if (latest === "empty") {
      assert.equal(await main.getByText("No orders yet").count(), 1);
      assert.deepEqual(await main.getByRole("link").allInnerTexts(), ["Browse the menu"]);
      assert.equal(await main.getByRole("button").count(), 0);
    }
    if (latest === "unavailable") {
      assert.deepEqual(await main.getByRole("button").allInnerTexts(), ["Try again"]);
      assert.doesNotMatch(await main.innerText(), /service|backend|relay/i);
    }
    await context.close();
  }
  return "Track: loading, live stage, empty and unavailable states, with Incident Lab navigation";
}

async function checkTracker(page) {
  const progress = page.getByRole("list", { name: "Order progress" });
  const labels = await progress.locator("li > p:first-of-type").allInnerTexts();
  assert.deepEqual(labels, ["Placed", "Confirmed", "Preparing", "On the way", "Delivered"]);
  const current = progress.locator('li[aria-current="step"]');
  assert.match(await current.innerText(), /Preparing/);
  assert.equal(
    await current.locator("div").evaluate((bar) => bar.classList.contains("ae-stage-live")),
    true,
    "the current stage moves while the order is in progress",
  );
  assert.equal(
    await current.locator("div").evaluate((bar) => getComputedStyle(bar, "::after").animationName),
    "none",
    "reduced motion stops the sweep",
  );
  assert.doesNotMatch(
    await page.locator("main").innerText(),
    /reader|writer|replica|behind|status_id|cohort/i,
  );
}

/** Only the tracker page reads the tracker: the band and the other pages never do. */
export async function checkTrackerReads(browser, base) {
  const context = await fixtureContext(browser, { latest: "order" });
  const page = await context.newPage();
  const reads = [];
  page.on("request", (request) => {
    if (request.url().includes("/tracker")) reads.push(new URL(page.url()).pathname);
  });
  for (const path of ["/", "/dish/wings-40", "/offers", "/kitchens", "/cart"]) {
    await page.goto(`${base}${path}`);
    await page.getByRole("heading", { level: 1 }).first().waitFor();
    await page.waitForTimeout(300);
  }
  assert.deepEqual(reads, [], "a page other than /track read the tracker");
  await context.close();
  return "Only /track reads the tracker; the order band states only the order record";
}

/** Keyboard only, from the menu to a confirmed order, with a visible ring on every stop. Focus
 *  follows Add to the stepper and back. */
export async function checkKeyboardCheckout(browser, base) {
  const { context, page } = await open(browser, base, "/", { latest: "empty" });
  await page.waitForFunction(() => !document.querySelector("fieldset[disabled]"));
  await tabTo(page, (name) => name === "Add Smash stack to your bag");
  await page.keyboard.press("Enter");
  const focused = () => page.evaluate(() => document.activeElement.getAttribute("aria-label"));
  assert.equal(await focused(), "Increase Smash stack quantity");
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Enter");
  assert.equal(await focused(), "Add Smash stack to your bag");
  await page.keyboard.press("Enter");
  await tabTo(page, (name) => name === "Bag, 1 item", { back: true });
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { name: "Your bag", level: 1 }).waitFor();
  await tabTo(page, (name) => name === "Place order");
  await page.keyboard.press("Enter");
  await page.getByRole("heading", { name: "Order confirmed", level: 1 }).waitFor();
  await tabTo(page, (name) => name === "Track this order");
  await context.close();
  return "Keyboard-only checkout with visible focus; focus follows Add and the stepper";
}

/** Wait until the polite status in `scope` says `text`. */
async function said(page, scope, text) {
  await page.waitForFunction(
    ([selector, want]) =>
      document.querySelector(`${selector} [role="status"]`)?.textContent === want,
    [scope, text],
  );
}

/** The results status waits for typing to pause for half a second, then speaks once; Enter
 *  speaks at once. Never one announcement per keystroke. */
async function checkAnnouncements(page, hero) {
  await page.evaluate(() => {
    const status = document.querySelector('#favorites [role="status"]');
    window.spoken = [];
    window.lastKey = 0;
    document.addEventListener("keydown", () => (window.lastKey = performance.now()), true);
    new MutationObserver(() =>
      window.spoken.push({
        text: status.textContent,
        afterKey: performance.now() - window.lastKey,
      }),
    ).observe(status, { childList: true, characterData: true, subtree: true });
  });
  const heard = () => page.evaluate(() => window.spoken);
  await hero.click();
  await page.keyboard.type("ramen", { delay: 120 });
  await page.waitForFunction(() => window.spoken.length > 0);
  await page.waitForFunction(() => performance.now() - window.lastKey > 1200);
  const typing = await heard();
  assert.deepEqual(
    typing.map((entry) => entry.text),
    ["2 dishes for “ramen”"],
    "one announcement once typing pauses",
  );
  assert.ok(typing[0].afterKey >= 450, `spoke ${Math.round(typing[0].afterKey)} ms after a key`);
  await page.keyboard.press("Escape");
  await said(page, "#favorites", "");
  await page.evaluate(() => (window.spoken = []));
  await page.keyboard.type("tofu", { delay: 120 });
  await page.keyboard.press("Enter");
  await said(page, "#favorites", "2 dishes for “tofu”");
  const submitted = await heard();
  assert.deepEqual(
    submitted.map((entry) => entry.text),
    ["2 dishes for “tofu”"],
  );
  assert.ok(
    submitted[0].afterKey < 250,
    `Enter spoke after ${Math.round(submitted[0].afterKey)} ms`,
  );
  await page.keyboard.press("Escape");
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
}

/** The home page's search: plurals, categories and cuisines, the results heading, a polite
 *  count after a pause, the empty state said once, a single letter as no search, Enter and
 *  Escape, and one search on screen at a time. */
export async function checkSearch(browser, base, catalog) {
  const { context, page } = await open(browser, base, "/", { latest: "empty" });
  const hero = page.getByRole("textbox", { name: "Search the menu" });
  await page.waitForFunction(() => !document.querySelector("#craving input[disabled]"));
  assert.equal(await page.getByRole("textbox", { name: "Search dishes" }).count(), 0);
  const heading = page.locator("#menu-heading");
  await checkAnnouncements(page, hero);
  for (const [query, ids] of [
    ["burgers", ["mushroom-smash", "smash-stack"]],
    ["burger", ["mushroom-smash", "smash-stack"]],
    ["pizzas", ["burrata-pizza", "nonna-pie"]],
    ["tomatoes", ["burrata-pizza", "roast-salmon"]],
    ["Korean", ["seafood-ramen", "tofu-noodles"]],
    ["mexican", ["carnitas", "eggplant-tacos"]],
  ]) {
    await hero.fill(query);
    await cards(
      page,
      ids.map((id) => ({ id })),
    );
    const expected = `${ids.length} dishes for “${query}”`;
    assert.equal(await heading.innerText(), expected);
    await said(page, "#favorites", expected);
  }
  await hero.fill("a");
  await cards(
    page,
    catalog.dishes.filter((dish) => dish.featured),
  );
  assert.equal(await heading.innerText(), "Popular near you", "one letter is not a search");
  await said(page, "#favorites", "");
  await hero.fill("sushi");
  await page.getByRole("heading", { name: "Nothing for “sushi” yet.", exact: true }).waitFor();
  const shown = await page.locator("#favorites").evaluate((section) => {
    const copy = section.cloneNode(true);
    copy.querySelectorAll(".sr-only").forEach((node) => node.remove());
    return copy.textContent;
  });
  assert.equal(shown.split("Nothing for").length, 2, "the empty state is said once");
  assert.doesNotMatch(shown, /\d+ dishes? for/, "no count above the empty state");
  assert.match(shown, /Try wings, ramen or vegan\./);
  await said(page, "#favorites", "Nothing for “sushi” yet. Try wings, ramen or vegan.");
  await page.locator("#favorites").getByRole("button", { name: "ramen", exact: true }).click();
  await cards(page, [{ id: "seafood-ramen" }, { id: "tofu-noodles" }]);
  assert.equal(await heading.innerText(), "2 dishes for “ramen”");
  await hero.press("Enter");
  await page.waitForFunction(() => {
    const box = document.getElementById("favorites").getBoundingClientRect();
    return box.top < innerHeight / 2 && box.bottom > 0;
  });
  const onScreen = () =>
    page.evaluate(
      () =>
        [...document.querySelectorAll('[role="search"] input')].filter((input) => {
          const box = input.getBoundingClientRect();
          return input.offsetParent !== null && box.bottom > 0 && box.top < innerHeight;
        }).length,
    );
  await page.getByRole("textbox", { name: "Search dishes" }).waitFor();
  assert.equal(await onScreen(), 1, "one search on screen after scrolling to the results");
  await page.evaluate(() => window.scrollTo({ top: 0, behavior: "instant" }));
  await page.getByRole("textbox", { name: "Search dishes" }).waitFor({ state: "detached" });
  assert.equal(await onScreen(), 1, "one search on screen at the top");
  await hero.focus();
  await page.keyboard.press("Escape");
  assert.equal(await hero.inputValue(), "");
  assert.equal(await heading.innerText(), "Popular near you");
  await said(page, "#favorites", "");
  await page.getByRole("button", { name: "Burgers", exact: true }).click();
  await cards(
    page,
    catalog.dishes.filter((dish) => dish.category === "burgers"),
  );
  assert.equal(await heading.innerText(), "Burgers");
  await page.getByRole("button", { name: "Show popular", exact: true }).click();
  assert.equal(await heading.innerText(), "Popular near you");
  await context.close();
  return "Search: word starts, plurals, a letter is no search, count after a pause or at Enter, empty state said once, Escape, one search on screen";
}

/** Open the header's field on a page other than home: behind its icon below 640 px. */
async function openHeaderSearch(page, width) {
  await page.waitForFunction(() => !document.querySelector("header input[disabled]"));
  const field = page.getByRole("textbox", { name: "Search dishes" });
  if (width < 640) {
    assert.equal(await field.isVisible(), false, "search waits behind its icon");
    await page.getByRole("button", { name: "Search", exact: true }).click();
  } else {
    await field.click();
  }
  return field;
}

/** The header's search on another page keeps every keystroke, drops down what it finds as the
 *  customer types, opens a dish from the list, and on Enter shows every result on the home page
 *  with the field still focused (I-3, R2-M5). At 390 px it opens behind its icon. */
export async function checkHeaderSearch(browser, base) {
  for (const width of [1440, 390]) {
    const { context, page } = await open(browser, base, "/kitchens", { latest: "empty", width });
    const matches = page.locator("header").getByRole("list", { name: "Matching dishes" });
    const field = await openHeaderSearch(page, width);
    await page.keyboard.type("a");
    assert.equal(await matches.count(), 0, "one letter lists nothing");
    await page.keyboard.press("Backspace");
    await page.keyboard.type("ramen", { delay: 40 });
    assert.equal(await field.inputValue(), "ramen");
    assert.equal(new URL(page.url()).pathname, "/kitchens", "typing does not navigate");
    assert.ok(await field.evaluate((el) => document.activeElement === el), "focus kept");
    assert.deepEqual(
      (await matches.getByRole("link").allInnerTexts()).map((text) => text.replace(/\s+/g, " ")),
      ["Seafood ramen Haneul", "Chili-crisp tofu noodles Haneul"],
    );
    await page
      .locator("header")
      .getByRole("button", { name: "Show 2 dishes for “ramen”", exact: true })
      .waitFor();
    await said(page, "header", "2 dishes for “ramen”");
    await noOverflow(page);
    await touchTargets(page);
    await page.keyboard.press("Tab");
    assert.ok(await matches.evaluate((list) => list.contains(document.activeElement)));
    await page.keyboard.press("Escape");
    assert.ok(await field.evaluate((el) => document.activeElement === el), "Escape returns");
    await page.keyboard.press("Enter");
    await page.waitForURL((url) => url.pathname === "/");
    await cards(page, [{ id: "seafood-ramen" }, { id: "tofu-noodles" }]);
    assert.equal(await page.locator("#menu-heading").innerText(), "2 dishes for “ramen”");
    assert.equal(await matches.count(), 0, "the home page lists results in its menu");
    await said(page, "#favorites", "2 dishes for “ramen”");
    assert.equal(await field.inputValue(), "ramen");
    assert.ok(await field.evaluate((el) => document.activeElement === el), "focus still kept");
    await page.keyboard.press("Escape");
    assert.equal(await field.inputValue(), "");

    await page.goto(`${base}/kitchens`);
    await openHeaderSearch(page, width);
    await page.keyboard.type("tofu");
    await matches.getByRole("link", { name: /^Chili-crisp tofu noodles/ }).click();
    await page.waitForURL((url) => url.pathname === "/dish/tofu-noodles");
    assert.equal(await matches.count(), 0, "a choice closes the list");
    assert.equal(await page.locator("header input").inputValue(), "", "and clears the search");
    await openHeaderSearch(page, width);
    await page.keyboard.type("sushi");
    await page
      .locator("header")
      .getByText("Nothing for “sushi” yet. Try wings, ramen or vegan.", { exact: true })
      .waitFor();
    await context.close();
  }
  return "Header search elsewhere: every keystroke kept, matches drop down as they type and open a dish, Enter shows all on the home page";
}

/** The home page has hydrated: its held "See all 15 dishes" is enabled. The load event can
 *  precede hydration, and a click or key before it does nothing. */
async function hydrated(page) {
  await page
    .getByRole("button", { name: "See all 15 dishes", exact: true })
    .and(page.locator(":enabled"))
    .waitFor();
}

/** The text of each of the strip's steps, without its number or its spoken "Step 1:". */
function stepTexts(texts) {
  return texts.map((text) =>
    text
      .replace(/\s+/g, " ")
      .replace(/^(\d )?Step \d(, done)?: /, "")
      .trim(),
  );
}

/** The workshop steps: the prepared order fills the bag (asking before it replaces another), the
 *  current step on each page, hiding and showing that survive a reload, storage that throws,
 *  the keyboard, and the one-line disclosure on a phone. */
export async function checkWorkshopSteps(browser, base) {
  const { context, page, errors } = await open(browser, base, "/", { latest: "empty" });
  const strip = page.locator(STRIP);
  assert.equal(await strip.locator("a[data-return-to-lab]").getAttribute("href"), "/lab");
  const current = async () =>
    stepTexts([await strip.locator('li[aria-current="step"]').innerText()])[0];
  assert.equal(await current(), STEP_TEXT[0]);
  assert.deepEqual(stepTexts(await strip.locator("li").allInnerTexts()), STEP_TEXT);
  await hydrated(page);
  const prepared = strip.getByRole("button", { name: "Use Maya's prepared order", exact: true });
  await page.locator("#favorites").getByRole("button", { name: /^Add / }).first().click();
  await prepared.click();
  const replace = strip.locator("[data-strip-replace]");
  await replace.getByRole("button", { name: "keep it", exact: true }).click();
  await replace.waitFor({ state: "detached" });
  assert.equal(new URL(page.url()).pathname, "/", "keeping the bag stays on the page");
  await prepared.click();
  await replace.getByRole("button", { name: "Replace it with Maya's order", exact: true }).click();
  await page.waitForURL((url) => url.pathname === "/cart");
  await page.getByText("Spinach-chive dumplings", { exact: true }).waitFor();
  assert.equal(await page.locator("main li").count(), 1, "the bag holds the prepared order only");
  assert.equal(await current(), STEP_TEXT[1]);
  assert.equal(await strip.locator('li[data-workshop-step="done"]').count(), 1);
  assert.equal(await page.locator("a[data-return-to-lab]").count(), 1, "one way to the lab");
  await page.goto(base);
  await hydrated(page);
  await strip.getByRole("button", { name: "Hide workshop steps" }).focus();
  await page.keyboard.press("Enter");
  await strip.waitFor({ state: "detached" });
  assert.equal(await page.evaluate(() => document.activeElement.id), "main-content");
  await page.reload();
  await page.getByRole("heading", { level: 1 }).waitFor();
  await hydrated(page);
  assert.equal(await page.locator(STRIP).isVisible(), false, "hidden after a reload");
  const show = page.locator("footer").getByRole("button", { name: "Show workshop steps" });
  await show.focus();
  await page.keyboard.press("Enter");
  await strip.waitFor();
  // The strip takes focus on the frame after it appears.
  await page.waitForFunction(() => document.activeElement?.hasAttribute("data-workshop-strip"));
  assert.ok(await strip.evaluate((el) => document.activeElement === el), "focus on the steps");
  await page.reload();
  await strip.waitFor();
  assert.deepEqual(errors, []);
  await context.close();

  // Once the order is placed both steps are done, and the way back to the lab is what is left.
  const ordered = await open(browser, base, "/offers", { latest: "order" });
  await ordered.page.waitForFunction(
    (strip) => document.querySelectorAll(`${strip} li[data-workshop-step="done"]`).length === 2,
    STRIP,
  );
  assert.equal(await ordered.page.locator(`${STRIP} li[aria-current="step"]`).count(), 0);
  await ordered.page.locator(`${STRIP} a[data-return-to-lab]`).waitFor();
  await ordered.context.close();

  const refused = await open(browser, base, "/", { latest: "empty", storage: "throws" });
  const refusedStrip = refused.page.locator(STRIP);
  await refusedStrip.waitFor();
  await hydrated(refused.page);
  await refusedStrip.getByRole("button", { name: "Hide workshop steps" }).click();
  await refusedStrip.waitFor({ state: "detached" });
  await refused.page
    .locator("footer")
    .getByRole("button", { name: "Show workshop steps" })
    .waitFor();
  assert.deepEqual(refused.errors, [], "storage that throws breaks nothing");
  await refused.context.close();

  for (const [width, latest, step, said] of [
    [390, "empty", 1, "step 1 of 2"],
    [320, "order", null, "done"],
  ]) {
    const phone = await open(browser, base, "/", { latest, width });
    const summary = phone.page.locator(`${STRIP} button[aria-controls]`);
    await phone.page.waitForFunction(
      ([strip, want]) =>
        document.querySelector(`${strip} button[aria-controls]`)?.innerText.includes(want),
      [STRIP, said],
    );
    assert.equal(await summary.getAttribute("aria-expanded"), "false");
    assert.equal((await summary.innerText()).replace(/\s+/g, " ").trim(), `Workshop: ${said}`);
    assert.deepEqual(
      await phone.page
        .locator(STRIP)
        .evaluate((strip) =>
          [...strip.querySelectorAll("*")]
            .filter((node) => node.offsetParent !== null && node.scrollWidth > node.clientWidth + 1)
            .map((node) => node.textContent),
        ),
      [],
      `the steps' one line fits at ${width} px`,
    );
    assert.equal(await phone.page.locator(`${STRIP} ol`).isVisible(), false);
    await summary.click();
    assert.equal(await summary.getAttribute("aria-expanded"), "true");
    assert.equal(await phone.page.locator(`${STRIP} li`).filter({ visible: true }).count(), 2);
    if (step)
      assert.equal(
        stepTexts([await phone.page.locator(`${STRIP} li[aria-current="step"]`).innerText()])[0],
        STEP_TEXT[step - 1],
      );
    await noOverflow(phone.page);
    await touchTargets(phone.page);
    if (step) {
      // The opened steps fold when the page changes: the prepared order goes to the bag.
      await hydrated(phone.page);
      await phone.page
        .locator(STRIP)
        .getByRole("button", { name: "Use Maya's prepared order", exact: true })
        .click();
      await phone.page.waitForURL((url) => url.pathname === "/cart");
      await phone.page.waitForFunction(
        (strip) =>
          document
            .querySelector(`${strip} button[aria-controls]`)
            ?.getAttribute("aria-expanded") === "false",
        STRIP,
      );
    }
    await phone.context.close();
  }
  await checkStepsBeforeScripts(browser, base);
  return "Workshop steps: the prepared order fills the bag, asks before replacing one, current step per page, hide and show across reloads, throwing storage, keyboard, phone disclosure at 390 and 320, hidden before first paint";
}

/** The storefront's tour (guides on, as a participant has them): it rings the way to the Incident
 *  Lab and the participant follows it. On a phone the strip is one line, so the page opens it
 *  first and the ring lands on the link. A tour is marked seen only when the participant acts on
 *  it (Skip, Escape or following the link), so a reload before that shows it again. */
export async function checkStoreTour(browser, base) {
  const SEEN = "agenteats-guide-seen:store-tour";
  const visit = async (width, { hideLink = false } = {}) => {
    const context = await fixtureContext(browser, { latest: "empty", width });
    await context.addInitScript(
      ({ hide }) => {
        localStorage.setItem("agenteats-guides", "on");
        if (!hide) return;
        document.addEventListener("DOMContentLoaded", () => {
          const style = document.createElement("style");
          style.textContent = '[data-tour="open-lab"] { display: none !important; }';
          document.head.append(style);
        });
      },
      { hide: hideLink },
    );
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await page.goto(base);
    await page.getByRole("heading", { level: 1 }).first().waitFor();
    return { context, page, errors };
  };
  const seen = (page) => page.evaluate((key) => localStorage.getItem(key), SEEN);

  for (const width of [390, 1440]) {
    const { context, page, errors } = await visit(width);
    const stop = page.locator('[data-spotlight="store"] [data-spotlight-stop="1"]');
    await stop.waitFor({ timeout: 8000 });
    assert.match(await stop.innerText(), /Start here/, `${width}: the tour's stop shows`);
    const ringed = await page.evaluate(() => {
      const target = document.querySelector('[data-tour="open-lab"]');
      const ring = document.querySelector(".spot-ring")?.getBoundingClientRect();
      const box = target?.getBoundingClientRect();
      return Boolean(ring && box && box.width > 0 && ring.x <= box.x + 1 && ring.y <= box.y + 1);
    });
    assert.ok(ringed, `${width}: the ring sits on the visible link to the Incident Lab`);
    assert.equal(await seen(page), null, `${width}: a tour that only showed is not marked seen`);
    // A reload before the participant acts brings the tour back.
    await page.reload();
    await stop.waitFor({ timeout: 8000 });
    assert.equal(await seen(page), null, `${width}: still not seen after a reload`);
    // A click on the dim does nothing: the tour stays and is not marked.
    await page.mouse.click(2, 2);
    assert.equal(await page.locator("[data-spotlight]").count(), 1, `${width}: the dim keeps it`);
    assert.equal(await seen(page), null, `${width}: a click on the dim does not mark it`);
    // The viewport grows after the tour shows (a browser bar closing, a window resize): the
    // dim still reaches the new bottom and right edges, and the card stays on screen.
    const size = page.viewportSize();
    const placed = await page.evaluate(() => {
      const box = document.querySelector("[data-spotlight-stop]").getBoundingClientRect();
      return { top: box.top, height: box.height };
    });
    await page.setViewportSize({ width: size.width, height: size.height + 240 });
    await page.waitForFunction((h) => window.innerHeight >= h, size.height + 240);
    const edges = await page.evaluate((placedHeight) => {
      const hits = (x, y) => {
        const el = document.elementFromPoint(x, y);
        return Boolean(el?.closest("[data-spotlight]")) && !el.closest("[role=dialog]");
      };
      const w = document.documentElement.clientWidth;
      const h = window.innerHeight;
      const card = document.querySelector("[data-spotlight-stop]")?.getBoundingClientRect();
      const ring = document.querySelector(".spot-ring")?.getBoundingClientRect();
      const apart =
        Boolean(card && ring) &&
        (card.bottom <= ring.top ||
          card.top >= ring.bottom ||
          card.right <= ring.left ||
          card.left >= ring.right);
      return {
        bottomLeft: hits(1, h - 1),
        bottomRight: hits(w - 1, h - 1),
        topRight: hits(w - 1, 1),
        cardInside: Boolean(
          card && card.top >= 0 && card.left >= 0 && card.bottom <= h && card.right <= w,
        ),
        cardClearOfRing: apart,
        cardHeightKept: Boolean(card && Math.abs(card.height - placedHeight) < 1),
      };
    }, placed.height);
    assert.deepEqual(
      edges,
      {
        bottomLeft: true,
        bottomRight: true,
        topRight: true,
        cardInside: true,
        cardClearOfRing: true,
        cardHeightKept: true,
      },
      `${width}: no undimmed band after the viewport grows`,
    );
    await page.locator("[data-spotlight-skip]").click();
    assert.notEqual(await seen(page), null, `${width}: skipping marks the tour seen`);
    await page.locator("[data-spotlight]").waitFor({ state: "detached" });
    if (width < 500)
      assert.equal(
        await page.locator(`${STRIP} button[aria-controls]`).getAttribute("aria-expanded"),
        "false",
        `${width}: the strip the tour opened folds when it ends`,
      );
    await page.reload();
    await page.getByRole("heading", { level: 1 }).first().waitFor();
    // No positive condition exists for a tour that must not appear: wait past the 1.5 s a tour
    // gives a missing target and its first frames, then count.
    await page.waitForTimeout(2500);
    assert.equal(await page.locator("[data-spotlight]").count(), 0, `${width}: not again`);
    assert.deepEqual(errors, [], `${width}: no page error`);
    await context.close();
  }

  // Escape and following the link are actions too; each marks the tour seen.
  const escaped = await visit(1440);
  await escaped.page.locator('[data-spotlight="store"] [data-spotlight-stop="1"]').waitFor();
  assert.equal(await seen(escaped.page), null, "Escape: not seen while showing");
  await escaped.page.keyboard.press("Escape");
  await escaped.page.locator("[data-spotlight]").waitFor({ state: "detached" });
  assert.notEqual(await seen(escaped.page), null, "Escape marks the tour seen");
  await escaped.context.close();
  const followed = await visit(1440);
  await followed.page.locator('[data-spotlight="store"] [data-spotlight-stop="1"]').waitFor();
  await followed.page.locator("[data-spotlight-go]").click();
  await followed.page.waitForFunction((key) => localStorage.getItem(key) !== null, SEEN);
  await followed.page.waitForURL((url) => url.pathname === "/lab");
  await followed.page.getByRole("heading", { level: 1 }).first().waitFor();
  // No positive condition for a tour that must not come back: wait past its first frames.
  await followed.page.waitForTimeout(2500);
  assert.equal(
    await followed.page.locator('[data-spotlight="store"]').count(),
    0,
    "following the link opens the lab page without the storefront tour",
  );
  await followed.context.close();

  const hidden = await visit(1440, { hideLink: true });
  // The same: no positive condition. A tour with a missing link waits `STOP_WAIT_MS` (1.5 s) for
  // it before it ends, so this outlasts that wait twice over.
  await hidden.page.waitForTimeout(3500);
  assert.equal(await hidden.page.locator("[data-spotlight]").count(), 0, "no tour without a link");
  assert.equal(await seen(hidden.page), null, "a tour that could not show is not marked seen");
  await hidden.context.close();
  return (
    "Storefront tour: shows on a phone with the strip opened first and at 1440, folds the strip " +
    "when it ends, not marked seen by showing or a reload or a click on the dim, marked by Skip, " +
    "Escape or following the link, dim and card follow a taller viewport, once only, not marked " +
    "when its link is missing"
  );
}

/** Steps the participant hid never flash back: before any script of the app runs, the stored
 *  choice already hides them. With nothing stored, the same page shows them. */
async function checkStepsBeforeScripts(browser, base) {
  for (const hidden of [true, false]) {
    const context = await fixtureContext(browser, { latest: "empty" });
    if (hidden) {
      await context.addInitScript(() => localStorage.setItem("agenteats-workshop-steps", "hidden"));
    }
    const page = await context.newPage();
    let release;
    const held = new Promise((resolve) => (release = resolve));
    await page.route("**/*", async (route) => {
      if (route.request().resourceType() === "script") await held;
      await route.continue();
    });
    await page.goto(base, { waitUntil: "commit" });
    await page.locator(STRIP).waitFor({ state: "attached" });
    await page.waitForFunction(() =>
      [...document.querySelectorAll('link[rel="stylesheet"]')].every((link) => link.sheet),
    );
    assert.equal(
      await page.evaluate(() => document.querySelector("#craving input")?.disabled),
      true,
      "the app's scripts have not run",
    );
    const display = await page.locator(STRIP).evaluate((strip) => getComputedStyle(strip).display);
    if (hidden) assert.equal(display, "none", "hidden steps show before the scripts run");
    else assert.notEqual(display, "none", "steps are shown before the scripts run");
    release();
    await context.close();
  }
}

/** Real states at 320 and 390 px: a bag with items, a live tracker, search results and the empty
 *  search, each without sideways scroll, with 44 px targets and tracker labels inside their rows. */
export async function checkNarrow(browser, base) {
  for (const width of [390, 320]) {
    for (const theme of ["light", "dark"]) {
      const bag = await open(browser, base, "/cart", {
        latest: "order",
        width,
        theme,
        bag: [
          { dishId: "smash-stack", qty: 2 },
          { dishId: "gochujang-cauliflower", qty: 1 },
        ],
      });
      await bag.page.getByRole("button", { name: "Place order", exact: true }).waitFor();
      await noOverflow(bag.page);
      await touchTargets(bag.page);
      const thumb = await bag.page.locator("main li img").first().boundingBox();
      assert.ok(thumb.width >= 128, `bag photograph is ${thumb.width} px`);
      await bag.context.close();

      const track = await open(browser, base, "/track", { latest: "order", width, theme });
      await track.page.getByRole("heading", { name: "Preparing your order" }).waitFor();
      await track.page.getByRole("heading", { name: "Your order is confirmed" }).waitFor();
      assert.equal(
        await track.page.locator("[data-workshop-handoff] a").getAttribute("href"),
        "/lab/midweek?step=impact",
        "the tracker links directly to the first incident's customer impact",
      );
      await noOverflow(track.page);
      const spill = await track.page.evaluate(() =>
        [...document.querySelectorAll('[aria-label="Order progress"] li p')]
          .filter(
            (p) =>
              p.scrollWidth > p.clientWidth + 1 ||
              p.getBoundingClientRect().right > p.closest("li").getBoundingClientRect().right + 1,
          )
          .map((p) => p.innerText),
      );
      assert.deepEqual(spill, [], `${width} px tracker labels spill`);
      await track.context.close();

      const home = await open(browser, base, "/", { latest: "empty", width, theme });
      await home.page.waitForFunction(() => !document.querySelector("#craving input[disabled]"));
      const hero = home.page.getByRole("textbox", { name: "Search the menu" });
      await hero.fill("noodles");
      await cards(home.page, [{ id: "seafood-ramen" }, { id: "tofu-noodles" }]);
      await noOverflow(home.page);
      await touchTargets(home.page);
      await hero.fill("sushi");
      await home.page.getByText("Nothing for “sushi” yet.", { exact: true }).waitFor();
      await noOverflow(home.page);
      await home.context.close();
    }
  }
  return "320 and 390 px, light and dark: bag with items, live tracker, search results and empty search";
}

/** Phones: the delivery area stays readable and the sticky bar is one row high. */
export async function checkPhones(browser, base) {
  for (const width of [390, 320]) {
    const { context, page } = await open(browser, base, "/", { latest: "order", width });
    const area = page.getByRole("button", { name: /^Delivery area:/ });
    assert.equal(await area.count(), 1);
    assert.ok((await area.locator(".truncate").boundingBox()).width >= 80, "address readable");
    assert.match(await area.innerText(), /Lower East Side/);
    const header = await page.locator("header").boundingBox();
    assert.ok(header.height <= 64, `sticky header is ${header.height} px`);
    const band = page.getByRole("region", { name: "Your order", exact: true });
    const id = await band.getByText(FIXTURE_ORDER.id, { exact: true }).boundingBox();
    assert.ok(id.height <= 24, `the order ID wraps at ${width} px`);
    assert.match(await band.innerText(), new RegExp(FIXTURE_ORDER.address));
    assert.deepEqual(
      await band.evaluate((el) =>
        [...el.querySelectorAll("*")]
          .filter((node) => node.scrollWidth > node.clientWidth + 1)
          .map((node) => node.textContent),
      ),
      [],
      `the order band cuts text at ${width} px`,
    );
    await touchTargets(page);
    await page.locator("#favorites").getByRole("button", { name: /^Add / }).first().click();
    await touchTargets(page);
    await customerOnly(page);
    for (const path of ["/offers", "/kitchens", "/kitchens/haneul", "/dish/tofu-noodles"]) {
      await page.goto(`${base}${path}`);
      await page.getByRole("heading", { level: 1 }).first().waitFor();
      await noOverflow(page);
      await touchTargets(page);
    }
    await context.close();
  }
  return "Phones: address shown, one-row sticky bar, 44 px targets, no overflow on any route at 320";
}

/** One link per dish card, the appearance switch in the footer, and photographs at slot width. */
export async function checkCards(browser, base, loadedImages) {
  const { context, page } = await open(browser, base, "/", { latest: "order" });
  const links = await page
    .locator("#favorites article")
    .evaluateAll((articles) => articles.map((article) => article.querySelectorAll("a").length));
  assert.ok(links.length > 0 && links.every((count) => count === 1), `${links}`);
  assert.equal(await page.locator("header").getByRole("radiogroup").count(), 0);
  await page.locator("footer").getByRole("radiogroup", { name: "Appearance" }).waitFor();
  await touchTargets(page);
  await loadedImages(page);
  await context.close();
  return "One link per dish card; appearance in the footer; AVIF at slot width";
}

/** axe on every route and the states that matter, light and dark, at 1440, 390 and 320 px. */
export async function checkAxe(browser, base) {
  const findings = { scans: 0, other: 0 };
  const scan = async (page, label) => {
    const counts = await axeClean(page, label);
    findings.scans += 1;
    findings.other += counts.other;
  };
  for (const theme of ["light", "dark"]) {
    for (const width of [1440, 390, 320]) {
      const context = await fixtureContext(browser, {
        latest: "order",
        width,
        theme,
        bag: [{ dishId: "smash-stack", qty: 1 }],
      });
      const page = await context.newPage();
      for (const [path] of STOREFRONT) {
        await page.goto(`${base}${path}`);
        await page.getByRole("heading", { level: 1 }).first().waitFor();
        await scan(page, `${path} ${theme} ${width}`);
      }
      await page.goto(`${base}/kitchens`);
      await openHeaderSearch(page, width);
      await page.keyboard.type("ramen");
      await page.locator("header").getByRole("list", { name: "Matching dishes" }).waitFor();
      await scan(page, `header matches ${theme} ${width}`);
      await page.goto(base);
      await page.waitForFunction(() => !document.querySelector("#craving input[disabled]"));
      await page.getByRole("textbox", { name: "Search the menu" }).fill("sushi");
      await page.getByText("Nothing for “sushi” yet.", { exact: true }).waitFor();
      await scan(page, `empty search ${theme} ${width}`);
      if (width < 640) {
        await page.locator(`${STRIP} button[aria-controls]`).click();
        await scan(page, `workshop steps open ${theme} ${width}`);
      }
      await context.close();
    }
  }
  return `axe: ${findings.scans} scans, no serious or critical finding, colour contrast included (${findings.other} minor or moderate nodes)`;
}
