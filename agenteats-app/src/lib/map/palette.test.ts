/* The one place raw colours are allowed, and the proof they are not drift.
 *
 * A MapLibre style is JSON: it cannot read a CSS custom property, so the basemap's
 * colours are literals. That is a hole in a design system that otherwise bans raw
 * hex from presentation code, so this test closes it - every literal must equal the
 * token it claims to mirror, read out of `styles.css` for its own appearance.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { MAP_PALETTES, MAP_TOKENS, withAlpha, type MapColor } from "./palette.ts";
import { THEME_CANVAS } from "../theme.ts";

const CSS = readFileSync(join(import.meta.dirname, "..", "..", "styles.css"), "utf8");

/** The block that declares one appearance: `@theme` for light, the dark selector for dark. */
function block(appearance: "light" | "dark"): string {
  const opener = appearance === "light" ? "@theme {" : ':root[data-theme="dark"] {';
  const start = CSS.indexOf(opener);
  assert.ok(start >= 0, `styles.css declares the ${appearance} appearance`);
  return CSS.slice(start, CSS.indexOf("\n}", start));
}

function token(appearance: "light" | "dark", name: string): string | null {
  const match = block(appearance).match(new RegExp(`${name}:\\s*(#[0-9a-fA-F]{3,8});`));
  return match ? match[1].toLowerCase() : null;
}

describe("map palette", () => {
  it("names a token for every colour it draws with, in both appearances", () => {
    const tokens = Object.keys(MAP_TOKENS).sort();
    for (const appearance of ["light", "dark"] as const) {
      assert.deepEqual(Object.keys(MAP_PALETTES[appearance]).sort(), tokens);
    }
    assert.ok(tokens.length >= 8, "the basemap draws with more than a couple of colours");
  });

  it("matches each appearance's token values in styles.css exactly", () => {
    for (const appearance of ["light", "dark"] as const) {
      for (const key of Object.keys(MAP_TOKENS) as MapColor[]) {
        const name = MAP_TOKENS[key];
        const declared = token(appearance, name);
        assert.ok(declared, `${name} is declared for ${appearance}`);
        assert.equal(
          MAP_PALETTES[appearance][key].toLowerCase(),
          declared,
          `${appearance} ${key} mirrors ${name} - update both or neither`,
        );
      }
    }
  });

  it("keeps the browser chrome colour on each appearance's canvas", () => {
    assert.equal(THEME_CANVAS.light, token("light", "--color-canvas"));
    assert.equal(THEME_CANVAS.dark, token("dark", "--color-canvas"));
    const root = readFileSync(
      join(import.meta.dirname, "..", "..", "routes", "__root.tsx"),
      "utf8",
    );
    assert.match(root, /name: "theme-color", content: THEME_CANVAS\.light/);
  });

  it("builds transparent stops without inventing a colour", () => {
    assert.equal(withAlpha("heat", 0, "light"), `${MAP_PALETTES.light.heat}00`);
    assert.equal(withAlpha("heat", 1, "dark"), `${MAP_PALETTES.dark.heat}ff`);
    assert.match(withAlpha("heat", 0.5, "light"), /^#[0-9a-f]{6}(7f|80)$/i);
  });
});
