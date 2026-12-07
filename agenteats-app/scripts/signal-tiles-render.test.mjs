/* The Live signals tiles as the page renders them: the before-recycle sentence must reach the
 * DOM, and only from the answer's own `recycled_at`. Loads the component through Vite's SSR
 * loader, so the JSX in `signal-tiles.tsx` is what runs. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import { STALE_AFTER_MS } from "../src/lib/workshop/signals.ts";

const root = fileURLToPath(new URL("..", import.meta.url));
const pinnedViews = JSON.parse(
  readFileSync(new URL("../../backend/tests/signals-views.json", import.meta.url), "utf8"),
);
const HEADLINE = "No reading since the recycle";
const SENTENCE = /Last reading 394 at \d{1,2}:\d{2}[^<]*, before connections were recycled\./;

/** The Pinned sessions tile's own markup. */
function pinnedTile(html) {
  const match = html.match(/<li data-signal-tile="pinned".*?<\/li>/s);
  assert.ok(match, "the Pinned sessions tile is drawn");
  return match[0];
}

let server;
let SignalTiles;

before(async () => {
  server = await createServer({
    root,
    configFile: false,
    logLevel: "silent",
    appType: "custom",
    server: { middlewareMode: true, hmr: false, ws: false },
    resolve: { alias: { "@": fileURLToPath(new URL("../src", import.meta.url)) } },
    esbuild: { jsx: "automatic" },
  });
  ({ SignalTiles } = await server.ssrLoadModule("/src/components/ops/signal-tiles.tsx"));
});

after(async () => {
  await server?.close();
});

function render(lab, signals) {
  return renderToStaticMarkup(
    createElement(SignalTiles, {
      lab,
      view: { state: "ok", signals },
      consoleEnabled: false,
      links: false,
    }),
  );
}

/** The recycled Midweek view with its Pinned reading taken a minute before the recycle. */
function recycled(latestAt) {
  const view = structuredClone(pinnedViews.midweek_recycled);
  const pinned = view.tiles.find((tile) => tile.id === "pinned");
  assert.ok(pinned.latest !== null, "the pinned view has a reading");
  pinned.latest = 394;
  pinned.latest_at = latestAt;
  return view;
}

test("the Pinned sessions tile reads No reading since the recycle, not 394", () => {
  const view = recycled("2026-10-07T12:08:00+00:00");
  assert.equal(view.recycled_at, "2026-10-07T12:10:00+00:00");
  const tile = pinnedTile(render("midweek", view));
  assert.match(tile, /data-signal-before-recycle/);
  assert.match(tile, SENTENCE);
  assert.ok(tile.includes(`>${HEADLINE}</b>`), "the headline");
  assert.doesNotMatch(tile, /<b[^>]*>\s*394/, "394 is not the headline");
  assert.doesNotMatch(tile, /data-signal-as-of/, "the as-of time gives way to the lines");
  assert.match(tile, /<svg/, "the sparkline is still drawn");
  const visible = tile.replace(/<[^>]*>/g, " ");
  assert.doesNotMatch(visible, /[\u00b7\u2013\u2014]/);
});

test("both lines show for the minute that holds the recycle, as on the event", () => {
  const view = recycled("2026-10-07T12:09:00+00:00");
  view.recycled_at = "2026-10-07T12:09:45.870+00:00";
  const tile = pinnedTile(render("midweek", view));
  assert.ok(tile.includes(`>${HEADLINE}</b>`), "the headline");
  assert.match(tile, SENTENCE);
  assert.doesNotMatch(tile, /full minute|during that minute/);
});

test("a reading from a minute starting at the recycle shows its number and drops both lines", () => {
  const view = recycled("2026-10-07T12:10:00+00:00");
  const tile = pinnedTile(render("midweek", view));
  assert.doesNotMatch(tile, /data-signal-before-recycle/);
  assert.ok(!tile.includes(HEADLINE));
  assert.match(tile, /<b[^>]*>\s*394/, "the number is the headline again");
});

test("a recycled run with no reading keeps the headline and drops the line", () => {
  const view = recycled("2026-10-07T12:08:00+00:00");
  const pinned = view.tiles.find((tile) => tile.id === "pinned");
  Object.assign(pinned, { state: "no_data", points: [], latest: null, latest_at: null });
  const tile = pinnedTile(render("midweek", view));
  assert.ok(tile.includes(`>${HEADLINE}</b>`));
  assert.ok(!tile.includes("No data yet"), "not No data yet");
  assert.doesNotMatch(tile, /data-signal-before-recycle/, "no reading to quote");
  assert.doesNotMatch(tile, SENTENCE);
});

test("a run that has not recycled shows its old reading with an as-of time", () => {
  const view = recycled("2026-10-07T12:08:00+00:00");
  view.recycled_at = null;
  const pinned = view.tiles.find((tile) => tile.id === "pinned");
  pinned.latest_at = new Date(Date.parse(view.observed_at) - STALE_AFTER_MS).toISOString();
  const tile = pinnedTile(render("midweek", view));
  assert.match(tile, /data-signal-as-of/);
  assert.match(tile, /as of /);
  assert.doesNotMatch(tile, /data-signal-before-recycle/);
});

test("the page passes the answer's recycled_at, and nothing else triggers the lines", () => {
  const view = recycled("2026-10-07T12:08:00+00:00");
  view.recycled_at = null;
  const tile = pinnedTile(render("midweek", view));
  assert.doesNotMatch(tile, /data-signal-before-recycle/);
  assert.match(tile, /<b[^>]*>\s*394/);
  assert.doesNotMatch(render("friday", pinnedViews.friday_orders), /data-signal-before-recycle/);
});
