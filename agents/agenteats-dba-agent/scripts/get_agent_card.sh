#!/usr/bin/env bash
# get_agent_card.sh -- fetch and VERIFY the deployed Agent Card using the real service API.
#
# IMPORTANT (fixes the previous attempt's bug): do NOT hand-construct the agent-card URL. Call
# the service:
#
#     aws bedrock-agentcore get-agent-card --agent-runtime-arn <arn> --runtime-session-id <uuid>
#
# and read the ACTUAL served card, including its authoritative `url` field. That `url` is what
# the DevOps Agent uses to reach the agent, and it is exactly what you paste into the remote-
# agent registration form. Constructing the URL by hand can silently disagree with what the
# runtime actually serves.
#
# This script prints:
#   1. the card's real `url` (from the service response) -- paste THIS into the DevOps form, and
#   2. the full card JSON (name, description, skills) for verification.
#
# Usage:  ./scripts/get_agent_card.sh [env-file]
#         (env-file defaults to environment.env)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"
# First positional arg is the env file to source (defaults to environment.env). Resolved relative
# to $HERE when a bare name/relative path is given.
ENV_FILE="${1:-environment.env}"
case "$ENV_FILE" in /*) : ;; *) ENV_FILE="$HERE/$ENV_FILE" ;; esac
[ -f "$ENV_FILE" ] || { echo "ERROR: env file not found: $ENV_FILE" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
[ -f "$HERE/environment.deployed.env" ] && source "$HERE/environment.deployed.env"

if [ -z "${AGENT_RUNTIME_ARN:-}" ]; then
  echo "ERROR: AGENT_RUNTIME_ARN is not set. Set it in environment.deployed.env to the" >&2
  echo "       Runtime ARN of the agent you deployed (for the workshop, its stack's output)." >&2
  exit 1
fi

SESSION_ID="$(uuidgen 2>/dev/null || python3 -c 'import uuid;print(uuid.uuid4())')"
CARD_FILE="$(mktemp)"
trap 'rm -f "$CARD_FILE"' EXIT

echo "Runtime ARN : ${AGENT_RUNTIME_ARN}"
echo "Region      : ${APG_REGION}"
echo "AWS service : ${AWS_SERVICE} (SigV4 signing service)"
echo
echo "== aws bedrock-agentcore get-agent-card (authoritative) =="
aws bedrock-agentcore get-agent-card \
  --region "${APG_REGION}" \
  --agent-runtime-arn "${AGENT_RUNTIME_ARN}" \
  --runtime-session-id "${SESSION_ID}" \
  > "$CARD_FILE"

# The response wraps the A2A card; the card object lives under .agentCard (fall back to the
# whole doc if the shape differs across CLI versions).
CARD="$(jq '.agentCard // .' "$CARD_FILE")"
CARD_URL="$(printf '%s' "$CARD" | jq -r '.url // empty')"

# The card's `url` is the A2A JSON-RPC *invocation* endpoint (POST), typically ending in
# `/invocations/`. It comes back from the CLI ALREADY PERCENT-ENCODED (the runtime ARN is encoded
# as arn%3Aaws%3A...%2F...). The DevOps Agent remote-agent form wants the AGENT CARD ENDPOINT, i.e.
# the well-known card document at `<url>/.well-known/agent-card.json`. What works is the ENCODED
# url straight from the CLI response with the well-known path appended -- we do NOT decode or
# rebuild it, so the encoding is preserved verbatim. Pasting the bare invocations URL instead
# makes the DevOps Agent GET it and get a 404 <UnknownOperationException/>.
CARD_ENDPOINT=""
if [ -n "$CARD_URL" ]; then
  _base="${CARD_URL%/}"                       # strip one trailing slash; keep the encoding as-is
  case "$_base" in
    */.well-known/agent-card.json) CARD_ENDPOINT="$_base" ;;   # already the well-known path
    *) CARD_ENDPOINT="${_base}/.well-known/agent-card.json" ;;
  esac
fi

echo
if [ -n "$CARD_ENDPOINT" ]; then
  echo "Agent card endpoint (paste THIS into the DevOps Agent remote-agent form's"
  echo "'Agent card endpoint / URL' field -- it is the ENCODED url from the CLI response with the"
  echo "well-known path appended):"
  echo "  ${CARD_ENDPOINT}"
  echo
  echo "  (For reference, the card's raw A2A JSON-RPC invocation url is: ${CARD_URL}"
  echo "   -- do NOT paste that bare url into the form; a GET on it returns 404 UnknownOperationException.)"
else
  echo "NOTE: the card did not contain a top-level 'url'. Full card below; append"
  echo "      '/.well-known/agent-card.json' to its 'url' (encoded, as returned) for the form."
fi

echo
echo "== Agent Card =="
printf '%s\n' "$CARD" | jq '{name, description, url, version, skills: (.skills // [] | map({id, name}))}'
