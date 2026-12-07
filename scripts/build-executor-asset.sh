#!/usr/bin/env bash
#
# Build the executor Lambda asset: one file, fixed timestamp, no extra attributes,
# so the same source always produces the same SHA-256 for RELEASE_ASSETS.sha256.
set -euo pipefail
export TZ=UTC

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUTPUT="${1:?usage: build-executor-asset.sh <output.zip>}"
case $OUTPUT in
    /*) ;;
    *) OUTPUT="$PWD/$OUTPUT" ;;
esac
SOURCE="$ROOT/agents/agentcore-executor/handler.py"
test -f "$SOURCE" || { echo "error: $SOURCE not found" >&2; exit 1; }

STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
cp "$SOURCE" "$STAGE/handler.py"
touch -t 202601010000 "$STAGE/handler.py"
rm -f "$OUTPUT"
( cd "$STAGE" && zip -q -X -D "$OUTPUT" handler.py )
shasum -a 256 "$OUTPUT"
