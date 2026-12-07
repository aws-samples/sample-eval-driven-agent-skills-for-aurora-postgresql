#!/usr/bin/env bash
# setup.sh -- prerequisite checks + `uv sync` for the apg_investigation_agent.
#
# Installs the runtime deps and (via the `deploy` group) the `agentcore` CLI into .venv.
#
# Usage:  ./scripts/setup.sh [--check]
#   --check   only check prerequisites; do not run uv sync.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"

CHECK_ONLY=0
[ "${1:-}" = "--check" ] && CHECK_ONLY=1

echo "== Prerequisite checks =="
missing=0
for tool in uv aws jq; do
  if command -v "$tool" >/dev/null 2>&1; then
    echo "  ok   $tool -> $(command -v "$tool")"
  else
    echo "  MISS $tool (required)"; missing=1
  fi
done
# docker is only needed for a manual local image build; agentcore builds in the cloud.
if command -v docker >/dev/null 2>&1; then echo "  ok   docker (optional) -> $(command -v docker)"; else echo "  --   docker (optional; not required -- AgentCore builds in the cloud)"; fi

[ "$missing" -eq 1 ] && { echo "ERROR: install the missing required tools first." >&2; exit 1; }

if [ "$CHECK_ONLY" -eq 1 ]; then
  echo "Check-only: skipping uv sync."; exit 0
fi

echo
echo "== uv sync (runtime + deploy group) =="
uv sync --group deploy

echo
echo "== Verify the agent imports =="
uv run python -c "import environment; print('  import OK:', environment.__name__)"

echo
echo "Done. Next:"
echo "  Create your env file : cp environment.env mydb.env   # then edit for your database"
echo "  Local test           : ./scripts/run_local.sh mydb.env --prompt 'why is CPU high?'"
echo "  Deploy to AgentCore  : the workshop CloudFormation stack (see README.md)"
