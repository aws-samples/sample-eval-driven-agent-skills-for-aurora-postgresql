/* What the shipped archive must be: the right format, the right coverage, only the layers the
 * style draws, and only a public-domain credit. A replacement archive that breaks any of these
 * fails here instead of rendering a blank or mislabelled map. */

import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { PMTiles, TileType, Compression, type RangeResponse, type Source } from "pmtiles";

const APP = join(import.meta.dirname, "..", "..", "..");
const ARCHIVE = join(APP, "public", "map", "nyc.pmtiles");

/** Reads the archive from disk, as the app's static path serves it. */
class FileSource implements Source {
  private readonly bytes = readFileSync(ARCHIVE);
  getKey = () => ARCHIVE;
  async getBytes(offset: number, length: number): Promise<RangeResponse> {
    const slice = this.bytes.subarray(offset, offset + length);
    return { data: slice.buffer.slice(slice.byteOffset, slice.byteOffset + slice.byteLength) };
  }
}

const archive = new PMTiles(new FileSource());
const style = readFileSync(join(APP, "src", "components", "ops", "nyc-basemap.tsx"), "utf8");

/** Reads a protobuf varint at `pos`; returns the value and the next position. */
function varint(buf: Uint8Array, pos: number): [number, number] {
  let value = 0;
  let shift = 0;
  for (;;) {
    const byte = buf[pos++];
    value += (byte & 0x7f) * 2 ** shift;
    if (byte < 0x80) return [value, pos];
    shift += 7;
  }
}

/** Walks one protobuf message, calling `visit` with each field number and its bytes or value. */
function fields(buf: Uint8Array, visit: (field: number, value: number | Uint8Array) => void) {
  let pos = 0;
  while (pos < buf.length) {
    let key: number;
    [key, pos] = varint(buf, pos);
    const wire = key & 7;
    if (wire === 0) {
      let value: number;
      [value, pos] = varint(buf, pos);
      visit(key >> 3, value);
    } else if (wire === 2) {
      let length: number;
      [length, pos] = varint(buf, pos);
      visit(key >> 3, buf.subarray(pos, pos + length));
      pos += length;
    } else {
      throw new Error(`unexpected wire type ${wire} in a vector tile`);
    }
  }
}

/** The `kind` values that features carry, per layer, in one decoded Mapbox vector tile. */
function kindsByLayer(tile: Uint8Array, into: Map<string, Set<string>>) {
  fields(tile, (field, layerBytes) => {
    if (field !== 3 || typeof layerBytes === "number") return;
    let name = "";
    const keys: string[] = [];
    const values: string[] = [];
    const tagLists: number[][] = [];
    fields(layerBytes, (f, v) => {
      if (typeof v === "number") return;
      if (f === 1) name = new TextDecoder().decode(v);
      if (f === 3) keys.push(new TextDecoder().decode(v));
      if (f === 4) fields(v, (vf, vv) => vf === 1 && typeof vv !== "number" && values.push(new TextDecoder().decode(vv)));
      if (f === 2) {
        fields(v, (ff, fv) => {
          if (ff !== 2 || typeof fv === "number") return;
          const tags: number[] = [];
          for (let pos = 0; pos < fv.length; ) {
            let tag: number;
            [tag, pos] = varint(fv, pos);
            tags.push(tag);
          }
          tagLists.push(tags);
        });
      }
    });
    const kindKey = keys.indexOf("kind");
    const found = into.get(name) ?? new Set<string>();
    for (const tags of tagLists) {
      for (let i = 0; i < tags.length; i += 2) {
        if (tags[i] === kindKey) found.add(values[tags[i + 1]]);
      }
    }
    into.set(name, found);
  });
}

/** Every tile of a zoom level inside the archive's bounds, decoded. */
async function kindsAtZooms(zooms: number[]): Promise<Map<string, Set<string>>> {
  const header = await archive.getHeader();
  const tileX = (lon: number, n: number) => Math.floor(((lon + 180) / 360) * n);
  const tileY = (lat: number, n: number) => {
    const rad = (lat * Math.PI) / 180;
    return Math.floor(((1 - Math.log(Math.tan(rad) + 1 / Math.cos(rad)) / Math.PI) / 2) * n);
  };
  const kinds = new Map<string, Set<string>>();
  for (const zoom of zooms) {
    const n = 2 ** zoom;
    for (let x = tileX(header.minLon, n); x <= tileX(header.maxLon, n); x++) {
      for (let y = tileY(header.maxLat, n); y <= tileY(header.minLat, n); y++) {
        const tile = await archive.getZxy(zoom, x, y);
        if (tile) kindsByLayer(new Uint8Array(tile.data), kinds);
      }
    }
  }
  return kinds;
}

interface VectorLayer {
  id: string;
  fields: Record<string, string>;
}

describe("shipped archive", () => {
  it("is a v3 vector archive covering New York at zoom 8 to 14", async () => {
    const header = await archive.getHeader();
    assert.equal(header.specVersion, 3);
    assert.equal(header.tileType, TileType.Mvt);
    assert.equal(header.tileCompression, Compression.Gzip);
    assert.equal(header.minZoom, 8);
    assert.equal(header.maxZoom, 14);
    assert.ok(header.clustered, "clustered, so range reads are sequential");
    const near = (actual: number, expected: number) => Math.abs(actual - expected) < 0.01;
    assert.ok(near(header.minLon, -74.22) && near(header.minLat, 40.54), "south-west corner");
    assert.ok(near(header.maxLon, -73.82) && near(header.maxLat, 40.89), "north-east corner");
  });

  it("has a tile at each scenario's zoom over Midtown", async () => {
    for (const zoom of [12, 13, 14]) {
      const n = 2 ** zoom;
      const x = Math.floor(((-73.985 + 180) / 360) * n);
      const latRad = (40.758 * Math.PI) / 180;
      const y = Math.floor(((1 - Math.log(Math.tan(latRad) + 1 / Math.cos(latRad)) / Math.PI) / 2) * n);
      const tile = await archive.getZxy(zoom, x, y);
      assert.ok(tile && tile.data.byteLength > 1000, `z${zoom} Midtown tile`);
    }
  });

  it("carries every layer and property the style reads", async () => {
    const metadata = (await archive.getMetadata()) as { vector_layers: VectorLayer[] };
    const layers = new Map(metadata.vector_layers.map((layer) => [layer.id, layer.fields]));
    const used = new Set([...style.matchAll(/"source-layer": "(\w+)"/g)].map((m) => m[1]));
    assert.ok(used.size >= 5, "the style draws earth, landuse, water, roads and places");
    for (const id of used) {
      assert.ok(layers.has(id), `archive has the ${id} layer`);
      assert.ok("kind" in layers.get(id)!, `${id} has a kind`);
    }
    assert.ok("name" in layers.get("places")!, "places have names");
  });

  it("has features of every kind the style filters on", async () => {
    const wanted = [
      ...style.matchAll(
        /"source-layer": "(\w+)",(?:(?!\bid:)[\s\S])*?\["literal", \[([^\]]*)\]\]/g,
      ),
    ].map((m) => ({ layer: m[1], kinds: [...m[2].matchAll(/"(\w+)"/g)].map((k) => k[1]) }));
    assert.ok(wanted.length >= 4, "parks, roads (two filters) and place labels filter on kind");
    const present = await kindsAtZooms([8, 10, 12, 13]);
    for (const { layer, kinds } of wanted) {
      for (const kind of kinds) {
        assert.ok(present.get(layer)?.has(kind), `${layer} has features of kind ${kind}`);
      }
    }
  });

  it("holds only the layers the style draws", async () => {
    const metadata = (await archive.getMetadata()) as { vector_layers: VectorLayer[] };
    const used = new Set([...style.matchAll(/"source-layer": "(\w+)"/g)].map((m) => m[1]));
    for (const layer of metadata.vector_layers) {
      assert.ok(used.has(layer.id), `${layer.id} is drawn, or it should not ship`);
    }
  });

  it("is credited to the Census Bureau and names no other data source", async () => {
    const metadata = JSON.stringify(await archive.getMetadata());
    assert.match(metadata, /U\.S\. Census Bureau TIGER\/Line/);
    assert.match(metadata, /public domain/);
    assert.doesNotMatch(metadata, /OpenStreetMap|Protomaps|planetiler|ODbL|Natural Earth/i);
    const attribution = style.match(/const ATTRIBUTION =([^;]*);/s)?.[1] ?? "";
    assert.match(attribution, /TIGER\/Line/);
    assert.doesNotMatch(attribution, /OpenStreetMap|Protomaps/i);
    assert.doesNotMatch(style, /protomaps/i, "the style names no Protomaps source");
  });
});
