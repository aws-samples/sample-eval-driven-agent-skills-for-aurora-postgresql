/* The neighbourhood labels are first-party data, so this test is what makes them trustworthy.
 *
 * Every label must sit where its two named streets cross in the shipped archive (TIGER/Line
 * roads, decoded here from the vector tiles), use only glyphs the app ships, and be drawn by a
 * layer that follows the theme and loses collisions to the borough names.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { PMTiles, type RangeResponse, type Source } from "pmtiles";

import { crossings, metresBetween, metresToRoad, roadsAround } from "./archive-roads.ts";
import { NEIGHBORHOODS, labelBox, namesCovered } from "./neighborhoods.ts";

const APP = join(import.meta.dirname, "..", "..", "..");
const ARCHIVE = join(APP, "public", "map", "nyc.pmtiles");
const FONTS = join(APP, "public", "map", "fonts");

/** How far a label may sit from either of its streets, in metres. */
const ON_STREET_METRES = 100;
/** How far the stored point may sit from the crossing the archive gives: the 5-decimal rounding. */
const REDERIVE_METRES = 2;

class FileSource implements Source {
  private readonly bytes = readFileSync(ARCHIVE);
  getKey = () => ARCHIVE;
  async getBytes(offset: number, length: number): Promise<RangeResponse> {
    const slice = this.bytes.subarray(offset, offset + length);
    return { data: slice.buffer.slice(slice.byteOffset, slice.byteOffset + slice.byteLength) };
  }
}

const archive = new PMTiles(new FileSource());

/** The component's source with comments removed, so prose cannot satisfy or break a check. */
const basemap = readFileSync(join(APP, "src", "components", "ops", "nyc-basemap.tsx"), "utf8")
  .replace(/\/\*[\s\S]*?\*\//g, "")
  .replace(/^\s*\/\/.*$/gm, "");
const styleFor = basemap.slice(
  basemap.indexOf("function styleFor"),
  basemap.indexOf("function recolor"),
);

/** The layer's object literal inside `styleFor()`, from its id to the next layer's. */
function layerSource(): string {
  const start = styleFor.indexOf("id: NEIGHBORHOOD_LAYER");
  assert.ok(start >= 0, "styleFor() defines the neighbourhood layer");
  const end = styleFor.indexOf('id: "place-labels"', start);
  assert.ok(end > start, "the neighbourhood layer comes before place-labels");
  return styleFor.slice(start, end);
}

/** The glyph ranges a font stack ships, as [first, last] code points. */
function shippedRanges(font: string): [number, number][] {
  return readdirSync(join(FONTS, font))
    .map((file) => file.match(/^(\d+)-(\d+)\.pbf$/))
    .filter((match): match is RegExpMatchArray => match !== null)
    .map((match) => [Number(match[1]), Number(match[2])]);
}

describe("every symbol layer's font", () => {
  it("is a stack the app ships, because an unshipped stack becomes a request", () => {
    const fonts = [...styleFor.matchAll(/"text-font": \[([^\]]*)\]/g)].flatMap((match) =>
      [...match[1].matchAll(/"([^"]+)"/g)].map((font) => font[1]),
    );
    const symbolLayers = [...styleFor.matchAll(/type: "symbol"/g)].length;
    assert.ok(symbolLayers >= 2, "the style has the place labels and the neighbourhood labels");
    assert.equal(fonts.length, symbolLayers, "every symbol layer names its font");
    for (const font of fonts) assert.ok(readdirSync(FONTS).includes(font), `${font} is shipped`);
  });
});

describe("neighbourhood names", () => {
  it("are unique and plain ASCII", () => {
    const names = NEIGHBORHOODS.map((place) => place.name);
    assert.ok(names.length >= 25 && names.length <= 40, `${names.length} labels`);
    assert.equal(new Set(names.map((name) => name.toLowerCase())).size, names.length);
    for (const name of names) assert.match(name, /^[\x20-\x7e]+$/, `${name} is plain ASCII`);
  });

  it("use only glyph ranges the font ships", () => {
    const fonts = [...layerSource().matchAll(/"text-font": \[([^\]]*)\]/g)].flatMap((match) =>
      [...match[1].matchAll(/"([^"]+)"/g)].map((font) => font[1]),
    );
    assert.equal(fonts.length, 1, "the layer names exactly one font stack");
    assert.ok(readdirSync(FONTS).includes(fonts[0]), `${fonts[0]} is a shipped stack`);
    const ranges = shippedRanges(fonts[0]);
    assert.ok(ranges.length >= 2, "the stack ships its glyph ranges");
    for (const { name } of NEIGHBORHOODS) {
      for (const char of name) {
        const code = char.codePointAt(0) as number;
        assert.ok(
          ranges.some(([first, last]) => code >= first && code <= last),
          `${name}: U+${code.toString(16)} is outside the shipped glyph ranges`,
        );
      }
    }
  });
});

describe("neighbourhood points", () => {
  it("lie inside the archive and name two different streets", async () => {
    const header = await archive.getHeader();
    for (const { name, lng, lat, at } of NEIGHBORHOODS) {
      assert.ok(lng > header.minLon && lng < header.maxLon, `${name} longitude`);
      assert.ok(lat > header.minLat && lat < header.maxLat, `${name} latitude`);
      assert.notEqual(at[0], at[1], `${name} anchors on two streets`);
    }
  });

  it("sit where their two streets cross in the archive's roads", async () => {
    for (const { name, lng, lat, at } of NEIGHBORHOODS) {
      const roads = await roadsAround(archive, [lng, lat]);
      for (const street of at) {
        const away = metresToRoad([lng, lat], roads, street);
        assert.ok(away <= ON_STREET_METRES, `${name} is ${Math.round(away)} m from ${street}`);
      }
      const meetings = crossings(roads, at[0], at[1]);
      const nearest = Math.min(...meetings.map((point) => metresBetween(point, [lng, lat])));
      assert.ok(
        nearest <= REDERIVE_METRES,
        `${name} is ${Math.round(nearest)} m from where ${at.join(" and ")} cross`,
      );
    }
  });
});

describe("neighbourhood layer", () => {
  it("sits in styleFor(), above the heat and before the place labels, on its own source", () => {
    const heat = styleFor.indexOf("id: HEAT_LAYER");
    const labels = styleFor.indexOf("id: NEIGHBORHOOD_LAYER");
    const places = styleFor.indexOf('id: "place-labels"');
    assert.ok(heat >= 0 && labels > heat, "after the heat layer");
    assert.ok(places > labels, "before place-labels, so boroughs win a collision");
    assert.match(layerSource(), /source: NEIGHBORHOOD_SOURCE/);
    assert.match(
      styleFor,
      /\[NEIGHBORHOOD_SOURCE\]: \{ type: "geojson", data: NEIGHBORHOOD_DATA \}/,
    );
  });

  it("takes its colours from the palette, so a theme switch recolours it", () => {
    const layer = layerSource();
    assert.match(layer, /"text-color": palette\.label\b/);
    assert.match(layer, /"text-halo-color": palette\.labelHalo\b/);
    assert.doesNotMatch(layer, /#[0-9a-fA-F]{3,8}/, "no raw colour");
    assert.doesNotMatch(layer, /"source-layer"/, "it does not read the archive");
  });
});

describe("names under a page element", () => {
  const at = (x: number, y: number) => () => ({ x, y });
  const cover = { x1: 100, x2: 150, y1: 100, y2: 150 };

  it("hide when a cover sits on them and show when it does not", () => {
    assert.equal(namesCovered([cover], at(125, 125)).length, NEIGHBORHOODS.length);
    assert.deepEqual(namesCovered([cover], at(400, 400)), []);
    assert.deepEqual(namesCovered([], at(125, 125)), []);
  });

  it("hide a name whose far end reaches the cover, not only one centred on it", () => {
    const box = labelBox("Lower East Side", 0, 0);
    const edge = { x1: box.x2 - 2, x2: box.x2 + 40, y1: -10, y2: 10 };
    const only = (name: string) => (place: { name: string }) =>
      place.name === name ? { x: 0, y: 0 } : { x: 9999, y: 9999 };
    assert.deepEqual(namesCovered([edge], only("Lower East Side")), ["Lower East Side"]);
    assert.deepEqual(namesCovered([{ ...edge, x1: box.x2 + 1 }], only("Lower East Side")), []);
  });

  it("give a wrapped name a taller box than a short one", () => {
    const tall = (name: string) => labelBox(name, 0, 0).y2 - labelBox(name, 0, 0).y1;
    assert.ok(tall("Bedford-Stuyvesant") > tall("SoHo"));
  });

  it("are applied to the layer by the component", () => {
    assert.match(basemap, /watchCovers\(\{/);
    assert.match(basemap, /layerId: NEIGHBORHOOD_LAYER/);
  });
});
