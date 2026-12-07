/* The real NYC basemap.
 *
 * Recognisable Manhattan, Brooklyn and Queens, the East River, the bridges and
 * the street grid - drawn from a local vector tile archive under `public/map/`, built from
 * U.S. Census Bureau TIGER/Line data (docs/map-assets.md).
 * Local on purpose: a workshop in a conference room cannot depend on tile
 * uptime, and the truth boundary forbids implying live anything. There is no
 * network request here beyond same-origin static files.
 *
 * If WebGL is unavailable or the archive cannot be read, the caller falls back to
 * the deterministic SVG city. Map availability is never an evaluation dependency.
 *
 * Three layers, and all three do something on this map as well as on the fallback:
 * incident heat over the stalled orders, the order pins themselves, and the zone
 * labels. Markers are distinguished by shape and by artwork, never by colour alone.
 */

import { useEffect, useRef, useState } from "react";
import { Layers, LocateFixed, Minus, Plus } from "lucide-react";
import {
  AttributionControl,
  Map as MapLibreMap,
  Marker,
  addProtocol,
  setWorkerUrl,
  type DataDrivenPropertyValueSpecification,
  type GeoJSONSource,
  type GeoJSONSourceSpecification,
  type StyleSpecification,
} from "maplibre-gl";
// MapLibre owns its own control and attribution chrome. Imported here, not in styles.css
// (F32), so it loads with this component's lazy chunk instead of every page's CSS.
import "maplibre-gl/dist/maplibre-gl.css";
import { ANCHOR_ORDER_ID, MARKER_ART, PINS, ZONES, type Pin } from "@/lib/workshop/nyc";
import { ARCHIVE_URL, archiveProtocol, probeRangeSupport } from "@/lib/map/archive";
import { watchCovers } from "@/lib/map/covered-names";
import { NEIGHBORHOODS } from "@/lib/map/neighborhoods";
import { MAP_PALETTES, withAlpha } from "@/lib/map/palette";
import { customerTone } from "@/lib/status-tone";
import { currentAppearance, useAppearance, type Appearance } from "@/lib/theme";
import { personById, type Person } from "@/lib/workshop/people";
import { cn } from "@/lib/utils";

/** A pin as the scenario currently shows it: the authored location plus whether the
 *  order at it is stalled. */
export interface PinState extends Pin {
  stalled: boolean;
}

const GLYPHS = "/map/fonts/{fontstack}/{range}.pbf";
const ATTRIBUTION =
  '<a href="https://www.census.gov/geographies/mapping-files/time-series/geo/tiger-line-file.html">' +
  "U.S. Census Bureau TIGER/Line</a>";
/** Counts the maps this page has drawn, so a test can tell a remounted map from the same one. */
let mapInstances = 0;
/** Below this width (the controls' `@lg` container query) the camera controls stack under
 * the map's credit, which MapLibre shows at the top right until the map is first moved. */
const COMPACT_WIDTH = 512;
/** Room around the customers when the camera fits them: the controls sit at the top, and the
 * tile's frosted strip covers the bottom. */
const FIT_PADDING = {
  compact: { top: 100, bottom: 180, left: 76, right: 120 },
  wide: { top: 100, bottom: 190, left: 64, right: 140 },
};
/** Below this map width the frosted strip wraps to two rows, so a fixed bottom padding can leave
 * a customer under it: the camera then fits above the strip's measured top instead. */
const PHONE_WIDTH = 640;
/** Room above the measured strip: half a persona marker (24 px) and a gap. */
const STRIP_CLEARANCE = 31;
/** The least height left for customers between the paddings, so a tall card cannot empty the fit. */
const FIT_ROOM = 80;
/** Extra room above an open customer card for the selected customer's label, which hangs below
 * its portrait by about half its height. */
const LABEL_CLEARANCE = 32;
/** Top padding on a phone: below the credit, which wraps to two lines (about 50 px) at 320 px. */
const PHONE_TOP = 72;

/** The camera's padding for a map `width` wide whose bottom `covered` pixels the tile's own
 * strip and open customer card hide, when the tile measured them. A customer card taller than
 * the strip raises the bottom padding on any width, so every portrait stays above it. */
function fitPadding(width: number, covered: number | null, height = Infinity, extra = 0) {
  const base = width < COMPACT_WIDTH ? FIT_PADDING.compact : FIT_PADDING.wide;
  if (covered === null) return base;
  const wide = width >= PHONE_WIDTH;
  const clear = covered + STRIP_CLEARANCE + extra;
  const top = wide ? base.top : PHONE_TOP;
  // MapLibre refuses a fit whose padding leaves no room, so keep a band for the customers.
  const bottom = Math.min(
    wide ? Math.max(base.bottom, clear) : clear,
    Math.max(base.bottom, height - top - FIT_ROOM),
  );
  return { ...base, top, bottom };
}
const HEAT_SOURCE = "incident";
const HEAT_LAYER = "incident-heat";
const NEIGHBORHOOD_SOURCE = "neighborhoods";
const NEIGHBORHOOD_LAYER = "neighborhood-labels";
const EMPTY_ORDER_IDS: readonly string[] = [];

let registeredProtocol: ReturnType<typeof archiveProtocol> | null = null;
function registerProtocol(mode: Parameters<typeof archiveProtocol>[0], reset: boolean) {
  if (registeredProtocol) {
    if (reset) {
      const replacement = archiveProtocol(mode).get(ARCHIVE_URL);
      if (replacement) registeredProtocol.add(replacement);
    }
    return;
  }
  /* Pin the worker before anything constructs a map. Vite pre-bundles
     maplibre-gl into `.vite/deps`, where the worker's sibling module does not
     exist - so it silently never starts, no tile is parsed, and the map paints
     its background colour and nothing else. `scripts/copy-maplibre-worker.mjs`
     puts the matching worker in `public/`. */
  setWorkerUrl("/maplibre-gl-worker.mjs");
  registeredProtocol = archiveProtocol(mode);
  addProtocol("pmtiles", registeredProtocol.tile);
}

/** The first-party neighbourhood names as GeoJSON, built inline so the labels need no request. */
const NEIGHBORHOOD_DATA: GeoJSONSourceSpecification["data"] = {
  type: "FeatureCollection",
  features: NEIGHBORHOODS.map(({ name, rank, lng, lat }) => ({
    type: "Feature",
    properties: { name, rank },
    geometry: { type: "Point", coordinates: [lng, lat] },
  })),
};

/* Built once per appearance. A style spec is ~a dozen fresh layer objects per call,
   and handing a new object to an effect dependency rebuilds the map and drops every
   marker with it. */
const cachedStyles: Partial<Record<Appearance, StyleSpecification>> = {};
function styleFor(appearance: Appearance): StyleSpecification {
  const cached = cachedStyles[appearance];
  if (cached) return cached;
  const palette = MAP_PALETTES[appearance];
  const style: StyleSpecification = {
    version: 8,
    glyphs: GLYPHS,
    sources: {
      basemap: { type: "vector", url: `pmtiles://${ARCHIVE_URL}`, attribution: ATTRIBUTION },
      // Populated from the snapshot's stalled orders.
      [HEAT_SOURCE]: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
      [NEIGHBORHOOD_SOURCE]: { type: "geojson", data: NEIGHBORHOOD_DATA },
    },
    // The console's own palette, so the map belongs to the product rather than
    // sitting inside it. Colours mirror the design tokens - see lib/map/palette.
    layers: [
      // Open water: the archive draws the land and the named water bodies, so what lies beyond
      // them reads as water rather than as land.
      { id: "bg", type: "background", paint: { "background-color": palette.water } },
      {
        id: "earth",
        type: "fill",
        source: "basemap",
        "source-layer": "earth",
        paint: { "fill-color": palette.land },
      },
      {
        id: "parks",
        type: "fill",
        source: "basemap",
        "source-layer": "landuse",
        filter: [
          "in",
          ["get", "kind"],
          ["literal", ["park", "national_park", "forest", "cemetery"]],
        ],
        paint: { "fill-color": palette.park },
      },
      {
        id: "water",
        type: "fill",
        source: "basemap",
        "source-layer": "water",
        paint: { "fill-color": palette.water },
      },
      {
        id: "roads-minor",
        type: "line",
        source: "basemap",
        "source-layer": "roads",
        minzoom: 12,
        filter: ["in", ["get", "kind"], ["literal", ["minor_road", "other", "path"]]],
        paint: {
          "line-color": palette.roadMinor,
          "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 12, 0.4, 15, 1.4, 17, 4],
        },
      },
      {
        id: "roads-major",
        type: "line",
        source: "basemap",
        "source-layer": "roads",
        filter: ["in", ["get", "kind"], ["literal", ["major_road", "highway"]]],
        paint: {
          "line-color": palette.roadMajor,
          "line-width": ["interpolate", ["exponential", 1.4], ["zoom"], 11, 1, 14, 3, 17, 9],
        },
      },
      /* Incident heat, under the labels so the city stays readable through it.
         Density from the stalled orders, opacity from the snapshot's own heat - so
         it drains as the incident drains rather than on a timer of its own. Red all
         the way down: heat is failure, and yellow would say warning. */
      {
        id: HEAT_LAYER,
        type: "heatmap",
        source: HEAT_SOURCE,
        paint: {
          "heatmap-weight": 1,
          "heatmap-intensity": 0.9,
          "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 10, 38, 12, 82, 15, 190],
          "heatmap-color": [
            "interpolate",
            ["linear"],
            ["heatmap-density"],
            0,
            withAlpha("heat", 0, appearance),
            0.35,
            withAlpha("heat", 0.35, appearance),
            1,
            withAlpha("heat", 0.85, appearance),
          ],
          "heatmap-opacity": 0,
        },
      },
      /* Neighbourhood names, which the TIGER archive does not carry (lib/map/neighborhoods).
         Above the heat so the incident does not tint them, below the place labels so a borough
         or locality name wins a collision. Lower rank sorts first and so is placed first. */
      {
        id: NEIGHBORHOOD_LAYER,
        type: "symbol",
        source: NEIGHBORHOOD_SOURCE,
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Noto Sans Italic"],
          "text-size": 12,
          "text-letter-spacing": 0.03,
          "text-max-width": 7,
          "symbol-sort-key": ["get", "rank"],
        },
        paint: {
          "text-color": palette.label,
          "text-halo-color": palette.labelHalo,
          "text-halo-width": 1.4,
          "text-opacity": ["match", ["get", "rank"], 1, 1, 2, 0.88, 0.76],
        },
      },
      {
        id: "place-labels",
        type: "symbol",
        source: "basemap",
        "source-layer": "places",
        filter: ["in", ["get", "kind"], ["literal", ["borough", "locality"]]],
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Noto Sans Medium"],
          // Place names sit on the type scale, 12 to 14 px, in their own case.
          "text-size": ["interpolate", ["linear"], ["zoom"], 10, 12, 14, 14],
        },
        paint: {
          "text-color": palette.label,
          "text-halo-color": palette.labelHalo,
          "text-halo-width": 1.4,
        },
      },
    ],
  };
  cachedStyles[appearance] = style;
  return style;
}

/* A theme change repaints the colours in place. `setStyle` would also reset the
   paint values the page animates at runtime, such as the heat layer's opacity. */
function recolor(instance: MapLibreMap, appearance: Appearance): void {
  for (const layer of styleFor(appearance).layers) {
    if (!("paint" in layer) || !layer.paint || !instance.getLayer(layer.id)) continue;
    const paint = layer.paint as Record<string, DataDrivenPropertyValueSpecification<string>>;
    for (const [property, value] of Object.entries(paint)) {
      if (property.endsWith("-color")) {
        // Every key here comes from this layer's own paint spec.
        instance.setPaintProperty(layer.id, property as "fill-color", value);
      }
    }
  }
}

/** Distinct silhouettes per marker type. Artwork where we own it, a drawn shape
 * where we do not, and always a shape difference as well as a colour one. */
function markerElement(pin: PinState, showAlert: boolean): HTMLElement {
  const wrap = document.createElement("div");
  wrap.className = `ae-marker ${pin.stalled ? "is-stalled" : "is-moving"}`;
  const size = pin.kind === "customer" ? 34 : 30;
  wrap.style.width = `${size}px`;
  wrap.style.height = `${size}px`;

  const img = document.createElement("img");
  img.src = MARKER_ART[pin.kind];
  img.alt = "";
  img.width = size;
  img.height = size;
  img.style.width = "100%";
  img.style.height = "100%";
  img.style.objectFit = "contain";
  wrap.appendChild(img);

  if (showAlert) {
    const alert = document.createElement("span");
    alert.className = "ae-marker-alert";
    alert.textContent = "!";
    alert.setAttribute("aria-hidden", "true");
    wrap.appendChild(alert);
  }

  // Screen-reader text, because a marker's meaning must not live in its picture.
  const label = document.createElement("span");
  label.className = "sr-only";
  label.textContent = `${pin.kind.replace("-", " ")} ${pin.label} order ${pin.id}${
    pin.stalled ? ", stalled" : ""
  }`;
  wrap.appendChild(label);
  return wrap;
}

function personaElement(
  person: Person,
  complaint: PersonaMarker,
  labelSide: "left" | "right",
): HTMLElement {
  // Green marks only a customer the participant's receipt restored; one the incident never
  // touched is grey, so green never means "nothing happened here".
  const tone = customerTone(complaint);
  const statusLabel =
    complaint.statusLabel ??
    (tone === "proven" ? "Resolved" : tone === "neutral" ? "Unaffected" : "Waiting");
  const marker = document.createElement("button");
  marker.type = "button";
  marker.className = `ae-persona is-label-${labelSide}${
    tone === "proven" ? " is-resolved is-restored" : tone === "neutral" ? " is-unaffected" : ""
  }`;
  marker.dataset.markerPerson = person.id;
  marker.setAttribute("aria-label", `${person.name}, ${person.neighborhood}, ${statusLabel}`);

  const avatar = document.createElement("span");
  avatar.className = "ae-persona-avatar";
  avatar.setAttribute("aria-hidden", "true");
  avatar.textContent = person.initials;

  const image = document.createElement("img");
  image.src = person.portrait;
  image.alt = "";
  image.width = 48;
  image.height = 48;
  image.addEventListener("error", () => image.remove(), { once: true });
  avatar.appendChild(image);

  const copy = document.createElement("span");
  copy.className = "ae-persona-copy";

  const name = document.createElement("strong");
  name.textContent = person.name;
  const detail = document.createElement("span");
  detail.textContent = person.neighborhood;
  const status = document.createElement("em");
  status.textContent = statusLabel;
  copy.append(name, detail, status);
  marker.append(avatar, copy);
  return marker;
}

type Box = { x1: number; x2: number; y1: number; y2: number };
/** A label's connector, and its size when it cannot be measured (the widest card, 8.75rem,
 * three lines tall). */
const LABEL = { gap: 10, width: 140, height: 64 };
/** Half the portrait ring, the part of a persona another label must not cover. */
const RING = 25;

const overlaps = (a: Box, b: Box) => a.x1 < b.x2 && b.x1 < a.x2 && a.y1 < b.y2 && b.y1 < a.y2;

/** How much of `box` the boxes already taken cover, in square pixels. */
const covered = (box: Box, taken: Box[]) =>
  taken.reduce(
    (sum, other) =>
      sum +
      Math.max(0, Math.min(box.x2, other.x2) - Math.max(box.x1, other.x1)) *
        Math.max(0, Math.min(box.y2, other.y2) - Math.max(box.y1, other.y1)),
    0,
  );

/** Puts each persona's label on the side where it covers no other label or portrait, measured
 * from the card itself. The selected customer, or else the scenario's lead, is placed first
 * and always keeps its label, on its less covered side and drawn above the others; the rest
 * follow in the scenario's order and prefer the side toward the map's centre. A later label
 * with no free side is hidden until its portrait is hovered or focused: the portrait stays,
 * and the phase strip still names every customer. Re-run after every move, since the
 * customers' distance on screen changes with the zoom. */
function placePersonaLabels(instance: MapLibreMap, markers: Marker[], selected: string | null) {
  const width = instance.getContainer().clientWidth;
  const placed = markers
    .map((marker, order) => ({
      element: marker.getElement(),
      point: instance.project(marker.getLngLat()),
      order,
    }))
    .sort(
      (a, b) =>
        Number(b.element.dataset.markerPerson === selected) -
          Number(a.element.dataset.markerPerson === selected) || a.order - b.order,
    );
  const taken: Box[] = placed.map(({ point }) => ({
    x1: point.x - RING,
    x2: point.x + RING,
    y1: point.y - RING,
    y2: point.y + RING,
  }));
  placed.forEach(({ element, point }, rank) => {
    element.classList.remove("is-label-hidden");
    const card = element.querySelector<HTMLElement>(".ae-persona-copy");
    const cardWidth = card?.offsetWidth || LABEL.width;
    const cardHeight = card?.offsetHeight || LABEL.height;
    const y1 = point.y - cardHeight / 2;
    const y2 = point.y + cardHeight / 2;
    const reach = RING + LABEL.gap + cardWidth;
    const right = { x1: point.x + RING, x2: point.x + reach, y1, y2 };
    const left = { x1: point.x - reach, x2: point.x - RING, y1, y2 };
    const order = point.x > width / 2 ? [left, right] : [right, left];
    // A label never counts its own portrait as an obstacle.
    const others = taken.filter((_, index) => index !== rank);
    const free = order.find((candidate) => !others.some((other) => overlaps(candidate, other)));
    const first = rank === 0;
    const chosen =
      free ??
      (first
        ? order.reduce((a, b) => (covered(b, others) < covered(a, others) ? b : a))
        : order[0]);
    element.classList.toggle("is-label-left", chosen === left);
    element.classList.toggle("is-label-right", chosen === right);
    element.classList.toggle("is-label-hidden", !free && !first);
    element.classList.toggle("is-label-first", first);
    if (free || first) taken.push(chosen);
  });
}

/** The page elements drawn over the map canvas, besides the customers: the camera and overlay
 * controls, the credit, the open story card and the story bar. The week map's frame is marked
 * `data-map-frame`, and its card and bar are inside it. */
const COVER_SELECTOR = "[data-map-cover], [data-map-strip], .maplibregl-ctrl-attrib";

export interface NycMapLayers {
  heat: boolean;
  pins: boolean;
  zones: boolean;
}

/** A participant marker can be shown by any scenario surface without importing
 * the deterministic simulator. The map only needs an identity and whether the
 * incident has been resolved for that person. */
export interface PersonaMarker {
  personId: string;
  resolved?: boolean;
  /** An authored comparison customer whose checkout is not affected. */
  unaffected?: boolean;
  statusLabel?: string;
  detail?: string;
}

export interface NycBasemapProps {
  resetArchive?: boolean;
  onUnavailable: () => void;
  onReady?: () => void;
  className?: string;
  pins: readonly PinState[];
  complaints: readonly PersonaMarker[];
  heat: number;
  layers: NycMapLayers;
  /** These pins set the initial scene focus, even after their incident is resolved. */
  focusOrderIds?: readonly string[];
  selectedPersonId?: string | null;
  onSelectPerson?: (id: string | null) => void;
  /** How many pixels at the map's bottom the tile's own overlay covers, read when the camera
   * fits; null when it cannot be measured. */
  coveredBottom?: () => number | null;
}

/** Counts the camera's fits on the map's element, so a test can tell the map was not refit. */
function countFit(node: HTMLElement | null) {
  if (node) node.dataset.mapFits = String(Number(node.dataset.mapFits ?? 0) + 1);
}

export function NycBasemap({
  resetArchive = false,
  onUnavailable,
  onReady,
  className,
  pins,
  complaints,
  heat,
  layers,
  focusOrderIds = EMPTY_ORDER_IDS,
  selectedPersonId = null,
  onSelectPerson,
  coveredBottom,
}: NycBasemapProps) {
  const [heatVisible, setHeatVisible] = useState(true);
  const bounds = useRef<[[number, number], [number, number]] | null>(null);
  const selectionCallback = useRef(onSelectPerson);
  selectionCallback.current = onSelectPerson;
  const covered = useRef(coveredBottom);
  covered.current = coveredBottom;
  const container = useRef<HTMLDivElement>(null);
  const map = useRef<MapLibreMap | null>(null);
  const markers = useRef<Marker[]>([]);
  const personaMarkers = useRef<Marker[]>([]);
  /* Only the zone labels wait for the style. Markers do not: MapLibre accepts
     them before load, and gating them on `load` means a slow archive silently
     drops every pin - which looks like a data bug rather than a loading map. */
  const [styled, setStyled] = useState(false);
  const appearance = useAppearance();
  const currentPins = useRef(pins);
  const currentComplaints = useRef(complaints);
  const currentFocusOrderIds = useRef(focusOrderIds);
  currentPins.current = pins;
  currentComplaints.current = complaints;
  currentFocusOrderIds.current = focusOrderIds;
  const pinSignature = pins.map((pin) => `${pin.id}:${pin.stalled}`).join("|");
  const complaintSignature = complaints
    .map(
      (complaint) =>
        `${complaint.personId}:${Boolean(complaint.resolved)}:${Boolean(complaint.unaffected)}:${complaint.statusLabel ?? ""}`,
    )
    .join("|");
  const focusSignature = focusOrderIds.join("|");

  useEffect(() => {
    let cancelled = false;
    let layoutFrame: number | undefined;
    let fitFrame: number | undefined;
    const node = container.current;
    if (!node || map.current) return;

    /* Probe the archive before constructing anything: the source the protocol uses
       depends on whether this host answers range requests. One request, and it is
       the same request the reader would have made first anyway. */
    void probeRangeSupport(ARCHIVE_URL).then((mode) => {
      if (cancelled || !container.current || map.current) return;
      try {
        registerProtocol(mode, resetArchive);
        const focusedIds = new Set(currentFocusOrderIds.current);
        const focusedPins = currentPins.current.filter((pin) => focusedIds.has(pin.id));
        const anchor = PINS.find((pin) => pin.id === ANCHOR_ORDER_ID);
        const cameraPoints =
          focusedPins.length > 0 ? focusedPins : [...ZONES, ...(anchor ? [anchor] : [])];
        const cameraLngs = cameraPoints.map((point) => point.lng);
        const cameraLats = cameraPoints.map((point) => point.lat);
        const initialBounds: [[number, number], [number, number]] = [
          [Math.min(...cameraLngs), Math.min(...cameraLats)],
          [Math.max(...cameraLngs), Math.max(...cameraLats)],
        ];
        bounds.current = initialBounds;
        const instance = new MapLibreMap({
          container: container.current,
          style: styleFor(currentAppearance()),
          center: [
            (initialBounds[0][0] + initialBounds[1][0]) / 2,
            (initialBounds[0][1] + initialBounds[1][1]) / 2,
          ],
          zoom: 12,
          // The tile's frosted strip covers the bottom, so the credit sits at the top right.
          attributionControl: false,
          // A workshop map is read, not flown. Rotation only invites a lost camera.
          dragRotate: false,
          pitchWithRotate: false,
          scrollZoom: false,
          touchPitch: false,
        });
        // MapLibre can emit a GPU error during construction, before our error
        // listener exists, and return an unusable map. Do not resize or retain
        // that instance; let React replace its container with the SVG fallback.
        if (!instance.getCanvas().getContext("webgl2")) {
          instance.remove();
          onUnavailable();
          return;
        }
        instance.on("load", () => {
          setStyled(true);
          /* The lazy map can be constructed before its panel has reached its
             final width. Fit only after two layout frames, while the real map is
             still hidden behind the loading state, so resize cannot preserve a
             camera calculated for the smaller construction box. */
          layoutFrame = window.requestAnimationFrame(() => {
            fitFrame = window.requestAnimationFrame(() => {
              if (cancelled) return;
              instance.resize();
              instance.once("idle", () => {
                if (cancelled) return;
                onReady?.();
              });
              countFit(container.current);
              // The map's own width decides, not the window's: beside the steps it is narrow.
              instance.fitBounds(initialBounds, {
                padding: fitPadding(
                  container.current?.clientWidth ?? 0,
                  covered.current?.() ?? null,
                ),
                duration: 0,
                maxZoom: 12.8,
              });
            });
          });
        });
        instance.addControl(new AttributionControl({ compact: true }), "top-right");
        instance.on("error", () => onUnavailable());
        map.current = instance;
        // One instance for the page's life: the steps beside it never replace or refit it.
        mapInstances += 1;
        container.current.dataset.mapInstance = String(mapInstances);
      } catch {
        // No WebGL. The caller draws the deterministic city instead.
        onUnavailable();
      }
    });

    return () => {
      cancelled = true;
      if (layoutFrame !== undefined) window.cancelAnimationFrame(layoutFrame);
      if (fitFrame !== undefined) window.cancelAnimationFrame(fitFrame);
      markers.current.forEach((marker) => marker.remove());
      markers.current = [];
      personaMarkers.current.forEach((marker) => marker.remove());
      personaMarkers.current = [];
      map.current?.remove();
      map.current = null;
    };
  }, [focusSignature, onReady, onUnavailable, resetArchive]);

  /* The frame is bounded independently of the evidence rail. ResizeObserver still
     covers viewport and breakpoint changes without coupling map height to content. */
  useEffect(() => {
    const node = container.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => map.current?.resize());
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  // Markers follow the snapshot, so a stalled order lights up from the same
  // derivation the gates read.
  useEffect(() => {
    const instance = map.current;
    if (!instance) return;
    markers.current.forEach((marker) => marker.remove());
    markers.current = [];
    if (!layers.pins) return;
    const personaPinIds = new Set(
      currentComplaints.current.flatMap((complaint) => {
        const person = personById(complaint.personId);
        const pin = person
          ? PINS.find((candidate) => candidate.label === person.neighborhood)
          : null;
        return pin ? [pin.id] : [];
      }),
    );
    for (const pin of currentPins.current) {
      if (personaPinIds.has(pin.id)) continue;
      const marker = new Marker({
        element: markerElement(pin, pin.stalled),
      })
        .setLngLat([pin.lng, pin.lat])
        .addTo(instance);
      markers.current.push(marker);
    }
  }, [complaintSignature, pinSignature, layers.pins, styled]);

  /* A complaint becomes a person on the same neighbourhood pin. The portrait,
     name and resolution state all come from the snapshot and people registry. */
  useEffect(() => {
    const instance = map.current;
    if (!instance) return;
    personaMarkers.current.forEach((marker) => marker.remove());
    personaMarkers.current = [];
    if (!layers.pins) return;

    for (const complaint of currentComplaints.current) {
      const person = personById(complaint.personId);
      const pin = person ? PINS.find((candidate) => candidate.label === person.neighborhood) : null;
      if (!person || !pin) continue;
      const labelSide = pin.lng > -73.945 ? "left" : "right";
      const element = personaElement(person, complaint, labelSide);
      element.setAttribute("aria-pressed", String(selectedPersonId === person.id));
      if (selectedPersonId === person.id) element.classList.add("is-selected");
      element.addEventListener("click", () => selectionCallback.current?.(person.id));
      const marker = new Marker({
        // The portrait ring is centered on the same coordinate as the customer pin.
        // Its label extends from that point with a visible connector.
        element,
        anchor: "center",
      })
        .setLngLat([pin.lng, pin.lat])
        .addTo(instance);
      personaMarkers.current.push(marker);
    }
    const place = () => placePersonaLabels(instance, personaMarkers.current, selectedPersonId);
    place();
    instance.on("moveend", place);
    instance.on("resize", place);
    return () => {
      instance.off("moveend", place);
      instance.off("resize", place);
    };
  }, [complaintSignature, layers.pins, styled, selectedPersonId]);

  /* The names under anything drawn over the canvas are filtered out, since the map cannot see a
     page element to avoid it: the customers, the controls, the credit and the story bar. So is any
     name the map frame's edge cuts. This effect is declared after the customers' so each move runs
     their label placement first. It reruns when the customers, the selection, the theme or the
     style change, on every camera move and resize, and when a covering element changes size (the
     story bar's note, an opened card). */
  useEffect(() => {
    const instance = map.current;
    const node = container.current;
    if (!instance || !node || !styled) return;
    const root = node.closest("[data-map-frame]") ?? node.parentElement ?? node;
    const coverElements = () => [
      ...personaMarkers.current.flatMap((marker) => [
        ...marker.getElement().querySelectorAll(".ae-persona-avatar, .ae-persona-copy"),
      ]),
      ...root.querySelectorAll(COVER_SELECTOR),
    ];
    return watchCovers({
      map: {
        getLayer: (id) => instance.getLayer(id),
        setFilter: (id, filter) => instance.setFilter(id, filter),
        on: (type, listener) => instance.on(type, listener),
        off: (type, listener) => instance.off(type, listener),
        project: ({ lng, lat }) => instance.project([lng, lat]),
      },
      layerId: NEIGHBORHOOD_LAYER,
      frame: () => node.getBoundingClientRect(),
      covers: () => coverElements().map((element) => element.getBoundingClientRect()),
      watched: [node, ...root.querySelectorAll(COVER_SELECTOR)],
      createObserver: (onResize) => new ResizeObserver(onResize),
    });
  }, [complaintSignature, selectedPersonId, layers.pins, styled, appearance]);

  /* Heat: the stalled orders, at the snapshot's own intensity. Updated in place
     rather than by adding and removing a layer, which would restart the paint on
     every tick of the replay. */
  useEffect(() => {
    const instance = map.current;
    if (!instance || !styled) return;
    const source = instance.getSource<GeoJSONSource>(HEAT_SOURCE);
    if (!source) return;
    source.setData({
      type: "FeatureCollection",
      features: pins
        .filter((pin) => pin.stalled)
        .map((pin) => ({
          type: "Feature" as const,
          properties: {},
          geometry: { type: "Point" as const, coordinates: [pin.lng, pin.lat] },
        })),
    });
    instance.setPaintProperty(
      HEAT_LAYER,
      "heatmap-opacity",
      layers.heat && heatVisible ? Math.min(0.8, heat * 0.9) : 0,
    );
  }, [pins, heat, layers.heat, styled, heatVisible]);

  /* A customer's card opens over the map's bottom. The camera keeps every customer in view and
     fits them above the card, so no portrait sits behind it and each stays clickable. Opening
     or closing a card is not a new fit for the step, so it is not counted. */
  const shownSelection = useRef(selectedPersonId);
  useEffect(() => {
    if (shownSelection.current === selectedPersonId) return;
    shownSelection.current = selectedPersonId;
    if (!styled || !bounds.current) return;
    map.current?.fitBounds(bounds.current, {
      padding: fitPadding(
        container.current?.clientWidth ?? 0,
        covered.current?.() ?? null,
        container.current?.clientHeight ?? Infinity,
        selectedPersonId ? LABEL_CLEARANCE : 0,
      ),
      duration: 0,
      maxZoom: 12.8,
    });
  }, [selectedPersonId, styled]);

  useEffect(() => {
    const instance = map.current;
    if (instance && styled) recolor(instance, appearance);
  }, [appearance, styled]);

  const refocus = () => {
    selectionCallback.current?.(null);
    if (bounds.current) countFit(container.current);
    if (bounds.current)
      map.current?.fitBounds(bounds.current, {
        padding: fitPadding(container.current?.clientWidth ?? 0, covered.current?.() ?? null),
        duration: 0,
        maxZoom: 12.8,
      });
  };

  return (
    <div className={cn("absolute inset-0", className)}>
      <div
        ref={container}
        className="size-full"
        role="region"
        aria-label="Interactive map of NYC incident locations"
      />
      {styled ? (
        <div
          data-map-cover
          className="absolute left-3 top-12 flex flex-col items-start gap-2 @lg:top-3 @lg:flex-row"
        >
          <div
            className="flex flex-col overflow-hidden rounded-sm border border-line-strong bg-raised shadow-card @lg:flex-row"
            role="group"
            aria-label="Map camera"
          >
            <button
              type="button"
              aria-label="Zoom in"
              onClick={() => {
                const instance = map.current;
                if (instance) instance.jumpTo({ zoom: instance.getZoom() + 1 });
              }}
              className="grid size-10 place-items-center text-ink-2 hover:bg-tile"
            >
              <Plus className="size-4" aria-hidden />
            </button>
            <button
              type="button"
              aria-label="Zoom out"
              onClick={() => {
                const instance = map.current;
                if (instance) instance.jumpTo({ zoom: instance.getZoom() - 1 });
              }}
              className="grid size-10 place-items-center border-y border-line text-ink-2 hover:bg-tile @lg:border-x @lg:border-y-0"
            >
              <Minus className="size-4" aria-hidden />
            </button>
            <button
              type="button"
              aria-label="Fit all affected customers"
              onClick={refocus}
              className="grid size-10 place-items-center text-ink-2 hover:bg-tile"
            >
              <LocateFixed className="size-4" aria-hidden />
            </button>
          </div>
          <button
            type="button"
            aria-pressed={heatVisible}
            onClick={() => setHeatVisible((value) => !value)}
            className="grid min-h-10 min-w-10 place-items-center rounded-pill border border-line-strong bg-raised text-xs font-medium text-ink-2 shadow-card hover:bg-tile @lg:px-3"
          >
            <Layers className="size-4 @lg:hidden" aria-hidden />
            <span className="sr-only @lg:not-sr-only">
              Impact overlay {heatVisible ? "on" : "off"}
            </span>
          </button>
        </div>
      ) : null}
    </div>
  );
}
