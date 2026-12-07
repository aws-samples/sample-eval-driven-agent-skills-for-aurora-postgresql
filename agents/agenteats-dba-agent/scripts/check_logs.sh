#!/usr/bin/env bash
# check_logs.sh -- verify CloudWatch log delivery + read the latest logs for the deployed runtime.
#
# Read-only. Answers "are the runtime's logs actually flowing?" WITHOUT trusting the misleading
# `storedBytes` field (CloudWatch updates it on a delay, so a populated stream can still report
# storedBytes=0). This reads ACTUAL log events from both destinations the runtime uses:
#
#   1. Native runtime logs (container stdout/stderr: your agent's prose + tool trace, uvicorn):
#        /aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT      (streams: runtime-logs-*)
#   2. Vended log delivery (structured OTEL-style records) for APPLICATION_LOGS and USAGE_LOGS:
#        /aws/vendedlogs/bedrock-agentcore/<runtime-id>/application_logs
#        /aws/vendedlogs/bedrock-agentcore/<runtime-id>/usage_logs
#
# It also prints the delivery-source/-delivery status so you can confirm the pipeline exists.
#
# Notes on expectations:
#   * Logs only appear AFTER the runtime is invoked (run ./scripts/invoke_agentcore.sh first).
#   * USAGE_LOGS may stay empty until the runtime emits usage/billing (token) records.
#   * storedBytes=0 does NOT mean empty -- this script reads events to tell the truth.
#
# Usage:  ./scripts/check_logs.sh [env-file] [--since MINUTES] [--limit N]
#         (env-file defaults to environment.env; --since defaults to 60, --limit to 15)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"

# Pull optional flags out first so the remaining positional stays [env-file].
SINCE_MIN=60
LIMIT=15
ARGS=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --since) SINCE_MIN="${2:-60}"; shift 2 ;;
    --limit) LIMIT="${2:-15}"; shift 2 ;;
    *) ARGS+=("$1"); shift ;;
  esac
done
set -- "${ARGS[@]+"${ARGS[@]}"}"

# First positional arg is the env file to source (defaults to environment.env).
ENV_FILE="${1:-environment.env}"
case "$ENV_FILE" in /*) : ;; *) ENV_FILE="$HERE/$ENV_FILE" ;; esac
[ -f "$ENV_FILE" ] || { echo "ERROR: env file not found: $ENV_FILE" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
[ -f "$HERE/environment.deployed.env" ] && source "$HERE/environment.deployed.env"

command -v jq >/dev/null 2>&1 || { echo "ERROR: jq not found." >&2; exit 1; }

REGION="${APG_REGION:-us-west-2}"

# Resolve the runtime id (…:runtime/<ID>) from the ARN, or from the runtime name via the API.
RUNTIME_ID=""
if [ -n "${AGENT_RUNTIME_ARN:-}" ]; then
  RUNTIME_ID="${AGENT_RUNTIME_ARN##*/}"
else
  RUNTIME_ID="$(aws bedrock-agentcore-control list-agent-runtimes --region "$REGION" \
      --query "agentRuntimes[?agentRuntimeName=='${RUNTIME_NAME:-apg_investigation_agent}'].agentRuntimeId" \
      --output text 2>/dev/null | tr '\t' '\n' | grep -Ev '^(None)?$' | head -1 || true)"
fi
if [ -z "$RUNTIME_ID" ] || [ "$RUNTIME_ID" = "None" ]; then
  echo "ERROR: could not resolve the runtime id." >&2
  echo "       Set AGENT_RUNTIME_ARN in environment.deployed.env to your deployed runtime's ARN." >&2
  exit 1
fi

# START_MS: only events newer than this are shown (get-log-events uses epoch ms).
START_MS="$(( ( $(date +%s) - SINCE_MIN * 60 ) * 1000 ))"

echo "================================================================================"
echo "Log check for runtime: ${RUNTIME_ID}   (region ${REGION}, last ${SINCE_MIN}m)"
echo "================================================================================"

# ------------------------------------------------------------------------------------
# 1. Delivery pipeline status (does the APPLICATION_LOGS / USAGE_LOGS delivery exist?)
# ------------------------------------------------------------------------------------
echo
echo "== Vended log delivery pipeline =="
for lt in application_logs usage_logs; do
  src="${RUNTIME_ID}-${lt}-source"
  if aws logs get-delivery-source --region "$REGION" --name "$src" >/dev/null 2>&1; then
    ltype="$(aws logs get-delivery-source --region "$REGION" --name "$src" \
              --query 'deliverySource.logType' --output text 2>/dev/null || echo '?')"
    echo "  ${lt}: delivery source present (logType=${ltype})"
  else
    echo "  ${lt}: NO delivery source -- enable the runtime's log delivery where it was deployed."
  fi
done

# Traces (spans / X-Ray) status -- a SEPARATE pipeline from the log delivery above. If you saw
# "Traces delivery setup warning ... Access Denied for this Delivery Destination", check this.
echo
echo "== Traces / spans delivery (X-Ray) =="
TS_STATUS="$(aws xray get-trace-segment-destination --region "$REGION" \
    --query 'Status' --output text 2>/dev/null || echo 'UNKNOWN')"
TS_DEST="$(aws xray get-trace-segment-destination --region "$REGION" \
    --query 'Destination' --output text 2>/dev/null || echo '?')"
echo "  CloudWatch Transaction Search: Status=${TS_STATUS} Destination=${TS_DEST}"
if [ "$TS_STATUS" != "ACTIVE" ]; then
  echo "  -> Transaction Search is NOT active. Spans/traces will not be delivered until it is"
  echo "     enabled (CloudWatch console -> Application Signals (APM) -> Transaction search)."
fi
# The agent's own span destination is the 'spans' stream in its runtime log group.
if aws logs describe-log-streams --region "$REGION" \
    --log-group-name "/aws/bedrock-agentcore/runtimes/${RUNTIME_ID}-DEFAULT" \
    --log-stream-name-prefix spans --query 'logStreams[0].logStreamName' \
    --output text 2>/dev/null | grep -Evq '^(None)?$'; then
  echo "  spans stream present in /aws/bedrock-agentcore/runtimes/${RUNTIME_ID}-DEFAULT"
else
  echo "  no 'spans' stream yet (appears after traces are delivered; needs an invocation)."
fi

# ------------------------------------------------------------------------------------
# Helper: print up to $LIMIT recent events from a (group, stream) pair. Reads actual
# events -- never trusts storedBytes. Returns 0 if any event was printed, 1 otherwise.
# ------------------------------------------------------------------------------------
_tail_stream() {
  local group="$1" stream="$2"
  local events
  events="$(aws logs get-log-events --region "$REGION" \
      --log-group-name "$group" --log-stream-name "$stream" \
      --start-time "$START_MS" --limit "$LIMIT" --no-start-from-head \
      --query 'events[].message' --output text 2>/dev/null || true)"
  if [ -n "$events" ] && [ "$events" != "None" ]; then
    printf '%s\n' "$events" | sed 's/^/    /'
    return 0
  fi
  return 1
}

# Helper: read the newest N events across the newest streams of a log group. Prints events or a
# clear "no events" line. Never fails the script (read-only, best-effort).
_tail_group() {
  local group="$1" label="$2"
  echo
  echo "== ${label} =="
  echo "   ${group}"
  if ! aws logs describe-log-groups --region "$REGION" \
        --log-group-name-prefix "$group" \
        --query 'logGroups[0].logGroupName' --output text 2>/dev/null | grep -Evq '^(None)?$'; then
    echo "   (log group does not exist yet -- appears after the first invocation)"
    return 0
  fi
  # Newest streams first, by last event time.
  local streams
  streams="$(aws logs describe-log-streams --region "$REGION" \
      --log-group-name "$group" --order-by LastEventTime --descending \
      --max-items 5 --query 'logStreams[].logStreamName' --output text 2>/dev/null || true)"
  if [ -z "$streams" ] || [ "$streams" = "None" ]; then
    echo "   (no log streams yet -- invoke the agent, then re-check)"
    return 0
  fi
  local printed=0 s
  for s in $streams; do
    # Skip the AWS delivery-validation stream noise.
    case "$s" in *validate_log_delivery*) continue ;; esac
    if _tail_stream "$group" "$s"; then
      printed=1
      break
    fi
  done
  if [ "$printed" -eq 0 ]; then
    echo "   (no events in the last ${SINCE_MIN}m -- widen with --since, or invoke the agent)"
  fi
}

# ------------------------------------------------------------------------------------
# 2. Native runtime logs (human-readable: agent prose + tool trace + uvicorn).
# ------------------------------------------------------------------------------------
_tail_group "/aws/bedrock-agentcore/runtimes/${RUNTIME_ID}-DEFAULT" \
  "Native runtime logs (stdout/stderr)"

# ------------------------------------------------------------------------------------
# 3. Vended APPLICATION_LOGS and USAGE_LOGS (structured records).
# ------------------------------------------------------------------------------------
_tail_group "/aws/vendedlogs/bedrock-agentcore/${RUNTIME_ID}/application_logs" \
  "Vended APPLICATION_LOGS"
_tail_group "/aws/vendedlogs/bedrock-agentcore/${RUNTIME_ID}/usage_logs" \
  "Vended USAGE_LOGS (only populated once the runtime emits usage/token records)"

# ------------------------------------------------------------------------------------
# 4. AUDIT RECORDs -- the governance trail (insight -> action) the agent writes for each
#    turn that produced an AUDIT RECORD / CHANGE ORDER / APPROVAL REQUEST block. Emitted by
#    the audit_logger under the "AUDIT_RECORD" marker into the native runtime log group.
# ------------------------------------------------------------------------------------
echo
echo "================================================================================"
echo "AUDIT RECORDs (governance trail) in the last ${SINCE_MIN:-60}m"
echo "================================================================================"
if aws logs filter-log-events \
     --region "${REGION}" \
     --log-group-name "/aws/bedrock-agentcore/runtimes/${RUNTIME_ID}-DEFAULT" \
     --filter-pattern "AUDIT_RECORD" \
     --start-time "$(( ($(date +%s) - 60 * ${SINCE_MIN:-60}) * 1000 ))" \
     --query 'events[].message' --output text 2>/dev/null | sed 's/^/  /'; then
  :
fi
echo
echo "  Query these directly in CloudWatch Logs Insights:"
echo "    fields @timestamp, @message | filter @message like /AUDIT_RECORD/ | sort @timestamp desc"

echo
echo "================================================================================"
echo "Tips:"
echo "  * storedBytes=0 in the console can lag -- this script reads real events instead."
echo "  * Logs appear only AFTER an invocation: ./scripts/invoke_agentcore.sh ${1:-environment.env} \"...\""
echo "  * Widen the window with --since MINUTES (e.g. --since 240) or --limit N."
echo "  * Follow native logs live:"
echo "      aws logs tail /aws/bedrock-agentcore/runtimes/${RUNTIME_ID}-DEFAULT --region ${REGION} --follow"
echo "  * AUDIT RECORDs are tagged with the AUDIT_RECORD marker in the native runtime log group."
echo "================================================================================"
