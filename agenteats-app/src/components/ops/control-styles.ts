/** The lab's shared button and link classes, so every control looks and focuses alike.
 *
 * - `PRIMARY`: the one filled action a lab view shows, in the action colour with its own label
 *   colour (white in light, near-black in dark, each at least 4.5:1): the open step's own action
 *   until it is done, then its Next, or the hub's next lab.
 * - `ACTION`: every other control, an outlined pill with an ink label.
 * - `LINK`: a quiet text link, such as Next before its step is done. */
export const ACTION =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-pill border border-line-strong bg-raised px-4 py-2 text-sm font-semibold text-ink transition-colors hover:bg-tile focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-60 aria-busy:cursor-wait";
export const PRIMARY =
  "inline-flex min-h-11 items-center justify-center gap-2 rounded-pill bg-accent px-4 py-2 text-sm font-semibold text-on-accent transition-colors hover:bg-accent-strong focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus";
export const LINK =
  "inline-flex min-h-11 items-center gap-1.5 text-sm font-semibold text-accent-ink underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-offset-4 focus-visible:outline-focus";

/** One answer among several whose words are a sentence (Predict first, Choose the fix, the guess,
 * a proof, a TODO's condition): a full-width row, ringed, its pressed answer on the tile and
 * ringed in ink. A short answer, a few words, is a PILL instead. */
export const CHOICE =
  "min-h-11 w-full rounded-[12px] px-3 py-2 text-left text-sm ring-1 ring-line-strong transition-colors hover:ring-ink-2 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-60 aria-pressed:bg-tile aria-pressed:ring-2 aria-pressed:ring-ink";

/** A part of a step's card, such as its result or a loader: flat on the card, set off by a
 * hairline above it, never a box inside the card's box. */
export const CARD_SECTION = "border-t border-line pt-4";
/** Each task panel's title row: as tall as the map's, so every panel's title and box line up
 * with the step's heading beside it. */
export const PANEL_HEAD = "flex min-h-11 flex-wrap items-center justify-between gap-x-3 gap-y-1";
/** A left panel's first row. From 1024 px it is 60 px deep, as deep as the task's heading row, with
 *  its title level with the heading and Help; with the panel's 12 px gap (`gap-3`) after it, the
 *  panel's first card starts level with the task's first step, which also sits 12 px below. It is
 *  the `head` container, so a control in it can shorten itself to keep the row on one line. */
export const PANEL_TOP = `${PANEL_HEAD} @container/head lg:min-h-15 lg:pb-4`;
/** The open step's marker in the progress bar: the action colour, with a white number. */
export const STEP_CURRENT = "bg-accent text-on-accent";

/** One answer among several whose words are short, such as Write skill's questions: a rounded
 * chip at least 44 px tall that sits beside its siblings and wraps in a row. The frame carries
 * the border and, for a chosen answer, the proven or failure tone (a right or wrong pick); the
 * button inside it is the control and takes no state colour. */
export const CHOICE_PILL_FRAME =
  "inline-flex rounded-[22px] border-2 border-line-strong bg-raised transition-colors hover:border-ink-2";
export const CHOICE_PILL =
  "inline-flex min-h-11 items-center rounded-[22px] bg-transparent px-4 py-2 text-left text-sm focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";
