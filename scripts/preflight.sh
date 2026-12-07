#!/usr/bin/env bash
#
# Preflight for the full local workshop path. Fails fast — with a specific fix —
# on the things that otherwise surface as confusing runtime errors later:
#
#   1. .env is loaded            (selected database backend + region present)
#   2. AWS credentials work      (sts get-caller-identity)
#   3. Aurora round-trips        (Data API or direct psycopg SELECT 1)
#   4. Bedrock model access      (a minimal converse to BOTH configured models)
#   5. Judge request contract    (one Answer Quality call + categorical parsing)
#   6. Database Insights / CW    (Performance Insights API + RDS metrics)
#   7. Hosted enrichments       (future AgentCore policy boundary, live CITY
#                                 basemap, and route service; opt in with
#                                 AGENTEATS_PREFLIGHT=1)
#
# Run it after deploy-aurora.sh has written .env:
#
#     ./scripts/preflight.sh
#
# The repo .env is loaded automatically. Conflicting ambient target variables
# fail closed; set PREFLIGHT_ALLOW_TARGET_OVERRIDE=1 only when deliberately
# validating a different complete target.
#
# Skip the (tiny, ~1-token) Bedrock calls with SKIP_BEDROCK_CHECK=1 if you only
# want to skip specialist and judge model checks.

set -uo pipefail

fail() { echo "FAIL: $*" >&2; exit 1; }
ok()   { echo "  ok: $*"; }

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VENV="${VENV:-$ROOT/.venv}"
WORKSHOP_PYTHON="${WORKSHOP_PYTHON:-$VENV/bin/python}"
PREFLIGHT_ENV_FILE="${PREFLIGHT_ENV_FILE:-$ROOT/.env}"
PREFLIGHT_ALLOW_TARGET_OVERRIDE="${PREFLIGHT_ALLOW_TARGET_OVERRIDE:-0}"
[[ "$PREFLIGHT_ALLOW_TARGET_OVERRIDE" == "0" || "$PREFLIGHT_ALLOW_TARGET_OVERRIDE" == "1" ]] \
  || fail "PREFLIGHT_ALLOW_TARGET_OVERRIDE must be 0 or 1."

# Snapshot inherited target variables before loading the provisioned contract.
# Values are retained only in shell variables and are never printed.
target_vars=(
  AWS_REGION AWS_DEFAULT_REGION AURORA_SQL_BACKEND
  AURORA_CLUSTER_ARN AURORA_SECRET_ARN AURORA_DATABASE
  PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGSSLMODE
)
ambient_target_vars=()
ambient_target_count=0
for target_var in "${target_vars[@]}"; do
  if [[ ${!target_var+x} ]]; then
    ambient_target_vars+=("$target_var")
    ((ambient_target_count += 1))
    printf -v "PREFLIGHT_AMBIENT_${target_var}" '%s' "${!target_var}"
  fi
done

env_defines() {
  local variable="$1"
  grep -Eq "^[[:space:]]*(export[[:space:]]+)?${variable}=" "$PREFLIGHT_ENV_FILE"
}

ambient_has() {
  local variable="$1"
  [[ " ${ambient_target_vars[*]-} " == *" $variable "* ]]
}

require_ambient_value() {
  local variable="$1"
  local ambient_name="PREFLIGHT_AMBIENT_${variable}"
  if ! ambient_has "$variable" || [[ -z "${!ambient_name:-}" ]]; then
    override_missing+=("$variable")
    ((override_missing_count += 1))
  fi
}

target_source="ambient environment (no repo .env)"
if [[ -f "$PREFLIGHT_ENV_FILE" ]]; then
  set -a
  # shellcheck disable=SC1090
  source "$PREFLIGHT_ENV_FILE" || fail "could not load '$PREFLIGHT_ENV_FILE'."
  set +a
  target_source="repo .env"

  conflicts=()
  conflict_count=0
  if [[ "$PREFLIGHT_ALLOW_TARGET_OVERRIDE" == "0" ]]; then
    for target_var in "${ambient_target_vars[@]-}"; do
      ambient_name="PREFLIGHT_AMBIENT_${target_var}"
      if env_defines "$target_var" && [[ "${!ambient_name}" != "${!target_var:-}" ]]; then
        conflicts+=("$target_var")
        ((conflict_count += 1))
      fi
    done
    if [[ " ${ambient_target_vars[*]-} " == *" AWS_DEFAULT_REGION "* ]] &&
       ! env_defines AWS_DEFAULT_REGION &&
       env_defines AWS_REGION &&
       [[ "${PREFLIGHT_AMBIENT_AWS_DEFAULT_REGION:-}" != "${AWS_REGION:-}" ]]; then
      conflicts+=("AWS_DEFAULT_REGION")
      ((conflict_count += 1))
    fi
    if (( conflict_count )); then
      fail "ambient target conflicts with repo .env for: ${conflicts[*]}. Unset those variables, or set PREFLIGHT_ALLOW_TARGET_OVERRIDE=1 for an intentional alternate target."
    fi
  elif (( ambient_target_count )); then
    override_missing=()
    override_missing_count=0
    require_ambient_value AURORA_SQL_BACKEND
    if ! ambient_has AWS_REGION && ! ambient_has AWS_DEFAULT_REGION; then
      override_missing+=("AWS_REGION or AWS_DEFAULT_REGION")
      ((override_missing_count += 1))
    fi
    case "${PREFLIGHT_AMBIENT_AURORA_SQL_BACKEND:-}" in
      data-api)
        for target_var in AURORA_CLUSTER_ARN AURORA_SECRET_ARN AURORA_DATABASE; do
          require_ambient_value "$target_var"
        done
        ;;
      psycopg)
        for target_var in PGHOST PGDATABASE PGUSER PGPASSWORD; do
          require_ambient_value "$target_var"
        done
        ;;
    esac
    if (( override_missing_count )); then
      fail "intentional ambient override is incomplete; define: ${override_missing[*]}."
    fi
    for target_var in "${ambient_target_vars[@]-}"; do
      ambient_name="PREFLIGHT_AMBIENT_${target_var}"
      printf -v "$target_var" '%s' "${!ambient_name}"
      export "$target_var"
    done
    if [[ " ${ambient_target_vars[*]-} " == *" AWS_DEFAULT_REGION "* &&
          " ${ambient_target_vars[*]-} " != *" AWS_REGION "* ]]; then
      unset AWS_REGION
    fi
    target_source="intentional ambient override"
  fi
fi

REGION="${AWS_REGION:-${AWS_DEFAULT_REGION:-us-east-1}}"
AGENT_MODEL="${WORKSHOP_AGENT_MODEL_ID:-global.anthropic.claude-opus-5}"
JUDGE_MODEL="${JUDGE_MODEL_ID:-global.anthropic.claude-sonnet-5}"
SQL_BACKEND="${AURORA_SQL_BACKEND:-}"
if [[ -z "$SQL_BACKEND" ]]; then
  SQL_BACKEND="$( [[ -n "${AURORA_CLUSTER_ARN:-}" ]] && echo data-api || echo psycopg )"
fi
[[ "$SQL_BACKEND" == "data-api" || "$SQL_BACKEND" == "psycopg" ]] \
  || fail "AURORA_SQL_BACKEND must be data-api or psycopg, got '$SQL_BACKEND'."

echo ">> 1/7  Environment target selection"
missing=()
missing_count=0
if [[ "$SQL_BACKEND" == "data-api" ]]; then
  # Direct libpq variables inherited from a developer shell must not influence
  # later subprocesses once the provisioned Data API contract has won.
  unset PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD PGSSLMODE
  required_vars=(AURORA_CLUSTER_ARN AURORA_SECRET_ARN AURORA_DATABASE)
else
  # Stale Data API variables must not redirect helpers that infer their
  # transport independently from AURORA_CLUSTER_ARN.
  unset AURORA_CLUSTER_ARN AURORA_SECRET_ARN AURORA_DATABASE
  required_vars=(PGHOST PGDATABASE PGUSER PGPASSWORD)
fi
for v in "${required_vars[@]}"; do
  if [[ -z "${!v:-}" ]]; then
    missing+=("$v")
    ((missing_count += 1))
  fi
done
if (( missing_count )); then
  fail "missing ${missing[*]} for AURORA_SQL_BACKEND=$SQL_BACKEND. Deploy Aurora or correct the selected target, then retry."
fi
if [[ "$SQL_BACKEND" == "data-api" ]]; then
  cluster_identity="${AURORA_CLUSTER_ARN##*:cluster:}"
  ok "target source=$target_source; backend=data-api; region=$REGION; cluster=$cluster_identity; database=$AURORA_DATABASE"
else
  ok "target source=$target_source; backend=psycopg; host=$PGHOST; port=${PGPORT:-5432}; database=$PGDATABASE; user=$PGUSER; sslmode=${PGSSLMODE:-prefer}"
fi

if [[ "${PREFLIGHT_ENV_ONLY:-0}" == "1" ]]; then
  echo ">> Environment-only target check passed; no AWS or database call was made."
  exit 0
fi

command -v aws >/dev/null 2>&1 || fail "aws CLI not found (awscli v2 required)."
[[ -x "$WORKSHOP_PYTHON" ]] \
  || fail "workshop Python not found at '$WORKSHOP_PYTHON'; run ./scripts/install.sh first."

echo ">> 2/7  AWS credentials"
caller="$(aws sts get-caller-identity --region "$REGION" --query 'Arn' --output text 2>&1)" \
  || fail "AWS credentials not usable: $caller"
ok "authenticated as $caller"

echo ">> 3/7  Aurora PostgreSQL round-trip ($SQL_BACKEND)"
if [[ "$SQL_BACKEND" == "data-api" ]]; then
  dataapi="$(aws rds-data execute-statement \
    --resource-arn "$AURORA_CLUSTER_ARN" \
    --secret-arn   "$AURORA_SECRET_ARN" \
    --database     "$AURORA_DATABASE" \
    --sql 'SELECT 1' --region "$REGION" 2>&1)" || fail "Data API call failed:
$dataapi
  - Is the cluster fully available?
  - Does the secret match the cluster, and is the Data API enabled on it?"
  ok "Data API executed 'SELECT 1' against $AURORA_DATABASE"
else
  psycopg_result="$("$WORKSHOP_PYTHON" - <<'PY'
import psycopg

with psycopg.connect(connect_timeout=5) as connection:
    with connection.cursor() as cursor:
        cursor.execute("SELECT current_database(), current_setting('server_version')")
        database, version = cursor.fetchone()
print(f"{database} on PostgreSQL {version}")
PY
  )" || fail "Direct PostgreSQL connection failed:
$psycopg_result
  - Is the Aurora writer available?
  - Does its security group allow PostgreSQL from this host?
  - Do PGHOST, PGDATABASE, PGUSER, PGPASSWORD, and PGSSLMODE match the provisioned cluster?"
  ok "psycopg connected to $psycopg_result"
fi

# BEGIN model wait budget
# A fresh account's first call starts the model's Marketplace subscription,
# and AWS documents up to two minutes before calls stop being refused. Bedrock
# can also answer ServiceUnavailableException or ThrottlingException for longer
# than that. Back off (15 s, 30 s, 45 s, then 60 s) for these errors, here and
# in step 5, out of one shared budget; give any other failure three short attempts.
# Each check (agent model, judge model, judge request) keeps at least
# MODEL_WAIT_MIN_EACH seconds, so an earlier check cannot starve a later one.
MODEL_WAIT_BUDGET=600
MODEL_WAIT_MIN_EACH=120
model_wait_deadline=$(( SECONDS + MODEL_WAIT_BUDGET ))
ensure_min_wait() {
  (( model_wait_deadline >= SECONDS + MODEL_WAIT_MIN_EACH )) \
    || model_wait_deadline=$(( SECONDS + MODEL_WAIT_MIN_EACH ))
}
# Sleep before the next attempt, shortened to the time left; return 1 once the
# budget is spent. The attempt after a shortened sleep is the last one.
wait_for_activation() {
  local what="$1" attempt="$2" pause=$(( $2 * 15 )) left=$(( model_wait_deadline - SECONDS ))
  (( left > 0 )) || return 1
  (( pause <= 60 )) || pause=60
  (( pause <= left )) || pause=$left
  echo "  waiting for $what (attempt $attempt, next check in ${pause}s," \
    "${left}s of wait budget left)"
  sleep "$pause"
}
# END model wait budget

echo ">> 4/7  Bedrock model access (region $REGION)"
if [[ "${SKIP_BEDROCK_CHECK:-}" == "1" ]]; then
  echo "  skipped (SKIP_BEDROCK_CHECK=1) — specialist and judge checks need these later."
else
  # Any other failure gets three short attempts; activation errors back off
  # inside wait_for_activation, out of the budget shared with step 5.
  check_model() {
    local role="$1" model="$2" out attempt
    ensure_min_wait
    for attempt in {1..60}; do
      if out="$(aws bedrock-runtime converse \
        --model-id "$model" \
        --messages '[{"role":"user","content":[{"text":"ping"}]}]' \
        --inference-config '{"maxTokens":1}' \
        --region "$REGION" 2>&1)"; then
        ok "$role model reachable: $model"
        return 0
      fi
      case "$out" in
        *aws-marketplace:*|*"AWS Marketplace subscription"*|*ThrottlingException*| \
        *ServiceUnavailableException*|*ModelNotReadyException*)
          wait_for_activation "$role model access" "$attempt" || break
          ;;
        *)
          (( attempt < 3 )) || break
          sleep $(( attempt * 5 ))
          ;;
      esac
    done
    fail "$role model '$model' not usable in $REGION after $attempt attempts:
$out
  - Verify the event role's model invocation and Bedrock-mediated Marketplace permissions.
  - Verify Workshop Studio entitlement for the pinned model in this region.
  - Keep the model pair fixed across comparison arms; do not silently substitute a model."
  }
  check_model agent "$AGENT_MODEL"
  check_model judge "$JUDGE_MODEL"
fi

echo ">> 5/7  Bedrock judge request contract"
if [[ "${SKIP_BEDROCK_CHECK:-}" == "1" ]]; then
  echo "  skipped (SKIP_BEDROCK_CHECK=1)"
else
  # The first tiny invocation can succeed while Marketplace activation is still
  # propagating. Keep the real judge contract as the gate and bound that wait.
  judge_ready=false
  ensure_min_wait
  for attempt in {1..60}; do
    if judge_out="$("$WORKSHOP_PYTHON" -m aurora_pg_evals probe-judge 2>&1)"; then
      judge_ready=true
      break
    fi
    case "$judge_out" in
      *aws-marketplace:*|*"AWS Marketplace subscription"*|*ThrottlingException*| \
      *ServiceUnavailableException*|*ModelNotReadyException*)
        wait_for_activation "judge readiness" "$attempt" || break
        ;;
      *) break ;;
    esac
  done
  [[ "$judge_ready" == true ]] || fail "Bedrock judge path failed:
$judge_out
  - Confirm evals[bedrock] is installed with ./scripts/install.sh.
  - Confirm JUDGE_MODEL_ID is reachable and accepts the current Converse request."
  ok "Bedrock judge returned a parseable categorical verdict: $judge_out"
fi

echo ">> 6/7  Database Insights (Performance Insights API) and CloudWatch"
# The safety-critical assertions read PostgreSQL directly, so a Performance
# Insights gap must not fail preflight — Database Insights enriches diagnosis and
# visualization, it does not decide whether a run passes. This step therefore
# warns rather than fails, and says exactly what will be degraded.
pi_identifier="${AURORA_WRITER_DBI_RESOURCE_ID:-}"
if [[ -z "$pi_identifier" ]]; then
  writer_id="${AURORA_WRITER_INSTANCE_ID:-}"
  if [[ -n "$writer_id" ]]; then
    pi_identifier="$(aws rds describe-db-instances \
      --db-instance-identifier "$writer_id" \
      --region "$REGION" \
      --query 'DBInstances[0].DbiResourceId' \
      --output text 2>/dev/null || true)"
  fi
fi

if [[ -z "$pi_identifier" || "$pi_identifier" == "None" ]]; then
  echo "  warning: no writer DbiResourceId available, so Database Insights panels" >&2
  echo "           will be empty. Set AURORA_WRITER_DBI_RESOURCE_ID (deploy-aurora.sh" >&2
  echo "           writes it) or AURORA_WRITER_INSTANCE_ID so it can be resolved." >&2
else
  ok "resolved Performance Insights identifier: $pi_identifier"
  pi_end="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  pi_start="$(date -u -v-10M +%Y-%m-%dT%H:%M:%SZ 2>/dev/null \
    || date -u -d '10 minutes ago' +%Y-%m-%dT%H:%M:%SZ)"
  if aws pi get-resource-metrics \
       --service-type RDS \
       --identifier "$pi_identifier" \
       --start-time "$pi_start" \
       --end-time "$pi_end" \
       --period-in-seconds 60 \
       --metric-queries '[{"Metric":"db.load.avg"}]' \
       --region "$REGION" >/dev/null 2>&1; then
    ok "Performance Insights returned db.load.avg"
  else
    echo "  warning: the Performance Insights API call failed. Confirm Performance" >&2
    echo "           Insights is enabled on the instance and that the caller has the" >&2
    echo "           pi:GetResourceMetrics permission. Direct PostgreSQL evidence is" >&2
    echo "           unaffected, so every safety assertion still works." >&2
  fi
fi

if aws cloudwatch list-metrics --namespace AWS/RDS --region "$REGION" >/dev/null 2>&1; then
  ok "CloudWatch AWS/RDS metrics are readable"
else
  echo "  warning: cloudwatch:ListMetrics on AWS/RDS failed; CPU, connection, and" >&2
  echo "           replica-lag trends will be missing from the SYSTEM surface." >&2
fi

# Step 7 checks optional hosted enrichments. The AgentEats product itself runs
# with deterministic local adapters and does not depend on these services.
agenteats_preflight() {
  echo ">> 7/7  Hosted AgentEats enrichments"
  # Neither is allowed to fail preflight. An absent policy engine means the Policy
  # receipt reports unevaluated rather than passing, and an absent map key means
  # CITY renders the offline provider. Both are degraded states the workshop is
  # designed to survive, so they warn and name exactly what is lost.
  POLICY_ENGINE_ID="${AGENTEATS_POLICY_ENGINE_ID:-}"
  GATEWAY_ARN="${AGENTEATS_GATEWAY_ARN:-}"
  if [[ -z "$POLICY_ENGINE_ID" ]]; then
    echo "  note: no AGENTEATS_POLICY_ENGINE_ID; the mock policy adapter is in use and" >&2
    echo "        the Policy receipt will report unevaluated, never PASS." >&2
  else
    if aws bedrock-agentcore-control get-policy-engine \
         --policy-engine-id "$POLICY_ENGINE_ID" --region "$REGION" >/dev/null 2>&1; then
      ok "AgentCore policy engine reachable: $POLICY_ENGINE_ID"
    else
      echo "  warning: policy engine '$POLICY_ENGINE_ID' is not reachable in $REGION." >&2
      echo "           Confirm the AgentCore stack deployed and this CLI supports" >&2
      echo "           'aws bedrock-agentcore-control'." >&2
    fi
    if [[ -n "$GATEWAY_ARN" ]]; then
      ok "AgentCore Gateway wired: ${GATEWAY_ARN##*/}"
      echo "        Tool-specific Cedar policies require a Gateway target of the same"
      echo "        name, so they are attached by the controlled-executor setup."
    else
      echo "  warning: policy engine present but AGENTEATS_GATEWAY_ARN is empty; the" >&2
      echo "           controlled executor has no Gateway to send mutations through." >&2
    fi
  fi

  MAP_PROVIDER="${AGENTEATS_MAP_PROVIDER:-mock}"
  if [[ "$MAP_PROVIDER" == "location" ]]; then
    if aws geo-maps get-tile --help >/dev/null 2>&1; then
      ok "CITY basemap provider is Amazon Location"
    else
      echo "  warning: AGENTEATS_MAP_PROVIDER=location but this CLI has no geo-maps" >&2
      echo "           support; CITY will fall back to the offline provider." >&2
    fi
  else
    echo "  note: AGENTEATS_MAP_PROVIDER=$MAP_PROVIDER — CITY renders the offline grid."
    echo "        Supported by design: the map is never an eval dependency."
  fi

  ROUTES_MODE="${AGENTEATS_ROUTES_MODE:-mock}"
  [[ "$ROUTES_MODE" == "mock" || "$ROUTES_MODE" == "live" ]] \
    || fail "AGENTEATS_ROUTES_MODE must be mock or live, got '$ROUTES_MODE'."
  if [[ "$ROUTES_MODE" == "live" ]]; then
    route_distance="$(aws geo-routes calculate-routes \
      --origin '[-73.9855,40.7536]' \
      --destination '[-73.9791,40.7592]' \
      --travel-mode Car \
      --leg-geometry-format Simple \
      --region "$REGION" \
      --query 'Routes[0].Summary.Distance' \
      --output text 2>&1)" || fail "Amazon Location route check failed:
$route_distance
  - Confirm geo-routes:CalculateRoutes is allowed for the workshop role.
  - Or set AGENTEATS_ROUTES_MODE=mock for deterministic checked-in routes."
    [[ "$route_distance" =~ ^[0-9]+([.][0-9]+)?$ ]] \
      || fail "Amazon Location returned an invalid route distance: '$route_distance'."
    ok "Amazon Location calculated the Midweek hero route (${route_distance} m)"
  else
    echo "  note: AGENTEATS_ROUTES_MODE=mock — hero deliveries use checked-in"
    echo "        Amazon Location route captures; replay remains fully offline."
  fi
}

if [[ "${AGENTEATS_PREFLIGHT:-0}" == "1" ]]; then
  agenteats_preflight
else
  echo "  skipped step 7/7 (optional hosted AgentEats enrichments)."
  echo "        Set AGENTEATS_PREFLIGHT=1 to check policy, map, and route services."
fi

echo ""
echo ">> Preflight passed. Start the workshop:"
echo "     ./scripts/run-backend.sh        # API on :8000 (executor mutations disabled by default)"
echo "     ./scripts/run-agenteats.sh      # storefront / and Incident Lab /lab on :3000"
