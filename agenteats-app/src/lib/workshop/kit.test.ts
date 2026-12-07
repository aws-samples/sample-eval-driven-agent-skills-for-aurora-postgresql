import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { describe, it } from "node:test";
import { kitDownloadName, kitFile } from "./kit";
import type { KitBody } from "./lab-records";

/** The smallest ZIP: an empty archive's end-of-central-directory record. */
const ZIP = Buffer.from([0x50, 0x4b, 0x05, 0x06, ...new Array(18).fill(0)]);
const body = (fields: Partial<KitBody> = {}): KitBody => ({
  lab: "midweek",
  filename: "agent-testing-kit-0123456789ab.zip",
  sha256: createHash("sha256").update(ZIP).digest("hex"),
  bytes: ZIP.length,
  created_at: "2026-10-07T12:00:00+00:00",
  zip_base64: ZIP.toString("base64"),
  ...fields,
});

describe("the testing kit download", () => {
  it("saves exactly the bytes the host hashed", async () => {
    const file = await kitFile(body());
    assert.equal(file?.name, "agent-testing-kit-midweek.zip");
    assert.deepEqual(Buffer.from(file!.bytes), ZIP);
  });

  it("names each lab's download for its day, not the host's file id", async () => {
    assert.equal(kitDownloadName("midweek"), "agent-testing-kit-midweek.zip");
    assert.equal(kitDownloadName("friday"), "agent-testing-kit-friday.zip");
    assert.equal(kitDownloadName("superbowl"), "agent-testing-kit-sunday.zip");
    for (const lab of ["friday", "superbowl"] as const)
      assert.equal((await kitFile(body({ lab })))?.name, kitDownloadName(lab));
  });

  it("refuses bytes that do not match the host's SHA-256 or length", async () => {
    assert.equal(await kitFile(body({ sha256: "0".repeat(64) })), null);
    assert.equal(await kitFile(body({ bytes: ZIP.length + 1 })), null);
    assert.equal(await kitFile(body({ zip_base64: "not base64!" })), null);
  });
});
