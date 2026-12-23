// The optional customer chat against the labelled fake host (fake-lab-relay.mjs: no AWS, no model;
// its replies are fixed lines). Off: nothing renders. On: the chip hangs from the customer's card,
// the sheet opens over the page, a suggested reply and a typed reply each get an answer, the fourth
// turn ends the conversation, Esc closes, an unanswered message stays in the box and can be sent
// again, a customer who never answers offers nothing else, and neither opening nor using the chat
// moves a control. The customer also messages the participant: once the incident is confirmed the
// message arrives by itself, in the page's flow and never fixed: as a row on the Now card of
// Customer impact (the opening in full, a Reply button), and as a pill in its own slot on the
// lab's title row, beside the promise, on every other task. It takes no focus, moves no control and covers no action (the task
// column's Do next button is hit-tested at 1728x841 and 1280x720), is announced once, opens the
// same sheet as the chip, and stays away for the run once opened or dismissed, or once the run has
// a receipt. A minimized sheet leaves nothing floating: the card's chip or the header pill reads
// Talk to Maya, with an unread dot once the customer answers. After Finish the incident's
// conversation is over: from the folded sheet, Talk to the customer on Return opens the Return
// conversation, and a message to the incident's conversation closes it with Talk to the customer.
// Set CHAT_SHOTS to a folder to save screenshots.
import assert from "node:assert/strict";
import { mkdirSync, readFileSync } from "node:fs";
import { chromium } from "playwright";
import { labHost } from "./fake-lab-relay.mjs";
import {
  assertSameBoxes,
  assertStill,
  boxesOf,
  readWatch,
  startWatch,
} from "./stable-controls-acceptance.mjs";

const base = process.env.AGENTEATS_UI_TEST_URL || "http://127.0.0.1:3000";
const shots = process.env.CHAT_SHOTS;
if (shots) mkdirSync(shots, { recursive: true });
const browser = await chromium.launch({ headless: true });
const errors = [];
const CONTROLS =
  "[data-now-goal], [data-stepper] [data-step-link], [data-step-panel]:not([hidden]) button, [data-step-panel]:not([hidden]) h2";

/** A lab host in the state a step needs: the incident confirmed, or a finished run. */
function hostFor(lab, { chat, step, recovered = true, receipt = null }) {
  const relay = labHost(lab, { comparison: true, receipt: true, customerChat: chat });
  const host = relay.host;
  if (receipt) host.receipt = receipt;
  if (step === "impact") {
    host.live = "incident";
    host.attempts = [
      {
        run_id: relay.run,
        order_id: `${relay.run}-manual-aaaaaaaa`,
        participant_attempt: true,
        outcome: lab === "superbowl" ? "COMMITTED" : "ERROR",
        database_rows: lab === "superbowl" ? 1 : 0,
        kitchen_tickets: lab === "superbowl" ? 0 : null,
        observed_at: new Date().toISOString(),
        sqlstate: null,
        incident_phase: "during",
      },
    ];
  } else {
    host.live = "finished";
    host.recovered = recovered;
  }
  return relay;
}

async function openLab(
  lab,
  relay,
  step,
  scheme = "light",
  {
    goal = true,
    viewport = { width: 1440, height: 900 },
    motion = "reduce",
    requests = null,
    hold = null,
    suggestions = null,
    toasts = false,
  } = {},
) {
  const context = await browser.newContext({
    viewport,
    reducedMotion: motion,
    colorScheme: scheme,
  });
  // The storefront's order note is raised only for a participant, or under automation with guides
  // on; every guide already seen, so none opens over the page.
  if (toasts)
    await context.addInitScript(() => {
      localStorage.setItem("agenteats-guides", "on");
      for (const id of ["lab101", "store-tour", "file:grader", "file:evaluator"])
        localStorage.setItem(`agenteats-guide-seen:${id}`, "seen");
      for (const task of ["impact", "skill", "evaluate", "prove", "operate", "return"]) {
        localStorage.setItem(`agenteats-guide-seen:intro:${task}`, "seen");
        for (const lab of ["midweek", "friday", "superbowl"])
          localStorage.setItem(`agenteats-guide-seen:tour:${lab}:${task}`, "seen");
      }
    });
  const page = await context.newPage();
  page.on("pageerror", (error) => errors.push(`${lab}: ${error.message}`));
  if (requests) page.on("request", (request) => requests.push(request.url()));
  await page.route(
    (url) => url.pathname === `/lab/${lab}`,
    async (intercepted) => {
      if (intercepted.request().resourceType() !== "document") return intercepted.continue();
      const response = await intercepted.fetch({ maxRetries: 2 });
      const body = (await response.text()).replace("workspaceFiles:!1", "workspaceFiles:!0");
      return intercepted.fulfill({ response, body });
    },
  );
  await page.route("**/api/workshop/**", relay.route);
  if (hold)
    await page.route(
      (url) => url.pathname.endsWith("/customer-chat/impact"),
      async (intercepted) => {
        await hold;
        return intercepted.fallback();
      },
    );
  if (suggestions)
    await page.route(
      (url) => url.pathname.endsWith("/customer-chat/impact"),
      async (intercepted) => {
        if (intercepted.request().method() !== "GET") return intercepted.fallback();
        const [json, status] = relay.answer(
          "GET",
          `/agenteats/workspace/${lab}/customer-chat/impact`,
          null,
        );
        return intercepted.fulfill({ status, json: { ...json, suggestions } });
      },
    );
  await page.route("**/api/map-archive", (intercepted) => intercepted.abort());
  await page.goto(`${base}/lab/${lab}?step=${step}`);
  await page.locator(`[data-step-panel="${step}"]:not([hidden])`).waitFor();
  if (goal) await page.locator("[data-now-goal]").waitFor();
  await page.waitForTimeout(1200);
  return { context, page };
}

const sheet = (page) => page.locator("[data-customer-chat-sheet]");
const arrival = (page) => page.locator("[data-customer-chat-arrival]");
/** Whatever opens the chat on this task: the chip, or the arrival's Reply button or pill. */
const opener = (page) =>
  page
    .locator("[data-customer-chat-open], [data-customer-chat-arrival-open]")
    .locator("visible=true");

/** Nothing the chat draws is `fixed` while the sheet is closed, and the Do next button's right end
 * and lower edge are hit-tested to the button itself. */
async function assertNothingCovers(page, where, { hit = true } = {}) {
  const fixedChat = await page.evaluate(() => {
    const parts = document.querySelectorAll(
      "[data-customer-chat-arrival], [data-customer-chat-open], [data-customer-chat-arrival-open]",
    );
    return [...parts].filter((part) => {
      for (let up = part; up; up = up.parentElement)
        if (getComputedStyle(up).position === "fixed") return true;
      return false;
    }).length;
  });
  assert.equal(fixedChat, 0, `${where}: nothing the chat draws floats over the page`);
  if (hit) await assertLastActionClear(page, where);
}

/** The task column's last action, scrolled into view, is hit-tested on its right end and lower
 * edge to the button itself. */
async function assertLastActionClear(page, where) {
  // The task column's last action: its Do next button, or else the last button of the open task.
  const next = page.locator("[data-do-next-run]").locator("visible=true");
  const last = page
    .locator("[data-step-panel]:not([hidden]) button, [data-step-panel]:not([hidden]) a")
    .locator("visible=true");
  const button = ((await next.count()) > 0 ? next : last).last();
  // Scrolled to the top of the task column, as a participant does to reach a button under the
  // sheet; with no room under the column it stays under the sheet.
  // The column goes back where it was afterwards, so this check moves nothing for the next one.
  await button.evaluate((node) => {
    const scrolled = [];
    for (let up = node.parentElement; up; up = up.parentElement) scrolled.push([up, up.scrollTop]);
    window.chatScrollBack = () => scrolled.forEach(([up, top]) => (up.scrollTop = top));
    node.scrollIntoView({ block: "start" });
  });
  const box = await button.boundingBox();
  for (const [dx, dy] of [
    [box.width - 24, box.height / 2],
    [box.width - 24, box.height - 4],
    [box.width / 2, box.height - 4],
    [24, box.height / 2],
  ]) {
    const hit = await button.evaluate(
      (node, [x, y]) => {
        const rect = node.getBoundingClientRect();
        const found = document.elementFromPoint(rect.left + x, rect.top + y);
        return found !== null && node.contains(found)
          ? "ok"
          : `${found?.tagName}.${found?.className}|${found?.textContent?.slice(0, 40)}`;
      },
      [dx, dy],
    );
    assert.equal(hit, "ok", `${where}: the task's last action is covered at (${dx}, ${dy}) by`);
  }
  await page.evaluate(() => window.chatScrollBack());
}
const OPENING = JSON.parse(
  readFileSync(
    new URL("../../backend/workshop_backend/customer_chat_personas.json", import.meta.url),
    "utf8",
  ),
).labs;
const shot = (page, name) => shots && page.screenshot({ path: `${shots}/${name}.png` });

// 1. Switch off: nothing renders, and the page is the page it was.
const off = await openLab("midweek", hostFor("midweek", { chat: false, step: "impact" }), "impact");
assert.equal(await off.page.locator("[data-customer-chat-open]").count(), 0, "no chip when off");
assert.equal(await sheet(off.page).count(), 0, "no sheet when off");
const offBoxes = await boxesOf(off.page.locator(CONTROLS).locator("visible=true"));
await off.context.close();

// 2. Switch on at Customer impact.
const relay = hostFor("midweek", { chat: true, step: "impact" });
const { context, page } = await openLab("midweek", relay, "impact");
// The arrival is a row on the Now card, under its text, with the opening in full.
const row = page.locator('[data-customer-chat-arrival="card"]');
await row.waitFor();
assert.equal(
  await page.locator("[data-customer-chat-open]").count(),
  0,
  "the row stands in for the chip",
);
assert.equal(await page.locator('[data-customer-chat-arrival="pill"]').count(), 0, "no pill here");
assert.match(await row.innerText(), /Maya sent a message/);
assert.ok(
  (await row.innerText()).replace(/\s+/g, " ").includes(OPENING.midweek.impact.opening),
  "the opening shows in full",
);
assert.equal(await row.locator("[data-customer-chat-unread]").count(), 1, "an unread dot");
assert.equal(
  await row.getByRole("button", { name: "Reply to Maya" }).count(),
  1,
  "an outlined Reply to Maya button",
);
const cardBox = await page.locator('[data-now-goal] section[aria-label="Now"]').boundingBox();
const rowBox = await row.boundingBox();
assert.ok(
  rowBox.y + rowBox.height <= cardBox.y + cardBox.height + 1 && rowBox.x >= cardBox.x,
  "the row sits inside the Now card",
);
assert.equal(
  await row.getByRole("button", { name: "Dismiss message" }).evaluate((n) => n.offsetHeight >= 44),
  true,
  "the dismiss control is at least 44 px",
);
await shot(page, "00-arrival-row-impact-light");
await row.getByRole("button", { name: "Dismiss message" }).click();
await row.waitFor({ state: "detached" });
const chip = page.locator("[data-customer-chat-open]");
await chip.waitFor();
assert.equal(await chip.innerText(), "Talk to Maya");
assert.equal(await sheet(page).count(), 1);
assert.equal(await sheet(page).isHidden(), true, "the sheet is closed until asked for");
assertSameBoxes(
  offBoxes,
  await boxesOf(page.locator(CONTROLS).locator("visible=true")),
  "with the chat on, closed",
);
await shot(page, "01-closed-impact-light");

await startWatch(page, {
  "Now card": "[data-now-goal]",
  "progress bar": "[data-stepper] [data-step-link]",
  "first step control": '[data-step-panel="impact"]:not([hidden]) button',
});
await chip.click();
await sheet(page).waitFor({ state: "visible" });
const label = await sheet(page).locator("[data-customer-chat-label]").innerText();
assert.match(label, /simulated customer, played by an AI model/i);
assert.match(label, /not a support bot, nothing here is graded, and it changes nothing/i);
assert.match(label, /not stored beyond this page/i);
const input = page.locator("[data-customer-chat-input]");
assert.equal(await input.evaluate((node) => node === document.activeElement), true, "focus in box");
const log = sheet(page).locator("[data-customer-chat-log]");
assert.equal(await log.getAttribute("aria-live"), "polite");
assert.match(await log.innerText(), /Lunch break is almost over/);
const suggestions = sheet(page).locator("[data-chat-suggestion]");
assert.equal(await suggestions.count(), 3);
await shot(page, "02-open-impact-light");
assertSameBoxes(
  offBoxes,
  await boxesOf(page.locator(CONTROLS).locator("visible=true")),
  "with the sheet open",
);

// A suggested reply, then a typed one, then two more: the fourth ends it.
const first = await suggestions.first().innerText();
await suggestions.first().click();
await log.getByText("Labelled fixture reply 1").waitFor();
assert.equal(relay.host.chat.posts[0].message, first);
assert.equal(await input.evaluate((node) => node === document.activeElement), true, "focus stays");
await input.fill("Which restaurant was it?");
await input.press("Enter");
await log.getByText("Labelled fixture reply 2").waitFor();
assert.equal(relay.host.chat.posts[1].message, "Which restaurant was it?");
assert.equal(await input.evaluate((node) => node === document.activeElement), true, "focus stays");
assert.equal(await input.inputValue(), "", "a sent message clears the box");
// Minimize folds the sheet away and leaves nothing floating: the card's chip stands in for it, the
// conversation is kept, nothing is sent, and expanding brings the messages back.
const openBox = await sheet(page).boundingBox();
const fold = sheet(page).locator("[data-customer-chat-minimize]");
await fold.click();
await sheet(page).waitFor({ state: "hidden" });
assert.equal(await sheet(page).getAttribute("data-chat-minimized"), "true");
assert.equal(await chip.innerText(), "Talk to Maya", "the chip stands in for the sheet");
assert.equal(await chip.getAttribute("data-chat-minimized"), "true");
assert.equal(await chip.locator("[data-customer-chat-unread]").count(), 0, "no unread dot");
assert.equal(await chip.evaluate((node) => node === document.activeElement), true, "focus on chip");
await assertNothingCovers(page, "minimized chat");
assert.equal(
  await page.evaluate(
    () =>
      [...document.querySelectorAll("body *")].filter(
        (n) =>
          getComputedStyle(n).position === "fixed" &&
          n.getBoundingClientRect().width > 0 &&
          n.matches("[data-customer-chat-sheet], [data-customer-chat-sheet] *"),
      ).length,
  ),
  0,
  "a minimized chat leaves no floating element",
);
await shot(page, "07-minimized-impact-light");
await chip.click();
await sheet(page).waitFor({ state: "visible" });
await log.getByText("Labelled fixture reply 2").waitFor();
assert.equal(relay.host.chat.posts.length, 2, "minimizing sends nothing");
assert.equal(await sheet(page).getAttribute("data-chat-minimized"), null);
// The open sheet sits at the page's lower right, and the chip at the top right of the card.
const view = page.viewportSize();
assert.ok(openBox.x + openBox.width > view.width - 40, "the sheet is at the right edge");
assert.ok(openBox.y + openBox.height > view.height - 40, "the sheet is at the bottom edge");
const card = await page.locator("[data-now-goal]").boundingBox();
const chipBox = await chip.boundingBox();
assert.ok(chipBox.y - card.y < 40, "the chip is at the top of the customer's card");
await input.fill("Thanks.");
await input.press("Enter");
await log.getByText("Labelled fixture reply 3").waitFor();
await sheet(page).locator("[data-chat-suggestion]").first().click();
await log.getByText("Labelled fixture reply 4").waitFor();
await sheet(page).getByText("This conversation is over.").waitFor();
assert.equal(await input.count(), 0, "no box once it is over");
assert.equal(await suggestions.count(), 0, "no suggestions once it is over");
assert.equal(relay.host.chat.posts.length, 4);
await shot(page, "03-ended-impact-light");
await page.keyboard.press("Escape");
await sheet(page).waitFor({ state: "hidden" });
assert.equal(await chip.evaluate((node) => node === document.activeElement), true, "Esc to chip");
const watched = await readWatch(page);
for (const [name, samples] of Object.entries(watched))
  assertStill(name, samples, "opening and using the chat");
assertSameBoxes(
  offBoxes,
  await boxesOf(page.locator(CONTROLS).locator("visible=true")),
  "after the chat",
);
await context.close();

// 3. The customer does not answer once: the participant keeps the message and the conversation,
// closes and reopens the sheet, and a retry gets the reply without a reload. Three unanswered
// sends in a row end it.
const down = hostFor("friday", { chat: true, step: "impact" });
down.host.chat.unavailable = true;
const gone = await openLab("friday", down, "impact");
const goneSheet = sheet(gone.page);
const goneInput = gone.page.locator("[data-customer-chat-input]");
const goneLog = goneSheet.locator("[data-customer-chat-log]");
await opener(gone.page).click();
const picked = await gone.page.locator("[data-chat-suggestion]").first().innerText();
await gone.page.locator("[data-chat-suggestion]").first().click();
const notice = gone.page.locator("[data-chat-notice]");
await gone.page.waitForFunction(() =>
  document.querySelector("[data-chat-notice]")?.textContent?.includes("No answer this time"),
);
assert.equal(await notice.getAttribute("role"), "status", "the note is announced once");
assert.equal(await gone.page.locator("[data-chat-unavailable]").count(), 0, "not given up on yet");
assert.equal(await goneInput.inputValue(), picked, "the message is back in the box");
assert.equal(await goneInput.evaluate((node) => node === document.activeElement), true, "focus");
assert.equal(await gone.page.locator("[data-chat-suggestion]").count(), 3, "suggestions stay");
assert.ok(
  (await goneLog.innerText()).includes(OPENING.friday.impact.opening),
  "the customer's opening stays",
);
assert.equal(await goneLog.locator("[data-chat-from='you']").count(), 0, "no line for a lost send");
await shot(gone.page, "06-unavailable-light");
await gone.page.keyboard.press("Escape");
await goneSheet.waitFor({ state: "hidden" });
await gone.page.locator("[data-customer-chat-open]").click();
await goneSheet.waitFor({ state: "visible" });
assert.equal(await goneInput.inputValue(), picked, "reopening keeps the message");
down.host.chat.unavailable = false;
await gone.page.getByRole("button", { name: "Send" }).click();
await goneLog.getByText("Labelled fixture reply 1").waitFor();
assert.equal(down.host.chat.posts.length, 1, "the retry is the first message the host took");
assert.equal(down.host.chat.posts[0].message, picked);
assert.equal(await goneInput.inputValue(), "", "a sent message clears the box");
assert.equal(await goneLog.locator("[data-chat-from='you']").count(), 1);
down.host.chat.unavailable = true;
for (const attempt of [1, 2, 3]) {
  await goneInput.fill(`Still there? ${attempt}`);
  const answered = gone.page.waitForResponse(
    (response) => response.request().method() === "POST" && /customer-chat/.test(response.url()),
  );
  await goneInput.press("Enter");
  await answered;
  if (attempt < 3) {
    await goneLog.getByText(`Still there? ${attempt}`).waitFor({ state: "detached" });
    await gone.page.waitForFunction(() =>
      document.querySelector("[data-chat-notice]")?.textContent?.includes("No answer"),
    );
    assert.equal(await goneInput.inputValue(), `Still there? ${attempt}`);
  }
}
await gone.page.locator("[data-chat-unavailable]").waitFor();
assert.match(await goneSheet.innerText(), /Omar is not available right now\./);
assert.equal(await goneInput.count(), 0);
assert.equal(await gone.page.locator("[data-chat-suggestion]").count(), 0);
await gone.context.close();

// 3b. A tapped suggestion sends only itself: words the participant typed stay in the box, both
// after the customer answers and after a send that got no answer.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact");
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  const input = sheet(page).locator("[data-customer-chat-input]");
  const log = sheet(page).locator("[data-customer-chat-log]");
  const typed = "My own words, not sent yet";
  await input.fill(typed);
  const tapped = await sheet(page).locator("[data-chat-suggestion]").first().innerText();
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await log.getByText("Labelled fixture reply 1").waitFor();
  assert.equal(relay.host.chat.posts[0].message, tapped, "the suggestion is what was sent");
  assert.equal(await input.inputValue(), typed, "a tapped suggestion keeps the typed words");
  relay.host.chat.unavailable = true;
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await page.waitForFunction(() =>
    document.querySelector("[data-chat-notice]")?.textContent?.includes("No answer this time"),
  );
  assert.equal(await input.inputValue(), typed, "an unanswered suggestion keeps the typed words");
  relay.host.chat.unavailable = false;
  await input.press("Enter");
  await log.getByText("Labelled fixture reply 2").waitFor();
  assert.equal(relay.host.chat.posts[1].message, typed, "the typed words are sent as typed");
  assert.equal(await input.inputValue(), "", "a sent message clears the box");
  await context.close();
}

// 4. Return to customer: the opening is the customer's question, the suggestions follow the result.
for (const [lab, recovered, receipt, name, begins] of [
  ["midweek", true, null, "04-return-recovered", /^Yes\./],
  ["friday", false, "friday-psql-bypass", "05-return-not-proven", /^I cannot prove/],
]) {
  const host = hostFor(lab, { chat: true, step: "return", recovered, receipt });
  const opened = await openLab(lab, host, "return");
  await opened.page.locator("[data-customer-chat-open]").waitFor();
  await opened.page.waitForTimeout(1500);
  assert.equal(
    await arrival(opened.page).count(),
    0,
    `${lab}: a run with a receipt shows no unread complaint at Return to customer`,
  );
  await opened.page.locator("[data-customer-chat-open]").click();
  await sheet(opened.page).waitFor({ state: "visible" });
  const texts = await sheet(opened.page).locator("[data-chat-suggestion]").allInnerTexts();
  assert.equal(texts.length, 3);
  assert.match(texts[0], begins, `${lab}: suggestions follow the receipt's result`);
  assert.match(await sheet(opened.page).innerText(), /Can I order now\?/);
  await shot(opened.page, `${name}-light`);
  await opened.context.close();
  if (shots) {
    const dark = await openLab(
      lab,
      hostFor(lab, { chat: true, step: "return", recovered, receipt }),
      "return",
      "dark",
    );
    await opener(dark.page).click();
    await sheet(dark.page).waitFor({ state: "visible" });
    await shot(dark.page, `${name}-dark`);
    await dark.context.close();
  }
}

// 5. Sunday's customer, in dark, for the screenshots; and Return before a receipt shows no chat.
const early = hostFor("superbowl", { chat: true, step: "impact" });
early.host.live = "started";
early.host.attempts = [];
const wait = await openLab("superbowl", early, "impact");
assert.equal(
  await wait.page.locator("[data-customer-chat-open]").count(),
  0,
  "not before the order fails",
);
await wait.context.close();
if (shots) {
  const dark = await openLab(
    "superbowl",
    hostFor("superbowl", { chat: true, step: "impact" }),
    "impact",
    "dark",
  );
  await opener(dark.page).click();
  await sheet(dark.page).waitFor({ state: "visible" });
  assert.match(await sheet(dark.page).innerText(), /kitchen never got my order/);
  await shot(dark.page, "02-open-impact-dark");
  await dark.context.close();
}

// 6. The customer messages the participant. Press Start incident (it runs a few seconds), go on to
// Write skill, and the bar arrives there by itself once the order has failed.
const SAYS = "Maya sent you a message. Select it to open the chat.";
const WRITE_SKILL = {
  "Write skill's main control": '[data-step-panel="skill"]:not([hidden]) [data-card-run]',
  "progress bar": "[data-stepper] [data-step-link]",
  "Write skill's heading": '[data-step-panel="skill"]:not([hidden]) h2',
};

async function press(page, id) {
  const card = page.locator(`[data-card="${id}"]`);
  const options = card.locator("[data-learning-option]");
  const button = card.locator(`[data-card-run="${id}"]`);
  for (let index = 0; index < (await options.count()); index += 1) {
    if (await button.isEnabled()) break;
    await options.nth(index).click();
  }
  await button.click();
}

async function gotoStep(page, id) {
  await page
    .locator(`[data-stepper] [data-step-link="${id}"]`)
    .locator("visible=true")
    .first()
    .click();
  await page.locator(`[data-step-panel="${id}"]:not([hidden])`).waitFor();
}

/** Records what the page does to focus and to the status line from now on. */
function watchQuietly(page) {
  return page.evaluate(() => {
    const region = document.querySelector("[data-customer-chat-announcement]");
    const describe = (node) =>
      node ? `${node.tagName}|${node.id}|${(node.textContent ?? "").slice(0, 40)}` : "none";
    window.__quiet = { says: [], focusEvents: 0, focusAtStart: describe(document.activeElement) };
    window.__describe = describe;
    new MutationObserver(() => {
      const text = (region.textContent ?? "").trim();
      if (text) window.__quiet.says.push(text);
    }).observe(region, { childList: true, characterData: true, subtree: true });
    document.addEventListener("focusin", () => (window.__quiet.focusEvents += 1));
  });
}

{
  const flow = labHost("midweek", { strictLint: true, customerChat: true, startAfterMs: 4_000 });
  const { context, page } = await openLab("midweek", flow, "impact", "light", {
    motion: "no-preference",
  });
  await page.locator('.guided-shell [data-card-run="start-traffic"]').waitFor();
  assert.equal(await arrival(page).count(), 0, "no bar before the incident");
  for (const id of ["start-traffic", "place-order"]) {
    await page.locator(`[data-card="${id}"]:not([data-guided])`).waitFor({ timeout: 10_000 });
    await press(page, id);
    await page.locator(`[data-card="${id}"][data-guided="done"]`).waitFor({ timeout: 15_000 });
  }
  await page
    .locator('[data-card="start-incident"]:not([data-guided])')
    .waitFor({ timeout: 10_000 });
  await press(page, "start-incident");
  await page.locator('[data-card="start-incident"][data-guided="live"]').waitFor();
  await gotoStep(page, "skill");
  await page.locator('[data-step-panel="skill"] [data-card-run]').first().waitFor();
  await page.waitForTimeout(800);
  assert.equal(await arrival(page).count(), 0, "no bar while the incident is starting");
  assert.equal(
    await page.locator("[data-customer-chat-open]").count(),
    0,
    "no chip on Write skill",
  );

  await watchQuietly(page);
  // The page's own redraw when the incident is confirmed is not the bar's. The bar waits on the
  // customer's opening, so that read is held back: the controls are watched from 1.5 s after the
  // page learned of the incident, and the bar arrives a second into the watch.
  let held = false;
  await page.route(
    (url) => url.pathname.endsWith("/customer-chat/impact"),
    async (intercepted) => {
      if (held || intercepted.request().method() !== "GET") return intercepted.fallback();
      held = true;
      await page.waitForTimeout(1_500);
      await startWatch(page, WRITE_SKILL);
      await page.waitForTimeout(1_000);
      return intercepted.fallback();
    },
  );
  await arrival(page).waitFor({ timeout: 40_000 });
  await page.waitForTimeout(1500);
  const bar = arrival(page);
  assert.equal(await bar.count(), 1);
  assert.equal(
    await bar.getAttribute("data-customer-chat-arrival"),
    "pill",
    "a pill on Write skill",
  );
  const opening = OPENING.midweek.impact.opening;
  const text = (await bar.locator("[data-customer-chat-arrival-open]").innerText()).replace(
    /\s+/g,
    " ",
  );
  assert.match(text, /^Maya sent a message/, "the pill names the customer");
  assert.equal(
    text.includes(opening.slice(0, 24)),
    false,
    "the pill keeps the opening for the card",
  );
  assert.equal(await bar.locator("[data-customer-chat-unread]").count(), 1, "an unread dot");
  assert.equal(await sheet(page).isHidden(), true, "it never opens itself into the sheet");
  const pillOpen = await bar.locator("[data-customer-chat-arrival-open]").boundingBox();
  assert.ok(pillOpen.height >= 44, `the pill is at least 44 px to press (${pillOpen.height})`);
  const beside = await bar.evaluate((node) => {
    const group = document.querySelector("h1").parentElement;
    const promise = [...group.querySelectorAll("p")].find((line) =>
      line.textContent.startsWith("The promise:"),
    );
    const box = node.getBoundingClientRect();
    const said = promise?.getBoundingClientRect();
    return {
      onTitleRow: group.parentElement.contains(node) && !group.contains(node),
      inSlot: node.closest("[data-customer-chat-slot]") !== null,
      promiseShown: promise?.checkVisibility({ visibilityProperty: true }) === true,
      overPromise: said
        ? box.left < said.right &&
          box.right > said.left &&
          box.top < said.bottom &&
          box.bottom > said.top
        : null,
      fixed: getComputedStyle(node).position === "fixed",
      left: box.left,
      right: box.right,
      width: document.documentElement.clientWidth,
    };
  });
  assert.equal(
    beside.onTitleRow && beside.inSlot,
    true,
    "the pill has its own slot on the title row",
  );
  assert.equal(beside.promiseShown, true, "the lab's promise stays in view beside the pill");
  assert.equal(beside.overPromise, false, "the pill is not drawn over the promise");
  assert.equal(beside.fixed, false, "the pill is in the page's flow");
  assert.ok(beside.left >= 0 && beside.right <= beside.width, "the whole pill is on screen");
  await assertNothingCovers(page, "Write skill with the arrival", { hit: false });
  const quiet = await page.evaluate(() => ({
    ...window.__quiet,
    now: window.__describe(document.activeElement),
  }));
  assert.equal(quiet.focusEvents, 0, "arriving moves focus nowhere");
  assert.equal(quiet.now, quiet.focusAtStart, "the focused element did not change");
  assert.deepEqual(quiet.says, [SAYS], "announced once, politely");
  assert.equal(
    await page.locator("[data-customer-chat-announcement]").getAttribute("role"),
    "status",
  );
  for (const [name, samples] of Object.entries(await readWatch(page)))
    assertStill(name, samples, "the bar arriving");
  await shot(page, "10-arrived-write-skill-light");

  // It shows on every task: a row on Customer impact's card, the pill elsewhere, and it is not
  // announced again.
  await gotoStep(page, "impact");
  await arrival(page).waitFor();
  assert.equal(await arrival(page).getAttribute("data-customer-chat-arrival"), "card");
  assert.equal(await arrival(page).count(), 1, "one arrival on Customer impact");
  assert.equal(
    await page.locator("[data-customer-chat-open]").count(),
    0,
    "the row replaces the chip",
  );
  await assertNothingCovers(page, "Customer impact with the arrival");
  await gotoStep(page, "skill");
  await page.waitForTimeout(500);
  assert.equal(await arrival(page).count(), 1);
  assert.equal(await arrival(page).getAttribute("data-customer-chat-arrival"), "pill");
  const again = await page.evaluate(() => window.__quiet);
  assert.deepEqual(again.says, [SAYS], "not repeated by a task change");
  assert.equal(again.focusEvents > 0, true, "the stepper links took focus when pressed");

  // Selecting it expands the chat sheet: one sheet, the opening there, a suggested reply works.
  await arrival(page).locator("[data-customer-chat-arrival-open]").click();
  await sheet(page).waitFor({ state: "visible" });
  assert.equal(await arrival(page).count(), 0, "the arrival gives way to the sheet");
  assert.equal(await sheet(page).count(), 1, "one sheet on the page");
  assert.match(await sheet(page).innerText(), new RegExp(opening.slice(0, 20)));
  assert.equal(
    (await page.locator("[data-customer-chat-announcement]").innerText()).trim(),
    "",
    "opening it clears the notice",
  );
  await shot(page, "11-expanded-write-skill-light");
  const picked = await sheet(page).locator("[data-chat-suggestion]").first().innerText();
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await sheet(page)
    .locator("[data-customer-chat-log]")
    .getByText("Labelled fixture reply 1")
    .waitFor();
  assert.equal(flow.host.chat.posts[0].message, picked);
  // Minimized on a task without the Now card, it is the header pill: Talk to Maya, no dot until the
  // customer answers, nothing floating, and the pill opens the sheet again.
  await sheet(page).locator("[data-customer-chat-minimize]").click();
  await sheet(page).waitFor({ state: "hidden" });
  const minimizedPill = page.locator("[data-customer-chat-open][data-chat-minimized]");
  assert.equal(await minimizedPill.innerText(), "Talk to Maya");
  assert.equal(await minimizedPill.locator("[data-customer-chat-unread]").count(), 0);
  assert.equal(
    await minimizedPill.evaluate((node) => node === document.activeElement),
    true,
    "focus goes to the pill",
  );
  assert.ok((await minimizedPill.boundingBox()).height >= 44, "the pill is 44 px to press");
  await assertNothingCovers(page, "Write skill with the chat minimized", { hit: false });
  await shot(page, "17-minimized-write-skill-light");
  // Esc while the sheet is minimized is not the chat's. Pressed in the page (the editor, a menu),
  // it leaves the pill where it is and focus where it was: closing the hidden sheet took both.
  await page.locator('[data-stepper] [data-step-link="skill"]').locator("visible=true").focus();
  const focused = await page.evaluate(() => window.__describe(document.activeElement));
  await page.keyboard.press("Escape");
  await page.waitForTimeout(300);
  assert.equal(await minimizedPill.count(), 1, "Esc in the page keeps the minimized chat's pill");
  assert.equal(await sheet(page).getAttribute("data-chat-minimized"), "true", "still minimized");
  assert.equal(
    await page.evaluate(() => window.__describe(document.activeElement)),
    focused,
    "Esc in the page leaves focus where it was",
  );
  await minimizedPill.click();
  await sheet(page).waitFor({ state: "visible" });
  await page.keyboard.press("Escape");
  await sheet(page).waitFor({ state: "hidden" });
  const parked = await page.evaluate(() => {
    const node = document.activeElement;
    return { tag: node?.tagName, tabindex: node?.getAttribute("tabindex") };
  });
  assert.deepEqual(
    parked,
    { tag: "SPAN", tabindex: "-1" },
    "no chip here: focus parks in the page",
  );
  assert.equal(await arrival(page).count(), 0, "opened once, the arrival does not come back");
  assert.equal(await page.locator("[data-customer-chat-open]").count(), 0, "no pill once closed");

  // On Customer impact the chip opens that same sheet with the earlier messages.
  await gotoStep(page, "impact");
  const chipHere = page.locator("[data-customer-chat-open]");
  await chipHere.click();
  await sheet(page).waitFor({ state: "visible" });
  assert.equal(await sheet(page).count(), 1, "still one sheet");
  await sheet(page)
    .locator("[data-customer-chat-log]")
    .getByText("Labelled fixture reply 1")
    .waitFor();
  assert.match(await sheet(page).innerText(), new RegExp(opening.slice(0, 20)));
  await shot(page, "12-impact-chip-and-sheet-light");
  await page.keyboard.press("Escape");
  await sheet(page).waitFor({ state: "hidden" });
  assert.equal(
    await chipHere.evaluate((node) => node === document.activeElement),
    true,
    "Esc to chip",
  );

  // A reload after it was opened does not notify again.
  await page.reload();
  await page.locator('[data-step-panel="impact"]:not([hidden])').waitFor();
  await page.locator("[data-customer-chat-open]").waitFor({ timeout: 20_000 });
  await watchQuietly(page);
  await page.waitForTimeout(2_000);
  assert.equal(await arrival(page).count(), 0, "a reload after opening does not notify again");
  assert.deepEqual((await page.evaluate(() => window.__quiet)).says, []);
  await context.close();
}

/** The pill's three forms, by the width of its slot alone. The row decides that width (the
 * lab's title, the promise, the controls, the font), so the slot is held at each width here:
 * words with the dismiss control, the portrait with the dismiss control, and, in a slot too
 * narrow for both, the portrait alone, still 44 px to press and still inside its slot. It leaves
 * the slot narrow, where Esc is the only way to dismiss without opening the chat. */
async function checkPillForms(page) {
  const open = arrival(page).locator("[data-customer-chat-arrival-open]");
  const words = open.getByText("Maya sent a message", { exact: true });
  const dismiss = arrival(page).getByRole("button", { name: "Dismiss message" });
  for (const [width, wordsShown, dismissShown] of [
    [240, true, true],
    [86, false, true],
    [80, false, false],
    [44, false, false],
  ]) {
    const inside = await page.locator("[data-customer-chat-slot]").evaluate((slot, px) => {
      slot.style.flex = `0 0 ${px}px`;
      slot.style.minWidth = "0";
      const box = slot.getBoundingClientRect();
      const within = (node) => {
        const own = node.getBoundingClientRect();
        return own.width === 0 || (own.left >= box.left - 0.5 && own.right <= box.right + 0.5);
      };
      return [...slot.querySelectorAll("button")].every(within);
    }, width);
    const where = `a ${width} px slot`;
    assert.equal(await words.isVisible(), wordsShown, `${where}: the pill's words`);
    assert.equal(await dismiss.isVisible(), dismissShown, `${where}: the dismiss control`);
    assert.equal(inside, true, `${where}: the pill stays inside its slot`);
    assert.ok((await open.boundingBox()).height >= 44, `${where}: 44 px to press`);
    assert.equal(await open.locator("img").isVisible(), true, `${where}: the portrait shows`);
  }
}

// 7. Dismissed: closing the bar keeps it away for the run, also after a reload. A reload before
// it was opened or closed shows the bar again, without announcing it again.
for (const [how, task] of [
  ["close button", "skill"],
  ["Esc", "skill"],
  ["Esc on a narrow slot", "skill"],
  ["card close button", "impact"],
]) {
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, task, "light", {
    goal: task === "impact",
  });
  await arrival(page).waitFor({ timeout: 20_000 });
  await page.waitForTimeout(500);
  assert.equal(
    (await page.locator("[data-customer-chat-announcement]").innerText()).trim(),
    SAYS,
    "a first arrival is announced",
  );
  await page.reload();
  await page.locator(`[data-step-panel="${task}"]:not([hidden])`).waitFor();
  await watchQuietly(page);
  await arrival(page).waitFor({ timeout: 20_000 });
  await page.waitForTimeout(500);
  assert.deepEqual(
    await page.evaluate(() => window.__quiet.says),
    [],
    "not announced after a reload",
  );
  assert.equal(
    (await page.locator("[data-customer-chat-announcement]").innerText()).trim(),
    "",
    "the status line stays empty after a reload",
  );
  if (how === "Esc on a narrow slot") await checkPillForms(page);
  if (how.startsWith("Esc")) {
    await arrival(page).locator("[data-customer-chat-arrival-open]").focus();
    await page.keyboard.press("Escape");
  } else await arrival(page).getByRole("button", { name: "Dismiss message" }).click();
  await arrival(page).waitFor({ state: "detached" });
  assert.equal(await sheet(page).isHidden(), true, `${how}: dismissing opens nothing`);
  if (task === "impact")
    assert.equal(
      await page.locator("[data-customer-chat-open]").count(),
      1,
      `${how}: the card shows its chip again`,
    );
  assert.equal(
    await page.evaluate(() => document.activeElement?.tagName),
    "SPAN",
    `${how}: focus parks in the page`,
  );
  await page.reload();
  await page.locator(`[data-step-panel="${task}"]:not([hidden])`).waitFor();
  await page.waitForTimeout(3_000);
  assert.equal(await arrival(page).count(), 0, `${how}: dismissed, it stays away after a reload`);
  await context.close();
}

// 7b. Nothing the chat draws covers the task column's last action: at the viewport that hid 324 px
// of the Next button (1728x841) and at a laptop (1280x720), on the card's row and the header pill.
for (const viewport of [
  { width: 1728, height: 841 },
  { width: 1280, height: 720 },
]) {
  for (const task of ["impact", "skill", "evaluate", "operate"]) {
    const relay = hostFor("midweek", { chat: true, step: "impact" });
    const { context, page } = await openLab("midweek", relay, task, "light", {
      goal: task === "impact",
      viewport,
    });
    await arrival(page).waitFor({ timeout: 20_000 });
    await page.waitForTimeout(500);
    await assertNothingCovers(page, `${task} at ${viewport.width}x${viewport.height}`);
    await context.close();
  }
}

// 7c. Once the run has a receipt the complaint is no longer unread on Operate. The arrival is first
// shown there (the positive control: chat ready, no receipt yet), then the run finishes and the
// receipt is read: the arrival goes and the page asked for the receipt before it did.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const fetched = [];
  const { context, page } = await openLab("midweek", relay, "operate", "light", {
    goal: false,
    requests: fetched,
  });
  await arrival(page).waitFor({ timeout: 20_000 });
  assert.equal(await arrival(page).getAttribute("data-customer-chat-arrival"), "pill");
  const before = fetched.length;
  relay.host.live = "finished";
  relay.host.recovered = true;
  await arrival(page).waitFor({ state: "detached", timeout: 40_000 });
  assert.ok(
    fetched.slice(before).some((url) => /\/receipt(\?|$)/.test(url)),
    "the receipt was read before the arrival went",
  );
  await context.close();
}

// 7h. The open sheet covers no action on a laptop at least 841 px tall: the task column leaves
// room under its last control while the sheet floats. On a shorter screen the sheet, tall enough
// for its header, a reply and its controls, leaves too little of the column above it, so
// Minimize frees the action. The incident's conversation closes by itself once the run has a
// receipt. Both are the owner's decisions of 16 November 2026.
for (const [viewport, short] of [
  [{ width: 1728, height: 841 }, false],
  [{ width: 1440, height: 900 }, false],
  [{ width: 1280, height: 720 }, true],
  [{ width: 1024, height: 768 }, true],
]) {
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact", "light", { viewport });
  const where = `${viewport.width}x${viewport.height}`;
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  if (short) {
    await sheet(page).locator("[data-customer-chat-minimize]").click();
    await sheet(page).waitFor({ state: "hidden" });
    await assertLastActionClear(page, `${where} with the sheet minimized`);
    await opener(page).click();
    await sheet(page).waitFor({ state: "visible" });
  } else {
    await assertLastActionClear(page, `${where} with the sheet open`);
  }
  relay.host.live = "finished";
  relay.host.recovered = true;
  await sheet(page).waitFor({ state: "hidden", timeout: 40_000 });
  assert.equal(
    await page.evaluate(() => document.documentElement.dataset.chatSheet ?? null),
    null,
    `${where}: no room is kept once the sheet is closed`,
  );
  await context.close();
}

// 7h. One column (an iPad in portrait): the page scrolls and the panel follows the steps, so the
// room under the open sheet belongs to the end of the page, not to the step column. Scrolled to
// the bottom, the last thing the page draws sits above the sheet.
{
  // Write skill has no Now card, so the arrival is the header pill, as on a phone.
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const viewport = { width: 834, height: 1194 };
  const { context, page } = await openLab("midweek", relay, "skill", "light", {
    viewport,
    goal: false,
  });
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  const room = await page.evaluate(() => {
    window.scrollTo(0, document.documentElement.scrollHeight);
    const grid = document.querySelector("[data-lab-grid]");
    const shown = [...grid.children].filter((node) => node.getClientRects().length);
    const last = shown.at(-1);
    const column = document.querySelector("[data-step-column]");
    const sheetTop = document
      .querySelector("[data-customer-chat-sheet]")
      .getBoundingClientRect().top;
    return {
      lastBottom: last.getBoundingClientRect().bottom,
      sheetTop,
      columnPad: getComputedStyle(column).paddingBottom,
      gridPad: parseFloat(getComputedStyle(grid).paddingBottom),
    };
  });
  assert.ok(
    room.lastBottom <= room.sheetTop + 1,
    "834x1194: the page's last content clears the sheet",
  );
  assert.equal(room.columnPad, "0px", "834x1194: the step column keeps no room of its own");
  assert.ok(room.gridPad > 400, "834x1194: the room is the grid's, under whichever is last");
  await context.close();
}

const LONG_REPLIES = [
  "I think the connection pools are too small for the traffic you are seeing right now",
  "I think the release added a setting that ties up connections for the whole proxy",
  "I think the database is out of CPU or memory at the busiest minute of the night",
];
// 7i. The sheet always holds its controls: Close, the three suggestions, the input and Send sit
// inside its box and are not covered, with the log shrinking to what is left, at three small
// sizes. After a reply the customer's answer shows in full in the log, and Close is still there:
// the log scrolls itself, never the sheet.
for (const viewport of [
  { width: 1280, height: 720 },
  { width: 1024, height: 768 },
  { width: 320, height: 568 },
]) {
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  // A phone shows the arrival as the header pill, so it opens from a task with no Now card.
  const step = viewport.width < 400 ? "skill" : "impact";
  const { context, page } = await openLab("midweek", relay, step, "light", {
    viewport,
    goal: false,
    suggestions: LONG_REPLIES,
  });
  const where = `${viewport.width}x${viewport.height}`;
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  const suggestions = sheet(page).locator("[data-chat-suggestion]");
  assert.equal(await suggestions.count(), 3, `${where}: three suggestions show`);
  const close = sheet(page).getByRole("button", { name: "Close chat" });
  const assertInside = async (parts, moment) => {
    const frame = await sheet(page).boundingBox();
    for (const [index, part] of parts.entries()) {
      const box = await part.boundingBox();
      assert.ok(box, `${where} ${moment}: control ${index} is drawn`);
      assert.ok(
        box.y >= frame.y - 0.5 &&
          box.y + box.height <= frame.y + frame.height + 0.5 &&
          box.x >= frame.x - 0.5 &&
          box.x + box.width <= frame.x + frame.width + 0.5,
        `${where} ${moment}: control ${index} is inside the sheet (${JSON.stringify(box)} in ${JSON.stringify(frame)})`,
      );
      const hit = await part.evaluate((node) => {
        const rect = node.getBoundingClientRect();
        const found = document.elementFromPoint(
          rect.left + rect.width / 2,
          rect.top + rect.height / 2,
        );
        return found !== null && node.contains(found);
      });
      assert.ok(hit, `${where} ${moment}: control ${index} is not covered`);
    }
  };
  await assertInside(
    [
      close,
      ...(await suggestions.all()),
      sheet(page).locator("[data-customer-chat-input]"),
      sheet(page).locator('form button[type="submit"]'),
    ],
    "opened",
  );
  await suggestions.first().click();
  const answer = sheet(page).locator('[data-customer-chat-log] [data-chat-from="customer"]').nth(1);
  await answer.waitFor();
  await page.waitForTimeout(300);
  await assertInside([close, sheet(page).locator("[data-customer-chat-input]")], "after a reply");
  const shown = await answer.evaluate((node) => {
    const line = node.getBoundingClientRect();
    const log = node.closest("[data-customer-chat-log]").getBoundingClientRect();
    return line.top >= log.top - 0.5 && line.bottom <= log.bottom + 0.5;
  });
  assert.ok(shown, `${where}: the customer's answer shows in full in the log`);
  await context.close();
}

// 7j. On a phone held sideways the sheet is shorter than its header and controls together. The
// sheet then scrolls as a whole, so Close at its top and the message box at its bottom can each
// be reached with the wheel; nothing it holds is cut off for good.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  // Below the laptop layout the arrival is the header pill, on a task with no Now card.
  const { context, page } = await openLab("midweek", relay, "skill", "light", {
    viewport: { width: 844, height: 340 },
    goal: false,
    suggestions: LONG_REPLIES,
  });
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await sheet(page)
    .locator('[data-customer-chat-log] [data-chat-from="customer"]')
    .nth(1)
    .waitFor();
  await page.waitForTimeout(300);
  assert.ok(
    await sheet(page).evaluate((node) => node.scrollHeight > node.clientHeight + 1),
    "844x340: the sheet is shorter than its content, so the scrolling sheet is what is checked",
  );
  const reach = async (part, dy, name) => {
    const frame = await sheet(page).boundingBox();
    await page.mouse.move(frame.x + frame.width / 2, frame.y + frame.height - 6);
    await page.mouse.wheel(0, dy);
    await page.waitForTimeout(300);
    const box = await part.boundingBox();
    assert.ok(
      box && box.y >= frame.y - 0.5 && box.y + box.height <= frame.y + frame.height + 0.5,
      `844x340: ${name} is reached by scrolling the sheet (${JSON.stringify(box)} in ${JSON.stringify(frame)})`,
    );
  };
  await reach(sheet(page).getByRole("button", { name: "Close chat" }), -2000, "Close");
  await reach(sheet(page).locator("[data-customer-chat-input]"), 2000, "the message box");
  await context.close();
}

// 7d. Minimized while the customer is still answering, the chip gets an unread dot when the answer
// arrives, and opening it clears the dot.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact");
  await page.route(
    (url) => /customer-chat/.test(url.pathname),
    async (intercepted) => {
      if (intercepted.request().method() === "POST") await page.waitForTimeout(1_500);
      return intercepted.fallback();
    },
  );
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await sheet(page).locator("[data-customer-chat-minimize]").click();
  const chipNow = page.locator("[data-customer-chat-open][data-chat-minimized]");
  await chipNow.waitFor();
  await chipNow.locator("[data-customer-chat-unread]").waitFor({ timeout: 10_000 });
  assert.match(await chipNow.innerText(), /Talk to Maya/);
  await shot(page, "18-minimized-unread-impact-light");
  await chipNow.click();
  await sheet(page).waitFor({ state: "visible" });
  assert.equal(await page.locator("[data-customer-chat-unread]").count(), 0, "opening clears it");
  await context.close();
}

// 7e. The header and the first task card hold still while the pill arrives and when it is
// dismissed, at three widths.
for (const viewport of [
  { width: 1024, height: 768 },
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
]) {
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  let release;
  const hold = new Promise((resolve) => (release = resolve));
  const { context, page } = await openLab("midweek", relay, "skill", "light", {
    goal: false,
    viewport,
    hold,
  });
  const where = `${viewport.width}x${viewport.height}`;
  const sample = () =>
    page.evaluate(() => {
      const header = document
        .querySelector("h1")
        .parentElement.parentElement.getBoundingClientRect();
      const card = document
        .querySelector('[data-step-panel="skill"]:not([hidden])')
        .getBoundingClientRect();
      return { height: header.height, top: card.top };
    });
  const before = await sample();
  assert.equal(
    await arrival(page).count(),
    0,
    `${where}: no pill before the customer's opening is read`,
  );
  release();
  await arrival(page).waitFor({ timeout: 40_000 });
  await page.waitForTimeout(600);
  const showing = await sample();
  await arrival(page).getByRole("button", { name: "Dismiss message" }).click();
  await arrival(page).waitFor({ state: "detached" });
  await page.waitForTimeout(300);
  const after = await sample();
  assert.deepEqual(showing, before, `${where}: the pill moves neither header nor card`);
  assert.deepEqual(after, before, `${where}: dismissing moves neither header nor card`);
  await context.close();
}

// 7f. A focused arrival that unmounts on a task change parks focus in the page, not the body.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "skill", "light", { goal: false });
  const parkedNow = () =>
    page.evaluate(() => {
      const node = document.activeElement;
      return { tag: node?.tagName, tabindex: node?.getAttribute("tabindex") };
    });
  const change = (id) =>
    page.evaluate((step) => {
      [...document.querySelectorAll(`[data-stepper] [data-step-link="${step}"]`)]
        .find((link) => link.getBoundingClientRect().width > 0)
        .click();
    }, id);
  await arrival(page).waitFor({ timeout: 20_000 });
  await page.locator("[data-customer-chat-arrival-open]").focus();
  await change("impact");
  await page.locator('[data-customer-chat-arrival="card"]').waitFor();
  assert.deepEqual(await parkedNow(), { tag: "SPAN", tabindex: "-1" }, "pill to card");
  await page.locator("[data-customer-chat-arrival-open]").focus();
  await change("skill");
  await page.locator('[data-customer-chat-arrival="pill"]').waitFor();
  assert.deepEqual(await parkedNow(), { tag: "SPAN", tabindex: "-1" }, "card to pill");
  await context.close();
}

// 7g. The incident's conversation closes with the incident. Open on Customer impact, the receipt
// lands: the sheet closes by itself, nothing claims to be minimized, and Return to customer's own
// chat opens the Return conversation.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact");
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  relay.host.live = "finished";
  relay.host.recovered = true;
  await sheet(page).waitFor({ state: "hidden", timeout: 40_000 });
  await gotoStep(page, "return");
  await page.locator("[data-customer-chat-open]").waitFor({ timeout: 20_000 });
  assert.equal(
    await page.locator("[data-chat-minimized]").count(),
    0,
    "nothing claims to be minimized",
  );
  await page.locator("[data-customer-chat-open]").click();
  await sheet(page).waitFor({ state: "visible" });
  assert.equal(await sheet(page).getAttribute("data-chat-stage"), "return", "Return is reachable");
  await context.close();
}

// 7k. A reply that arrives while the sheet is minimized is in view when the sheet shows again: a
// hidden sheet has no height to scroll, so the log scrolls to its newest line on showing.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact", "light", {
    viewport: { width: 1280, height: 720 },
    suggestions: LONG_REPLIES,
  });
  let slow = false;
  await page.route(
    (url) => /customer-chat/.test(url.pathname),
    async (intercepted) => {
      if (slow && intercepted.request().method() === "POST") await page.waitForTimeout(1_500);
      return intercepted.fallback();
    },
  );
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await sheet(page).getByText("Labelled fixture reply 1").waitFor();
  const input = sheet(page).locator("[data-customer-chat-input]");
  await input.fill("Is anything else going on?");
  await input.press("Enter");
  await sheet(page).getByText("Labelled fixture reply 2").waitFor();
  slow = true;
  await input.fill("Can you try once more?");
  await input.press("Enter");
  await sheet(page).locator("[data-customer-chat-minimize]").click();
  const chip = page.locator("[data-customer-chat-open][data-chat-minimized]");
  await chip.locator("[data-customer-chat-unread]").waitFor({ timeout: 10_000 });
  await chip.click();
  await sheet(page).waitFor({ state: "visible" });
  const log = sheet(page).locator("[data-customer-chat-log]");
  await sheet(page).getByText("Labelled fixture reply 3").waitFor();
  const reach = await log.evaluate((node) => ({
    overflows: node.scrollHeight > node.clientHeight + 1,
    gap: node.scrollHeight - node.clientHeight - node.scrollTop,
  }));
  assert.ok(reach.overflows, "1280x720: the log is longer than its box, so scrolling is checked");
  assert.ok(
    reach.gap <= 1,
    `1280x720: the newest reply is in view after minimizing (${reach.gap})`,
  );
  await context.close();
}

// 7l. In the dark appearance the pill on the title row is inverted (the light ink as its surface,
// the canvas colour as its words), so it stands out from the page and reads at 4.5:1. The row on
// the Now card is a charcoal surface set off by a light grey edge, its words reading at 4.5:1, and
// its unread dot breathes unless the participant asks for less motion. In the light appearance the
// pill face stays on the raised surface and the row stays flat on its card.
{
  const contrast = (page, selector) =>
    page.locator(selector).evaluate((node) => {
      const rgb = (value) =>
        value
          .match(/[\d.]+/g)
          .slice(0, 4)
          .map(Number);
      const lum = ([r, g, b]) => {
        const lin = (c) => ((c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
        return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
      };
      const ratio = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
      const solid = (element) => {
        for (let at = element; at; at = at.parentElement) {
          const color = rgb(getComputedStyle(at).backgroundColor);
          if ((color[3] ?? 1) > 0.5) return color;
        }
        return [255, 255, 255];
      };
      const bar = node.matches("[data-customer-chat-arrival='pill']")
        ? node.querySelector("[data-customer-chat-arrival-open] > span")
        : node;
      const face = rgb(getComputedStyle(bar).backgroundColor);
      const behind = solid(bar.parentElement);
      const wordsNode = node.matches("[data-customer-chat-arrival='pill']")
        ? node.querySelector("[data-customer-chat-arrival-open] > span > span:last-child")
        : node.querySelector("p");
      const words = rgb(getComputedStyle(wordsNode).color);
      const own = (face[3] ?? 1) > 0.5 ? face : behind;
      const edge = rgb(getComputedStyle(bar).borderTopColor);
      const edged = parseFloat(getComputedStyle(bar).borderTopWidth) > 0 && (edge[3] ?? 1) > 0.5;
      return {
        filled: (face[3] ?? 1) > 0.5,
        // The pill stands out by its fill; the row, whose charcoal fill is near its card's, by its edge.
        fromPage: ratio(
          lum(node.matches("[data-customer-chat-arrival='card']") ? edge : own),
          lum(behind),
        ),
        edged,
        wordsOnBar: ratio(lum(words), lum(own)),
        dot: getComputedStyle(node.querySelector("[data-customer-chat-unread]") ?? node)
          .animationName,
      };
    });
  for (const [step, where, selector] of [
    ["impact", "the row on Customer impact", "[data-customer-chat-arrival='card']"],
    ["skill", "the pill on Write skill", "[data-customer-chat-arrival='pill']"],
  ]) {
    const dark = await openLab(
      "midweek",
      hostFor("midweek", { chat: true, step: "impact" }),
      step,
      "dark",
      {
        goal: step === "impact",
      },
    );
    await arrival(dark.page).waitFor({ timeout: 20_000 });
    await dark.page.evaluate(() =>
      Promise.all(
        document
          .querySelector("[data-customer-chat-arrival]")
          .getAnimations()
          .map((a) => a.finished),
      ),
    );
    const seen = await contrast(dark.page, selector);
    assert.equal(seen.filled, true, `dark, ${where}: the bar is a filled surface`);
    if (step === "impact") assert.equal(seen.edged, true, `dark, ${where}: the row has an edge`);
    assert.equal(seen.dot, "none", `dark, ${where}: the dot stands still under reduced motion`);
    assert.ok(
      seen.fromPage >= 3,
      `dark, ${where}: the bar stands out from the page (${seen.fromPage})`,
    );
    assert.ok(seen.wordsOnBar >= 4.5, `dark, ${where}: its words read (${seen.wordsOnBar})`);
    if (step === "impact") {
      // The Reply button's hover must show on the row: a fill that is not the row's, words that
      // still read on it, and the edge a step lighter.
      const reply = dark.page.locator("[data-customer-chat-arrival-open]");
      const look = () =>
        reply.evaluate((button) => {
          const channels = (value) =>
            value
              .match(/[\d.]+/g)
              .slice(0, 3)
              .map(Number);
          const lin = (c) => ((c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
          const lum = ([r, g, b]) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
          const style = getComputedStyle(button);
          const row = getComputedStyle(button.closest("[data-customer-chat-arrival]"));
          const fill = channels(style.backgroundColor);
          const ratio = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
          return {
            fill: style.backgroundColor,
            row: row.backgroundColor,
            edge: style.borderTopColor,
            words: ratio(lum(channels(style.color)), lum(fill)),
          };
        });
      const resting = await look();
      await reply.hover();
      await dark.page.waitForTimeout(500);
      const hovered = await look();
      assert.notEqual(
        hovered.fill,
        hovered.row,
        "dark, the row: Reply's hover fill is not the row's",
      );
      assert.notEqual(hovered.fill, resting.fill, "dark, the row: Reply's hover changes its fill");
      assert.notEqual(hovered.edge, resting.edge, "dark, the row: Reply's hover lightens its edge");
      assert.ok(hovered.words >= 4.5, `dark, the row: Reply reads on hover (${hovered.words})`);
    }
    await dark.context.close();
    if (step === "impact") {
      const moving = await openLab(
        "midweek",
        hostFor("midweek", { chat: true, step: "impact" }),
        step,
        "dark",
        { goal: true, motion: "no-preference" },
      );
      await arrival(moving.page).waitFor({ timeout: 20_000 });
      const breathing = await contrast(moving.page, selector);
      assert.equal(breathing.dot, "unread-breathe", "dark, the row: the unread dot breathes");
      await moving.context.close();
    }
    const light = await openLab(
      "midweek",
      hostFor("midweek", { chat: true, step: "impact" }),
      step,
      "light",
      {
        goal: step === "impact",
      },
    );
    await arrival(light.page).waitFor({ timeout: 20_000 });
    const plain = await contrast(light.page, selector);
    assert.equal(plain.filled, step === "skill", `light, ${where}: the bar is as it was`);
    await light.context.close();
  }
}

// 7o. One notification per customer event. On Customer impact at 1440x900 the Now card and the
// arriving message already tell the customer's failure, so the storefront's note for the same
// failure is not raised and the Reply button stays reachable. Where nothing else tells it, on
// another task or with the Now card folded on a phone, the note is raised.
for (const lab of ["friday", "superbowl"]) {
  const toast = (page) => page.locator("[data-order-toast='fail']");
  const here = await openLab(lab, hostFor(lab, { chat: true, step: "impact" }), "impact", "light", {
    toasts: true,
  });
  await arrival(here.page).waitFor({ timeout: 20_000 });
  await here.page.waitForTimeout(1500);
  assert.equal(await toast(here.page).count(), 0, `${lab}: no storefront note over the Now card`);
  const reach = await here.page
    .locator("[data-customer-chat-arrival-open]")
    .locator("visible=true")
    .evaluate((button) => {
      const box = button.getBoundingClientRect();
      const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      return button.contains(top);
    });
  assert.equal(reach, true, `${lab}: the arriving card's Reply is reachable`);
  await here.context.close();
  for (const [where, step, viewport] of [
    ["on another task", "skill", { width: 1440, height: 900 }],
    ["with the Now card folded on a phone", "impact", { width: 390, height: 844 }],
  ]) {
    const other = await openLab(lab, hostFor(lab, { chat: true, step: "impact" }), step, "light", {
      toasts: true,
      viewport,
      goal: false,
    });
    await toast(other.page).waitFor({ timeout: 20_000 });
    assert.equal(await toast(other.page).count(), 1, `${lab}: the note is raised ${where}`);
    await other.context.close();
  }
}

// 7m. A reload keeps the open conversation: the lines come back, the next message goes to the same
// conversation (the host answers reply 2, not a new reply 1), and the incident's conversation is
// forgotten once the run has a receipt.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact");
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await sheet(page).getByText("Labelled fixture reply 1").waitFor();
  const said = await sheet(page).locator("[data-chat-from='you']").first().innerText();
  await page.reload();
  await page.locator(`[data-step-panel="impact"]:not([hidden])`).waitFor();
  await page.locator("[data-now-goal]").waitFor();
  await opener(page).waitFor({ timeout: 20_000 });
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  const log = sheet(page).locator("[data-customer-chat-log]");
  await log.getByText("Labelled fixture reply 1").waitFor();
  assert.ok((await log.innerText()).includes(said.replace(/^You: /, "")), "the participant's line");
  assert.ok((await log.innerText()).includes(OPENING.midweek.impact.opening), "the opening");
  const input = sheet(page).locator("[data-customer-chat-input]");
  await input.fill("Thanks, one more thing");
  await input.press("Enter");
  await log.getByText("Labelled fixture reply 2").waitFor();
  assert.equal(relay.host.chat.conversations.size, 1, "the same conversation went on");
  // A new run is a different key: the conversation is not brought back.
  await page.evaluate(() => {
    const key = Object.keys(localStorage).find((name) => name.startsWith("agenteats-chat:"));
    const kept = JSON.parse(localStorage.getItem(key));
    const [only] = Object.keys(kept);
    localStorage.setItem(key, JSON.stringify({ [only.replace(/-[^-]+$/, "-other")]: kept[only] }));
  });
  await page.reload();
  await opener(page).waitFor({ timeout: 20_000 });
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  assert.equal(await log.locator("[data-chat-from='you']").count(), 0, "another run starts afresh");
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await log.getByText("Labelled fixture reply 1").waitFor();
  // The receipt ends the incident's conversation: nothing of it stays in this browser.
  relay.host.live = "finished";
  relay.host.recovered = true;
  await sheet(page).waitFor({ state: "hidden", timeout: 40_000 });
  // The sheet hides as soon as the run finishes; the page reads the receipt on its own poll, and
  // only then is the incident's conversation forgotten. Wait for that, not for the sheet.
  await page
    .waitForFunction(
      () =>
        !Object.keys(localStorage)
          .filter((name) => name.startsWith("agenteats-chat:"))
          .some((name) => (localStorage.getItem(name) ?? "").includes("impact-")),
      undefined,
      { timeout: 30_000 },
    )
    .catch(() => {});
  // Then a second's settle: an entry written back after it was forgotten still fails the check.
  await page.waitForTimeout(1000);
  const left = await page.evaluate(() =>
    Object.keys(localStorage)
      .filter((name) => name.startsWith("agenteats-chat:"))
      .map((name) => localStorage.getItem(name)),
  );
  assert.equal(
    left.some((value) => value.includes("impact-")),
    false,
    "the incident's conversation is not kept once the run has a receipt",
  );
  await context.close();
}

// 7n. A conversation the host lost does not trap the participant. The host keeps conversations in
// memory only, so after it restarts a kept conversation's id is unknown to it. A reload brings the
// kept lines back; sending gets no answer three times; the sheet then starts again from the
// opening with a note and working controls, and nothing is kept of the dead conversation, so the
// next reload also starts afresh.
{
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact");
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await sheet(page).getByText("Labelled fixture reply 1").waitFor();
  relay.host.chat.conversations.clear();
  await page.reload();
  await page.locator('[data-step-panel="impact"]:not([hidden])').waitFor();
  await page.locator("[data-now-goal]").waitFor();
  await opener(page).waitFor({ timeout: 20_000 });
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  const log = sheet(page).locator("[data-customer-chat-log]");
  await log.getByText("Labelled fixture reply 1").waitFor();
  const input = sheet(page).locator("[data-customer-chat-input]");
  for (const attempt of [1, 2, 3]) {
    await input.fill(`Hello again ${attempt}`);
    const answered = page.waitForResponse(
      (response) => response.request().method() === "POST" && /customer-chat/.test(response.url()),
    );
    await input.press("Enter");
    await answered;
    await page.waitForTimeout(300);
  }
  await page.locator("[data-chat-notice]").waitFor();
  assert.equal(await page.locator("[data-chat-unavailable]").count(), 0, "not given up on");
  assert.equal(await log.getByText("Labelled fixture reply 1").count(), 0, "the dead lines go");
  assert.ok((await log.innerText()).includes(OPENING.midweek.impact.opening), "the opening");
  assert.equal(await input.count(), 1, "the message box is still there");
  assert.equal(await input.inputValue(), "Hello again 3", "the message is kept to send again");
  assert.equal(
    await page.evaluate(
      () => Object.keys(localStorage).filter((name) => name.startsWith("agenteats-chat:")).length,
    ),
    0,
    "nothing is kept of the lost conversation",
  );
  await page.reload();
  await opener(page).waitFor({ timeout: 20_000 });
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  assert.equal(await log.locator("[data-chat-from='you']").count(), 0, "a reload starts afresh");
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await log.getByText("Labelled fixture reply 1").waitFor();
  await context.close();
}

// 8. Chat off: nothing renders on any task.
{
  const relay = hostFor("midweek", { chat: false, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact", "light", { goal: false });
  for (const id of ["impact", "skill", "evaluate", "operate", "return"]) {
    await page.goto(`${base}/lab/midweek?step=${id}`);
    await page.locator(`[data-step-panel="${id}"]`).waitFor();
    await page.waitForTimeout(1_500);
    for (const part of [
      "[data-customer-chat-arrival]",
      "[data-customer-chat-open]",
      "[data-customer-chat-sheet]",
    ])
      assert.equal(await page.locator(part).count(), 0, `chat off, ${id}: no ${part}`);
  }
  await context.close();
}

// 9. The incident's chat after Finish (the 12 November event walk, changed on 16 November: the
// sheet, open or minimized, closes once the run has a receipt). Left minimized or open during
// the incident, it is gone at Return to customer, whose own chat opens the Return conversation
// and takes the message; it never says the customer is not available.
for (const left of ["minimized", "open"]) {
  const relay = hostFor("midweek", { chat: true, step: "impact" });
  const { context, page } = await openLab("midweek", relay, "impact");
  await opener(page).click();
  await sheet(page).waitFor({ state: "visible" });
  await sheet(page).locator("[data-chat-suggestion]").first().click();
  await sheet(page).getByText("Labelled fixture reply 1").waitFor();
  if (left === "minimized") await sheet(page).locator("[data-customer-chat-minimize]").click();
  relay.host.live = "finished";
  relay.host.recovered = true;
  await gotoStep(page, "return");
  await page.locator("[data-customer-chat-open]").waitFor({ timeout: 20_000 });
  assert.equal(await page.locator("[data-chat-minimized]").count(), 0, `${left}: not folded`);
  assert.equal(await sheet(page).isVisible(), false, `${left}: the incident's sheet is closed`);
  await page.locator("[data-customer-chat-open]").click();
  await page.locator('[data-customer-chat-sheet][data-chat-stage="return"]').waitFor();
  assert.equal(await sheet(page).getAttribute("data-chat-minimized"), null, `${left}: expanded`);
  assert.match(await sheet(page).innerText(), /Can I order now\?/, `${left}: Return's opening`);
  assert.equal(await page.locator("[data-chat-unavailable]").count(), 0, "not 'not available'");
  const box = sheet(page).locator("[data-customer-chat-input]");
  await box.fill("A fresh order went through just now");
  await box.press("Enter");
  await sheet(page).getByText("Labelled fixture reply 1").waitFor();
  assert.deepEqual(
    relay.host.chat.posts.map((post) => post.stage),
    ["impact", "return"],
    `${left}: the message went to the Return conversation`,
  );
  await context.close();
}

// 10. Screenshots of the bar: light and dark, at 1440x900 and 1280x720.
if (shots) {
  for (const scheme of ["light", "dark"])
    for (const [width, height] of [
      [1440, 900],
      [1280, 720],
    ]) {
      const relay = hostFor("midweek", { chat: true, step: "impact" });
      const opened = await openLab("midweek", relay, "skill", scheme, {
        goal: false,
        viewport: { width, height },
      });
      await arrival(opened.page).waitFor({ timeout: 20_000 });
      await opened.page.waitForTimeout(500);
      await shot(opened.page, `13-arrived-write-skill-${scheme}-${width}x${height}`);
      if (width === 1440) {
        await opened.page.locator("[data-customer-chat-arrival-open]").click();
        await sheet(opened.page).waitFor({ state: "visible" });
        await shot(opened.page, `14-expanded-write-skill-${scheme}-${width}x${height}`);
      }
      await opened.context.close();
    }
  for (const scheme of ["light", "dark"]) {
    const relay = hostFor("midweek", { chat: true, step: "impact" });
    const opened = await openLab("midweek", relay, "impact", scheme);
    await opener(opened.page).click();
    await sheet(opened.page).waitFor({ state: "visible" });
    await shot(opened.page, `15-impact-chip-and-sheet-${scheme}-1440x900`);
    await opened.context.close();
  }
}

await browser.close();
// This page rewrites the server's `workspaceFiles` flag after it rendered, so a hydration
// mismatch (React #418) is expected here, as in test-click-through-ui.mjs; any other error fails.
const unexpected = errors.filter(
  (message) =>
    !/^\w+: (Minified React error #418\b|Hydration failed because the server rendered (HTML|text) didn't match)/.test(
      message,
    ),
);
assert.deepEqual(unexpected, [], "no page errors");
console.log("customer chat: ok");
