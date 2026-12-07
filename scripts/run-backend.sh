#!/usr/bin/env bash
#
# Start the workshop backend for the full local path.
#
# Loads .env, activates the local .venv if present, and launches the FastAPI
# service for live AgentEats storefront, evidence, skills, and readiness APIs.
# Scripted replay routes exist only when AGENTEATS_ENABLE_REPLAY is explicitly
# enabled for developer use.
#
# Usage:
#   scripts/run-backend.sh                 # http://localhost:8000
#
# Prerequisite: scripts/install.sh. Participant storefront and evidence APIs
# require a deployed cluster and .env. The skill catalog remains available
# without them; developer replay additionally requires AGENTEATS_ENABLE_REPLAY.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

# Load .env when present. Static skill metadata does not require one.
if [[ -f .env && -z "${AURORA_CLUSTER_ARN:-}" ]]; then
  echo ">> Loading .env"
  set -a; # shellcheck disable=SC1091
  source .env; set +a
fi

# Activate the repo's own .venv unless it's already the active one. We compare
# against $ROOT/.venv specifically (not just "is any VIRTUAL_ENV set"), so that a
# different venv/conda env already active in the caller's shell doesn't shadow the
# workshop install and leave the entry point off PATH.
if [[ -f "$ROOT/.venv/bin/activate" && "${VIRTUAL_ENV:-}" != "$ROOT/.venv" ]]; then
  # shellcheck disable=SC1091
  source "$ROOT/.venv/bin/activate"
fi

if ! command -v aurora-pg-workshop-backend >/dev/null 2>&1; then
  echo "error: aurora-pg-workshop-backend not found." >&2
  if [[ ! -d "$ROOT/.venv" ]]; then
    echo "       No .venv here — run scripts/install.sh first." >&2
  else
    echo "       A .venv exists but the entry point is missing; re-run scripts/install.sh," >&2
    echo "       or activate it directly: source \"$ROOT/.venv/bin/activate\"" >&2
  fi
  exit 1
fi

echo ">> Backend starting on http://${WORKSHOP_HOST:-127.0.0.1}:${WORKSHOP_PORT:-8000}"
echo "   local keyless mode is declared only after the entry point validates a loopback bind"
echo "   specialist_model=${WORKSHOP_AGENT_MODEL_ID:-global.anthropic.claude-opus-5}  region=${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
echo "   the backend's executor is structurally read-only; WORKSHOP_ALLOW_MUTATIONS gates only the standalone MCP server"
exec aurora-pg-workshop-backend
