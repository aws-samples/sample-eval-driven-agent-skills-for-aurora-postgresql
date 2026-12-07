import assert from "node:assert/strict";
import { after, describe, it } from "node:test";
import { mkdtemp, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { tmpdir } from "node:os";
import { serveMapArchive } from "./archive.server.ts";

const directory = await mkdtemp(join(tmpdir(), "agenteats-map-range-"));
const archive = join(directory, "map.pmtiles");
await writeFile(
  archive,
  Uint8Array.from({ length: 100 }, (_, index) => index),
);
after(() => rm(directory, { recursive: true, force: true }));
const request = (headers: HeadersInit = {}, method = "GET") =>
  new Request("http://localhost/api/map-archive", { headers, method });

describe("map archive byte ranges", () => {
  it("returns only the requested header bytes", async () => {
    const response = await serveMapArchive(request({ range: "bytes=0-15" }), archive);
    assert.equal(response.status, 206);
    assert.equal(response.headers.get("content-range"), "bytes 0-15/100");
    assert.equal(response.headers.get("content-length"), "16");
    assert.deepEqual([...new Uint8Array(await response.arrayBuffer())], [...Array(16).keys()]);
  });
  it("supports suffix and open-ended ranges, and clamps the end", async () => {
    for (const range of ["bytes=-5", "bytes=95-", "bytes=95-900"]) {
      const response = await serveMapArchive(request({ range }), archive);
      assert.equal(response.status, 206);
      assert.deepEqual([...new Uint8Array(await response.arrayBuffer())], [95, 96, 97, 98, 99]);
    }
  });
  it("rejects invalid, multiple and unsatisfiable ranges", async () => {
    for (const range of [
      "bytes=100-",
      "bytes=9-2",
      "bytes=-0",
      "bytes=-",
      "bytes=0-1,8-9",
      "bytes=999999999999999999-",
      "garbage",
    ]) {
      const response = await serveMapArchive(request({ range }), archive);
      assert.equal(response.status, 416, range);
      assert.equal(response.headers.get("content-range"), "bytes */100");
    }
  });
  it("supports HEAD, cache validation and stale If-Range", async () => {
    const head = await serveMapArchive(request({ range: "bytes=0-15" }, "HEAD"), archive);
    assert.equal(head.status, 206);
    assert.equal((await head.arrayBuffer()).byteLength, 0);
    const cached = await serveMapArchive(
      request({ "if-none-match": head.headers.get("etag")! }),
      archive,
    );
    assert.equal(cached.status, 304);
    const changed = await serveMapArchive(
      request({ range: "bytes=0-15", "if-range": '"old"' }),
      archive,
    );
    assert.equal(changed.status, 200);
    assert.equal((await changed.arrayBuffer()).byteLength, 100);
  });
  it("restricts methods and falls back to the fixed CDN asset when absent", async () => {
    assert.equal((await serveMapArchive(request({}, "POST"), archive)).status, 405);
    const missing = await serveMapArchive(request(), join(directory, "absent"));
    assert.equal(missing.status, 307);
    assert.equal(missing.headers.get("location"), "/map/nyc.pmtiles");
  });
});
