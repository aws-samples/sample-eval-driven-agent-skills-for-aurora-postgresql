/* The map's data contract, and the people on it.
 *
 * The geometry itself is verified in a browser; what is testable here is that
 * every pin can be drawn on a real map *and* on the fallback, that marker meaning
 * never depends on colour, and that the seven people the pulse names are the seven
 * we actually own portraits for.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

import { ANCHOR_ORDER_ID, MARKER_ART, PINS, ZONES } from "./nyc.ts";
import { PEOPLE, personById } from "./people.ts";

const PUBLIC = join(import.meta.dirname, "..", "..", "..", "public");

/** A baseline or progressive JPEG's size, from its first start-of-frame marker. */
function jpegSize(data: Buffer): { width: number; height: number } {
  let at = 2;
  while (at < data.length) {
    const marker = data.readUInt16BE(at);
    if (marker === 0xffc0 || marker === 0xffc2)
      return { height: data.readUInt16BE(at + 5), width: data.readUInt16BE(at + 7) };
    at += 2 + data.readUInt16BE(at + 2);
  }
  throw new Error("no JPEG frame header");
}

describe("map pins", () => {
  it("carries both real coordinates and fallback coordinates", () => {
    /* Both, always. lng/lat draws the vector basemap; x/y draws the deterministic
       city when there is no WebGL - and the workshop has to finish either way. */
    for (const pin of PINS) {
      assert.ok(pin.lng < -73.7 && pin.lng > -74.3, `${pin.id} lng in NYC`);
      assert.ok(pin.lat > 40.5 && pin.lat < 40.95, `${pin.id} lat in NYC`);
      assert.ok(Number.isFinite(pin.x) && Number.isFinite(pin.y), `${pin.id} has fallback xy`);
    }
  });

  it("sits inside the shipped archive's bounds", () => {
    // The local archive covers -74.220 40.540 to -73.820 40.890. A pin outside it
    // would render on blank canvas.
    for (const pin of PINS) {
      assert.ok(pin.lng >= -74.22 && pin.lng <= -73.82, `${pin.id} lng in archive`);
      assert.ok(pin.lat >= 40.54 && pin.lat <= 40.89, `${pin.id} lat in archive`);
    }
    for (const zone of ZONES) {
      assert.ok(zone.lng >= -74.22 && zone.lng <= -73.82, `${zone.id} lng in archive`);
      assert.ok(zone.lat >= 40.54 && zone.lat <= 40.89, `${zone.id} lat in archive`);
    }
  });

  it("distinguishes marker meaning by kind, not by colour", () => {
    const kinds = new Set(PINS.map((pin) => pin.kind));
    assert.ok(kinds.size >= 4, "customers, restaurants and both courier types");
    for (const kind of kinds) {
      const art = MARKER_ART[kind];
      assert.ok(art, `${kind} has artwork declared`);
      assert.ok(existsSync(join(PUBLIC, art)), `${kind} artwork exists at ${art}`);
    }
    // And every declared file is distinct, so two kinds cannot look identical.
    const files = Object.values(MARKER_ART);
    assert.equal(new Set(files).size, files.length, "each kind has its own image");
  });

  it("draws each marker from a first-party SVG, as a 96 x 96 transparent PNG", () => {
    for (const art of Object.values(MARKER_ART)) {
      const name = art.replace(/^\/map\//, "").replace(/\.png$/, "");
      const png = readFileSync(join(PUBLIC, art));
      assert.equal(png.readUInt32BE(16), 96, `${art} width`);
      assert.equal(png.readUInt32BE(20), 96, `${art} height`);
      assert.equal(png[25], 6, `${art} is RGBA, so the corners stay transparent`);
      const drawing = join(import.meta.dirname, "..", "..", "..", "scripts", "brand", "map-pins");
      assert.ok(existsSync(join(drawing, `${name}.svg`)), `${art} has its drawing`);
    }
  });

  it("keeps one anchor order, and it is a real pin", () => {
    const anchor = PINS.find((pin) => pin.id === ANCHOR_ORDER_ID);
    assert.ok(anchor, "the anchor order exists");
    assert.equal(anchor!.kind, "customer", "the human thread is a customer");
  });

  it("ships the archive and its fonts locally", () => {
    // No network dependency: the whole point of the local archive.
    assert.ok(existsSync(join(PUBLIC, "map", "nyc.pmtiles")), "archive present");
    assert.ok(existsSync(join(PUBLIC, "map", "fonts")), "glyphs present");
    // And the worker MapLibre needs, without which tiles silently never parse.
    assert.ok(existsSync(join(PUBLIC, "maplibre-gl-worker.mjs")), "worker copied");
    assert.ok(existsSync(join(PUBLIC, "maplibre-gl-shared.mjs")), "worker's import copied");
  });
});

describe("people", () => {
  it("gives every person a portrait that exists on disk", () => {
    assert.ok(PEOPLE.length >= 5);
    for (const person of PEOPLE) {
      assert.match(person.portrait, /^\/people\/[a-z-]+\.jpg$/, person.id);
      assert.ok(existsSync(join(PUBLIC, person.portrait)), `${person.id} portrait present`);
      // Portraits show at up to 128 CSS px, so a 2x screen needs at least 256 source px.
      const { width, height } = jpegSize(readFileSync(join(PUBLIC, person.portrait)));
      assert.ok(width >= 256 && width === height, `${person.id} portrait is ${width}x${height}`);
      assert.equal(person.initials.length, 2, `${person.id} has a two-letter fallback`);
      assert.ok(person.neighborhood.length > 0, `${person.id} is somewhere`);
    }
  });

  it("resolves every id the registry claims", () => {
    for (const person of PEOPLE) {
      assert.equal(personById(person.id), person, person.id);
    }
    assert.equal(personById("nobody"), undefined);
  });

  it("places people in neighbourhoods the map actually shows", () => {
    /* A person in a neighbourhood with no pin cannot be found on the map, which
       breaks the one thread the workshop follows from a complaint to a place. */
    const labels = new Set(PINS.map((pin) => pin.label));
    for (const person of PEOPLE) {
      assert.ok(labels.has(person.neighborhood), `${person.id} in ${person.neighborhood}`);
    }
  });
});
