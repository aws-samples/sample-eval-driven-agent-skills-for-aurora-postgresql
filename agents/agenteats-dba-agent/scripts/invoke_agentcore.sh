#!/usr/bin/env bash
# invoke_agentcore.sh -- invoke the deployed runtime directly over SigV4 (mode 2 test).
#
# Sends an A2A JSON-RPC `message/send` to the deployed runtime using your AWS (SigV4) identity
# -- the same wire path the DevOps Agent uses. Confirms the agent works before going through
# the agent space UI.
#
# Usage:  ./scripts/invoke_agentcore.sh [env-file] ["your question"] [--parse] [--apply|--no-apply]
#         (env-file defaults to environment.env; question has its own default)
#
#   --parse   Instead of printing the raw JSON-RPC response, parse it and print ONLY the agent's
#             text message (the A2A artifact / message text). Falls back to the raw JSON if no
#             text can be extracted. --parse may appear anywhere in the arguments.
#   --apply / --no-apply
#             Turn change-apply mode ON/OFF for THIS invocation only (per-request override of the
#             deployed APG_APPLY default) -- prepends a `[[change-apply: on|off]]` control
#             directive to the message. Lets you ask for a CHANGE RECORD + ROLLBACK on demand
#             without redeploying the runtime. May appear anywhere in the arguments.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"

# Pull the optional --parse / --apply / --no-apply flags out of the arguments first, so the
# remaining positionals stay [env-file] [question] regardless of where the flags were placed.
PARSE=0
APPLY_DIRECTIVE=""   # "" = no override (use the deployed default); else the directive line
ARGS=()
for a in "$@"; do
  case "$a" in
    --parse)    PARSE=1 ;;
    --apply)    APPLY_DIRECTIVE="[[change-apply: on]]" ;;
    --no-apply) APPLY_DIRECTIVE="[[change-apply: off]]" ;;
    *)          ARGS+=("$a") ;;
  esac
done
set -- "${ARGS[@]+"${ARGS[@]}"}"

# First positional arg is the env file to source (defaults to environment.env). Resolved relative
# to $HERE when a bare name/relative path is given.
ENV_FILE="${1:-environment.env}"
case "$ENV_FILE" in /*) : ;; *) ENV_FILE="$HERE/$ENV_FILE" ;; esac
[ -f "$ENV_FILE" ] || { echo "ERROR: env file not found: $ENV_FILE" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
[ -f "$HERE/environment.deployed.env" ] && source "$HERE/environment.deployed.env"

# Second positional arg is the question (env file is $1).
PROMPT="${2:-What is driving DB load over the last hour?}"

# Prepend the per-request change-apply directive (if --apply/--no-apply was given) so the runtime
# overrides its deployed APG_APPLY default for THIS turn only.
if [ -n "$APPLY_DIRECTIVE" ]; then
  PROMPT="${APPLY_DIRECTIVE}"$'\n'"${PROMPT}"
fi

if [ -z "${AGENT_RUNTIME_ARN:-}" ]; then
  echo "ERROR: AGENT_RUNTIME_ARN not set. Set AGENT_RUNTIME_ARN in environment.deployed.env to your deployed runtime's ARN." >&2
  exit 1
fi

SESSION_ID="$(uuidgen 2>/dev/null || python3 -c 'import uuid;print(uuid.uuid4())')"
PAYLOAD_FILE="$(mktemp)"; OUT_FILE="$(mktemp)"
trap 'rm -f "$PAYLOAD_FILE" "$OUT_FILE"' EXIT

# A2A JSON-RPC message/send envelope (the same shape the DevOps Agent sends). jq builds it so
# the prompt is safely JSON-escaped.
jq -n --arg mid "$SESSION_ID" --arg text "$PROMPT" \
  '{jsonrpc:"2.0",id:"invoke-001",method:"message/send",
    params:{message:{role:"user",kind:"message",messageId:$mid,
                     parts:[{kind:"text",text:$text}]}}}' > "$PAYLOAD_FILE"

echo "Invoking ${AGENT_RUNTIME_ARN}"
echo "  region=${APG_REGION} session=${SESSION_ID}"
echo "  prompt=\"${PROMPT}\""
echo

AWS_MAX_ATTEMPTS=1 aws bedrock-agentcore invoke-agent-runtime \
  --region "${APG_REGION}" \
  --agent-runtime-arn "${AGENT_RUNTIME_ARN}" \
  --runtime-session-id "${SESSION_ID}" \
  --content-type "application/json" \
  --accept "application/json" \
  --payload "fileb://${PAYLOAD_FILE}" \
  --cli-read-timeout 900 \
  "$OUT_FILE"

# jq filter that extracts the agent's FULL text from an A2A `message/send` response.
#
# The response may be a Message (result.parts[].text) or a Task. For a Task, AgentCore streams the
# answer and the FINAL ARTIFACT (result.artifacts[].parts[].text) can be a TRUNCATED TAIL of the
# stream -- it starts mid-answer and skips the beginning (the "header" the user sees missing). The
# COMPLETE answer is reconstructable from result.history: concatenate the agent-role message parts
# in order. So we compute three candidate texts and return the LONGEST, which is the most complete
# and always includes the header:
#   1) artifacts + top-level parts (the intended final answer, but may be truncated),
#   2) status.message parts,
#   3) the full agent-role history reconstruction (the entire streamed answer).
# Selecting on the presence of a non-empty `.text` (not `.kind == "text"`) also avoids dropping
# parts that omit `kind`.
A2A_TEXT_FILTER='
  ( .result // . ) as $r
  | ( [ ( $r.parts // [] )[]?, ( $r.artifacts // [] )[]?.parts[]? ]
      | map(.text // empty | select(. != "")) | join("\n") ) as $artifact
  | ( [ ( $r.status.message.parts // [] )[]? ]
      | map(.text // empty | select(. != "")) | join("\n") ) as $status
  | ( [ ( $r.history // [] )[]? | select(.role == "agent") | .parts[]? ]
      | map(.text // empty | select(. != "")) | join("") ) as $history
  | [ $artifact, $status, $history ]
  | max_by(length)
'

if [ "$PARSE" -eq 1 ]; then
  echo "== Agent message =="
  TEXT=""
  if jq -e . "$OUT_FILE" >/dev/null 2>&1; then
    TEXT="$(jq -r "$A2A_TEXT_FILTER" "$OUT_FILE" 2>/dev/null || true)"
  fi
  if [ -n "$TEXT" ]; then
    # The complete text (reconstructed from history) can be prefixed by the agent's streamed
    # tool-progress narration before the final structured answer, and the streamed chunks are
    # concatenated without separators -- so the "Root Cause" heading may sit MID-LINE. When the
    # answer clearly follows the governed OUTPUT CONTRACT (a "Root Cause" heading AND an AUDIT
    # RECORD are both present), trim everything before the LAST "Root Cause" heading so we print
    # the clean final answer from its true start -- without ever cutting into it. Otherwise print
    # the full text unchanged, so the beginning is never skipped. python3 does the trim reliably
    # (regex, mid-line safe); if anything goes wrong TEXT is left untouched.
    TEXT="$(printf '%s' "$TEXT" | python3 -c '
import re, sys
t = sys.stdin.read()
if re.search(r"Root Cause", t) and "AUDIT RECORD" in t:
    # last occurrence of a Root Cause heading: optional leading #/whitespace, then "Root Cause"
    ms = list(re.finditer(r"#{0,6}\s*Root Cause", t))
    if ms:
        t = t[ms[-1].start():]
sys.stdout.write(t)
' 2>/dev/null || printf '%s' "$TEXT")"
    printf '%s\n' "$TEXT"
  else
    echo "(could not extract agent text; raw response below)" >&2
    if jq . "$OUT_FILE" >/dev/null 2>&1; then jq . "$OUT_FILE"; else cat "$OUT_FILE"; echo; fi
  fi
else
  echo "== Response =="
  if jq . "$OUT_FILE" >/dev/null 2>&1; then jq . "$OUT_FILE"; else cat "$OUT_FILE"; echo; fi
fi
