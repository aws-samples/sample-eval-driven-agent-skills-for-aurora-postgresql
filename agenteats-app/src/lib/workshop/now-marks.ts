/* The width of the dashes on a card's top line (`NowLine`). A task has six, which fit at 20 px
 * each; Fast track has one for each of its 14 or 15 steps, which would run past a phone's card, so
 * a longer line gets narrower dashes. The card is 256 px wide on a 320 px phone: the lab page's
 * wrapper has `px-4` (week-workspace.tsx) and the Fast track card `p-4` (fast-track.tsx), each
 * 16 px a side, and `now-marks.test.ts` reads both classes from those files. The classes below
 * are written out so Tailwind finds them. */

const GAP_PX = 4;
export const MARK_WIDTHS = [
  { upTo: 8, className: "w-5", px: 20 },
  { upTo: 12, className: "w-3", px: 12 },
  { upTo: Infinity, className: "w-2", px: 8 },
] as const;

/** The dash width for a line of `count` dashes. */
export function markWidth(count: number): (typeof MARK_WIDTHS)[number] {
  return MARK_WIDTHS.find((width) => count <= width.upTo)!;
}

/** The width in pixels the whole row of dashes takes. */
export function marksPx(count: number): number {
  return count * markWidth(count).px + Math.max(0, count - 1) * GAP_PX;
}
