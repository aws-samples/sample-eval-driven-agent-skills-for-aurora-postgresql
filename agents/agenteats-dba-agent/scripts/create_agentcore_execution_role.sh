#!/usr/bin/env bash
# create_agentcore_execution_role.sh -- create the AgentCore Runtime EXECUTION role from the
# examples/ JSON policies, then print its ARN to paste into environment.env (EXECUTION_ROLE_ARN).
#
# This is the role the runtime assumes for BOTH the Bedrock model call and the read-only
# telemetry calls. A minimal role lacks the RDS/PI/CloudWatch/Data-API/Secrets + OTEL
# permissions this agent needs, so create it from examples/. The workshop's own Runtime gets its
# role from the CloudFormation stack instead.
#
# If your identity lacks IAM write permissions (iam:CreateRole / iam:PutRolePolicy), this script
# does NOT hard-fail: it prints a step-by-step manual runbook with the exact policy JSON and CLI
# commands to copy/paste (see scripts/_iam_helpers.sh).
#
# Usage:  ./scripts/create_agentcore_execution_role.sh [env-file] [role-name]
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
ROLE_NAME="${2:-apg-agentcore-execution-role}"
TRUST="examples/iam_role_agentcore_execution_trust.json"
PERMS="examples/iam_role_agentcore_execution_permissions.json"
POLICY_NAME="apg-agentcore-execution-permissions"
DESC="Execution role for the apg_investigation_agent AgentCore runtime"

echo "== Create/update execution role: ${ROLE_NAME} (region ${APG_REGION}) =="
iam_ensure_role "$ROLE_NAME" "$TRUST" "$DESC" "$PERMS" "$POLICY_NAME"
iam_put_role_policy "$ROLE_NAME" "$POLICY_NAME" "$PERMS"

ARN="$(iam_role_arn "$ROLE_NAME")"
echo
echo "Execution role ARN:"
echo "  ${ARN}"
echo
echo "Set it in your env file (${ENV_ARG}) for the Runtime you create:"
echo "  export EXECUTION_ROLE_ARN=\"${ARN}\""
