/* The neighbourhood names the basemap draws, which its TIGER/Line archive cannot supply.
 *
 * TIGER/Line has no neighbourhoods, so these are first-party: hand-chosen names, each placed at
 * the crossing of two named streets. The streets are the `at` pair, written as the archive spells
 * them. `lng` and `lat` were computed from where those two roads meet in
 * `public/map/nyc.pmtiles` itself (rounded to 5 decimals, about a metre), and
 * `neighborhoods.test.ts` re-derives every point from the archive and fails on a drift, a street
 * the archive lacks or a point that is not on both streets. No position comes from
 * OpenStreetMap, a commercial map, Wikipedia or a city dataset. The method is in
 * docs/map-assets.md.
 *
 * `rank` is the collision priority and sets the opacity: 1 is a well-known district, 2 a smaller
 * one and 3 a small one. A lower rank is placed first and so keeps its name when two collide.
 * The layer has no zoom limit of its own; collisions thin the names as the map zooms out.
 */

export type Borough = "Manhattan" | "Brooklyn" | "Queens";
export type NeighborhoodRank = 1 | 2 | 3;

export interface Neighborhood {
  /** What the map shows: plain ASCII, so every character is in a shipped glyph range. */
  name: string;
  borough: Borough;
  lng: number;
  lat: number;
  rank: NeighborhoodRank;
  /** The two TIGER street names whose crossing anchors the label. */
  at: readonly [string, string];
}

export const NEIGHBORHOODS: readonly Neighborhood[] = [
  {
    name: "Lower East Side",
    borough: "Manhattan",
    lng: -73.98817,
    lat: 40.71861,
    rank: 1,
    at: ["Essex St", "Delancey St"],
  },
  {
    name: "East Village",
    borough: "Manhattan",
    lng: -73.98266,
    lat: 40.72726,
    rank: 1,
    at: ["Ave A", "E 9th St"],
  },
  {
    name: "Chinatown",
    borough: "Manhattan",
    lng: -73.99776,
    lat: 40.71681,
    rank: 1,
    at: ["Mott St", "Canal St"],
  },
  {
    name: "SoHo",
    borough: "Manhattan",
    lng: -73.99935,
    lat: 40.72501,
    rank: 1,
    at: ["Greene St", "Prince St"],
  },
  {
    name: "Tribeca",
    borough: "Manhattan",
    lng: -74.00643,
    lat: 40.71908,
    rank: 2,
    at: ["Franklin St", "W Broadway"],
  },
  {
    name: "Greenwich Village",
    borough: "Manhattan",
    lng: -74.00119,
    lat: 40.72917,
    rank: 1,
    at: ["Bleecker St", "Macdougal St"],
  },
  {
    name: "West Village",
    borough: "Manhattan",
    lng: -74.00475,
    lat: 40.73466,
    rank: 2,
    at: ["Bleecker St", "Charles St"],
  },
  {
    name: "Meatpacking District",
    borough: "Manhattan",
    lng: -74.00645,
    lat: 40.7394,
    rank: 3,
    at: ["Gansevoort St", "9th Ave"],
  },
  {
    name: "Chelsea",
    borough: "Manhattan",
    lng: -73.99849,
    lat: 40.74529,
    rank: 1,
    at: ["W 23rd St", "8th Ave"],
  },
  {
    name: "Flatiron",
    borough: "Manhattan",
    lng: -73.98958,
    lat: 40.74155,
    rank: 2,
    at: ["5th Ave", "W 23rd St"],
  },
  {
    name: "Gramercy",
    borough: "Manhattan",
    lng: -73.98612,
    lat: 40.73764,
    rank: 2,
    at: ["Irving Pl", "E 20th St"],
  },
  {
    name: "Murray Hill",
    borough: "Manhattan",
    lng: -73.97879,
    lat: 40.74768,
    rank: 2,
    at: ["Lexington Ave", "E 36th St"],
  },
  {
    name: "Midtown",
    borough: "Manhattan",
    lng: -73.98089,
    lat: 40.75348,
    rank: 1,
    at: ["5th Ave", "W 42nd St"],
  },
  {
    name: "Hell's Kitchen",
    borough: "Manhattan",
    lng: -73.99076,
    lat: 40.76099,
    rank: 2,
    at: ["9th Ave", "W 46th St"],
  },
  {
    name: "Financial District",
    borough: "Manhattan",
    lng: -74.01068,
    lat: 40.70712,
    rank: 1,
    at: ["Wall St", "Broad St"],
  },
  {
    name: "Seaport",
    borough: "Manhattan",
    lng: -74.00406,
    lat: 40.70744,
    rank: 3,
    at: ["Fulton St", "Pearl St"],
  },
  {
    name: "Williamsburg",
    borough: "Brooklyn",
    lng: -73.95832,
    lat: 40.71728,
    rank: 1,
    at: ["Bedford Ave", "N 6th St"],
  },
  {
    name: "Greenpoint",
    borough: "Brooklyn",
    lng: -73.95424,
    lat: 40.7302,
    rank: 2,
    at: ["Manhattan Ave", "Greenpoint Ave"],
  },
  {
    name: "East Williamsburg",
    borough: "Brooklyn",
    lng: -73.94439,
    lat: 40.71453,
    rank: 3,
    at: ["Metropolitan Ave", "Graham Ave"],
  },
  {
    name: "Bushwick",
    borough: "Brooklyn",
    lng: -73.91837,
    lat: 40.69881,
    rank: 1,
    at: ["Myrtle Ave", "Knickerbocker Ave"],
  },
  {
    name: "Bedford-Stuyvesant",
    borough: "Brooklyn",
    lng: -73.94956,
    lat: 40.68039,
    rank: 1,
    at: ["Nostrand Ave", "Fulton St"],
  },
  {
    name: "Clinton Hill",
    borough: "Brooklyn",
    lng: -73.96682,
    lat: 40.68809,
    rank: 2,
    at: ["Lafayette Ave", "Waverly Ave"],
  },
  {
    name: "Fort Greene",
    borough: "Brooklyn",
    lng: -73.97313,
    lat: 40.68962,
    rank: 2,
    at: ["Dekalb Ave", "Cumberland St"],
  },
  {
    name: "Downtown Brooklyn",
    borough: "Brooklyn",
    lng: -73.98735,
    lat: 40.69146,
    rank: 1,
    at: ["Jay St", "Fulton St"],
  },
  {
    name: "Brooklyn Heights",
    borough: "Brooklyn",
    lng: -73.99045,
    lat: 40.69374,
    rank: 2,
    at: ["Court St", "Montague St"],
  },
  {
    name: "DUMBO",
    borough: "Brooklyn",
    lng: -73.98669,
    lat: 40.70242,
    rank: 3,
    at: ["Front St", "Jay St"],
  },
  {
    name: "Cobble Hill",
    borough: "Brooklyn",
    lng: -73.99379,
    lat: 40.68676,
    rank: 3,
    at: ["Court St", "Warren St"],
  },
  {
    name: "Carroll Gardens",
    borough: "Brooklyn",
    lng: -73.99391,
    lat: 40.68164,
    rank: 3,
    at: ["Smith St", "Union St"],
  },
  {
    name: "Park Slope",
    borough: "Brooklyn",
    lng: -73.97547,
    lat: 40.67447,
    rank: 2,
    at: ["7th Ave", "Union St"],
  },
  {
    name: "Prospect Heights",
    borough: "Brooklyn",
    lng: -73.9639,
    lat: 40.67852,
    rank: 3,
    at: ["Washington Ave", "Bergen St"],
  },
  {
    name: "Crown Heights",
    borough: "Brooklyn",
    lng: -73.95052,
    lat: 40.66965,
    rank: 2,
    at: ["Nostrand Ave", "Eastern Pkwy"],
  },
  {
    name: "Long Island City",
    borough: "Queens",
    lng: -73.94859,
    lat: 40.74462,
    rank: 1,
    at: ["Jackson Ave", "47th Ave"],
  },
  {
    name: "Astoria",
    borough: "Queens",
    lng: -73.92139,
    lat: 40.7669,
    rank: 1,
    at: ["30th Ave", "31st St"],
  },
  {
    name: "Sunnyside",
    borough: "Queens",
    lng: -73.91868,
    lat: 40.74329,
    rank: 3,
    at: ["Queens Blvd", "46th St"],
  },
];

export interface Box {
  x1: number;
  x2: number;
  y1: number;
  y2: number;
}

/** About how wide one character of the label font is at 12 px, in pixels. */
const CHAR_PX = 6.4;
const LINE_PX = 16;
/** The layer wraps a name at 7 em, which is 84 px at 12 px. */
const WRAP_PX = 84;
const PAD_PX = 4;

/** The screen box a name takes when drawn at 12 px and centred on pixel (`x`, `y`), a little
 * generous so a name that only touches a cover is hidden rather than half-covered. */
export function labelBox(name: string, x: number, y: number): Box {
  const text = name.length * CHAR_PX;
  const half = Math.min(text, WRAP_PX + CHAR_PX) / 2 + PAD_PX;
  const lines = Math.max(1, Math.ceil(text / WRAP_PX));
  const tall = (lines * LINE_PX) / 2 + PAD_PX;
  return { x1: x - half, x2: x + half, y1: y - tall, y2: y + tall };
}

/** The names whose box overlaps any of the `covers`. A customer's portrait and card are page
 * elements drawn over the map, which the map cannot see, so a name beneath one would show
 * half-covered. `project` gives a name's pixel position on the map. */
export function namesCovered(
  covers: readonly Box[],
  project: (place: Neighborhood) => { x: number; y: number },
): string[] {
  return NEIGHBORHOODS.filter((place) => {
    const { x, y } = project(place);
    const box = labelBox(place.name, x, y);
    return covers.some(
      (cover) => box.x1 < cover.x2 && cover.x1 < box.x2 && box.y1 < cover.y2 && cover.y1 < box.y2,
    );
  }).map((place) => place.name);
}
