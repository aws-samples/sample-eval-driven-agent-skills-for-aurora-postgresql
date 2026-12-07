/* Responsive AVIF copies of the food photographs, and the manifest that proves they are current.
 *
 * Every `public/food/<name>.jpg` gets `<name>-<width>.avif` at each width in `FOOD_WIDTHS`,
 * which `src/lib/catalog.ts` mirrors for `srcset`. The JPEG stays the `<img>` fallback for a
 * browser without AVIF. `scripts/food-variants.json` records the encoders' versions and the
 * SHA-256 of every source and copy; `src/lib/catalog.test.ts` fails when a photograph or a copy
 * no longer matches it. Run this after adding or replacing a photograph, then commit the copies
 * and the manifest:
 *
 *   node scripts/food-variants.mjs
 *
 * It needs `cwebp` and `dwebp` (libwebp, for the lossless resize) and `avifenc` (libavif) on
 * PATH; Homebrew and most Linux distributions package both. With the recorded versions it
 * reproduces the committed copies byte for byte.
 */
import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const FOOD_WIDTHS = [480, 800, 1440];
const AVIF_ARGS = ["-q", "52", "-s", "4", "-j", "all", "-y", "420", "--cicp", "1/13/6"];

const FOOD = new URL("../public/food/", import.meta.url).pathname;
const MANIFEST = new URL("./food-variants.json", import.meta.url).pathname;
const run = (tool, args) =>
  execFileSync(tool, args, { stdio: ["ignore", "pipe", "pipe"], encoding: "utf8" });
const sha256 = (path) => createHash("sha256").update(readFileSync(path)).digest("hex");

function versions() {
  const found = {};
  for (const [tool, flag] of [
    ["cwebp", "-version"],
    ["dwebp", "-version"],
    ["avifenc", "--version"],
  ]) {
    try {
      found[tool] = run(tool, [flag]).split("\n")[0].trim();
    } catch {
      throw new Error(`${tool} is not on PATH. Install libwebp and libavif, then run this again.`);
    }
  }
  return found;
}

function encode(photo, scratch) {
  const name = photo.replace(/\.jpg$/, "");
  const copies = {};
  for (const width of FOOD_WIDTHS) {
    const lossless = join(scratch, `${name}-${width}.webp`);
    const png = join(scratch, `${name}-${width}.png`);
    const avif = `${name}-${width}.avif`;
    run("cwebp", [
      "-quiet",
      "-lossless",
      "-exact",
      "-resize",
      `${width}`,
      "0",
      join(FOOD, photo),
      "-o",
      lossless,
    ]);
    run("dwebp", ["-quiet", lossless, "-o", png]);
    run("avifenc", [...AVIF_ARGS, png, join(FOOD, avif)]);
    copies[avif] = sha256(join(FOOD, avif));
  }
  return copies;
}

const tools = versions();
const photos = readdirSync(FOOD)
  .filter((file) => /^[a-z0-9-]+\.jpg$/.test(file))
  .sort();
if (photos.length === 0) throw new Error(`No JPEG photographs in ${FOOD}`);
const scratch = mkdtempSync(join(tmpdir(), "food-variants-"));
try {
  const manifest = { tools, widths: FOOD_WIDTHS, avifenc: AVIF_ARGS, photos: {} };
  for (const photo of photos) {
    manifest.photos[photo] = { sha256: sha256(join(FOOD, photo)), copies: encode(photo, scratch) };
  }
  writeFileSync(MANIFEST, `${JSON.stringify(manifest, null, 2)}\n`);
  console.log(`${photos.length} photographs, ${photos.length * FOOD_WIDTHS.length} AVIF copies`);
} finally {
  rmSync(scratch, { recursive: true, force: true });
}
