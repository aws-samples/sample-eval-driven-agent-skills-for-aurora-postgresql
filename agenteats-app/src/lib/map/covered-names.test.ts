/* The covered-name filter must never throw on a style that has not loaded, and must never leave
 * an earlier run's names hidden. Both were real faults in the first version, so each case below
 * stands in for MapLibre with a recording target. */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";

import {
  boxesWithin,
  createNameFilter,
  edgeBands,
  watchCovers,
  type CoverWatch,
  type FilterTarget,
  type ScreenRect,
  type WatchedMap,
} from "./covered-names.ts";
import { NEIGHBORHOODS } from "./neighborhoods.ts";

const APP = join(import.meta.dirname, "..", "..", "..");
const read = (...parts: string[]) =>
  readFileSync(join(APP, "src", ...parts), "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/^\s*\/\/.*$/gm, "");

/** A map whose style loads on demand: `setFilter` throws until it has, as MapLibre does. */
function fakeMap() {
  const state = { loaded: false, calls: [] as unknown[] };
  const target: FilterTarget = {
    getLayer: (id) => (state.loaded ? { id } : undefined),
    setFilter: (id, filter) => {
      if (!state.loaded) throw new Error("Style is not done loading");
      state.calls.push([id, filter]);
    },
  };
  return { state, target };
}

const hiding = (names: string[]) => ["!", ["in", ["get", "name"], ["literal", names]]];

describe("name filter", () => {
  it("does nothing, and does not throw, before the style has loaded", () => {
    const { state, target } = fakeMap();
    const filter = createNameFilter(target, "labels");
    assert.equal(filter.apply(["Chelsea"]), false);
    assert.deepEqual(state.calls, []);
  });

  it("applies the same names once the style has loaded", () => {
    const { state, target } = fakeMap();
    const filter = createNameFilter(target, "labels");
    filter.apply(["Chelsea"]);
    state.loaded = true;
    assert.equal(filter.apply(["Chelsea"]), true);
    assert.deepEqual(state.calls, [["labels", hiding(["Chelsea"])]]);
  });

  it("clears an earlier run's names when a later run covers none", () => {
    const { state, target } = fakeMap();
    state.loaded = true;
    createNameFilter(target, "labels").apply(["Chelsea"]);
    createNameFilter(target, "labels").apply([]);
    assert.deepEqual(state.calls.at(-1), ["labels", hiding([])]);
    assert.equal(state.calls.length, 2, "the second run's first apply is never skipped");
  });

  it("sets the filter again only when the names change", () => {
    const { state, target } = fakeMap();
    state.loaded = true;
    const filter = createNameFilter(target, "labels");
    filter.apply(["Chelsea"]);
    filter.apply(["Chelsea"]);
    filter.apply([]);
    assert.equal(state.calls.length, 2);
  });
});

describe("cover boxes", () => {
  const rect = (left: number, top: number, width: number, height: number) => ({
    left,
    top,
    width,
    height,
    right: left + width,
    bottom: top + height,
  });

  it("are in the map frame's pixels, and leave out an element with no size", () => {
    const frame = rect(100, 200, 600, 300);
    const boxes = boxesWithin([rect(110, 210, 50, 40), rect(300, 300, 0, 40)], frame);
    assert.deepEqual(boxes, [{ x1: 10, x2: 60, y1: 10, y2: 50 }]);
  });
});

describe("what covers the map", () => {
  const basemap = read("components", "ops", "nyc-basemap.tsx");
  const week = read("components", "ops", "week-scenario-map.tsx");

  it("includes the controls, the credit, the open card and the story bar", () => {
    assert.match(
      basemap,
      /COVER_SELECTOR = "\[data-map-cover\], \[data-map-strip\], \.maplibregl-ctrl-attrib"/,
    );
    assert.match(basemap, /<div\s+data-map-cover\s+className="absolute left-3 top-12/);
    assert.match(week, /data-map-frame/);
    assert.match(week, /<div\s+data-map-cover\s+className="pointer-events-auto relative/);
    assert.match(week, /data-map-strip/);
  });

  it("is recomputed on camera moves, resizes, size changes and a theme change", () => {
    assert.match(basemap, /new ResizeObserver\(onResize\)/);
    assert.match(
      basemap,
      /\[complaintSignature, selectedPersonId, layers\.pins, styled, appearance\]/,
    );
    assert.match(basemap, /watchCovers\(\{/);
    assert.match(basemap, /layerId: NEIGHBORHOOD_LAYER/);
  });
});

/** A map and an observer that record what is still attached, standing in for MapLibre and the
 * browser's ResizeObserver. */
function fakeWatch(frame: ScreenRect, covers: ScreenRect[] = []) {
  const listeners = new Map<string, Set<() => void>>();
  const state = {
    observed: new Set<Element>(),
    resizes: [] as (() => void)[],
    filters: [] as unknown[],
  };
  const map: WatchedMap = {
    getLayer: () => ({}),
    setFilter: (_id, filter) => state.filters.push(filter),
    on: (type, listener) =>
      (listeners.get(type) ?? listeners.set(type, new Set()).get(type)!).add(listener),
    off: (type, listener) => listeners.get(type)?.delete(listener),
    project: () => ({ x: frame.width / 2, y: frame.height / 2 }),
  };
  const watch: CoverWatch = {
    map,
    layerId: "labels",
    frame: () => frame,
    covers: () => covers,
    watched: [{} as Element, {} as Element],
    createObserver: (onResize) => {
      state.resizes.push(onResize);
      return {
        observe: (element) => state.observed.add(element),
        disconnect: () => state.observed.clear(),
      };
    },
  };
  const attached = () => [...listeners.values()].reduce((total, set) => total + set.size, 0);
  return { watch, state, attached };
}

const rect = (left: number, top: number, width: number, height: number): ScreenRect => ({
  left,
  top,
  width,
  height,
  right: left + width,
  bottom: top + height,
});

describe("watching the covers", () => {
  it("listens to moves, resizes and the watched elements while it runs", () => {
    const { watch, state, attached } = fakeWatch(rect(0, 0, 800, 400));
    const stop = watchCovers(watch);
    assert.equal(attached(), 2, "moveend and resize");
    assert.equal(state.observed.size, 2, "both watched elements");
    stop();
  });

  it("detaches the move and resize handlers and the observer when it stops", () => {
    const { watch, state, attached } = fakeWatch(rect(0, 0, 800, 400));
    watchCovers(watch)();
    assert.equal(attached(), 0, "no move or resize handler is left on the map");
    assert.equal(state.observed.size, 0, "the observer is disconnected");
  });

  it("recomputes when a watched element changes size", () => {
    const { watch, state } = fakeWatch(rect(0, 0, 800, 400));
    const cover = { current: [] as ScreenRect[] };
    watch.covers = () => cover.current;
    const stop = watchCovers(watch);
    assert.deepEqual(namesIn(state.filters.at(-1)), []);
    cover.current = [rect(350, 150, 100, 100)];
    state.resizes[0]();
    assert.equal(namesIn(state.filters.at(-1)).length, NEIGHBORHOODS.length);
    stop();
  });
});

/** The names a recorded filter hides. */
function namesIn(filter: unknown): string[] {
  const [, [, , [, names]]] = filter as [string, [string, unknown, [string, string[]]]];
  return names;
}

describe("names cut by the map's edge", () => {
  const hidden = (frame: ScreenRect, at: { x: number; y: number }) => {
    const { watch, state } = fakeWatch(frame);
    watch.map.project = () => at;
    watchCovers(watch)();
    return namesIn(state.filters.at(-1));
  };

  it("are covered when their box crosses any side, and kept when it sits inside", () => {
    const frame = rect(0, 0, 800, 400);
    assert.equal(hidden(frame, { x: 400, y: 200 }).length, 0, "inside: none hidden");
    for (const at of [
      { x: 10, y: 200 },
      { x: 790, y: 200 },
      { x: 400, y: 5 },
      { x: 400, y: 395 },
    ]) {
      assert.equal(
        hidden(frame, at).length,
        NEIGHBORHOODS.length,
        `near the edge at ${at.x},${at.y}`,
      );
    }
  });

  it("form four bands along the frame's sides", () => {
    const [left, right, top, bottom] = edgeBands(800, 400);
    assert.equal(left.x2, 0);
    assert.equal(right.x1, 800);
    assert.equal(top.y2, 0);
    assert.equal(bottom.y1, 400);
  });
});
