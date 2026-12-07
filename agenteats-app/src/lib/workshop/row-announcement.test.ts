import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { announcementText, keepAnnounced } from "./row-announcement.ts";

/** What the row's live region says after each render, as the card feeds it: `said` is the row's
 * result and reveal cue, or "" for the render where the command has ended but its record has
 * not been read yet; null while the row runs. */
function spoken(title: string, renders: (string | null)[]): string[] {
  let announced: string | null = null;
  return renders.map((said) => {
    announced = keepAnnounced(announced, said === null ? null : said);
    return announcementText(title, announced);
  });
}

describe("a finished row's live announcement", () => {
  it("includes the result that arrives a render after the command ends", () => {
    // Friday's Try order again: the row ends, then its record reads COMMITTED.
    const heard = spoken("Try order again", [null, "", "COMMITTED."]);
    assert.equal(heard.at(-1), "Try order again finished. COMMITTED.");
  });

  it("never says finished twice", () => {
    for (const text of spoken("Try order again", [null, "", "COMMITTED."]))
      assert.doesNotMatch(text, /finished\..*finished/i);
    assert.equal(spoken("Try order again", [null, ""]).at(-1), "Try order again finished.");
  });

  it("stays empty while the row runs", () => {
    assert.deepEqual(spoken("Start incident", [null, null]), ["", ""]);
  });

  it("keeps the first result, so reading the reveal says nothing new", () => {
    const first = "Incident live. Open the row to compare it with your prediction.";
    const heard = spoken("Start incident", [null, first, "Incident live."]);
    assert.equal(heard.at(-1), `Start incident finished. ${first}`);
  });

  it("announces a second run afresh after the row ran again", () => {
    const heard = spoken("Start incident", [null, "One.", null, "Two."]);
    assert.equal(heard.at(-1), "Start incident finished. Two.");
  });
});
