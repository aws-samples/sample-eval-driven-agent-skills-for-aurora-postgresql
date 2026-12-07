/* Reading the local map archive on whatever is serving it.
 *
 * The fixed same-origin archive endpoint supports byte ranges on node-server.
 * CDN deployments can redirect to their static copy of the same public asset.
 * PMTiles is a single file read with HTTP range requests. That is a property of
 * the *server*, not of the archive: a host that answers `Range: bytes=0-15` with
 * the whole 21MB body - the local Nitro preview does exactly this - leaves the
 * reader unable to parse a header, and the map degrades to the deterministic city.
 *
 * So the archive is probed once and the source is chosen from the answer:
 *
 *   206 Partial Content  →  range reads, a few KB per tile (the normal path)
 *   anything else        →  one whole-archive read, sliced in memory
 *
 * The fallback is same-origin and unconditional - no external tile service, no API
 * token, no network dependency the workshop did not already have. It costs one
 * cached download of a file the workshop already ships.
 */

import { PMTiles, Protocol, type RangeResponse, type Source } from "pmtiles";

export const ARCHIVE_URL = "/api/map-archive";

export type ArchiveMode = "range" | "whole-archive";

/** Does this host answer a byte-range request for the archive?
 *
 * `fetchImpl` is injected so the decision is testable without a server. A failed
 * probe is not an error: it just means the whole-archive path is used. */
export async function probeRangeSupport(
  url: string,
  fetchImpl: typeof fetch = fetch,
): Promise<ArchiveMode> {
  try {
    const response = await fetchImpl(url, { headers: { Range: "bytes=0-15" } });
    // A host without range support otherwise downloads the entire archive twice.
    await response.body?.cancel();
    if (response.status === 206) return "range";
    return "whole-archive";
  } catch {
    return "whole-archive";
  }
}

/** A pmtiles `Source` that reads one copy of the archive out of memory.
 *
 * The fetch is started at most once and shared by every waiting tile request, so a
 * map that asks for forty tiles while the archive is in flight still causes one
 * download. */
export class WholeArchiveSource implements Source {
  private buffer: Promise<ArrayBuffer> | null = null;
  /* Explicit fields rather than constructor parameter properties: those emit code
     rather than only types, and the test runner strips types without compiling. */
  private readonly url: string;
  private readonly fetchImpl: typeof fetch;

  constructor(url: string, fetchImpl: typeof fetch = fetch) {
    this.url = url;
    this.fetchImpl = fetchImpl;
  }

  getKey(): string {
    return this.url;
  }

  private load(): Promise<ArrayBuffer> {
    if (!this.buffer) {
      /* A plain call, not `this.fetchImpl(...)`: the browser's fetch is
         this-sensitive, and a field call hands it the source as `this` - an
         `Illegal invocation` that rejects before any request is made. */
      const { fetchImpl, url } = this;
      this.buffer = fetchImpl(url)
        .then((response) => {
          if (!response.ok) throw new Error(`archive ${response.status}`);
          return response.arrayBuffer();
        })
        .catch((error: unknown) => {
          this.buffer = null;
          throw error;
        });
    }
    return this.buffer;
  }

  async getBytes(offset: number, length: number): Promise<RangeResponse> {
    const archive = await this.load();
    return { data: archive.slice(offset, offset + length) };
  }
}

/** Register the protocol for the chosen mode.
 *
 * In range mode the protocol resolves `pmtiles://<url>` itself with its own fetch
 * source. In whole-archive mode a `PMTiles` instance is registered under the same
 * key, so the style URL does not change either way. */
export function archiveProtocol(mode: ArchiveMode, url = ARCHIVE_URL): Protocol {
  const protocol = new Protocol();
  protocol.add(new PMTiles(mode === "whole-archive" ? new WholeArchiveSource(url) : url));
  return protocol;
}
