/* Keeps the neighbourhood names that page elements cover off the map.
 *
 * The portraits, cards, controls, credit and story bar are page elements drawn over the map
 * canvas. The map's own collision cannot see them, so a name beneath one would show half-covered.
 * The component measures those elements on screen, and this module turns the measurements into
 * boxes and applies the resulting filter to the label layer without ever throwing.
 */

import type { FilterSpecification } from "maplibre-gl";

import { namesCovered, type Box, type Neighborhood } from "./neighborhoods.ts";

export interface ScreenRect {
  left: number;
  right: number;
  top: number;
  bottom: number;
  width: number;
  height: number;
}

/** What the filter needs of a map, so a test can stand in for MapLibre. */
export interface FilterTarget {
  getLayer(id: string): unknown;
  setFilter(id: string, filter: FilterSpecification | null): unknown;
}

/** The covers as boxes in the map frame's own pixels, leaving out elements that take no room
 * (a hidden customer label measures zero). */
export function boxesWithin(rects: readonly ScreenRect[], frame: ScreenRect): Box[] {
  return rects
    .filter((rect) => rect.width > 0 && rect.height > 0)
    .map((rect) => ({
      x1: rect.left - frame.left,
      x2: rect.right - frame.left,
      y1: rect.top - frame.top,
      y2: rect.bottom - frame.top,
    }));
}

/** Applies "hide these names" to a label layer. `apply` does nothing while the layer is not
 * there yet (MapLibre throws on a style that has not loaded) and answers `false`, so the caller
 * can apply again once it has; it sets the filter whenever the names differ from what this
 * object last set, and always on its first success, so a run with no covered names still clears
 * what an earlier run set. */
export function createNameFilter(target: FilterTarget, layerId: string) {
  let applied: string | null = null;
  return {
    apply(names: readonly string[]): boolean {
      if (!target.getLayer(layerId)) return false;
      const key = names.join("|");
      if (key === applied) return true;
      target.setFilter(layerId, ["!", ["in", ["get", "name"], ["literal", [...names]]]]);
      applied = key;
      return true;
    },
  };
}

/** Four bands along and beyond the map frame's edges. A name whose box crosses one is cut by the
 * edge, so it counts as covered exactly as a name under a control does. */
export function edgeBands(width: number, height: number): Box[] {
  const far = 100_000;
  return [
    { x1: -far, x2: 0, y1: -far, y2: far },
    { x1: width, x2: far, y1: -far, y2: far },
    { x1: -far, x2: far, y1: -far, y2: 0 },
    { x1: -far, x2: far, y1: height, y2: far },
  ];
}

/** The map as the watch needs it, so a test can stand in for MapLibre. */
export interface WatchedMap extends FilterTarget {
  on(type: "moveend" | "resize", listener: () => void): unknown;
  off(type: "moveend" | "resize", listener: () => void): unknown;
  project(place: { lng: number; lat: number }): { x: number; y: number };
}

export interface CoverObserver {
  observe(element: Element): void;
  disconnect(): void;
}

export interface CoverWatch {
  map: WatchedMap;
  layerId: string;
  /** The map frame's rectangle on screen. */
  frame: () => ScreenRect;
  /** The rectangles of everything drawn over the map's canvas. */
  covers: () => ScreenRect[];
  /** The elements whose change of size changes the covers. */
  watched: readonly Element[];
  createObserver: (onResize: () => void) => CoverObserver;
}

/** Keeps the label layer's filter in step with what covers it: now, after each camera move and
 * resize, and whenever a watched element changes size. Returns the cleanup, which stops all of
 * it. */
export function watchCovers(watch: CoverWatch): () => void {
  const filter = createNameFilter(watch.map, watch.layerId);
  const refresh = () => {
    const frame = watch.frame();
    const covers = [...boxesWithin(watch.covers(), frame), ...edgeBands(frame.width, frame.height)];
    filter.apply(namesCovered(covers, (place: Neighborhood) => watch.map.project(place)));
  };
  refresh();
  watch.map.on("moveend", refresh);
  watch.map.on("resize", refresh);
  const observer = watch.createObserver(refresh);
  for (const element of watch.watched) observer.observe(element);
  return () => {
    watch.map.off("moveend", refresh);
    watch.map.off("resize", refresh);
    observer.disconnect();
  };
}
