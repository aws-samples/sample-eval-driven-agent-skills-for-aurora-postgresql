import { test } from "node:test";
import assert from "node:assert/strict";
import { BEACON_MS, useGuides } from "./use-guides";

function reset() {
  useGuides.setState({ lab101: false, beaconDue: false, beacon: false });
}

test("the still-here note hides itself after its few seconds", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  reset();
  useGuides.getState().closeLab101();
  assert.equal(useGuides.getState().beaconDue, true);
  useGuides.getState().showBeacon(true);
  assert.equal(useGuides.getState().beacon, true);
  assert.equal(useGuides.getState().beaconDue, false);
  t.mock.timers.tick(BEACON_MS - 1);
  assert.equal(useGuides.getState().beacon, true);
  t.mock.timers.tick(1);
  assert.equal(useGuides.getState().beacon, false);
});

test("opening Lab 101 dismisses the note and cancels its timer", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  reset();
  useGuides.getState().showBeacon(true);
  useGuides.getState().openLab101();
  assert.equal(useGuides.getState().beacon, false);
  useGuides.getState().showBeacon(true);
  t.mock.timers.tick(BEACON_MS - 1);
  assert.equal(useGuides.getState().beacon, true);
});
