import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import { markWidth, marksPx } from "./now-marks.ts";

const source = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
/** The pixels of a Tailwind spacing class such as `px-4` (4 px a step) found in `text`. */
const spacing = (text: string, pattern: RegExp) => Number(pattern.exec(text)![1]) * 4;

/** A phone's card, from the page's own classes: the lab page wrapper's gutter on each side and
 * the Fast track card's padding on each side, below the `sm` breakpoint. */
const GUTTER_PX = spacing(
  source("../../components/ops/week-workspace.tsx"),
  /"flex w-full flex-col px-(\d+) sm:px-\d+ lg:h-full/,
);
const CARD_PADDING_PX = spacing(
  source("../../components/ops/fast-track.tsx"),
  /rounded-card bg-tile p-(\d+) sm:p-\d+/,
);
const PHONE_CARD_PX = 320 - 2 * GUTTER_PX - 2 * CARD_PADDING_PX;

describe("the top line's dashes", () => {
  it("reads a 256 px card on a 320 px phone from the page's classes", () => {
    assert.equal(GUTTER_PX, 16);
    assert.equal(CARD_PADDING_PX, 16);
    assert.equal(PHONE_CARD_PX, 256);
  });

  it("takes 176 px for Fast track's 15 dashes", () => {
    assert.equal(marksPx(15), 15 * 8 + 14 * 4);
    assert.equal(marksPx(14), 14 * 8 + 13 * 4);
  });

  it("keeps a task's six dashes at 20 px", () => {
    assert.equal(markWidth(6).className, "w-5");
    assert.equal(marksPx(6), 6 * 20 + 5 * 4);
  });

  it("fits Fast track's 14 and 15 dashes, and every count up to 20, in a phone's card", () => {
    for (let count = 1; count <= 20; count += 1)
      assert.ok(marksPx(count) <= PHONE_CARD_PX, `${count} dashes take ${marksPx(count)} px`);
    assert.ok(marksPx(15) <= PHONE_CARD_PX);
  });

  it("would have overflowed at 20 px each", () => {
    assert.ok(15 * 20 + 14 * 4 > PHONE_CARD_PX);
  });
});
