#!/usr/bin/env bash
# Builds public/map/nyc.pmtiles from U.S. Census Bureau TIGER/Line 2026 (public domain).
#
#   scripts/build-map-tiles.sh <work-dir> [output.pmtiles]
#
# <work-dir> holds the downloads and intermediate files; keep it outside the repository.
# Needs curl, shasum, ogr2ogr (GDAL 3.x with SQLite dialect) and tippecanoe 2.x, which writes
# .pmtiles directly. The 29 source files, their URLs and SHA-256 sums are in
# scripts/map-tiles-sources.sha256; the build stops when a download does not match.
# docs/map-assets.md records the tool versions and the archive this script produced.
#
# Layers, as nyc-basemap.tsx reads them:
#   earth   county polygons                     kind=land
#   water   AREAWATER polygons                  kind=bay|ocean|river|canal|lake|reservoir|water
#   landuse AREALM parks and cemeteries         kind=park|national_park|forest|cemetery
#   roads   EDGES road centerlines              kind=highway|major_road|minor_road|other|path, name
#   places  borough and municipality points     kind=borough|locality, name
# TIGER/Line has no buildings and no neighbourhood names, so the archive has neither.
set -euo pipefail

W=-74.22 S=40.54 E=-73.82 N=40.89
PREFIX=tl_2026
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="${1:?usage: build-map-tiles.sh <work-dir> [output.pmtiles]}"
OUT="${2:-$HERE/../public/map/nyc.pmtiles}"
case "$OUT" in /*) ;; *) OUT="$PWD/$OUT" ;; esac
SOURCES="$HERE/map-tiles-sources.sha256"

for tool in curl shasum ogr2ogr tippecanoe; do
  command -v "$tool" >/dev/null || { echo "missing tool: $tool" >&2; exit 1; }
done

DL="$WORK/tiger"
GEO="$WORK/geojson"
mkdir -p "$DL" "$GEO"
rm -f "$GEO"/*.geojsons

echo "Downloading and verifying the TIGER/Line files"
while read -r sum url; do
  file="$DL/$(basename "$url")"
  [ -f "$file" ] || curl -sSfL --retry 3 -o "$file" "$url"
  echo "$sum  $file" | shasum -a 256 -c --quiet - ||
    { echo "checksum mismatch: $url" >&2; exit 1; }
done <"$SOURCES"

# emit <zip> <output> <minzoom> <select ... FROM {T} ...> : one SQLite-dialect query over a TIGER
# shapefile, clipped to the bounding box and appended to a GeoJSON text sequence whose features
# carry tippecanoe's per-feature "minzoom" (a layer-level minimum zoom is ignored when several
# files share one layer). TIGER is NAD83; the coordinates are relabelled WGS 84 rather than
# transformed, a shift of about 1 m in New York, under a pixel at zoom 14, which keeps the build
# the same on every machine whatever PROJ grids it has installed.
emit() {
  local zip="$1" out="$GEO/$2.geojsons" minzoom="$3" sql="$4" table part
  table="$(basename "$zip" .zip)"
  part="$(mktemp "$WORK/part.XXXXXX")"
  ogr2ogr -f GeoJSONSeq "$part" "/vsizip/$DL/$zip" -dialect SQLITE \
    -sql "${sql//\{T\}/\"$table\"}" -makevalid -clipsrc "$W" "$S" "$E" "$N" \
    -a_srs EPSG:4326 -lco COORDINATE_PRECISION=6
  sed "s/^{\"type\":\"Feature\",/{\"type\":\"Feature\",\"tippecanoe\":{\"minzoom\":$minzoom},/" \
    "$part" >>"$out"
  rm -f "$part"
}

# The counties are the ones the pinned list names, never whatever else sits in a reused work dir.
COUNTIES="$(sed -n "s|.*/${PREFIX}_\([0-9]*\)_edges\.zip\$|\1|p" "$SOURCES" | sort)"
STATES="34 36"
INBOX="ST_Intersects(geometry, BuildMbr($W,$S,$E,$N,4269))"

echo "Earth"
emit "${PREFIX}_us_county.zip" earth 8 \
  "SELECT 'land' AS kind, geometry FROM {T} WHERE $INBOX"

echo "Water"
WATER_KIND="CASE MTFCC WHEN 'H2030' THEN 'lake' WHEN 'H2040' THEN 'reservoir' WHEN 'H2051' THEN 'bay'
  WHEN 'H2053' THEN 'ocean' WHEN 'H3010' THEN 'river' WHEN 'H3020' THEN 'canal' ELSE 'water' END"
for c in $COUNTIES; do
  z="${PREFIX}_${c}_areawater.zip"
  emit "$z" water 8 "SELECT $WATER_KIND AS kind, geometry FROM {T} WHERE AWATER >= 500000"
  emit "$z" water 11 \
    "SELECT $WATER_KIND AS kind, geometry FROM {T} WHERE AWATER >= 20000 AND AWATER < 500000"
  emit "$z" water 13 "SELECT $WATER_KIND AS kind, geometry FROM {T} WHERE AWATER < 20000"
done

echo "Parks and cemeteries"
for s in $STATES; do
  emit "${PREFIX}_${s}_arealm.zip" landuse 8 "SELECT CASE
      WHEN MTFCC = 'K2582' THEN 'cemetery'
      WHEN MTFCC = 'K2181' THEN 'national_park'
      WHEN MTFCC = 'K2182' THEN 'forest'
      ELSE 'park' END AS kind, geometry FROM {T}
    WHERE MTFCC IN ('K2180','K2181','K2182','K2183','K2184','K2185','K2186','K2187','K2188',
      'K2189','K2582')"
done

echo "Roads"
for c in $COUNTIES; do
  z="${PREFIX}_${c}_edges.zip"
  road() { # road <kind> <minzoom> <MTFCC list>
    emit "$z" roads "$2" "SELECT '$1' AS kind, FULLNAME AS name, geometry FROM {T}
      WHERE MTFCC IN ($3)"
  }
  road highway 8 "'S1100'"
  road major_road 10 "'S1200'"
  road major_road 12 "'S1630'"
  road minor_road 12 "'S1400'"
  road other 13 "'S1500','S1640','S1730'"
  road path 13 "'S1710','S1720','S1820','S1830'"
done

echo "Places"
BOROUGHS="CASE GEOID WHEN '36005' THEN 'Bronx' WHEN '36047' THEN 'Brooklyn'
  WHEN '36061' THEN 'Manhattan' WHEN '36081' THEN 'Queens' WHEN '36085' THEN 'Staten Island' END"
emit "${PREFIX}_us_county.zip" places 8 "SELECT 'borough' AS kind, $BOROUGHS AS name,
  MakePoint(CAST(INTPTLON AS REAL), CAST(INTPTLAT AS REAL), 4269) AS geometry FROM {T}
  WHERE GEOID IN ('36005','36047','36061','36081','36085')"
for s in $STATES; do
  emit "${PREFIX}_${s}_place.zip" places 10 "SELECT 'locality' AS kind, NAME AS name,
    ST_PointOnSurface(geometry) AS geometry FROM {T}
    WHERE MTFCC = 'G4110' AND GEOID <> '3651000'
    AND ST_Intersects(ST_PointOnSurface(geometry), BuildMbr($W,$S,$E,$N,4269))"
done

echo "Tiling"
# Run inside the GeoJSON folder with relative names: tippecanoe records its command line in the
# archive's metadata, and absolute paths would put this machine's folders in a public file.
cd "$GEO"
tippecanoe --force --output nyc.pmtiles \
  --name "AgentEats NYC basemap" \
  --description "Vector tiles built from U.S. Census Bureau TIGER/Line 2026, a U.S. Government work in the public domain" \
  --attribution "U.S. Census Bureau TIGER/Line" \
  --minimum-zoom 8 --maximum-zoom 14 \
  --coalesce --drop-rate=1 --no-tile-size-limit --no-feature-limit --quiet \
  -L earth:earth.geojsons \
  -L water:water.geojsons \
  -L landuse:landuse.geojsons \
  -L roads:roads.geojsons \
  -L places:places.geojsons

mkdir -p "$(dirname "$OUT")"
mv nyc.pmtiles "$OUT"
shasum -a 256 "$OUT"
