#!/usr/bin/env bash
#
# Deploy (or update) the workshop's Aurora Serverless v2 cluster and write its
# outputs into a local .env the MCP server, scenarios, and evals all read.
#
# This helper is for the standalone Data API preview. The re:Invent Workshop
# Studio stack separately provisions Aurora PostgreSQL 18.6 and configures a
# private direct psycopg connection.
#
# Usage:
#   scripts/deploy-aurora.sh                       # deploy stack, then write .env
#   scripts/deploy-aurora.sh --no-deploy           # stack already exists; just write .env
#   STACK_NAME=my-stack REGION=us-east-1 scripts/deploy-aurora.sh
#
# Requires: awscli v2 with credentials for a DISPOSABLE workshop account.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT/scripts/aws-safety.sh"
STACK_NAME="${STACK_NAME:-aurora-workshop}"
EXPECTED_STACK_NAME="${EXPECTED_STACK_NAME:-}"
EXPECTED_ACCOUNT_ID="${EXPECTED_AWS_ACCOUNT_ID:-}"
REGION="${REGION:-${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}}"
# Aurora PostgreSQL engine version. This standalone preview retains the
# documented 13-17 Data API majors and calibrated 17.10 default. This guard does
# not establish support for newer releases. Empty = use the template default.
ENGINE_VERSION="${ENGINE_VERSION:-}"
TEMPLATE="$ROOT/templates/aurora-serverless-v2.yaml"
ENV_FILE="${ENV_FILE:-.env}"
DEPLOY=1

for arg in "$@"; do
  case "$arg" in
    --no-deploy) DEPLOY=0 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

command -v aws >/dev/null 2>&1 || { echo "error: aws CLI not found" >&2; exit 1; }
require_expected_value \
  "EXPECTED_STACK_NAME" "$EXPECTED_STACK_NAME" \
  "STACK_NAME" "$STACK_NAME" || exit 1
require_aws_account "$EXPECTED_ACCOUNT_ID" || exit 1

if [[ "$DEPLOY" -eq 1 ]]; then
  param_overrides=()
  if [[ -n "$ENGINE_VERSION" ]]; then
    param_overrides+=("EngineVersion=$ENGINE_VERSION")
    echo ">> Pinning EngineVersion=$ENGINE_VERSION"
  fi
  echo ">> Deploying stack '$STACK_NAME' in $REGION (this can take ~10-15 min the first time)..."
  aws cloudformation deploy \
    --stack-name "$STACK_NAME" \
    --template-file "$TEMPLATE" \
    --region "$REGION" \
    --no-fail-on-empty-changeset \
    --capabilities CAPABILITY_NAMED_IAM \
    ${param_overrides:+--parameter-overrides "${param_overrides[@]}"} \
    --tags Project=eval-driven-aurora-workshop
else
  echo ">> Skipping deploy; reading outputs from existing stack '$STACK_NAME'."
fi

echo ">> Reading stack outputs..."
# One describe-stacks call; pull each output by key.
outputs_json="$(aws cloudformation describe-stacks \
  --stack-name "$STACK_NAME" --region "$REGION" \
  --query 'Stacks[0].Outputs' --output json)"

get_output() {
  echo "$outputs_json" | python3 -c "
import json, sys
key = sys.argv[1]
data = json.load(sys.stdin) or []
for o in data:
    if o.get('OutputKey') == key:
        print(o.get('OutputValue', ''))
        break
" "$1"
}

CLUSTER_ARN="$(get_output ClusterArn)"
SECRET_ARN="$(get_output SecretArn)"
DATABASE="$(get_output DatabaseName)"
# Performance Insights identifiers. The DatabaseInsightsAdapter takes the
# DbiResourceId as the PI API Identifier, so reading it from the stack saves a
# DescribeDBInstances round trip at startup. Reader values are empty unless the
# stack was deployed with CreateReaderInstance=true.
WRITER_INSTANCE_ID="$(get_output WriterInstanceIdentifier)"
WRITER_DBI_RESOURCE_ID="$(get_output WriterDbiResourceId)"
READER_INSTANCE_ID="$(get_output ReaderInstanceIdentifier)"
READER_DBI_RESOURCE_ID="$(get_output ReaderDbiResourceId)"
READER_ENDPOINT="$(get_output ReaderEndpoint)"

if [[ -z "$CLUSTER_ARN" || -z "$SECRET_ARN" || -z "$DATABASE" ]]; then
  echo "error: could not read ClusterArn/SecretArn/DatabaseName from stack outputs." >&2
  echo "       Is the stack '$STACK_NAME' fully deployed in $REGION?" >&2
  exit 1
fi

echo ">> Writing $ENV_FILE ..."
# Preserve any non-Aurora lines already in the env file; replace the Aurora block.
tmp="$(mktemp)"
if [[ -f "$ENV_FILE" ]]; then
  grep -vE '^(AURORA_CLUSTER_ARN|AURORA_SECRET_ARN|AURORA_DATABASE|AURORA_SQL_BACKEND|AURORA_WRITER_INSTANCE_ID|AURORA_WRITER_DBI_RESOURCE_ID|AURORA_READER_INSTANCE_ID|AURORA_READER_DBI_RESOURCE_ID|PGHOST_READER|AWS_REGION)=' "$ENV_FILE" > "$tmp" || true
fi
{
  echo "AURORA_CLUSTER_ARN=$CLUSTER_ARN"
  echo "AURORA_SECRET_ARN=$SECRET_ARN"
  echo "AURORA_DATABASE=$DATABASE"
  echo "AURORA_SQL_BACKEND=data-api"
  echo "AURORA_WRITER_INSTANCE_ID=$WRITER_INSTANCE_ID"
  echo "AURORA_WRITER_DBI_RESOURCE_ID=$WRITER_DBI_RESOURCE_ID"
  echo "AURORA_READER_INSTANCE_ID=$READER_INSTANCE_ID"
  echo "AURORA_READER_DBI_RESOURCE_ID=$READER_DBI_RESOURCE_ID"
  echo "PGHOST_READER=$READER_ENDPOINT"
  echo "AWS_REGION=$REGION"
} >> "$tmp"
mv "$tmp" "$ENV_FILE"

# Enable pg_stat_statements once, over the Data API. Aurora PostgreSQL *preloads*
# the library (shared_preload_libraries), but the extension must still be created
# once per database before get_slow_queries or the AgentEats evidence plane can
# read the view. Doing it here means both standalone deploy and --no-deploy paths get a
# ready database. Idempotent and non-fatal: a warning, never a hard stop.
echo ">> Enabling pg_stat_statements (one-time, over the Data API) ..."
if aws rds-data execute-statement \
     --resource-arn "$CLUSTER_ARN" --secret-arn "$SECRET_ARN" --database "$DATABASE" \
     --region "$REGION" --sql "CREATE EXTENSION IF NOT EXISTS pg_stat_statements" \
     >/dev/null 2>&1; then
  echo "   ok."
else
  echo "   warning: could not create pg_stat_statements now (the cluster may still" >&2
  echo "            be finishing its first resume). get_slow_queries needs it; retry:" >&2
  echo "            aws rds-data execute-statement --resource-arn \"$CLUSTER_ARN\" \\" >&2
  echo "              --secret-arn \"$SECRET_ARN\" --database \"$DATABASE\" --region $REGION \\" >&2
  echo "              --sql 'CREATE EXTENSION IF NOT EXISTS pg_stat_statements'" >&2
fi

echo ""
echo ">> Done. $ENV_FILE now points at the workshop cluster over the RDS Data API."
echo "   Load it with:  set -a && source $ENV_FILE && set +a"
echo "   Sanity check:  aws rds-data execute-statement \\"
echo "                    --resource-arn \"$CLUSTER_ARN\" \\"
echo "                    --secret-arn \"$SECRET_ARN\" \\"
echo "                    --database \"$DATABASE\" --sql 'SELECT version()' --region $REGION"
