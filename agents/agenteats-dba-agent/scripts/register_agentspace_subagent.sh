#!/usr/bin/env bash
# register_agentspace_subagent.sh -- authorize the DevOps Agent agent space to invoke this
# runtime, and print the exact values for the remote-agent registration form (mode 3).
#
# The AWS DevOps Agent calls the remote agent over A2A signed with SigV4 using the agent space
# INVOKE role (aidevops.amazonaws.com trust; see create_agentspace_invoke_role.sh). That role
# must be an allowed principal on this runtime's resource-based policy. This script attaches
# that policy to the runtime and its DEFAULT endpoint, then prints the form values.
#
# put-resource-policy REPLACES the whole policy, so this writes a single Allow for the invoke
# role. If you already have a runtime resource policy, merge by hand instead.
#
# Prereq: AGENTSPACE_INVOKE_ROLE_ARN set in environment.env (from create_agentspace_invoke_role.sh),
#         AGENT_RUNTIME_ARN set (the deployed runtime's ARN).
#
# Usage:  ./scripts/register_agentspace_subagent.sh [env-file]
#         (env-file defaults to environment.env)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"
# First positional arg is the env file to source (defaults to environment.env). Resolved relative
# to $HERE when a bare name/relative path is given.
ENV_ARG="${1:-environment.env}"   # as the user typed it, for reprinting example commands
ENV_FILE="$ENV_ARG"
case "$ENV_FILE" in /*) : ;; *) ENV_FILE="$HERE/$ENV_FILE" ;; esac
[ -f "$ENV_FILE" ] || { echo "ERROR: env file not found: $ENV_FILE" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"
# The deployed runtime ARN is written by the matching deploy script. Default to
# environment.deployed.env (investigation agent); the apply agent's deploy script sets
# DEPLOYED_ENV_FILE=environment.apply.deployed.env before calling this, so the right ARN loads.
DEPLOYED_ENV_FILE="${DEPLOYED_ENV_FILE:-environment.deployed.env}"
case "$DEPLOYED_ENV_FILE" in /*) : ;; *) DEPLOYED_ENV_FILE="$HERE/$DEPLOYED_ENV_FILE" ;; esac
[ -f "$DEPLOYED_ENV_FILE" ] && source "$DEPLOYED_ENV_FILE"

if [ -z "${AGENT_RUNTIME_ARN:-}" ]; then
  echo "ERROR: AGENT_RUNTIME_ARN not set. Set AGENT_RUNTIME_ARN in environment.deployed.env to your deployed runtime's ARN." >&2; exit 1
fi
if [ -z "${AGENTSPACE_INVOKE_ROLE_ARN:-}" ]; then
  echo "ERROR: AGENTSPACE_INVOKE_ROLE_ARN is empty in environment.env." >&2
  echo "       Run ./scripts/create_agentspace_invoke_role.sh, set the ARN, and re-run." >&2
  exit 1
fi

RUNTIME_POLICY="$(mktemp)"; ENDPOINT_POLICY="$(mktemp)"
trap 'rm -f "$RUNTIME_POLICY" "$ENDPOINT_POLICY"' EXIT

jq -n --arg role "$AGENTSPACE_INVOKE_ROLE_ARN" --arg res "$AGENT_RUNTIME_ARN" \
  '{Version:"2012-10-17",Statement:[{Sid:"AllowAgentSpaceInvoke",Effect:"Allow",
    Principal:{AWS:$role},Action:"bedrock-agentcore:InvokeAgentRuntime",Resource:$res}]}' \
  > "$RUNTIME_POLICY"

echo "== put-resource-policy on runtime =="
echo "  runtime : ${AGENT_RUNTIME_ARN}"
echo "  allow   : ${AGENTSPACE_INVOKE_ROLE_ARN}"
# put-resource-policy REPLACES the whole policy, so re-running is safe and convergent (idempotent).
if aws bedrock-agentcore-control get-resource-policy \
     --region "${APG_REGION}" --resource-arn "${AGENT_RUNTIME_ARN}" >/dev/null 2>&1; then
  echo "  (a resource policy already exists on the runtime -- it will be REPLACED with the single"
  echo "   Allow for the invoke role; merge by hand if you maintain additional statements)"
fi
aws bedrock-agentcore-control put-resource-policy \
  --region "${APG_REGION}" \
  --resource-arn "${AGENT_RUNTIME_ARN}" \
  --policy "file://${RUNTIME_POLICY}"
echo "  runtime policy applied."

ENDPOINT_ARN="${AGENT_RUNTIME_ARN}/runtime-endpoint/DEFAULT"
jq -n --arg role "$AGENTSPACE_INVOKE_ROLE_ARN" --arg res "$ENDPOINT_ARN" \
  '{Version:"2012-10-17",Statement:[{Sid:"AllowAgentSpaceInvokeEndpoint",Effect:"Allow",
    Principal:{AWS:$role},Action:"bedrock-agentcore:InvokeAgentRuntime",Resource:$res}]}' \
  > "$ENDPOINT_POLICY"

echo
echo "== put-resource-policy on DEFAULT endpoint =="
echo "  endpoint: ${ENDPOINT_ARN}"
if aws bedrock-agentcore-control put-resource-policy \
     --region "${APG_REGION}" \
     --resource-arn "${ENDPOINT_ARN}" \
     --policy "file://${ENDPOINT_POLICY}" 2>/tmp/apg-endpoint-policy.err; then
  echo "  endpoint policy applied."
else
  echo "  ! endpoint policy not applied (may be unnecessary same-account, or ARN form differs):"
  sed 's/^/      /' /tmp/apg-endpoint-policy.err || true
fi

# Resolve the authoritative card URL for the form (via the service, not by hand).
SESSION_ID="$(uuidgen 2>/dev/null || python3 -c 'import uuid;print(uuid.uuid4())')"
CARD_URL="$(aws bedrock-agentcore get-agent-card --region "${APG_REGION}" \
  --agent-runtime-arn "${AGENT_RUNTIME_ARN}" --runtime-session-id "${SESSION_ID}" 2>/dev/null \
  | jq -r '(.agentCard // .).url // empty' || true)"

# The form needs the AGENT CARD ENDPOINT (the well-known card document), NOT the bare
# `/invocations/` JSON-RPC url (a GET on that returns 404 UnknownOperationException). Append the
# well-known path to the ENCODED url from the CLI, preserving its percent-encoding verbatim.
# Confirmed-working form (another agent):
#   https://bedrock-agentcore.us-west-2.amazonaws.com/runtimes/<encoded-arn>/invocations/.well-known/agent-card.json
CARD_ENDPOINT=""
if [ -n "$CARD_URL" ]; then
  _base="${CARD_URL%/}"
  case "$_base" in
    */.well-known/agent-card.json) CARD_ENDPOINT="$_base" ;;
    *) CARD_ENDPOINT="${_base}/.well-known/agent-card.json" ;;
  esac
fi

cat <<EOF

============================================================================
Now register the remote agent in the AWS DevOps Agent console.

  Agent space          : ${AGENTSPACE_NAME} (${AGENTSPACE_ID})
  Name                 : ${AGENT_NAME}
  Agent card endpoint  : ${CARD_ENDPOINT:-<run ./scripts/get_agent_card.sh to get it>}
  Authentication       : AWS IAM (SigV4)
  AWS service to sign   : ${AWS_SERVICE}
  AWS region           : ${APG_REGION}
  Configure IAM role   : ${AGENTSPACE_INVOKE_ROLE_ARN}

  NOTE: 'Agent card endpoint' is the WELL-KNOWN card URL (…/invocations/.well-known/agent-card.json),
        not the bare …/invocations/ url. 'Name' must be a spaceless identifier (e.g.
        apg_investigation_agent) -- the DevOps Agent rejects names with spaces.

Then ASSOCIATE the registered remote agent with the agent space to enable it.

** SAME-ACCOUNT WHITELISTING REQUIRED **
The AWS DevOps Agent gates same-account A2A remote agents. Your agent space and your runtime
are BOTH in account ${APG_ACCOUNT_ID}, so registration may fail with:
  "Account ${APG_ACCOUNT_ID} is not authorized. Only external accounts and exempted accounts
   are allowed at this time."
Your build is correct; this is an allowlisting gate. Request that account ${APG_ACCOUNT_ID} be
exempted for same-account A2A registration (provide agent space ${AGENTSPACE_ID}, region
${APG_REGION}, and the runtime ARN above), then re-register. See README_agentspace.md.
============================================================================
EOF

# ============================================================================
# SKILLS: what the DEPLOYED runtime already loads, and how to add more.
# ============================================================================
# The subagent inherits its skills from the AgentCore runtime it points at -- the agent space
# does not hold skills of its own. We read the LIVE runtime's APG_SKILLS (authoritative: what is
# actually running) and classify each entry the same way load_skills() does.
echo
echo "============================================================================"
echo "SKILLS active in the deployed runtime (inherited by this subagent)"
echo "============================================================================"
_DEPLOYED_SKILLS="$(aws bedrock-agentcore-control get-agent-runtime \
  --region "${APG_REGION}" \
  --agent-runtime-id "${AGENT_RUNTIME_ARN##*/}" \
  --query 'environmentVariables.APG_SKILLS' --output text 2>/dev/null || true)"

if [ -z "$_DEPLOYED_SKILLS" ] || [ "$_DEPLOYED_SKILLS" = "None" ]; then
  echo "  (none) -- the deployed runtime has no APG_SKILLS set. The agent runs with its base"
  echo "  system prompt only."
else
  echo "  APG_SKILLS (on the runtime) = ${_DEPLOYED_SKILLS}"
  echo "  Resolved at container startup by load_skills() and folded into the system prompt:"
  IFS=',' read -r -a _DS_ARR <<< "${_DEPLOYED_SKILLS}"
  for _sk in "${_DS_ARR[@]}"; do
    _sk="$(printf '%s' "$_sk" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
    [ -n "$_sk" ] || continue
    if printf '%s' "$_sk" | grep -Eq '/|\.md$'; then
      echo "    ✔ [file] ${_sk}"
      echo "             -> baked into the image, inlined from /app/${_sk} at startup"
    else
      echo "    ✔ [name] ${_sk}"
      echo "             -> agent-space skill reference (body supplied by the agent space)"
    fi
  done
fi

cat <<EOF

How to ADD more skills:

  A) A local skill FOLDER (baked into the image, always available to the agent):
     1. Put/keep the skill folder in the build context (e.g. skills/<name>/ with SKILL.md +
        optional references/ and assets/).
     2. Add it to APG_SKILLS in your env file (${ENV_ARG:-environment.env}), comma-separated,
        e.g.  export APG_SKILLS="skills/aurora_incident_rca,skills/<name>"
     3. Add a Dockerfile COPY for its folder and redeploy the runtime so it is baked in and
        picked up.
     The subagent keeps pointing at the same runtime ARN, so NO re-registration is needed.

  B) A skill managed in the DevOps Agent AGENT SPACE (add without rebuilding the image):
     1. Create/register the skill in the AWS DevOps Agent console for agent space
        "${AGENTSPACE_NAME}" (${AGENTSPACE_ID}) so it exists there by NAME.
     2. Add that NAME (no path) to APG_SKILLS in your env file, e.g.
          export APG_SKILLS="skills/aurora_incident_rca,my_agent_space_skill"
     3. Redeploy the runtime with the new APG_SKILLS value.
        (name entries need no image change; the agent references them and the agent space supplies
        the body at invocation time.)

  Verify what the runtime ended up with any time by re-running this script, or:
    aws bedrock-agentcore-control get-agent-runtime --region ${APG_REGION} \\
      --agent-runtime-id ${AGENT_RUNTIME_ARN##*/} --query 'environmentVariables.APG_SKILLS'
============================================================================
EOF
