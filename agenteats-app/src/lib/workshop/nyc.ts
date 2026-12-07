/* The gazetteer: where the incident happens.
 *
 * Lifted out of the scenario fold because it is geography, not simulation - and
 * because `model.ts` reaches for the `@/` alias, which plain Node cannot resolve,
 * so nothing importing it can be unit tested. Coordinates and marker semantics
 * are exactly the kind of thing worth a test.
 */

export interface Pin {
  id: string;
  /** Coordinates for the SVG fallback, in its own viewBox space. Kept alongside
   * lng/lat so the map degrades without losing the pins. */
  x: number;
  y: number;
  /** Real NYC coordinates, for the vector basemap. */
  lng: number;
  lat: number;
  hot: boolean;
  label: string;
  /** What the marker is. Communicated by shape and art, never by colour alone. */
  kind: "customer" | "restaurant" | "courier-bike" | "courier-car";
}

export const PINS: Pin[] = [
  {
    id: "48-2117",
    x: 468,
    y: 400,
    lng: -73.9442,
    lat: 40.6872,
    hot: true,
    label: "Bed-Stuy",
    kind: "customer",
  },
  {
    id: "12-4401",
    x: 328,
    y: 338,
    lng: -73.9876,
    lat: 40.718,
    hot: true,
    label: "LES",
    kind: "customer",
  },
  {
    id: "12-4408",
    x: 300,
    y: 288,
    lng: -74.002,
    lat: 40.7233,
    hot: false,
    label: "SoHo",
    kind: "restaurant",
  },
  {
    id: "22-0912",
    x: 262,
    y: 240,
    lng: -74.0014,
    lat: 40.7465,
    hot: false,
    label: "Chelsea",
    kind: "restaurant",
  },
  {
    id: "22-0933",
    x: 318,
    y: 198,
    lng: -73.9845,
    lat: 40.7368,
    hot: false,
    label: "Gramercy",
    kind: "courier-bike",
  },
  {
    id: "31-1180",
    x: 500,
    y: 188,
    lng: -73.949,
    lat: 40.7447,
    hot: true,
    label: "LIC",
    kind: "customer",
  },
  {
    id: "31-1194",
    x: 560,
    y: 215,
    lng: -73.9196,
    lat: 40.7644,
    hot: false,
    label: "Astoria",
    kind: "courier-car",
  },
  {
    id: "48-2088",
    x: 500,
    y: 330,
    lng: -73.9571,
    lat: 40.7081,
    hot: true,
    label: "Williamsburg",
    kind: "customer",
  },
  {
    id: "48-2201",
    x: 478,
    y: 455,
    lng: -73.9903,
    lat: 40.6928,
    hot: true,
    label: "Downtown Bk",
    kind: "customer",
  },
  {
    id: "48-2219",
    x: 420,
    y: 478,
    lng: -74.0004,
    lat: 40.6869,
    hot: false,
    label: "Cobble Hill",
    kind: "courier-bike",
  },
  {
    id: "12-4510",
    x: 298,
    y: 398,
    lng: -74.003,
    lat: 40.706,
    hot: true,
    label: "Seaport",
    kind: "restaurant",
  },
  {
    id: "12-4388",
    x: 250,
    y: 355,
    lng: -74.0036,
    lat: 40.7359,
    hot: false,
    label: "West Village",
    kind: "courier-bike",
  },
  {
    id: "22-1011",
    x: 250,
    y: 150,
    lng: -73.9899,
    lat: 40.7589,
    hot: false,
    label: "Midtown W",
    kind: "restaurant",
  },
  {
    id: "31-1302",
    x: 328,
    y: 128,
    lng: -73.9712,
    lat: 40.7549,
    hot: false,
    label: "Midtown E",
    kind: "courier-car",
  },
  {
    id: "48-2304",
    x: 540,
    y: 400,
    lng: -73.9219,
    lat: 40.6944,
    hot: true,
    label: "Bushwick",
    kind: "customer",
  },
];

/** The order that anchors the incident to one person, across every lens. */
export const ANCHOR_ORDER_ID = "48-2117";

/** Operating zones the incident is scoped to, as real coordinates. */
export const ZONES: { id: string; label: string; lng: number; lat: number }[] = [
  { id: "manhattan-south", label: "Manhattan South", lng: -73.9935, lat: 40.7185 },
  { id: "brooklyn-north", label: "Brooklyn North", lng: -73.954, lat: 40.715 },
  { id: "queens-west", label: "Queens West", lng: -73.9485, lat: 40.7447 },
];

/** Marker artwork per kind. Beside the pins rather than inside the map component
 * so there is one source of truth and a test can assert every file exists - a
 * missing marker image is a silently invisible order. */
export const MARKER_ART: Record<Pin["kind"], string> = {
  customer: "/map/customer-pin.png",
  restaurant: "/map/restaurant-pin.png",
  "courier-bike": "/map/courier-bike.png",
  "courier-car": "/map/courier-car.png",
};
