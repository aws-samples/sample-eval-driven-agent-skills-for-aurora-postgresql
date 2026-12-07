import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { dimPanels, guideForTour, markTourActed } from "./spotlight-rules";

test("only the storefront tour records a seen guide, and only when acted on", () => {
  const marked: string[] = [];
  const mark = (id: string) => marked.push(id);
  assert.equal(guideForTour("store"), "store-tour");
  assert.equal(guideForTour(null), null);
  markTourActed(null, mark);
  assert.deepEqual(marked, []);
  markTourActed("store", mark);
  assert.deepEqual(marked, ["store-tour"]);
});

test("the dim panels reach the viewport's right and bottom edges whatever its size", () => {
  const hole = { x: 40, y: 120, w: 200, h: 60 };
  const [top, bottom, left, right] = dimPanels(hole);
  assert.deepEqual(top, { top: 0, left: 0, right: 0, height: 120 });
  assert.equal(bottom.bottom, 0, "the bottom panel is pinned to the viewport's bottom edge");
  assert.equal(bottom.top, 180);
  assert.equal(bottom.height, undefined, "no measured height to go stale");
  assert.equal(right.right, 0, "the right panel is pinned to the viewport's right edge");
  assert.equal(right.left, 240);
  assert.equal(right.width, undefined, "no measured width to go stale");
  assert.deepEqual(left, { top: 120, left: 0, width: 40, height: 60 });
});

test("a hole at the viewport's origin leaves no negative panel", () => {
  for (const panel of dimPanels({ x: 0, y: 0, w: 10, h: 10 })) {
    for (const value of Object.values(panel)) assert.ok(value >= 0);
  }
});

/** The text of the call that opens at `start` (a "name(" in `source`), parentheses balanced. */
function callAt(source: string, start: number): string {
  let depth = 0;
  for (let i = source.indexOf("(", start); i < source.length; i += 1) {
    if (source[i] === "(") depth += 1;
    if (source[i] === ")" && --depth === 0) return source.slice(start, i + 1);
  }
  throw new Error(`unbalanced call at ${start}`);
}

function spotlightSource(): string {
  const file = readFileSync(new URL("../../components/ops/spotlight.tsx", import.meta.url), "utf8");
  return file.replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");
}

test("spotlight.tsx never marks a tour seen from an effect that runs when it shows", () => {
  const source = spotlightSource();
  const effects = [...source.matchAll(/useEffect\(/g)].map((m) => callAt(source, m.index));
  assert.ok(effects.length > 0, "the scan finds the component's effects");
  for (const effect of effects) {
    const marks = /markGuideSeen|markTourActed|\bacted\(/.test(effect);
    const keyedOnShown = /\[[^\]]*\bshown\b[^\]]*\]\s*\)$/.test(effect);
    assert.ok(!(marks && keyedOnShown), `an effect keyed on shown marks the tour:\n${effect}`);
  }
});

test("spotlight.tsx marks a tour only once it has shown, so an early Escape does not", () => {
  const source = spotlightSource();
  const at = source.indexOf("const acted = useCallback(");
  assert.ok(at >= 0, "the marking callback exists");
  const acted = callAt(source, at + "const acted = ".length);
  assert.match(acted, /markTourActed\(shown \? key : null/);
  assert.match(acted, /\[key, shown\]/);
  assert.match(source, /event\.key === "Escape"[^;]*\bskip\(\)/);
});
