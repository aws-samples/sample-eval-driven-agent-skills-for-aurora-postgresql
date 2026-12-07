/* Reading the archive on a host that does not answer range requests.
 *
 * The failure this covers was found by smoking the production build: PMTiles reads
 * a single file with `Range` headers, the local preview answered one with the whole
 * 21MB body, and the map silently degraded to the deterministic city. Whether the
 * host cooperates is not something the app can assume, so it probes - and these
 * tests pin both branches without needing a server.
 */

import { describe, it } from "node:test";
import assert from "node:assert/strict";

import { WholeArchiveSource, probeRangeSupport } from "./archive.ts";

/** A fetch that reports whatever status the test wants, and counts calls. */
function fakeFetch(status: number, body = new Uint8Array(64)) {
  const calls: { url: string; range: string | null }[] = [];
  const impl = (async (input: string | URL | Request, init?: RequestInit) => {
    const headers = new Headers(init?.headers);
    calls.push({ url: String(input), range: headers.get("Range") });
    return {
      status,
      ok: status < 400,
      arrayBuffer: async () => body.buffer.slice(0) as ArrayBuffer,
    } as unknown as Response;
  }) as unknown as typeof fetch;
  return { impl, calls };
}

describe("range probe", () => {
  it("cancels an unused whole-file response on hosts without range support", async () => {
    let cancelled = false;
    const impl = (async () =>
      new Response(
        new ReadableStream({
          cancel() {
            cancelled = true;
          },
        }),
      )) as typeof fetch;
    assert.equal(await probeRangeSupport("/map/nyc.pmtiles", impl), "whole-archive");
    assert.equal(cancelled, true);
  });
  it("uses range reads when the host answers 206", async () => {
    const { impl, calls } = fakeFetch(206);
    assert.equal(await probeRangeSupport("/map/nyc.pmtiles", impl), "range");
    assert.equal(calls.length, 1, "one probe");
    assert.equal(calls[0].range, "bytes=0-15", "and it actually asks for a range");
  });

  it("falls back to the whole archive when the host answers 200", async () => {
    // The local Nitro preview does exactly this: a range request, the entire file.
    const { impl } = fakeFetch(200);
    assert.equal(await probeRangeSupport("/map/nyc.pmtiles", impl), "whole-archive");
  });

  it("falls back when the probe cannot be made at all", async () => {
    const failing = (async () => {
      throw new Error("offline");
    }) as unknown as typeof fetch;
    assert.equal(await probeRangeSupport("/map/nyc.pmtiles", failing), "whole-archive");
  });
});

describe("whole-archive source", () => {
  it("can retry a failed download after connectivity returns", async () => {
    let requests = 0;
    const impl = (async () => {
      if (++requests === 1) throw new Error("connection lost");
      return new Response(new Uint8Array([1, 2, 3, 4]));
    }) as typeof fetch;
    const source = new WholeArchiveSource("/map/nyc.pmtiles", impl);
    await assert.rejects(source.getBytes(0, 2), /connection lost/);
    assert.deepEqual([...new Uint8Array((await source.getBytes(0, 2)).data)], [1, 2]);
    assert.equal(requests, 2);
  });
  it("keys on the archive url, so the style url does not change", () => {
    const source = new WholeArchiveSource("/map/nyc.pmtiles");
    assert.equal(source.getKey(), "/map/nyc.pmtiles");
  });

  it("serves slices of one download, however many tiles ask", async () => {
    const bytes = new Uint8Array(256);
    for (let i = 0; i < bytes.length; i++) bytes[i] = i;
    const { impl, calls } = fakeFetch(200, bytes);
    const source = new WholeArchiveSource("/map/nyc.pmtiles", impl);

    const [first, second] = await Promise.all([source.getBytes(0, 4), source.getBytes(8, 4)]);
    assert.deepEqual([...new Uint8Array(first.data)], [0, 1, 2, 3]);
    assert.deepEqual([...new Uint8Array(second.data)], [8, 9, 10, 11]);
    const third = await source.getBytes(16, 2);
    assert.deepEqual([...new Uint8Array(third.data)], [16, 17]);

    assert.equal(calls.length, 1, "one download for every read");
    assert.equal(calls[0].range, null, "and it is a plain request, not a range");
  });

  it("surfaces a missing archive rather than serving empty tiles", async () => {
    const { impl } = fakeFetch(404);
    const source = new WholeArchiveSource("/map/nyc.pmtiles", impl);
    await assert.rejects(() => source.getBytes(0, 4), /archive 404/);
  });

  it("calls fetch as a plain function, because the browser's is this-sensitive", async () => {
    /* Chromium's `fetch` throws `Illegal invocation` when called with any `this`
       other than the window - which is exactly what a stored-field call like
       `this.fetchImpl(url)` does. Node's fetch does not care, and `fakeFetch`
       above is an arrow that cannot care, so only a this-checking stub sees it. */
    const impl = async function (this: unknown) {
      if (this !== undefined && this !== globalThis) {
        throw new TypeError("Failed to execute 'fetch' on 'Window': Illegal invocation");
      }
      return {
        status: 200,
        ok: true,
        arrayBuffer: async () => new Uint8Array(64).buffer.slice(0) as ArrayBuffer,
      } as unknown as Response;
    } as unknown as typeof fetch;
    const source = new WholeArchiveSource("/map/nyc.pmtiles", impl);
    const slice = await source.getBytes(0, 4);
    assert.equal(slice.data.byteLength, 4);
  });
});
