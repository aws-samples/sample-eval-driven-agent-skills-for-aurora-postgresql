import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readdir, readFile, stat } from "node:fs/promises";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { DISHES, FOOD_WIDTHS, KITCHENS, foodSrcSet } from "./catalog.ts";

const FOOD = new URL("../../public/food/", import.meta.url);
const FOOD_IMAGES = new Set([
  ...DISHES.map((dish) => dish.image),
  ...KITCHENS.map((kitchen) => kitchen.image),
  "/food/cauliflower-gochujang-hero.jpg",
]);

/* Words that belong to the workshop's incidents, never to a menu. */
const INCIDENT_WORDS =
  /\b(checkout|stall(s|ed)?|pin(s|ned|ning)?|incident|outage|database|aurora|postgres|replica|lock(s|ed)?|timeouts?|proxy|vacuum|slot|lab|workshop|agent)\b/i;

const sha256 = async (name: string) =>
  createHash("sha256")
    .update(await readFile(new URL(name, FOOD)))
    .digest("hex");

type Manifest = {
  widths: number[];
  photos: Record<string, { sha256: string; copies: Record<string, string> }>;
};

describe("storefront catalog", () => {
  it("offers a balanced dietary mix without duplicate dish identities", () => {
    assert.equal(DISHES.length, 15);
    assert.equal(new Set(DISHES.map((dish) => dish.id)).size, DISHES.length);
    assert.equal(DISHES.filter((dish) => dish.dietary).length, 8);
    assert.equal(DISHES.filter((dish) => dish.dietary === "vegan").length, 4);

    const featured = DISHES.filter((dish) => dish.featured);
    assert.equal(featured.length, 8);
    assert.equal(featured.filter((dish) => dish.dietary).length, 4);
    assert.ok(DISHES.every((dish) => !("rating" in dish)));
    assert.ok(DISHES.every((dish) => !("minutes" in dish)));
  });

  it("describes every dish and kitchen as food, with no incident or workshop words", () => {
    const copy = [
      ...DISHES.flatMap((dish) => [dish.name, dish.description]),
      ...KITCHENS.flatMap((kitchen) => [kitchen.name, kitchen.cuisine, kitchen.blurb]),
    ];
    assert.deepEqual(
      copy.filter((text) => INCIDENT_WORDS.test(text)),
      [],
    );
  });

  it("puts no deal on a single dish, since GAMEDAY40 covers every dish", () => {
    assert.ok(DISHES.every((dish) => !("badge" in dish)));
  });

  it("ships every menu image on the same origin below 400 KiB", async () => {
    for (const name of FOOD_IMAGES) {
      assert.match(name, /^\/food\/[a-z-]+\.jpg$/);
      const path = fileURLToPath(new URL(`../../public${name}`, import.meta.url));
      const image = await stat(path);
      assert.ok(image.size < 400 * 1024, `${name} is ${image.size} bytes`);
    }
  });

  it("serves each photograph as AVIF at every srcset width, smaller than its JPEG", async () => {
    for (const name of FOOD_IMAGES) {
      const jpeg = await stat(new URL(name.slice("/food/".length), FOOD));
      const set = foodSrcSet(name).split(", ");
      assert.deepEqual(
        set.map((candidate) => candidate.split(" ")[1]),
        FOOD_WIDTHS.map((width) => `${width}w`),
      );
      for (const candidate of set) {
        const [path] = candidate.split(" ");
        assert.match(path, new RegExp(`^${name.replace(/\.jpg$/, "")}-\\d+\\.avif$`));
        const copy = await stat(new URL(path.slice("/food/".length), FOOD));
        assert.ok(copy.size > 0 && copy.size < jpeg.size, `${path} is ${copy.size} bytes`);
      }
    }
  });

  it("keeps every AVIF copy current with its photograph, as the manifest records", async () => {
    const manifest = JSON.parse(
      await readFile(new URL("../../scripts/food-variants.json", import.meta.url), "utf8"),
    ) as Manifest;
    assert.deepEqual(manifest.widths, [...FOOD_WIDTHS]);
    const files = (await readdir(FOOD)).sort();
    const photos = files.filter((file) => file.endsWith(".jpg"));
    assert.deepEqual(Object.keys(manifest.photos).sort(), photos, "one entry per photograph");
    const copies: string[] = [];
    for (const photo of photos) {
      const entry = manifest.photos[photo];
      assert.equal(
        await sha256(photo),
        entry.sha256,
        `${photo} changed since its copies were made; run node scripts/food-variants.mjs`,
      );
      const stem = photo.replace(/\.jpg$/, "");
      assert.deepEqual(
        Object.keys(entry.copies).sort(),
        FOOD_WIDTHS.map((width) => `${stem}-${width}.avif`).sort(),
      );
      for (const [copy, hash] of Object.entries(entry.copies)) {
        assert.equal(await sha256(copy), hash, `${copy} is not the copy the manifest records`);
        copies.push(copy);
      }
    }
    assert.deepEqual(
      files.filter((file) => !file.endsWith(".jpg")),
      copies.sort(),
      "public/food holds only the photographs and their recorded copies",
    );
  });
});
