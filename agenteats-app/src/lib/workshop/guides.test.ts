import { readFileSync } from "node:fs";
import { test } from "node:test";
import assert from "node:assert/strict";
import { guidesAuto } from "./guides";
import { DOTS, LAB_101_GOAL, SIX_WORDS, taskLine, WHO_DOES_WHAT } from "./guide-copy";
import { glossaryEntry } from "./glossary";
import { STEP_IDS } from "./steps";
import { WEEK_IDS } from "./week";

const LONG_DASH = new RegExp(String.fromCharCode(0x2014));

test("guides open by themselves for people, not for automation, unless switched", () => {
  assert.equal(guidesAuto(null, false), true);
  assert.equal(guidesAuto(null, true), false);
  assert.equal(guidesAuto("on", true), true);
  assert.equal(guidesAuto("off", false), false);
});

test("Lab 101's cards turn over to a real definition", () => {
  for (const card of [...WHO_DOES_WHAT, ...SIX_WORDS]) {
    const back = card.back ?? (card.term ? glossaryEntry(card.term)?.text : undefined);
    assert.ok(back && back.length > 20, card.id);
  }
  assert.deepEqual(
    SIX_WORDS.map((card) => card.title),
    ["Runbook", "Skill", "Rubric", "Freeze", "Grader", "Recovery check"],
  );
  assert.equal(DOTS.length, 5);
});

test("each task's line names the lab's own customer where it names one", () => {
  for (const lab of WEEK_IDS) {
    for (const step of STEP_IDS) assert.doesNotMatch(taskLine(lab, step), LONG_DASH);
  }
  assert.match(taskLine("midweek", "impact"), /Maya/);
  assert.match(taskLine("friday", "return"), /Omar/);
  assert.match(taskLine("superbowl", "impact"), /Alex/);
});

test("task introductions are keyed by task", () => {
  const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
  assert.match(read("../../components/ops/lab-guides.tsx"), /`intro:\$\{open\}`/);
});

test("the rubric, grader and evaluator introductions start only from a press", () => {
  // Guards the 8 November 2026 walk's findings: the grader and evaluator intros opened on the
  // first press and swallowed it, and the rubric tour opened over the Check my skill result.
  // Tours are started through a store, with no pure seam, so this pins the calls that must not
  // exist: a start of these tours anywhere but the replay control's onClick.
  const read = (path: string) => readFileSync(new URL(path, import.meta.url), "utf8");
  const starts = (source: string) =>
    source.split("\n").filter((line) => /\.start\(/.test(line) || /\bstart\(/.test(line));
  assert.deepEqual(starts(read("./rubric-example.ts")), [], "the rubric file starts nothing");
  const replay = starts(read("../../components/ops/tour-replay.tsx"));
  assert.equal(replay.length, 1);
  assert.match(replay[0], /onClick=/, "the replay control starts it on a press");
  // Comment-blind: the file's prose names the tours it no longer starts.
  const fileTour = read("./file-tour.ts")
    .split("\n")
    .filter((line) => !/^\s*(\/\*|\*|\/\/)/.test(line))
    .join("\n");
  assert.doesNotMatch(fileTour, /grader-intro|evaluator-intro/, "no introduction starts from here");
  assert.doesNotMatch(fileTour, /addEventListener|useEffect/, "and nothing listens for a press");
});

test("Lab 101's goal says each lab's proof and that only the app writes the receipt", () => {
  const proof =
    " You can't just declare it: at the end of the lab, the app checks every order and writes the receipt that proves it.";
  assert.deepEqual(LAB_101_GOAL, {
    midweek: "Every order AgentEats accepted is saved in Aurora exactly once." + proof,
    friday: "A new order goes through, and every payout is paid exactly once." + proof,
    superbowl: "Every paid order reaches its kitchen exactly once." + proof,
  });
  for (const text of Object.values(LAB_101_GOAL)) assert.doesNotMatch(text, /[\u00b7\u2013\u2014]/);
});
