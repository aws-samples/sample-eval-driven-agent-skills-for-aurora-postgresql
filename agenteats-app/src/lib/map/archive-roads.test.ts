/* The road helpers behind the neighbourhood test must measure in metres and refuse streets that
 * do not meet, or that test would pass for any point. These cases use hand-made lines at
 * Manhattan's latitude, where a degree of longitude is about 84 km, not 111 km. */

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { crossings, metresBetween, metresToRoad, type LngLat, type Road } from "./archive-roads.ts";

const LAT = 40.7;
const METRES_PER_DEGREE_LAT = 111_320;
const metresPerDegreeLng = METRES_PER_DEGREE_LAT * Math.cos((LAT * Math.PI) / 180);
const road = (name: string, ...line: LngLat[]): Road => ({ name, lines: [line] });
const near = (actual: number, expected: number, within: number) =>
  assert.ok(
    Math.abs(actual - expected) <= within,
    `${actual} is not within ${within} of ${expected}`,
  );

describe("metresBetween", () => {
  it("shrinks east-west distance by the cosine of the latitude", () => {
    near(metresBetween([-74, LAT], [-73.99, LAT]), 0.01 * metresPerDegreeLng, 1);
    near(metresBetween([-74, LAT], [-74, LAT + 0.01]), 0.01 * METRES_PER_DEGREE_LAT, 1);
  });
});

describe("metresToRoad", () => {
  it("measures the true perpendicular distance to a diagonal street", () => {
    const start: LngLat = [-74, LAT];
    const end: LngLat = [-73.99, LAT + 0.01];
    const eastM = 0.01 * metresPerDegreeLng;
    const northM = 0.01 * METRES_PER_DEGREE_LAT;
    const length = Math.hypot(eastM, northM);
    const away: LngLat = [
      -73.995 + ((-northM / length) * 200) / metresPerDegreeLng,
      LAT + 0.005 + ((eastM / length) * 200) / METRES_PER_DEGREE_LAT,
    ];
    near(metresToRoad(away, [road("Diagonal", start, end)], "Diagonal"), 200, 2);
  });

  it("answers Infinity for a street the roads do not hold", () => {
    assert.equal(metresToRoad([-74, LAT], [road("A", [-74, LAT], [-73.99, LAT])], "B"), Infinity);
  });
});

describe("crossings", () => {
  const eastWest = road("East West", [-74.01, LAT], [-74, LAT], [-73.99, LAT]);
  const offset = (metres: number) => LAT + metres / METRES_PER_DEGREE_LAT;

  const eastOf = (metres: number) => -74 + metres / metresPerDegreeLng;

  it("finds where one street ends on another, as TIGER edges do at a junction", () => {
    const northSouth = road("North South", [-74, LAT], [-74, LAT + 0.005]);
    const found = crossings([eastWest, northSouth], "East West", "North South");
    assert.ok(found.length > 0, "the streets meet");
    for (const point of found) near(metresBetween(point, [-74, LAT]), 0, 1);
  });

  it("accepts a street that ends 12 m east of the other's end, measured in true metres", () => {
    const shifted = road("Shifted", [eastOf(12), LAT + 0.0001], [eastOf(12), LAT + 0.005]);
    const flat = road("Flat", [-74.01, LAT + 0.0001], [-74, LAT + 0.0001]);
    assert.ok(crossings([flat, shifted], "Flat", "Shifted").length > 0);
  });

  it("rejects a street that ends 20 m east of the other's end", () => {
    const shifted = road("Shifted", [eastOf(20), LAT + 0.0001], [eastOf(20), LAT + 0.005]);
    const flat = road("Flat", [-74.01, LAT + 0.0001], [-74, LAT + 0.0001]);
    assert.deepEqual(crossings([flat, shifted], "Flat", "Shifted"), []);
  });

  it("rejects two streets that run side by side 100 m apart and never meet", () => {
    const parallel = road("Parallel", [-74.01, offset(100)], [-73.99, offset(100)]);
    assert.deepEqual(crossings([eastWest, parallel], "East West", "Parallel"), []);
  });

  it("rejects a street that stops 100 m short of the other", () => {
    const stub = road("Stub", [-74, offset(100)], [-74, LAT + 0.01]);
    assert.deepEqual(crossings([eastWest, stub], "East West", "Stub"), []);
  });
});
