import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";
import {
  canonicalJson,
  checkImportedFile,
  reportDigest,
  UNVERIFIED_EXPLANATION,
  UNVERIFIED_REASONS,
} from "./comparison-provenance.ts";

/** The canonical digest of the backend's pinned report. `test_comparison_retention.py` pins
 * the same value, so the two languages write the canonical form byte for byte. */
const FIXTURE_DIGEST = "c9735337ac40df8031a15526840be433ba379e132de4f37358d5edb9f9d6c1da";
const fixture = JSON.parse(
  readFileSync(new URL("../../../../backend/tests/live-comparison-report.json", import.meta.url), {
    encoding: "utf8",
  }),
);
const ID = "4f1c2d3e-0000-4000-8000-000000000001";

describe("canonical report JSON", () => {
  it("sorts keys, drops whitespace and writes whole numbers without a fraction", () => {
    assert.equal(
      canonicalJson({ b: 1.0, a: { y: [1, 2.5], x: "é" } }),
      '{"a":{"x":"é","y":[1,2.5]},"b":1}',
    );
    assert.equal(
      canonicalJson({ n: null, t: true, f: 0.0005, s: 'q"\n' }),
      '{"f":0.0005,"n":null,"s":"q\\"\\n","t":true}',
    );
  });
  it("agrees with the backend's digest of the pinned report", async () => {
    assert.equal(await reportDigest(fixture), FIXTURE_DIGEST);
  });
  it("changes with one flipped grade", async () => {
    const edited = structuredClone(fixture);
    const [first] = Object.keys(edited.rows[0].grades);
    edited.rows[0].grades[first] = edited.rows[0].grades[first] === "PASS" ? "FAIL" : "PASS";
    assert.notEqual(await reportDigest(edited), FIXTURE_DIGEST);
  });
  it("ignores the key order of the file", async () => {
    const shuffled = Object.fromEntries(Object.entries(fixture).reverse());
    assert.equal(await reportDigest(shuffled), FIXTURE_DIGEST);
  });
});

const RETAINED = { server: "report" };
function answering(body: unknown, status = 200, retained: unknown = { report: RETAINED }) {
  const calls: { url: string; body: unknown }[] = [];
  const fetchImpl = async (url: string | URL | Request, init?: RequestInit) => {
    if (init?.method !== "POST") return Response.json(retained);
    calls.push({ url: String(url), body: JSON.parse(String(init?.body)) });
    return Response.json(body, { status });
  };
  return { calls, fetchImpl: fetchImpl as typeof fetch };
}

describe("checking an imported file against the retained comparison", () => {
  const file = { ...fixture, comparison_id: ID };

  it("asks the backend about the digest of the file's own content", async () => {
    const { calls, fetchImpl } = answering({ verified: true });
    const check = await checkImportedFile(file, fetchImpl);
    assert.deepEqual(check, { state: "verified", retained: RETAINED });
    assert.equal(calls[0].url, "/api/workshop/agenteats/agent/comparisons/verify");
    assert.deepEqual(calls[0].body, { comparison_id: ID, sha256: await reportDigest(file) });
  });
  it("hands back the server's retained report, never the file's own content", async () => {
    const { fetchImpl } = answering({ verified: true }, 200, { report: { server: "copy" } });
    const check = await checkImportedFile({ ...file, rows: ["client data"] }, fetchImpl);
    assert.deepEqual(check, { state: "verified", retained: { server: "copy" } });
  });
  it("is unverified when the retained report cannot be read after a match", async () => {
    const { fetchImpl } = answering({ verified: true }, 200, {});
    assert.deepEqual(await checkImportedFile(file, fetchImpl), {
      state: "unverified",
      reason: UNVERIFIED_REASONS.unavailable,
    });
  });
  it("never reads a checksum or hash the file carries about itself", async () => {
    const { calls, fetchImpl } = answering({ verified: false });
    const forged = { ...file, sha256: FIXTURE_DIGEST, report_sha256: FIXTURE_DIGEST };
    const check = await checkImportedFile(forged, fetchImpl);
    assert.equal(check.state, "unverified");
    assert.notEqual((calls[0].body as { sha256: string }).sha256, FIXTURE_DIGEST);
  });
  it("is unverified when the backend does not match it", async () => {
    const { fetchImpl } = answering({ verified: false });
    assert.deepEqual(await checkImportedFile(file, fetchImpl), {
      state: "unverified",
      reason: UNVERIFIED_REASONS.mismatch,
    });
  });
  it("is unverified, without asking, when the file names no comparison", async () => {
    const { calls, fetchImpl } = answering({ verified: true });
    const { comparison_id: _omitted, ...nameless } = file;
    assert.deepEqual(await checkImportedFile(nameless, fetchImpl), {
      state: "unverified",
      reason: UNVERIFIED_REASONS.unnamed,
    });
    assert.deepEqual(await checkImportedFile({ ...file, comparison_id: "x" }, fetchImpl), {
      state: "unverified",
      reason: UNVERIFIED_REASONS.unnamed,
    });
    assert.equal(calls.length, 0);
  });
  it("is unverified when the backend cannot be asked or answers oddly", async () => {
    const down = answering({}, 503);
    assert.deepEqual(await checkImportedFile(file, down.fetchImpl), {
      state: "unverified",
      reason: UNVERIFIED_REASONS.unavailable,
    });
    const odd = answering({ verified: "yes" });
    assert.equal((await checkImportedFile(file, odd.fetchImpl)).state, "unverified");
    const broken = (async () => {
      throw new Error("offline");
    }) as unknown as typeof fetch;
    assert.deepEqual(await checkImportedFile(file, broken), {
      state: "unverified",
      reason: UNVERIFIED_REASONS.unavailable,
    });
  });
  it("says what an unverified file cannot do", () => {
    assert.match(UNVERIFIED_EXPLANATION, /does not mark 3 Evaluate done/);
    assert.match(UNVERIFIED_EXPLANATION, /Your executed recovery/);
  });
});
