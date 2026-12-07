import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { LabStatusLines } from "../../components/ops/hub-lab-status.tsx";
import { cardStatus, hubNext, withFastTrack, type LabProgress } from "./hub-progress.ts";
import { handOffLabel } from "./steps.ts";
import { WEEK, WEEK_IDS } from "./week.ts";

const NOTHING: LabProgress = {
  exercise: "No report loaded",
  receipt: false,
  begun: false,
  finished: false,
  finishedRun: null,
};
const titleOf = (id: string) => WEEK.find((item) => item.id === id)!.title;
const card = (progress: LabProgress) =>
  renderToStaticMarkup(createElement(LabStatusLines, { progress }));

describe("a hub lab card", () => {
  it("says Not started for a lab this browser and the host know nothing of", () => {
    assert.match(card(NOTHING), />Not started</);
  });

  it("says Fast track running for a lab whose Fast track runs on the host", () => {
    const html = card(withFastTrack(NOTHING, "running"));
    assert.match(html, />Fast track running</);
    assert.doesNotMatch(html, /Not started/);
  });

  it("says Fast track stopped for a stopped one, as the lab page's session does", () => {
    const html = card(withFastTrack(NOTHING, "stopped"));
    assert.match(html, />Fast track stopped</);
    assert.doesNotMatch(html, /Not started/);
  });

  it("keeps the receipt and finished lines beside the Fast track line", () => {
    const html = card(
      withFastTrack({ ...NOTHING, receipt: true, finished: true, finishedRun: "run-1" }, "running"),
    );
    assert.match(html, /Fast track running/);
    assert.match(html, /A live receipt is saved/);
    assert.match(html, /You finished run run-1\./);
  });

  it("falls back to the exercise line once Fast track is not live", () => {
    assert.equal(
      cardStatus(
        withFastTrack({ ...NOTHING, begun: true, exercise: "Recovery checks remain" }, undefined),
      ),
      "Your exercise: Recovery checks remain",
    );
  });
});

describe("the hub's next-lab button", () => {
  const held =
    (fast: Partial<Record<string, "running" | "stopped">>, finished: string[] = []) =>
    (id: string) =>
      withFastTrack(
        { ...NOTHING, begun: finished.includes(id), finished: finished.includes(id) },
        fast[id as "friday"],
      );

  it("says Start Friday Frenzy after Midweek when no Fast track is live", () => {
    const next = hubNext(WEEK_IDS, held({}, ["midweek"]))!;
    assert.equal(handOffLabel(next.verb, titleOf(next.id)), `Start ${titleOf("friday")}`);
  });

  it("says Continue on the lab whose Fast track is running", () => {
    const next = hubNext(WEEK_IDS, held({ friday: "running" }, ["midweek"]))!;
    assert.equal(next.id, "friday");
    assert.equal(handOffLabel(next.verb, titleOf(next.id)), `Continue ${titleOf("friday")}`);
  });

  it("says Continue for a stopped Fast track, and puts a live one before an unfinished Midweek", () => {
    const next = hubNext(WEEK_IDS, held({ superbowl: "stopped" }))!;
    assert.deepEqual(next, { id: "superbowl", verb: "Continue" });
  });
});
