// Holds the guide screens one walk saved against an earlier walk's, pixel by pixel, before a UI
// push: a screen a Studio guide shows that changed is listed with how much of it changed, and a
// diff image marks where. The comparison runs in Chromium on a canvas, so no image library is
// needed. Make each set with the walk:
//
//   export AGENTEATS_GUIDE_SHOTS=/path/to/before AGENTEATS_UI_TEST_URL=http://127.0.0.1:<port>
//   npm run test:e2e:walk
//
// then the same with an AFTER folder, and compare:
//
//   node scripts/compare-guide-shots.mjs BEFORE AFTER [--diff DIR] [--threshold PERCENT]
//
// It exits 1 when a screen is missing from either set, changed size, or has more than
// `--threshold` percent of its pixels changed (default 0.1).
import { mkdirSync, readFileSync, readdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { chromium } from "playwright";

/** A channel difference at or under this is antialiasing, not a change. */
const TOLERANCE = 24;

function parse(argv) {
  const [before, after, ...rest] = argv;
  if (!before || !after) {
    console.error("usage: compare-guide-shots.mjs BEFORE AFTER [--diff DIR] [--threshold PERCENT]");
    process.exit(2);
  }
  const option = (name) => {
    const at = rest.indexOf(name);
    return at === -1 ? null : rest[at + 1];
  };
  return { before, after, diff: option("--diff"), threshold: Number(option("--threshold") ?? 0.1) };
}

const pngs = (folder) => readdirSync(folder).filter((name) => name.endsWith(".png"));
const dataUrl = (path) => `data:image/png;base64,${readFileSync(path).toString("base64")}`;

/** Compares two PNGs in the page: their sizes, the share of pixels that differ, and a diff image
 * (the after screen dimmed, changed pixels in red) when they are the same size. */
function compareInPage([before, after, tolerance]) {
  const load = (src) =>
    new Promise((resolve, reject) => {
      const image = new Image();
      image.onload = () => resolve(image);
      image.onerror = () => reject(new Error("an image did not load"));
      image.src = src;
    });
  const pixels = (image) => {
    const canvas = document.createElement("canvas");
    canvas.width = image.width;
    canvas.height = image.height;
    const context = canvas.getContext("2d");
    context.drawImage(image, 0, 0);
    return context.getImageData(0, 0, image.width, image.height);
  };
  return Promise.all([load(before), load(after)]).then(([a, b]) => {
    if (a.width !== b.width || a.height !== b.height)
      return { size: [a.width, a.height, b.width, b.height], changed: null, diff: null };
    const [one, two] = [pixels(a), pixels(b)];
    const out = new ImageData(b.width, b.height);
    let changed = 0;
    for (let index = 0; index < one.data.length; index += 4) {
      const differs = [0, 1, 2, 3].some(
        (channel) => Math.abs(one.data[index + channel] - two.data[index + channel]) > tolerance,
      );
      if (differs) changed += 1;
      out.data.set(
        differs
          ? [255, 0, 0, 255]
          : [
              two.data[index] / 3 + 170,
              two.data[index + 1] / 3 + 170,
              two.data[index + 2] / 3 + 170,
              255,
            ],
        index,
      );
    }
    const canvas = document.createElement("canvas");
    canvas.width = b.width;
    canvas.height = b.height;
    canvas.getContext("2d").putImageData(out, 0, 0);
    return {
      size: null,
      changed: (changed / (one.data.length / 4)) * 100,
      diff: changed ? canvas.toDataURL("image/png") : null,
    };
  });
}

const { before, after, diff, threshold } = parse(process.argv.slice(2));
const names = [...new Set([...pngs(before), ...pngs(after)])].sort();
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage();
if (diff) mkdirSync(diff, { recursive: true });
let failed = false;
for (const name of names) {
  const [left, right] = [pngs(before).includes(name), pngs(after).includes(name)];
  if (!left || !right) {
    console.log(`MISSING ${name}: only in ${left ? "BEFORE" : "AFTER"}`);
    failed = true;
    continue;
  }
  const result = await page.evaluate(compareInPage, [
    dataUrl(join(before, name)),
    dataUrl(join(after, name)),
    TOLERANCE,
  ]);
  if (result.size) {
    const [w1, h1, w2, h2] = result.size;
    console.log(`SIZE    ${name}: ${w1}x${h1} became ${w2}x${h2}`);
    failed = true;
    continue;
  }
  const over = result.changed > threshold;
  failed ||= over;
  console.log(`${over ? "CHANGED" : "same   "} ${name}: ${result.changed.toFixed(3)}% of pixels`);
  if (diff && result.diff)
    writeFileSync(join(diff, name), Buffer.from(result.diff.split(",")[1], "base64"));
}
await browser.close();
console.log(
  failed
    ? `Screens changed beyond ${threshold}%: look at each before pushing.`
    : `PASS: ${names.length} guide screens within ${threshold}%.`,
);
process.exit(failed ? 1 : 0);
