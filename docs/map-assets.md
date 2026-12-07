# AgentEats local map artifact

The `Local NYC` basemap. `agenteats-app/public/map` is the **complete** map-data
dependency of the required workshop path: with those files present, the Incident
Lab renders NYC with no network request to any map, tile, glyph, sprite, or style
service.

That directory is the single source of truth and the only copy in the repository.
A second copy under the retired Next.js dashboard was deleted with it; nothing
now needs to be kept in step. Update the artifact and this document together.

> **Licensing scope.** The repository is licensed MIT-0. `nyc.pmtiles` is built only from
> U.S. Census Bureau TIGER/Line files, which are works of the U.S. Government in the public
> domain, so it carries no licence conditions; the Census Bureau asks for a credit, which the
> map shows. The glyphs are SIL OFL 1.1. See
> [Licensing and attribution](#licensing-and-attribution) and the repository's
> `THIRD-PARTY-LICENSES.md`.

## Contents

Paths below are relative to `agenteats-app/public/map/`.

| File | Bytes | SHA-256 |
|---|---|---|
| `nyc.pmtiles` | 5,205,748 | `7312fb56026a22e41998b640d627eb8ee72f6958c3d30af01e0125161e8e7fbd` |
| `fonts/Noto Sans Italic/0-255.pbf` | 79,344 | `43edfca91c285ba1226f09d5e74d68e1473a088c517f02a5212ff6ccb10037dc` |
| `fonts/Noto Sans Italic/8192-8447.pbf` | 52,891 | `5dc4e6680116fef01be024e272859d130262613c7e634409a590e5d50ad124ae` |
| `fonts/Noto Sans Medium/0-255.pbf` | 77,628 | `ba2f0118dd024e3041b158e5f9eb49bc0a658019f53f458e9f5c0b8efcd79b91` |
| `fonts/Noto Sans Medium/8192-8447.pbf` | 65,101 | `cc38e4956207f0edba1aaf749b61e8f6f1678ef1ad443d32ee285b21d0eb67aa` |
| `fonts/Noto Sans Regular/0-255.pbf` | 76,044 | `62c6d49b15fa836eb6aa45e259c7ca6762f44b011b09e47776efbe4a6db1b397` |
| `fonts/Noto Sans Regular/8192-8447.pbf` | 64,220 | `8ea977a587352fe31b4159ffdbc9a40be79056f2472017c742ea1e4a931864b9` |

Total ~5 MB. `agenteats-app/src/lib/map/archive-contents.test.ts` reads the archive's header and
metadata (format, zoom range, bounds, layers, credit) and `src/lib/workshop/map.test.ts` guards
the offline path, so an accidental or silent artifact replacement fails CI rather than shipping.

**Treat this as a versioned workshop asset.** PMTiles is binary, so each
replacement adds another ~5 MB to git history permanently. Update it
deliberately: rerun `scripts/build-map-tiles.sh`, add a row in
[Revision history](#revision-history), and refreshed checksums in one commit.
Git LFS is deliberately **not** used: it would turn a self-contained map back
into an environment dependency, which is the problem this artifact solves.

## `nyc.pmtiles`

### Format and coverage

Read directly from the archive's 127-byte v3 header and its JSON metadata block:

| Property | Value |
|---|---|
| Format | PMTiles **spec version 3** |
| Tile type | **MVT (vector)** — light and dark are style definitions over this one archive |
| Tile compression | gzip |
| Directory compression | gzip |
| Clustered | yes |
| Zoom range | **z8–z14** |
| Bounds | `-74.22000, 40.54000` → `-73.82000, 40.89000` (WGS84) |
| Center | `-73.97095, 40.85537` @ z14 (as tippecanoe writes it; the app sets its own camera) |
| Addressed tiles | 599 (596 entries, 590 unique) |

Coverage is a New York City bounding box: all five boroughs plus Jersey City, Hoboken and
Newark's eastern edge, which is what makes the ambient metro traffic outside the incident zones
render as a working city. The bounding box touches twelve counties, and the archive draws land
for all of them: the five boroughs' counties (Bronx, Kings, New York, Queens, Richmond), Westchester,
and Bergen, Essex, Hudson, Middlesex, Passaic and Union in New Jersey.

**The labs' cameras.** Each lab's map shows its lead customer alone (Maya in the Lower East Side,
Omar in Bed-Stuy, Alex in Chelsea) and fits that one pin with `fitBounds(..., { maxZoom: 12.8 })`
in `nyc-basemap.tsx`, so all three labs have the same zoom. Read with `map.getZoom()` and
`map.getBounds()` on 7 December 2026, from the CI-style production build in headless Chromium:

| Window | Map size | Zoom | Midweek (Maya) | Friday (Omar) | Sunday (Alex) |
|---|---|---|---|---|---|
| 1920 x 1080 | 1064 x 429 | 12.8 | -74.036 to -73.931, 40.699 to 40.731 | -73.993 to -73.888, 40.668 to 40.700 | -74.050 to -73.945, 40.727 to 40.759 |
| 1440 x 960 | 660 x 275 to 289 | 12.0 | -74.044 to -73.931, 40.700 to 40.736 | -74.001 to -73.888, 40.668 to 40.706 | -74.058 to -73.945, 40.728 to 40.765 |
| 1024 x 1366 | 461 x 432 to 484 | 12.8 | -74.008 to -73.963, 40.696 to 40.728 | -73.965 to -73.919, 40.664 to 40.699 | -74.022 to -73.977, 40.723 to 40.759 |

Bounds are west to east, then south to north. The zoom is 12.8, the cap, whenever the map is about
400 px tall or more (also 1440 x 1100 and 1300, 2560 x 1440). Where the map is under about 290 px
tall (1440 x 960, 1280 x 800 and 1024 x 768, where it is 275, 275 and 258 px) the fit's padding,
100 px above and 180 px or more below, leaves no room, MapLibre keeps the camera as constructed,
and the zoom stays at the constructed 12.0. No lab's default camera reaches z13, so the archive's
z14 data is never overzoomed until a participant zooms in; the zoom control adds a whole level per
press. **There is no data above z14**: zooming past it softens the map rather than revealing
detail. A phone-width map was not measured.

`default_viewport` in `agenteats/scenarios/catalog.py` (zoom 14.15, 13.5 and 12.35) is not this
camera. The map never reads it: the catalog serves it to `/api/agenteats` clients and a backend
test only bounds it between 12 and 14.5, so it is a stale catalog fact, not a map claim.

### Vector layers

Five layers, from the archive's `vector_layers` metadata. The style (`nyc-basemap.tsx`) draws
all five, and `archive-contents.test.ts` fails if the archive holds a layer the style does not
draw or lacks one it does.

| Layer | Source | Properties | Zooms | Used by the AgentEats style |
|---|---|---|---|---|
| `earth` | county polygons | `kind` (`land`) | 8-14 | land fill |
| `water` | AREAWATER | `kind` (`ocean`, `bay`, `river`, `canal`, `lake`, `reservoir`, `water`) | 8-14: area of 0.5 km2 or more from z8, 0.02 km2 or more from z11, the rest from z13 | water fill |
| `landuse` | AREALM | `kind` (`park`, `national_park`, `forest`, `cemetery`) | 8-14 | parks |
| `roads` | EDGES | `kind` (`highway`, `major_road`, `minor_road`, `other`, `path`), `name` | 8-14: highways from z8, secondary roads from z10, ramps and local streets from z12, service roads, alleys and paths from z13 | the road hierarchy |
| `places` | COUNTY, PLACE | `kind` (`borough`, `locality`), `name` | 8-14: boroughs from z8, municipalities from z10 | place labels |

How TIGER's codes become `kind`:

- Roads, from EDGES `MTFCC`: `S1100` (primary road) is `highway`; `S1200` (secondary road) and
  `S1630` (ramp) are `major_road`; `S1400` (local neighbourhood road) is `minor_road`; `S1500`
  (4WD trail), `S1640` (service drive) and `S1730` (alley) are `other`; `S1710` (walkway),
  `S1720` (stairway), `S1820` (bike path) and `S1830` (bridle path) are `path`. Private
  roads (`S1740`), internal roads (`S1750`) and parking lot roads (`S1780`) are left out, as
  are rail, boundaries and every other edge.
- Water, from AREAWATER `MTFCC`: `H2030` lake, `H2040` reservoir, `H2051` bay, `H2053` ocean,
  `H3010` river, `H3020` canal, anything else `water`.
- Parks, from AREALM `MTFCC`: `K2181` is `national_park`, `K2182` is `forest`, `K2582` is
  `cemetery`, and `K2180` and `K2183` to `K2189` are `park`.
- Places: a borough point is its county's internal point, named from the county (New York
  County is Manhattan, Kings is Brooklyn, Richmond is Staten Island; Bronx and Queens keep
  their names). A municipality point is the point on the polygon of an incorporated PLACE (`G4110`; census-designated
  places are left out), with the city of New York left out because the boroughs name it.

The county polygons are the land, and the water polygons are drawn over them, so the style paints
the background as water and everything outside a county reads as water.

**What this archive does not have.** TIGER/Line has no buildings and no neighbourhood names, and
no public-domain source for either was found, so the archive omits both rather than borrowing
from OpenStreetMap, Microsoft footprints, Overture or NYC Open Data. It also carries no points of
interest, wide-zoom land cover or administrative boundaries, which the style never drew. TIGER's
coastline file is not used: the county and water polygons already draw the shore. The archive
has no neighbourhood names, and the app draws a first-party label layer over it; see
[Neighbourhood labels](#neighbourhood-labels).

### Provenance

The archive is built by `agenteats-app/scripts/build-map-tiles.sh` from **TIGER/Line 2026**
(<https://www2.census.gov/geo/tiger/TIGER2026/>), the latest vintage, which is complete for
every layer used here. The script downloads each file, checks it against
`agenteats-app/scripts/map-tiles-sources.sha256`, and stops on a mismatch.

```bash
brew install tippecanoe gdal pmtiles          # versions below
cd agenteats-app
scripts/build-map-tiles.sh "$(mktemp -d)"
```

The build takes about a minute, writes `public/map/nyc.pmtiles`, and is repeatable: two runs
produced the same SHA-256. The archive's metadata records tippecanoe's command line with
relative paths only.

| Tool | Version |
|---|---|
| tippecanoe | v2.79.0 (Homebrew) |
| GDAL `ogr2ogr` | 3.13.3 (Homebrew) |
| `pmtiles` CLI (inspection only) | 1.31.2 (Homebrew) |
| Host | macOS 26.7.3, arm64 |

What the script does, in order: `ogr2ogr` reads each zipped shapefile through `/vsizip/`, runs
one SQLite-dialect query that picks the rows and computes `kind`, repairs invalid
geometry (`-makevalid`), clips to the bounding box (`-74.22 40.54 -73.82 40.89`) and writes
GeoJSON text sequences. TIGER coordinates are NAD83; they are relabelled WGS 84 and not
transformed, a shift of about one metre in New York and under a pixel at zoom 14, which keeps the
build identical whatever PROJ grids a machine has. A `sed` step stamps each feature with
tippecanoe's per-feature `minzoom` (the zooms in the layer table; a layer-level minimum is ignored
when several files share one layer). `tippecanoe` then tiles the five layers at z8 to z14 with
`--coalesce` (merging polygons that share a `kind`, so county and river seams disappear) and
`--drop-rate=1 --no-tile-size-limit --no-feature-limit` (so no point or feature is thinned
or dropped), and writes the `.pmtiles` file directly.

Source files, all from `https://www2.census.gov/geo/tiger/TIGER2026/<LAYER>/`, with SHA-256 as
downloaded on 4 December 2026 (the same list, with full URLs, is in
`scripts/map-tiles-sources.sha256`):

| File | SHA-256 |
|---|---|
| `tl_2026_34_arealm.zip` | `ddc275eee2629ace095ca5d91356aa94a538cb94b95f86af2525d79897d85b26` |
| `tl_2026_36_arealm.zip` | `8044cd5a1947cfd6e41b23e3542b5f258cfe6786e98f34fded4cca682e48a9bb` |
| `tl_2026_34003_areawater.zip` | `f3f5099d69bc1536bb04c3ce36e3fa3c15b2ac7b5a5ca848284a8c3045116d74` |
| `tl_2026_34013_areawater.zip` | `deb620f8a9f44167c28ee1aaf9ac993e02068350e19131f4c4226bb772ed7c37` |
| `tl_2026_34017_areawater.zip` | `69c177fbabc211c30c2b3b651c907c462ee2b3d06860bd7b08db2dddd70750fa` |
| `tl_2026_34023_areawater.zip` | `30e39078dab542c3ad3b16995d3b2baad1bc233b6734dab83ba5594bbfd5cd35` |
| `tl_2026_34031_areawater.zip` | `9e9bacbd849d2a661a3ffc074819613bff87df8e58671b177ffc1cbc62a35523` |
| `tl_2026_34039_areawater.zip` | `1e6f6f7e8131fa187a3a32648235e5e96d9c4fc6586820d4c6396e54a278c932` |
| `tl_2026_36005_areawater.zip` | `d6375e4facbe71264e70de48409915d020a9b22eaa8b9fbd13524ea559d0b062` |
| `tl_2026_36047_areawater.zip` | `1fb97e0894cac2971b0c5bca7df449bd6f6ab675192dd3d5fe9e4dd6b6df76c0` |
| `tl_2026_36061_areawater.zip` | `cafe96a35b107a6f3b029b941d3443d19720ae847cdb882af0d30d406384042a` |
| `tl_2026_36081_areawater.zip` | `2f880eec3c92cf1b6113843015ad8187ec9f14a96782cae20f0c1b5b8904fc8a` |
| `tl_2026_36085_areawater.zip` | `be2a4fcde490785ac8a65ad0a9c44fccfe8e0d7aba3ec0b98341918891e2f6cb` |
| `tl_2026_36119_areawater.zip` | `0c28b324884d10467d81203d5edec210748be4f220e1a787c5b74bf6fa4ed155` |
| `tl_2026_us_county.zip` | `b527c9ba7aeb8f17ef118f026eae5e5a938aa1d00b873bc32342d0dce59321c0` |
| `tl_2026_34003_edges.zip` | `7b4c740946a037462779000b87b4fe9a6193168cd8170af4d5d391d79c9a7c23` |
| `tl_2026_34013_edges.zip` | `b8671732f67c9b3819e041b150e6dc8f6e0e48330c76b75f2e5140a51b444491` |
| `tl_2026_34017_edges.zip` | `a271c45ffccaa14a2ff826812b8bf8bb937fa52d5ef16020478834b7aefd8af2` |
| `tl_2026_34023_edges.zip` | `0482074ae7ae0a45cf3d9d0342051dc6699b1ecc244a202db5310456b3ca3f16` |
| `tl_2026_34031_edges.zip` | `6b6a81425d42e29c6f434614a0a10eaaf11a4e743cceab29eae5abb7dde77977` |
| `tl_2026_34039_edges.zip` | `d889b42f7b2b78a52bd5f774aac0e0a984e31bbb8ba3cb8137e4dc3bbb96099a` |
| `tl_2026_36005_edges.zip` | `0565f8a15af8bfb2b893d2ddb11d86f6c44f68cf7aa3763db2c22ae8d904a933` |
| `tl_2026_36047_edges.zip` | `4891dc93987c8b0f197963ffdd52e1c51d9d7fc10dc33dfcc89a6859f72d207b` |
| `tl_2026_36061_edges.zip` | `2d2854ac43f558d9d05fc82ec236d6c7d2df1b53e521ad6accdcb60357364ead` |
| `tl_2026_36081_edges.zip` | `8397a2600762831e13b35cd5e8d385a08c7918bb28d69252cb9a8f7df46e5d15` |
| `tl_2026_36085_edges.zip` | `c2ff024bedaaba112fd8114f4fd45ab0418718708cb6f70b0e04bed91cfb616c` |
| `tl_2026_36119_edges.zip` | `5fe1e81bda44e491e677d9ef57ea2a5a1f1225dde8a7f02a17ed8719bc6c71ad` |
| `tl_2026_34_place.zip` | `03457086b4e4d957d2a445a56164dc256308845a6e0d4f84181238881b7e42ed` |
| `tl_2026_36_place.zip` | `4a78264f9d15d6b827ed48f18242074d35836873d63a0c05f18af85c28f8a564` |

`tl_2026_us_county.zip` is the national county file; the other 28 are the twelve counties' EDGES
and AREAWATER, and the AREALM and PLACE files of New York (`36`) and New Jersey (`34`).
TIGER's LINEARWATER (streams) is not downloaded: the archive has no layer for it.

The counties came from a query, not a list: the twelve counties whose polygons intersect the
bounding box (`ogr2ogr ... -sql "SELECT GEOID, NAME FROM tl_2026_us_county WHERE
ST_Intersects(geometry, BuildMbr(-74.22,40.54,-73.82,40.89,4269))"`).

## Neighbourhood labels

The archive names only the five boroughs and the surrounding municipalities, so the style draws a
second set of names over it: 34 New York neighbourhoods in
`agenteats-app/src/lib/map/neighborhoods.ts`, chosen for what the three labs' cameras show (above)
rather than for all five boroughs. They are first-party data, and nothing in them comes from
OpenStreetMap, Google, Wikipedia, NYC Open Data or any other map or dataset.

Method:

1. Each name is chosen by hand, together with two street names whose crossing anchors it (the `at`
   pair, spelled as the archive's `roads` layer spells them: `Essex St` and `Delancey St` for the
   Lower East Side).
2. The coordinates were computed from the archive: the crossing of those two roads was read from
   the z14 tiles of `nyc.pmtiles` (decoded by `src/lib/map/archive-roads.ts`) and rounded to 5
   decimals, about a metre. No generator script is tracked; `neighborhoods.test.ts` re-derives
   every point from the archive on each run, so the pasted numbers are checked. Where two roads
   cross more than once, the crossing nearest the author's own idea of the neighbourhood is kept.
3. The points were checked only against the archive's own road names and geometry and against the
   customer pins in `src/lib/workshop/nyc.ts`.

Names in the list: Manhattan has Lower East Side, East Village, Chinatown, SoHo, Tribeca,
Greenwich Village, West Village, Meatpacking District, Chelsea, Flatiron, Gramercy, Murray Hill,
Midtown, Hell's Kitchen, Financial District and Seaport. Brooklyn has Williamsburg, Greenpoint,
East Williamsburg, Bushwick, Bedford-Stuyvesant, Clinton Hill, Fort Greene, Downtown Brooklyn,
Brooklyn Heights, DUMBO, Cobble Hill, Carroll Gardens, Park Slope, Prospect Heights and Crown
Heights. Queens has Long Island City, Astoria and Sunnyside.

`src/lib/map/neighborhoods.test.ts` holds the data to that method. It fails when a name is
duplicated, is not plain ASCII or uses a character outside the glyph ranges the label font ships;
when a point lies outside the archive, is more than 100 m from either of its streets, or is more
than 2 m from where the archive's two roads cross (so a street the archive lacks, a drifted point
or a re-built archive that moved a road fails); and when the `neighborhood-labels` layer is not
inside `styleFor()`, after the heat layer, before `place-labels`, on the inline `neighborhoods`
source and coloured by the palette. Each of these was proven red by breaking it once.

The layer is one `symbol` layer in `styleFor()`, so `recolor()` repaints it on a light and dark
switch. It reuses the palette's Label and Halo colours, so no token was added, and draws in Noto
Sans Italic at 12 px with a lower opacity for the smaller districts (`rank` 2 and 3). It sits
before the borough and locality names, which win a collision with it. `rank` is only the priority
among the neighbourhoods (`symbol-sort-key`) and their opacity; the layer has no zoom limit, so
the map's own collision thins the names as it zooms out.

Everything drawn over the canvas is a page element, not a map symbol, so the map cannot avoid it.
The component measures each of them on screen (`covered-names.ts`) and filters out every name
whose box one overlaps: the lead customer's portrait and card, the zoom and locate buttons, the
Impact overlay chip, the credit, and on the week map the open story card and the story bar
(`data-map-cover`, `data-map-strip` and the attribution control). A name whose box crosses the map
frame's own edge counts as covered the same way, so no guide image shows a clipped word. It reruns
after each camera move and resize, when one of those elements changes size, and on a theme or
customer change. The filter is applied only once the style has loaded, and a run that covers
nothing clears what an earlier run hid. In Chelsea for Alex and the Lower East Side for Maya the
name would otherwise show half-covered beside the card.

## Glyphs

Three font stacks, two Unicode ranges each:

- `0-255` — Basic Latin and Latin-1 Supplement, which covers every label the
  style draws.
- `8192-8447` — General Punctuation and arrows, for the typographic characters
  in place names.

The style requests only `Noto Sans Regular`, `Noto Sans Medium`, and `Noto Sans Italic` (the
neighbourhood labels use Italic); a test (`neighborhoods.test.ts`) asserts no symbol layer in
`styleFor()` names a font stack outside that set, because an unshipped stack becomes a network
request and breaks the offline path.

A character outside the shipped ranges requests a file that does not exist. Probe, 7 December
2026, on a CI-style production build in headless Chromium: a temporary label "Midtown" followed
by three Polish letters (U+0141, U+00F3, U+017A) on the Italic stack, on the Superbowl lab, with
the app's own `error` handler on the map in place (it swaps in the SVG city). The server answered
`404` (`text/html`) for `Noto Sans Italic/256-511.pbf`, and Chromium logged one console warning
per character: "Unable to load glyph range 1, 256-511. Rendering codepoint U+0141 locally
instead". `data-map-state` stayed `ready` and the "The detailed map is unavailable" text never
appeared over 12 s, so no `error` event reached the app's handler: the failure is a warning and a
failed request, not a fallback. I did not read the map's `error` events directly, and I did not
inspect the pixels of the locally rendered characters. The probe name was removed again;
`neighborhoods.test.ts` keeps every shipped name inside the ranges.

Directory names contain spaces, which MapLibre percent-encodes in the
`{fontstack}` URL template. This works on the app's static path and is covered
by the required-path test.

## Licensing and attribution

### Map data: U.S. Government work, public domain

`nyc.pmtiles` is derived only from U.S. Census Bureau TIGER/Line files. The Census Bureau's
TIGER/Line files are works of the U.S. Government and are in the public domain; the Bureau
asks that its data be credited. The style sets `U.S. Census Bureau TIGER/Line` on the
source's `attribution`, so MapLibre's attribution control renders it, and the archive's own
metadata carries the same credit. No OpenStreetMap, Natural Earth or other third-party data is in
the archive, so no share-alike or attribution obligation attaches to the file. The neighbourhood
names the style draws over it are first-party (see [Neighbourhood labels](#neighbourhood-labels)),
placed from the archive's own roads, and carry no licence conditions either.

The glyphs and the renderer, below, keep their own licences; `THIRD-PARTY-LICENSES.md`
lists them.

### Glyphs — SIL OFL 1.1

The PBF glyph packs are derived from **Noto Sans**, licensed under the
[SIL Open Font License 1.1](https://openfontlicense.org/). Redistribution is
permitted with the license notice; the OFL Reserved Font Name clause applies to
modified versions, and these stacks keep the original names because they are
format conversions rather than design changes.

### Renderer

[MapLibre GL JS](https://github.com/maplibre/maplibre-gl-js) (BSD-3-Clause) is a
bundled frontend dependency, not a runtime remote import. It renders its own
attribution.

## Verification

```bash
# Archive contents and offline-path guards (CI).
cd agenteats-app && npm test

# Every checksum in the table above.
cd agenteats-app/public/map && shasum -a 256 nyc.pmtiles fonts/*/*.pbf

# HTTP range serving, against the built server the workshop actually uses (node-server).
curl -s -D- -o /dev/null -H 'Range: bytes=0-126' \
  http://127.0.0.1:3000/api/map-archive
```

Range serving is a **release gate**: PMTiles reads the archive through range
requests, so the response must be `206 Partial Content` with `Accept-Ranges:
bytes` and a correct `Content-Range: bytes 0-126/5205748`, and must **not**
carry a `Content-Encoding`. A proxy that transparently decompresses or buffers
the body breaks tile reads while leaving the page superficially working.

Observed on 4 December 2026 against `node .output/server/index.mjs` from the CI-style
build (the app's `/api/map-archive` route, which `archive.ts` uses when the static file does
not answer ranges):

```text
HTTP/1.1 206
accept-ranges: bytes
content-length: 127
content-range: bytes 0-126/5205748
```

The same request to the static `/map/nyc.pmtiles` on that server answers `200` with the whole
5,205,748 bytes. The app requests `/api/map-archive` (`ARCHIVE_URL`), and `archive.ts` probes the
host and reads the whole file if it ever answers a range with `200`.

Re-verify against the Workshop Studio deployment path, not only a local static
server, before an event.

## Revision history

| Date | Change | Archive SHA-256 |
|---|---|---|
| 2026-08-22 | Initial commit. OSM replication `2026-08-21T04:00:00Z`, Protomaps Basemap 4.15.2, planetiler 0.10.2. | `04910fd2…39999a` |
| 2026-09-05 | Moved here from `dashboard/docs/` when the retired dashboard and its duplicate copy of the archive were deleted. Artifact unchanged. | `04910fd2…39999a` |
| 2026-12-04 | Rebuilt from U.S. Census Bureau TIGER/Line 2026 with `scripts/build-map-tiles.sh`, tippecanoe v2.79.0 and GDAL 3.13.3, replacing the OpenStreetMap-derived archive. Public domain; drops buildings and neighbourhood names; 21.9 MB to 5.2 MB; style adapted (see Vector layers). | `7312fb56…7fbd` |
| 2026-12-07 | Archive unchanged. The style draws a first-party layer of 34 neighbourhood names over it (`neighborhoods.ts`, positions computed from the archive's TIGER roads and re-derived by a test); the camera section now states the measured zooms. | `7312fb56…7fbd` |
