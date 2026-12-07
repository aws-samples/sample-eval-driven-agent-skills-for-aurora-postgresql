/* Named road geometry read back out of the shipped archive.
 *
 * The neighbourhood labels sit at crossings of two TIGER roads, and their test measures each
 * point against the archive's own road lines. This decodes the `roads` layer of a z14 vector
 * tile (Mapbox Vector Tile, protobuf) into longitude and latitude, and measures distances
 * between roads and points. It is test support: nothing in the app imports it.
 */

import { PMTiles } from "pmtiles";

export type LngLat = [number, number];

export interface Road {
  name: string;
  /** One polyline per LineString; a coalesced feature holds several. */
  lines: LngLat[][];
}

/** The tile level the labels are anchored at: the archive's deepest, so the roads are exact. */
export const ROAD_ZOOM = 14;

const MOVE_TO = 1;
const LINE_TO = 2;

function readVarint(buf: Uint8Array, pos: number): [number, number] {
  let value = 0;
  let shift = 0;
  for (;;) {
    const byte = buf[pos++];
    value += (byte & 0x7f) * 2 ** shift;
    if (byte < 0x80) return [value, pos];
    shift += 7;
  }
}

/** Calls `visit` for each field of one protobuf message: varint fields give a number, the
 * length-delimited ones give their bytes. */
function readFields(buf: Uint8Array, visit: (field: number, value: number | Uint8Array) => void) {
  let pos = 0;
  while (pos < buf.length) {
    let key: number;
    [key, pos] = readVarint(buf, pos);
    const wire = key & 7;
    let value: number;
    if (wire === 0) {
      [value, pos] = readVarint(buf, pos);
      visit(key >> 3, value);
    } else if (wire === 2) {
      [value, pos] = readVarint(buf, pos);
      visit(key >> 3, buf.subarray(pos, pos + value));
      pos += value;
    } else {
      throw new Error(`unexpected wire type ${wire} in a vector tile`);
    }
  }
}

const unzigzag = (value: number) => (value % 2 === 0 ? value / 2 : -(value + 1) / 2);

/** Splits a feature's geometry commands into polylines in tile units. A MoveTo starts a new
 * line; a LineTo extends it. Each command integer holds its id in 3 bits and a repeat count in
 * the rest, and each parameter is a zigzag delta from the cursor. */
function decodeLines(commands: number[]): [number, number][][] {
  const lines: [number, number][][] = [];
  let x = 0;
  let y = 0;
  for (let i = 0; i < commands.length;) {
    const id = commands[i] & 7;
    const count = commands[i] >> 3;
    i += 1;
    for (let n = 0; n < count; n++) {
      if (id !== MOVE_TO && id !== LINE_TO) continue;
      x += unzigzag(commands[i]);
      y += unzigzag(commands[i + 1]);
      i += 2;
      if (id === MOVE_TO) lines.push([]);
      lines[lines.length - 1].push([x, y]);
    }
  }
  return lines;
}

function tileToLngLat(zoom: number, tx: number, ty: number, extent: number) {
  const n = 2 ** zoom;
  return ([px, py]: [number, number]): LngLat => {
    const worldY = Math.PI * (1 - (2 * (ty + py / extent)) / n);
    return [((tx + px / extent) / n) * 360 - 180, (Math.atan(Math.sinh(worldY)) * 180) / Math.PI];
  };
}

const textOf = (bytes: Uint8Array) => new TextDecoder().decode(bytes);

/** The named roads of one tile's `roads` layer. */
export function decodeRoads(tile: Uint8Array, zoom: number, tx: number, ty: number): Road[] {
  const roads: Road[] = [];
  readFields(tile, (field, layerBytes) => {
    if (field !== 3 || typeof layerBytes === "number") return;
    let layerName = "";
    let extent = 4096;
    const keys: string[] = [];
    const values: string[] = [];
    const features: { tags: number[]; type: number; geometry: number[] }[] = [];
    readFields(layerBytes, (f, v) => {
      if (f === 1 && typeof v !== "number") layerName = textOf(v);
      if (f === 5 && typeof v === "number") extent = v;
      if (f === 3 && typeof v !== "number") keys.push(textOf(v));
      if (f === 4 && typeof v !== "number") {
        readFields(v, (vf, vv) => vf === 1 && typeof vv !== "number" && values.push(textOf(vv)));
      }
      if (f === 2 && typeof v !== "number") features.push(readFeature(v));
    });
    if (layerName !== "roads") return;
    const nameKey = keys.indexOf("name");
    const project = tileToLngLat(zoom, tx, ty, extent);
    for (const feature of features) {
      const at = feature.tags.findIndex((tag, i) => i % 2 === 0 && tag === nameKey);
      if (at < 0 || feature.type !== 2) continue;
      roads.push({
        name: values[feature.tags[at + 1]],
        lines: decodeLines(feature.geometry).map((line) => line.map(project)),
      });
    }
  });
  return roads;
}

function readFeature(bytes: Uint8Array) {
  const feature = { tags: [] as number[], type: 0, geometry: [] as number[] };
  const unpack = (packed: Uint8Array) => {
    const out: number[] = [];
    for (let pos = 0; pos < packed.length;) {
      let value: number;
      [value, pos] = readVarint(packed, pos);
      out.push(value);
    }
    return out;
  };
  readFields(bytes, (field, value) => {
    if (field === 2 && typeof value !== "number") feature.tags = unpack(value);
    if (field === 3 && typeof value === "number") feature.type = value;
    if (field === 4 && typeof value !== "number") feature.geometry = unpack(value);
  });
  return feature;
}

/** The z14 tile column and row holding a point. */
export function tileOf([lng, lat]: LngLat, zoom = ROAD_ZOOM): [number, number] {
  const n = 2 ** zoom;
  const rad = (lat * Math.PI) / 180;
  return [
    Math.floor(((lng + 180) / 360) * n),
    Math.floor(((1 - Math.log(Math.tan(rad) + 1 / Math.cos(rad)) / Math.PI) / 2) * n),
  ];
}

/** Every named road in the tiles within `reach` tiles of a point's tile. */
export async function roadsAround(archive: PMTiles, point: LngLat, reach = 1): Promise<Road[]> {
  const [cx, cy] = tileOf(point);
  const roads: Road[] = [];
  for (let x = cx - reach; x <= cx + reach; x++) {
    for (let y = cy - reach; y <= cy + reach; y++) {
      const tile = await archive.getZxy(ROAD_ZOOM, x, y);
      if (tile) roads.push(...decodeRoads(new Uint8Array(tile.data), ROAD_ZOOM, x, y));
    }
  }
  return roads;
}

const METRES_PER_DEGREE = 111_320;

/** Metres between two nearby points (equirectangular, exact enough inside one city). */
export function metresBetween(a: LngLat, b: LngLat): number {
  const east = (a[0] - b[0]) * METRES_PER_DEGREE * Math.cos((a[1] * Math.PI) / 180);
  const north = (a[1] - b[1]) * METRES_PER_DEGREE;
  return Math.hypot(east, north);
}

/** The point on segment `a`-`b` nearest `p`. */
function nearestOnSegment(p: LngLat, a: LngLat, b: LngLat): LngLat {
  const scale = Math.cos((p[1] * Math.PI) / 180);
  const dx = (b[0] - a[0]) * scale;
  const dy = b[1] - a[1];
  const length2 = dx * dx + dy * dy;
  const t =
    length2 === 0
      ? 0
      : Math.max(0, Math.min(1, ((p[0] - a[0]) * scale * dx + (p[1] - a[1]) * dy) / length2));
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}

/** Metres from `point` to the nearest part of any road called `name` in `roads`. */
export function metresToRoad(point: LngLat, roads: Road[], name: string): number {
  let best = Infinity;
  for (const road of roads.filter((candidate) => candidate.name === name)) {
    for (const line of road.lines) {
      for (let i = 1; i < line.length; i++) {
        best = Math.min(best, metresBetween(point, nearestOnSegment(point, line[i - 1], line[i])));
      }
    }
  }
  return best;
}

/** Where two named roads meet: the midpoint of their closest approach, within `within` metres.
 * Vertices shared by two TIGER edges meet exactly; this also finds crossings that tile
 * quantisation moved apart by a fraction of a metre. Returns every crossing found, one per
 * pair of road segments, so a caller can choose among a street's several meetings. */
export function crossings(roads: Road[], first: string, second: string, within = 15): LngLat[] {
  const segments = (name: string) =>
    roads
      .filter((road) => road.name === name)
      .flatMap((road) =>
        road.lines.flatMap((line) => line.slice(1).map((end, i) => [line[i], end])),
      );
  const found: LngLat[] = [];
  for (const [a1, a2] of segments(first)) {
    for (const [b1, b2] of segments(second)) {
      for (const probe of [a1, a2]) {
        const near = nearestOnSegment(probe, b1, b2);
        if (metresBetween(probe, near) <= within) {
          found.push([(probe[0] + near[0]) / 2, (probe[1] + near[1]) / 2]);
        }
      }
    }
  }
  return found;
}
