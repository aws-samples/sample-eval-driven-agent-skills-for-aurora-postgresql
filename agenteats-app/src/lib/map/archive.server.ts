import { open } from "node:fs/promises";
import { resolve } from "node:path";

/** Fixed public asset only. The request never supplies a filesystem path. */
export async function serveMapArchive(
  request: Request,
  archivePath = resolve(process.cwd(), "public/map/nyc.pmtiles"),
): Promise<Response> {
  if (!["GET", "HEAD"].includes(request.method)) {
    return new Response(null, { status: 405, headers: { allow: "GET, HEAD" } });
  }
  let file;
  try {
    file = await open(archivePath, "r");
  } catch (error) {
    // CDN deployments keep public assets outside the server filesystem.
    if (error && typeof error === "object" && "code" in error && error.code === "ENOENT") {
      return new Response(null, { status: 307, headers: { location: "/map/nyc.pmtiles" } });
    }
    return new Response(null, { status: 503 });
  }
  try {
    const { size, mtimeMs } = await file.stat();
    const etag = `"${size.toString(16)}-${Math.trunc(mtimeMs).toString(16)}"`;
    const headers = new Headers({
      "accept-ranges": "bytes",
      "content-type": "application/octet-stream",
      "cache-control": "private, max-age=3600",
      "x-content-type-options": "nosniff",
      etag,
    });
    if (request.headers.get("if-none-match") === etag) {
      return new Response(null, { status: 304, headers });
    }
    const ifRange = request.headers.get("if-range");
    const range = !ifRange || ifRange === etag ? request.headers.get("range") : null;
    let start = 0;
    let end = size - 1;
    if (range) {
      const match = /^bytes=(\d*)-(\d*)$/.exec(range);
      if (match && (match[1] || match[2])) {
        start = match[1] ? Number(match[1]) : Math.max(0, size - Number(match[2]));
        end = match[1] && match[2] ? Math.min(Number(match[2]), size - 1) : size - 1;
      }
      if (
        !match ||
        (!match[1] && !match[2]) ||
        !Number.isSafeInteger(start) ||
        !Number.isSafeInteger(end) ||
        start < 0 ||
        start >= size ||
        end < start
      ) {
        headers.set("content-range", `bytes */${size}`);
        return new Response(null, { status: 416, headers });
      }
      headers.set("content-range", `bytes ${start}-${end}/${size}`);
    }
    const length = Math.max(0, end - start + 1);
    headers.set("content-length", String(length));
    const status = range ? 206 : 200;
    if (request.method === "HEAD") return new Response(null, { status, headers });
    const bytes = new Uint8Array(length);
    let offset = 0;
    while (offset < length) {
      const result = await file.read(bytes, offset, length - offset, start + offset);
      if (!result.bytesRead) return new Response(null, { status: 503 });
      offset += result.bytesRead;
    }
    return new Response(bytes, { status, headers });
  } finally {
    await file.close();
  }
}
