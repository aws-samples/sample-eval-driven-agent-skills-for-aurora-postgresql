#!/usr/bin/env bash
#
# One-step install for the full local workshop path.
#
# Creates a local virtualenv (.venv) and installs all five Python packages
# editable, with the extras the live path needs (Data API and psycopg backends,
# the Bedrock judge, and the Strands agent). After this you only need a deployed
# cluster and a loaded .env — see scripts/deploy-aurora.sh and
# scripts/preflight.sh.
#
# Usage:
#   scripts/install.sh                 # create .venv (if needed) and install
#   VENV=/path/to/venv scripts/install.sh
#
# Idempotent: safe to re-run; it reuses an existing .venv and upgrades in place.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${VENV:-$ROOT/.venv}"
PYTHON="${PYTHON:-python3}"
CONSTRAINTS="$ROOT/constraints-reinvent-2026.txt"

command -v "$PYTHON" >/dev/null 2>&1 || { echo "error: $PYTHON not found" >&2; exit 1; }

# Require Python 3.13+ (every package sets requires-python >=3.13).
"$PYTHON" - <<'PY' || { echo "error: Python 3.13+ is required." >&2; exit 1; }
import sys
sys.exit(0 if sys.version_info >= (3, 13) else 1)
PY

if [[ ! -d "$VENV" ]]; then
  echo ">> Creating virtualenv at $VENV ..."
  "$PYTHON" -m venv "$VENV"
else
  echo ">> Reusing existing virtualenv at $VENV"
fi

# shellcheck disable=SC1091
source "$VENV/bin/activate"

echo ">> Installing the locked event pip ..."
python -m pip install --quiet --upgrade --constraint "$CONSTRAINTS" pip

echo ">> Installing the five workshop packages (editable, with live-path extras) ..."
# Run from the repo root so the relative -e paths in the requirements file resolve.
( cd "$ROOT" && python -m pip install -r requirements-workshop.txt )
python -m pip check

# Linux needs bubblewrap and user namespaces; setup must not silently omit isolation.
python "$ROOT/scripts/check-python-sandbox.py"

echo ""
echo ">> Done. Activate the venv in new shells with:  source $VENV/bin/activate"
echo "   Next:"
echo "     1. ./scripts/deploy-aurora.sh         # deploy Aurora + write .env"
echo "     2. ./scripts/preflight.sh             # verify creds, Aurora, Bedrock"
echo "     3. ./scripts/run-backend.sh           # start the API (mutations off by default)"
echo "     4. ./scripts/run-agenteats.sh         # storefront / and Incident Lab /lab"
