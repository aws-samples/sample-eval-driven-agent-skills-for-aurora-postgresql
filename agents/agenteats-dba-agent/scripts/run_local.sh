#!/usr/bin/env bash
# run_local.sh -- run the agent LOCALLY (mode 1) via uv, using parameters from an env file
# (environment.env by default; override with an explicit first positional arg).
#
# The agent makes real read-only AWS calls, so valid credentials for the target account are
# required (e.g. `aws configure sso`, environment variables, or an assumed role).
#
# Parameters come from environment.env (APG_* vars). Any extra args are passed straight through
# to the agent, so you can override a flag ad hoc.
#
# Usage:
#   ./scripts/run_local.sh                                  # interactive REPL
#   ./scripts/run_local.sh --prompt "why is CPU high?"      # seed + REPL
#   ./scripts/run_local.sh --prompt "..." --non-interactive # single-shot
#   ./scripts/run_local.sh --model-id us.anthropic.claude-sonnet-5  # override a param
#   ./scripts/run_local.sh myenv.env --prompt "..."         # use a different env file
#
# The optional FIRST positional arg is the env file to source (defaults to environment.env). It
# is only treated as an env file when it does NOT start with "-", so agent flags can still be
# passed first (e.g. `--prompt`). Remaining args are forwarded to the agent.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"

ENV_FILE="environment.env"
# Consume $1 as the env file only if present and not an option flag.
if [ "$#" -gt 0 ] && [ "${1#-}" = "$1" ]; then
  ENV_FILE="$1"
  shift
fi
case "$ENV_FILE" in /*) : ;; *) ENV_FILE="$HERE/$ENV_FILE" ;; esac
[ -f "$ENV_FILE" ] || { echo "ERROR: env file not found: $ENV_FILE" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"

echo "== apg_investigation_agent (local) =="
echo "  region=${APG_REGION} model=${APG_MODEL_ID}"
echo "  instance=${APG_DB_INSTANCE_ID} databases=${APG_DATABASES:-<all>}"
echo "  skills=${APG_SKILLS:-<none>}"
# Skills (APG_SKILLS, comma-separated) are resolved by load_skills() at startup: a FILE/DIR PATH
# is read straight from THIS workspace and inlined into the system prompt (no image involved
# locally, unlike AgentCore); a bare NAME is referenced as an agent-space skill. See
# the Dockerfile for how paths must be baked into the image for the deployed runtime.
echo

# The APG_* vars are already exported by environment.env, so the agent reads them directly.
# Extra CLI args ("$@") override any of them.
exec uv run apg-investigation-agent "$@"
