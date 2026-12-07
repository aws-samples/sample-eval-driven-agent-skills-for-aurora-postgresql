import assert from "node:assert/strict";
import test from "node:test";
import { ACCEPTED, severeAdvisories, verdict } from "./audit-prod.mjs";

const advisory = (id, name, severity) => ({
  source: 1,
  name,
  severity,
  url: `https://github.com/advisories/${id}`,
  range: "<=1.0.0",
});

const report = (...vias) => ({
  vulnerabilities: {
    picomatch: { severity: "high", via: vias },
    vite: { severity: "high", via: ["picomatch", "tinyglobby"] },
  },
});

const PICOMATCH = advisory("GHSA-fc5q-39xc-vjpf", "picomatch", "high");
/** A labelled acceptance for these tests; CI's own list is `ACCEPTED`. */
const PICOMATCH_ACCEPTED = [
  { id: "GHSA-fc5q-39xc-vjpf", name: "picomatch", reason: "Test fixture.", exit: "Test fixture." },
];

test("an accepted advisory passes and is named", () => {
  assert.deepEqual(verdict(report(PICOMATCH), PICOMATCH_ACCEPTED), {
    unanswered: [],
    stale: [],
    accepted: ["GHSA-fc5q-39xc-vjpf"],
  });
});

test("a new high or critical advisory fails", () => {
  const critical = advisory("GHSA-2222-3333-4444", "other", "critical");
  const high = advisory("GHSA-5555-6666-7777", "another", "high");
  assert.deepEqual(verdict(report(PICOMATCH, critical, high), PICOMATCH_ACCEPTED).unanswered, [
    "GHSA-2222-3333-4444",
    "GHSA-5555-6666-7777",
  ]);
});

test("moderate and low advisories do not fail", () => {
  const moderate = advisory("GHSA-2222-3333-4444", "other", "moderate");
  const low = advisory("GHSA-5555-6666-7777", "another", "low");
  assert.deepEqual(verdict(report(PICOMATCH, moderate, low), PICOMATCH_ACCEPTED).unanswered, []);
});

test("an accepted advisory the audit no longer reports fails as stale", () => {
  assert.deepEqual(verdict({ vulnerabilities: {} }, PICOMATCH_ACCEPTED).stale, [
    "GHSA-fc5q-39xc-vjpf",
  ]);
});

test("with nothing accepted, a clean report passes and any severe advisory fails", () => {
  assert.deepEqual(verdict({ vulnerabilities: {} }), { unanswered: [], stale: [], accepted: [] });
  assert.deepEqual(verdict(report(PICOMATCH)).unanswered, ["GHSA-fc5q-39xc-vjpf"]);
});

test("a report without vulnerabilities, such as a network error, fails closed", () => {
  assert.throws(() => severeAdvisories({ error: { code: "ENOTFOUND" } }), /no vulnerabilities/);
});

test("an advisory without a GHSA URL fails closed", () => {
  const unnamed = { ...PICOMATCH, url: "https://example.com/advisory" };
  assert.throws(() => verdict(report(unnamed)), /no GHSA URL/);
});

test("every accepted advisory carries its reason and exit condition", () => {
  for (const entry of [...ACCEPTED, ...PICOMATCH_ACCEPTED]) {
    assert.match(entry.id, /^GHSA-/);
    for (const field of ["name", "reason", "exit"]) assert.ok(entry[field]?.trim(), field);
  }
});
