#!/usr/bin/env bash
#
# Start the AgentEats product UI (TanStack Start, agenteats-app/).
#
# The participant storefront and Incident Lab read the workshop backend. The
# default is the supported loopback backend; hosted builds provide their own
# server-only WORKSHOP_BACKEND_URL value. The browser always calls the
# authenticated same-origin relay.
#
# Usage:
#   scripts/run-agenteats.sh            # http://127.0.0.1:3000/

set -euo pipefail
export WORKSHOP_BACKEND_URL="${WORKSHOP_BACKEND_URL:-http://127.0.0.1:8000}"
export WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT="${WORKSHOP_ISOLATED_PARTICIPANT_DEPLOYMENT:-1}"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT/agenteats-app"

command -v node >/dev/null 2>&1 || { echo "error: node not found (Node.js 22+ required)." >&2; exit 1; }
command -v npm >/dev/null 2>&1 || { echo "error: npm not found (Node.js 22+ required)." >&2; exit 1; }

NODE_MAJOR="$(node -p "Number(process.versions.node.split('.')[0])")"
if (( NODE_MAJOR < 22 )); then
  echo "error: Node.js 22+ is required (found $(node --version))." >&2
  exit 1
fi

if [[ ! -d node_modules ]]; then
  echo ">> Installing agenteats-app dependencies (first run) ..."
  npm ci
fi

echo ">> AgentEats storefront: http://127.0.0.1:3000/"
echo ">> AgentEats Incident Lab: http://127.0.0.1:3000/lab"
echo ">> Live workshop backend: $WORKSHOP_BACKEND_URL (server-side relay)"
exec npm run dev
