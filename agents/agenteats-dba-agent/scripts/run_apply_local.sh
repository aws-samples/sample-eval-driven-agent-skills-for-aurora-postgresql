#!/usr/bin/env bash
# run_apply_local.sh -- run the APPLY agent LOCALLY via uv, using parameters from an env file
# (environment.apply.env by default; override with an explicit first positional arg).
#
# The apply agent behaves like run_local.sh for the investigation agent, but drives the governed
# change-applying agent (apg-apply-agent) instead. It makes real AWS calls: read-only describe_*
# for target resolution in every mode, and -- ONLY in --do-apply, ONLY behind the approval gate --
# a write via the RDS Data API. Valid credentials for the target account are required.
#
# Parameters come from environment.apply.env (APG_* vars). Any extra args are passed straight
# through to the agent, so you can override a flag ad hoc, e.g. select a mode.
#
# Usage:
#   ./scripts/run_apply_local.sh --prompt "<CHANGE RECORD ...>" --non-interactive
#   ./scripts/run_apply_local.sh --do-mitigation --prompt "<...>" --non-interactive
#   ./scripts/run_apply_local.sh --do-rollback   --prompt "<...>" --non-interactive
#   ./scripts/run_apply_local.sh --do-apply      --prompt "<... APPROVAL REQUEST ...>" --non-interactive
#   ./scripts/run_apply_local.sh myenv.env --do-apply --prompt "..."   # different env file
#
# The optional FIRST positional arg is the env file to source (defaults to environment.apply.env).
# It is only treated as an env file when it does NOT start with "-", so agent flags can still be
# passed first. Remaining args are forwarded to the agent.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"

ENV_FILE="environment.apply.env"
if [ "$#" -gt 0 ] && [ "${1#-}" = "$1" ]; then
  ENV_FILE="$1"
  shift
fi
case "$ENV_FILE" in /*) : ;; *) ENV_FILE="$HERE/$ENV_FILE" ;; esac
[ -f "$ENV_FILE" ] || { echo "ERROR: env file not found: $ENV_FILE" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"

echo "== apg_apply_agent (local) =="
echo "  region=${APG_REGION} model=${APG_MODEL_ID}"
echo "  default-db=${APG_DB_INSTANCE_ID:-<none>} databases=${APG_DATABASES:-<all>}"
echo "  skills=${APG_SKILLS:-<none>}"
echo "  mode(env APG_APPLY_MODE)=${APG_APPLY_MODE:-default}  (override with --do-mitigation/--do-rollback/--do-apply)"
# The apply agent REQUIRES a skill defining the CHANGE RECORD / ROLLBACK / APPROVAL REQUEST
# formats; if APG_SKILLS has none, the agent prints an error and stops (exit 2). Point APG_SKILLS
# at example_skills/aurora_remediation_approval_policy (or your own governance skill).
if [ -z "${APG_SKILLS:-}" ]; then
  echo "  WARNING: APG_SKILLS is empty. The apply agent needs a governance skill (CHANGE RECORD /"
  echo "           ROLLBACK / APPROVAL REQUEST formats) and will stop with an error otherwise."
fi
echo

# The APG_* vars are exported by the env file; the agent reads them directly. Extra CLI args
# ("$@") override any of them.
exec uv run apg-apply-agent "$@"
