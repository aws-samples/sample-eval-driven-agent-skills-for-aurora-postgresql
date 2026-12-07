import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { STEP_IDS } from "./steps";
import { WEEK_IDS } from "./week";
import {
  fileTour,
  holeFor,
  introTour,
  labTour,
  placeCard,
  replayTour,
  rubricTour,
  scrollBlock,
  STORE_TOUR,
  taskTour,
  tourName,
  tourTarget,
  tourStops,
  type TourKey,
} from "./tours";

const LONG_DASH = new RegExp(String.fromCharCode(0x2014));

const SRC = join(import.meta.dirname, "..", "..");

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return sources(path);
    return /\.tsx?$/.test(name) && !name.endsWith(".test.ts") ? [path] : [];
  });
}

const CODE = sources(SRC)
  .map((path) => readFileSync(path, "utf8"))
  .join("\n");

test("every tour stop names a data-tour target some component sets", () => {
  const stops = [
    ...STORE_TOUR,
    ...WEEK_IDS.flatMap((lab) => [
      ...labTour(lab),
      ...STEP_IDS.flatMap((step) => taskTour(lab, step)),
      ...fileTour(lab, "grader"),
      ...fileTour(lab, "evaluator"),
      ...introTour("grader"),
      ...introTour("evaluator"),
      ...replayTour(lab, "grader"),
      ...replayTour(lab, "evaluator"),
    ]),
  ];
  for (const stop of stops) {
    const name = /data-tour="([^"]+)"/.exec(stop.target)?.[1];
    if (!name) {
      assert.match(stop.target, /data-step-panel=.*data-card-kind/, stop.target);
      continue;
    }
    const set =
      CODE.includes(`data-tour="${name}"`) || new RegExp(`data-tour=\\{[^}]*"${name}"`).test(CODE);
    assert.ok(set, `no component sets data-tour="${name}"`);
  }
});

test("the storefront tour starts in the Incident Lab and calls the prepared order a warm-up", () => {
  // Getting started step 3 says to select Open Incident Lab; the prepared order is optional.
  assert.equal(STORE_TOUR.length, 1);
  const [stop] = STORE_TOUR;
  assert.equal(stop.target, tourTarget("open-lab"));
  assert.equal(stop.go, "click");
  assert.equal(stop.cta, "Open Incident Lab");
  assert.match(stop.text, /^Open the Incident Lab to start\./);
  assert.match(stop.text, /prepared order[^.]*optional warm-up/);
  assert.ok(stop.text.length <= 140, stop.text);
  assert.doesNotMatch(`${stop.title} ${stop.text} ${stop.cta}`, LONG_DASH);
});

test("every lab has a tour for every task, short enough to read", () => {
  for (const lab of WEEK_IDS) {
    for (const step of STEP_IDS) {
      const stops = taskTour(lab, step);
      // Write skill introduces two new ideas, a skill and its steps, so its tour is longer.
      assert.ok(stops.length >= 1 && stops.length <= (step === "skill" ? 6 : 3), `${lab} ${step}`);
      for (const stop of stops) {
        assert.ok(stop.text.length <= 140, `${lab} ${step}: ${stop.text}`);
        assert.doesNotMatch(`${stop.title} ${stop.text}`, LONG_DASH);
        assert.doesNotMatch(`${stop.title} ${stop.text}`, /\bevaluator\b(?!\.py)|\bgate\b/);
      }
    }
    assert.equal(labTour(lab, "skill")[0].target, '[data-tour="steps"]');
    const own = lab === "midweek" ? 1 : 2;
    assert.deepEqual(tourStops(lab, "lab", "skill").slice(own), taskTour(lab, "skill"));
  }
  assert.deepEqual(tourStops(null, "impact"), []);
});

test("the rubric line has a short tour of its own, from targets the freeze card sets", () => {
  const stops = rubricTour();
  assert.deepEqual(tourStops("midweek", "rubric"), stops);
  assert.ok(stops.length >= 3 && stops.length <= 4);
  for (const stop of stops) {
    assert.ok(stop.text.length <= 140, stop.text);
    assert.doesNotMatch(`${stop.title} ${stop.text}`, LONG_DASH);
    const name = /data-tour="([^"]+)"/.exec(stop.target)![1];
    assert.ok(CODE.includes(`data-tour="${name}"`), `no component sets data-tour="${name}"`);
  }
});

test("grader.py and evaluator.py each have a short tour of their own", () => {
  for (const lab of WEEK_IDS)
    for (const file of ["grader", "evaluator"] as const) {
      const stops = fileTour(lab, file);
      assert.deepEqual(tourStops(lab, file), stops);
      assert.ok(stops.length >= 1 && stops.length <= 3, `${lab} ${file}`);
      for (const stop of stops) {
        assert.ok(stop.text.length <= 140, `${lab} ${file}: ${stop.text}`);
        assert.doesNotMatch(`${stop.title} ${stop.text}`, LONG_DASH);
      }
    }
});

test("each file's introduction and replay are short, plain and keep their order", () => {
  for (const lab of WEEK_IDS)
    for (const file of ["grader", "evaluator"] as const) {
      const intro = introTour(file);
      assert.deepEqual(tourStops(lab, `${file}-intro`), intro);
      assert.deepEqual(tourStops(lab, `${file}-all`), replayTour(lab, file));
      assert.ok(intro.length >= 3 && intro.length <= 4, `${lab} ${file} intro`);
      // The replay is the idea, then the editor's own stops, ending where the editor tour does.
      assert.deepEqual(replayTour(lab, file).slice(-3), fileTour(lab, file));
      for (const stop of [...intro, ...replayTour(lab, file)]) {
        assert.ok(stop.text.length <= 140, `${lab} ${file}: ${stop.text}`);
        assert.equal(stop.go, "next");
        assert.doesNotMatch(`${stop.title} ${stop.text}`, LONG_DASH);
        assert.doesNotMatch(`${stop.title} ${stop.text}`, /[\u00b7\u2013\u2014]/);
        assert.doesNotMatch(`${stop.title} ${stop.text}`, /\bgate\b|\bverdict\b/i);
      }
    }
  assert.deepEqual(
    introTour("grader").map((stop) => stop.target),
    [
      '[data-tour="grader-example"]',
      '[data-tour="grader-example-code"]',
      '[data-tour="grader-example-record"]',
      '[data-tour="grader-edit"]',
    ],
  );
  assert.match(introTour("grader")[0].text, /labelled example/);
  assert.match(introTour("grader")[3].text, /four labelled examples/);
  assert.match(introTour("grader")[3].text, /AI reviewers use your rubric/);
  assert.match(
    introTour("evaluator")[0].text,
    /submitted evaluator\.py alongside the workshop's own checks/,
  );
  assert.match(introTour("evaluator")[2].text, /Submit freezes it/);
});

test("the ring stays on screen and the card goes below, above or inside the view", () => {
  const view = { w: 1440, h: 900 };
  assert.deepEqual(holeFor({ left: 100, top: 100, width: 200, height: 50 }, view), {
    x: 92,
    y: 92,
    w: 216,
    h: 66,
  });
  assert.deepEqual(holeFor({ left: -20, top: 880, width: 100, height: 100 }, view), {
    x: 0,
    y: 872,
    w: 88,
    h: 28,
  });
  const card = { w: 352, h: 200 };
  assert.deepEqual(placeCard({ x: 100, y: 100, w: 200, h: 50 }, view, card), {
    top: 162,
    left: 100,
  });
  assert.deepEqual(placeCard({ x: 1300, y: 700, w: 100, h: 100 }, view, card), {
    top: 488,
    left: 1072,
  });
  assert.deepEqual(placeCard({ x: 0, y: 0, w: 1440, h: 900 }, view, card), {
    top: 684,
    left: 16,
  });
});

const overlaps = (
  hole: { x: number; y: number; w: number; h: number },
  place: { top: number; left: number },
  card: { w: number; h: number },
) =>
  place.left < hole.x + hole.w &&
  place.left + card.w > hole.x &&
  place.top < hole.y + hole.h &&
  place.top + card.h > hole.y;

test("the card never covers the element it explains while any side has room", () => {
  const view = { w: 1440, h: 900 };
  const card = { w: 352, h: 200 };
  let checked = 0;
  for (let x = 0; x < view.w; x += 120)
    for (let y = 0; y < view.h; y += 90)
      for (const [w, h] of [
        [200, 50],
        [300, 400],
        [1440, 300],
        [200, 880],
        [1000, 700],
      ]) {
        const hole = { x, y, w: Math.min(w, view.w - x), h: Math.min(h, view.h - y) };
        const room =
          hole.y + hole.h + 12 + card.h + 16 <= view.h ||
          hole.y - 12 - card.h >= 16 ||
          hole.x + hole.w + 12 + card.w + 16 <= view.w ||
          hole.x - 12 - card.w >= 16;
        if (!room) continue;
        checked += 1;
        const place = placeCard(hole, view, card);
        assert.ok(
          !overlaps(hole, place, card),
          `hole ${JSON.stringify(hole)} -> ${JSON.stringify(place)}`,
        );
        assert.ok(place.left >= 16 && place.left + card.w <= view.w - 16, "inside the sides");
        assert.ok(
          place.top >= 16 && place.top + card.h <= view.h - 16,
          "inside the top and bottom",
        );
      }
  assert.ok(checked > 100, "the grid reaches enough holes");
});

test("a tall target beside the edge gets the card to its side, not on top of it", () => {
  const view = { w: 1440, h: 900 };
  const card = { w: 352, h: 200 };
  // Full height and wide: no room above or below, so the card goes to the right.
  assert.deepEqual(placeCard({ x: 16, y: 0, w: 600, h: 900 }, view, card), { top: 16, left: 628 });
  // The same hole at the right edge: the card goes to its left.
  assert.deepEqual(placeCard({ x: 824, y: 0, w: 600, h: 900 }, view, card), {
    top: 16,
    left: 460,
  });
});

test("a hole that fills the view puts the card in the corner farthest from its centre", () => {
  const view = { w: 1440, h: 900 };
  const card = { w: 352, h: 200 };
  const place = placeCard({ x: 0, y: 0, w: 1440, h: 900 }, view, card);
  assert.deepEqual(place, { top: 684, left: 16 });
  // A hole filling the view but leaning right sends the card to the left corners.
  const lean = placeCard({ x: 300, y: 0, w: 1140, h: 900 }, view, card);
  assert.equal(lean.left, 16);
});

test("every tour has a name for its counter, and a task's tour is named by its task", () => {
  const keys: TourKey[] = [
    "store",
    "lab",
    "rubric",
    "grader",
    "evaluator",
    "grader-intro",
    "evaluator-intro",
    "grader-all",
    "evaluator-all",
  ];
  for (const key of keys) {
    const name = tourName(key);
    assert.ok(name && !/tour/i.test(name), key);
  }
  assert.equal(tourName("grader"), "grader.py");
  assert.equal(tourName("evaluator-intro"), "Recovery check");
  for (const step of STEP_IDS) assert.equal(tourName(step), null, "named by the step instead");
});

test("Lab 101's tour shows Fast track on Friday and Sunday, never on Midweek", () => {
  const ringed = (lab: (typeof WEEK_IDS)[number]) =>
    labTour(lab).some((stop) => stop.target === '[data-tour="fast-track"]');
  assert.deepEqual(WEEK_IDS.filter(ringed), ["friday", "superbowl"]);
  const stop = labTour("friday")[1];
  assert.match(stop.text, /agent investigates once.*host runs the repair/);
  assert.match(stop.text, /skip the graded comparison with and without your skill/);
  assert.ok(stop.text.length <= 140, stop.text);
  assert.doesNotMatch(`${stop.title} ${stop.text}`, LONG_DASH);
});

test("a tour stop left where it is when clear, centred when short, from its start when tall", () => {
  assert.equal(scrollBlock({ top: 120, bottom: 400, height: 280 }, 900, 200), null);
  assert.equal(scrollBlock({ top: -300, bottom: -100, height: 200 }, 900, 200), "center");
  assert.equal(scrollBlock({ top: 700, bottom: 900, height: 200 }, 900, 200), "center");
  // Taller than the room: centring it would put its top, and the ring, above the screen.
  assert.equal(scrollBlock({ top: -400, bottom: 500, height: 900 }, 900, 200), "start");
});
