#!/usr/bin/env bash
#
# Deploy the AgentCore stack (engine, gateway, executor target, policies) into the
# development account against the existing dev Aurora cluster, for the boundary proof.
# Requires: AWS credentials for the dev account, a dev IAM role name whose assumed-role
# sessions will call the Gateway, the executor and diagnostics assets built into the Studio
# bundle (see scripts/build-executor-asset.sh and build-diagnostics-asset.sh), and the DEV_*
# names the script asks for. It uploads both zips and passes both code pins; it refuses a
# parameter the Studio copy of the template does not declare, until a repin brings it.
#
# Every AWS call runs in the cluster's own region, taken from DEV_CLUSTER_ARN. The zip
# must match the Studio RELEASE_ASSETS.sha256 line for agentcore-executor.zip, and it is
# uploaded under a digest-named key so a changed handler always changes the Lambda code.
# The proof environment (region, Gateway URL, enforcement mode, asset digest) is written
# to DEV_PROOF_ENV for scripts/prove-policy-boundary.py to source.
set -euo pipefail

require() { # require NAME DESCRIPTION: the variable must be set and not empty
  if [[ -z ${!1:-} ]]; then
    echo "error: set $1 ($2)" >&2
    exit 1
  fi
}
require DEV_ASSETS_BUCKET "bucket, in the cluster region, that receives the Lambda assets"
require DEV_CLUSTER_ARN "dev Aurora cluster ARN"
require DEV_EXECUTOR_SECRET_ARN "secret created by scripts/provision-executor-login.py"
require DEV_CALLER_ROLE_NAME "IAM role name that scripts/prove-policy-boundary.py runs under"
require DEV_AGENT_ROLE_NAME "IAM role name of the AgentEats Agent's Runtime"
require DEV_READER_SECRET_ARN "the agenteats_live_reader login's secret"
require DEV_WRITER_INSTANCE_ID "writer DB instance identifier"
require DEV_READER_INSTANCE_ID "reader DB instance identifier"
require DEV_CLUSTER_IDENTIFIER "DB cluster identifier"
require DEV_PROXY_NAME "RDS Proxy name"
require DEV_WRITER_DBI_RESOURCE_ID "writer DbiResourceId, db-..."
require DEV_READER_DBI_RESOURCE_ID "reader DbiResourceId, db-..."
SOURCE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
STUDIO_REPO="build-eval-driven-skills-for-aurora-postgresql-operations"
STUDIO="${STUDIO:-$(cd "$SOURCE_ROOT/../$STUDIO_REPO" && pwd)}"
DEV_PROOF_ENV="${DEV_PROOF_ENV:-$SOURCE_ROOT/.local/executor-dev.env}"
STACK=agenteats-executor-dev
TEMPLATE="$STUDIO/assets/eval-skills-agentcore.yml"
MANIFEST="$STUDIO/RELEASE_ASSETS.sha256"

REGION="$(cut -d: -f4 <<<"$DEV_CLUSTER_ARN")"
if [[ -z $REGION ]]; then
  echo "error: DEV_CLUSTER_ARN=$DEV_CLUSTER_ARN names no region" >&2
  exit 1
fi

# asset_digest FILE: the file's hex SHA-256, refused unless the Studio manifest lists the same.
asset_digest() {
  local asset=$1 zip="$STUDIO/assets/$1" expected actual
  expected="$(awk -v asset="$asset" \
    '$2 == asset || $2 ~ ("/" asset "$") { print $1 }' "$MANIFEST")"
  actual="$(shasum -a 256 "$zip" | cut -d' ' -f1)"
  if [[ -z $expected || $expected != "$actual" ]]; then
    echo "error: $zip has SHA-256 $actual but $MANIFEST lists '${expected:-nothing}';" \
      "rebuild the asset or the manifest before deploying" >&2
    exit 1
  fi
  printf '%s\n' "$actual"
}
# code_sha256 HEX: the form Lambda reports as CodeSha256, the base64 of the digest. Python, not
# xxd, which some hosts and CI images lack.
code_sha256() {
  python3 -c 'import base64, sys; print(base64.b64encode(bytes.fromhex(sys.argv[1])).decode())' "$1"
}

ACTUAL="$(asset_digest agentcore-executor.zip)"
DIAGNOSTICS_ACTUAL="$(asset_digest agentcore-diagnostics.zip)"
ARCHIVE="agentcore-executor-${ACTUAL:0:8}.zip"
DIAGNOSTICS_ARCHIVE="agentcore-diagnostics-${DIAGNOSTICS_ACTUAL:0:8}.zip"

OVERRIDES=(
  WorkshopId=edev001
  PolicyEnforcementMode=ENFORCE
  ParticipantRoleName="$DEV_CALLER_ROLE_NAME"
  ClusterArn="$DEV_CLUSTER_ARN"
  ExecutorSecretArn="$DEV_EXECUTOR_SECRET_ARN"
  DatabaseName=workshop
  AssetsBucketName="$DEV_ASSETS_BUCKET"
  AssetsBucketPrefix=""
  ExecutorArchiveName="$ARCHIVE"
  ExecutorCodeSha256="$(code_sha256 "$ACTUAL")"
  DiagnosticsArchiveName="$DIAGNOSTICS_ARCHIVE"
  DiagnosticsCodeSha256="$(code_sha256 "$DIAGNOSTICS_ACTUAL")"
  AgentRoleName="$DEV_AGENT_ROLE_NAME"
  ReaderSecretArn="$DEV_READER_SECRET_ARN"
  WriterInstanceId="$DEV_WRITER_INSTANCE_ID"
  ReaderInstanceId="$DEV_READER_INSTANCE_ID"
  ClusterIdentifier="$DEV_CLUSTER_IDENTIFIER"
  ProxyName="$DEV_PROXY_NAME"
  WriterDbiResourceId="$DEV_WRITER_DBI_RESOURCE_ID"
  ReaderDbiResourceId="$DEV_READER_DBI_RESOURCE_ID"
)
# The Studio copy of the template changes only at a repin: refuse a parameter it does not declare.
for override in "${OVERRIDES[@]}"; do
  name="${override%%=*}"
  if ! grep -q "^  $name:" "$TEMPLATE"; then
    echo "error: $TEMPLATE does not declare $name; repin Studio to a source whose" \
      "template does (scripts/set-source-pins.py) before deploying" >&2
    exit 1
  fi
done

aws s3 cp --region "$REGION" "$STUDIO/assets/agentcore-executor.zip" "s3://$DEV_ASSETS_BUCKET/$ARCHIVE"
aws s3 cp --region "$REGION" "$STUDIO/assets/agentcore-diagnostics.zip" \
  "s3://$DEV_ASSETS_BUCKET/$DIAGNOSTICS_ARCHIVE"
aws cloudformation deploy \
  --region "$REGION" \
  --stack-name "$STACK" \
  --template-file "$TEMPLATE" \
  --capabilities CAPABILITY_NAMED_IAM \
  --parameter-overrides "${OVERRIDES[@]}"

stack_output() {
  local value
  value="$(aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
    --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text)"
  if [[ -z $value || $value == None ]]; then
    echo "error: stack $STACK has no $1 output" >&2
    return 1
  fi
  printf '%s\n' "$value"
}

OUTPUT_FILTER="Stacks[0].Outputs[?OutputKey=='GatewayUrl'||OutputKey=='GatewayArn'||"
OUTPUT_FILTER+="OutputKey=='ExecutorTargetName'||OutputKey=='ExecutorPolicyIds'||"
OUTPUT_FILTER+="OutputKey=='PolicyEnforcementMode'].[OutputKey,OutputValue]"
aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK" \
  --query "$OUTPUT_FILTER" --output table

GATEWAY_URL="$(stack_output GatewayUrl)"
POLICY_MODE="$(stack_output PolicyEnforcementMode)"
mkdir -p "$(dirname "$DEV_PROOF_ENV")"
{
  printf 'export AWS_REGION=%q\n' "$REGION"
  printf 'export AGENTEATS_GATEWAY_URL=%q\n' "$GATEWAY_URL"
  printf 'export AGENTEATS_POLICY_MODE=%q\n' "$POLICY_MODE"
  printf 'export EXECUTOR_ASSET_SHA256=%q\n' "$ACTUAL"
} >"$DEV_PROOF_ENV"
echo "Proof environment written to $DEV_PROOF_ENV; source it before prove-policy-boundary.py"
