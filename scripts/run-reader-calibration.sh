#!/usr/bin/env bash
# Run the reader-divergence calibration on the in-VPC scenario runner.
#
# Resolves the workshop credentials and hands them to the harness in the environment, which
# is the same division of labour PsycopgRunner uses: the tool measures, the caller
# authenticates. Nothing here writes a credential to disk.
#
# Intended to be invoked ON the scenario runner, via SSM Run Command or Session Manager. It
# needs direct psycopg access to both the writer and the reader endpoint, which the Data API
# cannot provide: the Data API is writer-only and has no reader routing.
#
#   run-reader-calibration.sh <mode> <trials> <id-offset>
#
# Modes, and what each one establishes:
#   idle                     baseline. The ceiling this measures is what any later
#                            threshold has to clear.
#   write_burst              steady commit-rate pressure from one session.
#   bulk_update_400k         one large dirty-page burst, then quiet.
#   sustained_update         continuous dirty-page pressure on a disposable relation.
#   sustained_tracker_update continuous status-transition churn on the tracker itself.
#   concurrent_bursts        four concurrent writers.
#   reader_pressure          eight concurrent readers. Read its numbers with the caveat in
#                            the module docstring: this mode slows the probe's own reads.
#
# The id offset spaces one run's probe rows from another's. Every run also clears rows above
# the generator's high-water mark on startup, so runs are independent either way.
set -euo pipefail

if [[ $# -lt 1 ]]; then
    echo "usage: $(basename "$0") <mode> [trials] [id-offset]" >&2
    exit 64
fi

ENV_FILE=${AGENTEATS_RUNNER_ENV:-/etc/agenteats-runner.env}
if [[ ! -r $ENV_FILE ]]; then
    echo "cannot read $ENV_FILE; run this on the scenario runner, or set" >&2
    echo "AGENTEATS_RUNNER_ENV to a file defining the endpoints and secret arn" >&2
    exit 78
fi

# shellcheck source=/dev/null
. "$ENV_FILE"

: "${AGENTEATS_WRITER_ENDPOINT:?not set in $ENV_FILE}"
: "${AGENTEATS_READER_ENDPOINT:?not set in $ENV_FILE}"
: "${AGENTEATS_DATABASE:?not set in $ENV_FILE}"
: "${AGENTEATS_SECRET_ARN:?not set in $ENV_FILE}"
: "${AGENTEATS_REGION:?not set in $ENV_FILE}"

# The env file names the secret by ARN, and an ARN carries its account. Refuse to
# drive write workloads with a credential from any account other than the one
# this runner is executing in, or than the one the operator said to expect.
secret_account=$(printf '%s' "$AGENTEATS_SECRET_ARN" | awk -F: '{print $5}')
if [[ ! $secret_account =~ ^[0-9]{12}$ ]]; then
    echo "AGENTEATS_SECRET_ARN in $ENV_FILE does not carry a 12-digit account id" >&2
    exit 78
fi
caller_account=$(aws sts get-caller-identity --region "$AGENTEATS_REGION" \
    --query Account --output text)
if [[ $caller_account != "$secret_account" ]]; then
    echo "refusing: this runner executes in account $caller_account but the secret" >&2
    echo "in $ENV_FILE belongs to account $secret_account" >&2
    exit 78
fi
if [[ -n ${EXPECTED_AWS_ACCOUNT_ID:-} && $EXPECTED_AWS_ACCOUNT_ID != "$caller_account" ]]; then
    echo "refusing: caller account $caller_account does not match" >&2
    echo "EXPECTED_AWS_ACCOUNT_ID $EXPECTED_AWS_ACCOUNT_ID" >&2
    exit 78
fi

secret=$(aws secretsmanager get-secret-value \
    --secret-id "$AGENTEATS_SECRET_ARN" \
    --region "$AGENTEATS_REGION" \
    --query SecretString --output text)
AGENTEATS_PGUSER=$(printf '%s' "$secret" | jq -r .username)
AGENTEATS_PGPASSWORD=$(printf '%s' "$secret" | jq -r .password)
export AGENTEATS_WRITER_ENDPOINT AGENTEATS_READER_ENDPOINT AGENTEATS_DATABASE
export AGENTEATS_PGUSER AGENTEATS_PGPASSWORD
unset secret

exec python3 -m aurora_pg_scenarios.agenteats.reader_calibration "$@"
