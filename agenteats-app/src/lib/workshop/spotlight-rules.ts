/* What the spotlight decides without a page: which guide a tour's own action settles, and where
 * the four dim panels sit around the ringed hole. */
import type { GuideId } from "./guides";
import type { Rect, TourKey } from "./tours";

/** The guide a tour records as seen, for the tours that record one. The other tours are marked
 * by the dialog that offers them. */
export function guideForTour(key: TourKey | null): GuideId | null {
  return key === "store" ? "store-tour" : null;
}

/** Records that the participant acted on a tour (followed the ringed control, skipped it or
 * pressed Escape). Showing the tour is not an action: a reload or a closed tab before one of
 * these leaves the tour due on the next visit. */
export function markTourActed(key: TourKey | null, mark: (id: GuideId) => void): void {
  const guide = guideForTour(key);
  if (guide) mark(guide);
}

/** Inline placement of one dim panel: pixels, or 0 for an edge pinned to the viewport. */
export type DimPlace = {
  top?: number;
  right?: number;
  bottom?: number;
  left?: number;
  width?: number;
  height?: number;
};

/** The four panels that dim everything but the hole. The edge panels are pinned to the viewport
 * edges with CSS rather than sized from the width and height measured at render, so a viewport
 * that grows after the stop shows (a browser bar collapsing, a window resize) leaves no band
 * of page that is not dimmed. */
export function dimPanels(hole: Rect): DimPlace[] {
  const bottom = hole.y + hole.h;
  const side = Math.max(0, hole.h);
  return [
    { top: 0, left: 0, right: 0, height: Math.max(0, hole.y) },
    { top: bottom, left: 0, right: 0, bottom: 0 },
    { top: hole.y, left: 0, width: Math.max(0, hole.x), height: side },
    { top: hole.y, left: hole.x + hole.w, right: 0, height: side },
  ];
}
