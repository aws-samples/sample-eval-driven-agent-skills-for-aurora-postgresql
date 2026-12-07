#!/usr/bin/env bash
# create_agentspace_invoke_role.sh -- create the IAM role the AWS DevOps Agent agent space
# assumes to invoke this remote agent over A2A (SigV4), from the examples/ JSON.
#
# Trust  : examples/iam_role_agentspace_trust.json  (Principal: aidevops.amazonaws.com)
# Perms  : examples/iam_role_agentspace_invoke.json (bedrock-agentcore InvokeAgentRuntime/
#          GetAgentCard on the runtimes in APG_REGION of APG_ACCOUNT_ID)
#
# This is the "Configure IAM role" you enter in the remote-agent registration form. It must
# also be authorized on the runtime's resource policy (register_agentspace_subagent.sh).
#
# If your identity lacks IAM write permissions (iam:CreateRole / iam:PutRolePolicy), this script
# does NOT hard-fail: it prints a step-by-step manual runbook with the exact policy JSON and CLI
# commands to copy/paste (see scripts/_iam_helpers.sh).
#
# Usage:  ./scripts/create_agentspace_invoke_role.sh [env-file] [role-name]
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
# shellcheck disable=SC1091
source "$HERE/scripts/_iam_helpers.sh"

# Second positional arg is the role name (env file is $1).
ROLE_NAME="${2:-${AGENTSPACE_INVOKE_ROLE_NAME:-apg-agentspace-invoke-role}}"
TRUST="examples/iam_role_agentspace_trust.json"
PERMS="examples/iam_role_agentspace_invoke.json"
POLICY_NAME="apg-agentspace-invoke-permissions"
DESC="Role the AWS DevOps Agent agent space assumes to invoke the apg_investigation_agent remote agent"

echo "== Create/update agent space invoke role: ${ROLE_NAME} =="
iam_ensure_role "$ROLE_NAME" "$TRUST" "$DESC" "$PERMS" "$POLICY_NAME"
iam_put_role_policy "$ROLE_NAME" "$POLICY_NAME" "$PERMS"

ARN="$(iam_role_arn "$ROLE_NAME")"
echo
echo "Agent space invoke role ARN (enter this in the remote-agent form's 'Configure IAM role'):"
echo "  ${ARN}"
echo
echo "Set it in your env file (${ENV_ARG}), then authorize it on the runtime:"
echo "  export AGENTSPACE_INVOKE_ROLE_ARN=\"${ARN}\""
echo "  ./scripts/register_agentspace_subagent.sh ${ENV_ARG}"
