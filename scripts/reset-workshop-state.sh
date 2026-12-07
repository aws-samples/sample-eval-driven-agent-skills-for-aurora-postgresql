#!/usr/bin/env bash
#
# Restore the three participant-authored skill artifacts.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
if [[ -n "${PYTHON:-}" ]]; then
  PYTHON_BIN="$PYTHON"
elif [[ -x "$ROOT/.venv/bin/python" ]]; then
  PYTHON_BIN="$ROOT/.venv/bin/python"
else
  PYTHON_BIN=python3
fi

command -v "$PYTHON_BIN" >/dev/null 2>&1 || {
  echo "error: Python interpreter not found: $PYTHON_BIN" >&2
  exit 1
}

"$PYTHON_BIN" "$ROOT/scripts/reset-participant-artifacts.py" --root "$ROOT"

echo "restored participant skill artifacts"
