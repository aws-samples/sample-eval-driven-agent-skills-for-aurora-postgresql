#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
TEST_TMP="$(mktemp -d)"
trap 'rm -rf "$TEST_TMP"' EXIT

ENV_FILE="$TEST_TMP/workshop.env"
cat > "$ENV_FILE" <<'ENV'
AURORA_CLUSTER_ARN=arn:aws:rds:us-east-1:111122223333:cluster:contract-cluster
AURORA_SECRET_ARN=arn:aws:secretsmanager:us-east-1:111122223333:secret:contract-secret
AURORA_DATABASE=workshop
AURORA_SQL_BACKEND=data-api
AWS_REGION=us-east-1
ENV

run_preflight() {
  env -i \
    HOME="${HOME:-$TEST_TMP}" \
    PATH="$PATH" \
    PREFLIGHT_ENV_FILE="$ENV_FILE" \
    PREFLIGHT_ENV_ONLY=1 \
    "$@" \
    bash "$ROOT/scripts/preflight.sh"
}

# A clean process environment must still select the repository contract.
clean_environment_output="$(run_preflight)"
grep -Fq "target source=repo .env; backend=data-api; region=us-east-1; cluster=contract-cluster; database=workshop" \
  <<<"$clean_environment_output"

# Unrelated ambient libpq values cannot redirect a provisioned Data API preflight.
data_api_output="$(
  run_preflight \
    PGHOST=localhost \
    PGPORT=5432 \
    PGDATABASE=postgres \
    PGUSER="$(id -un)" \
    PGPASSWORD=local-only
)"
grep -Fq "backend=data-api; region=us-east-1; cluster=contract-cluster; database=workshop" \
  <<<"$data_api_output"
if grep -Fq "localhost" <<<"$data_api_output"; then
  echo "preflight leaked or selected the ambient PostgreSQL host" >&2
  exit 1
fi

# A conflicting explicit backend/region fails before any AWS or database call.
set +e
conflict_output="$(
  run_preflight \
    AWS_REGION=us-east-2 \
    AURORA_SQL_BACKEND=psycopg \
    PGHOST=localhost \
    PGDATABASE=postgres \
    PGUSER="$(id -un)" \
    PGPASSWORD=local-only 2>&1
)"
conflict_status=$?
set -e
[[ "$conflict_status" -ne 0 ]]
grep -Fq "ambient target conflicts with repo .env" <<<"$conflict_output"
grep -Fq "AWS_REGION" <<<"$conflict_output"
grep -Fq "AURORA_SQL_BACKEND" <<<"$conflict_output"
if grep -Fq "local-only" <<<"$conflict_output"; then
  echo "preflight conflict output leaked a password" >&2
  exit 1
fi

# The override flag cannot create a mixed target from one ambient value plus
# the remaining repository contract.
set +e
partial_override_output="$(
  run_preflight \
    PREFLIGHT_ALLOW_TARGET_OVERRIDE=1 \
    AURORA_SQL_BACKEND=psycopg \
    PGHOST=localhost 2>&1
)"
partial_override_status=$?
set -e
[[ "$partial_override_status" -ne 0 ]]
grep -Fq "intentional ambient override is incomplete" <<<"$partial_override_output"
grep -Fq "PGDATABASE" <<<"$partial_override_output"
grep -Fq "AWS_REGION or AWS_DEFAULT_REGION" <<<"$partial_override_output"

# Deliberate alternate-target validation requires the explicit override flag.
override_output="$(
  run_preflight \
    PREFLIGHT_ALLOW_TARGET_OVERRIDE=1 \
    AWS_REGION=us-east-2 \
    AURORA_SQL_BACKEND=psycopg \
    PGHOST=localhost \
    PGPORT=5433 \
    PGDATABASE=alternate \
    PGUSER=operator \
    PGPASSWORD=local-only \
    PGSSLMODE=require
)"
grep -Fq "target source=intentional ambient override; backend=psycopg; host=localhost; port=5433; database=alternate; user=operator; sslmode=require" \
  <<<"$override_output"
if grep -Fq "local-only" <<<"$override_output"; then
  echo "preflight target identity leaked a password" >&2
  exit 1
fi

echo "preflight environment contract: PASS"
