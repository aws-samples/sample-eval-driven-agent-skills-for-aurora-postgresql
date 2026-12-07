#!/usr/bin/env bash
# Build the experiment Runtime image from one committed revision with finch and run the same
# smoke checks as agents/agentcore-runtime/buildspec.yml.
#
# Default mode is local: no AWS call, no registry. With --push the script also checks the
# AWS account, tags the image for the experiment stack's repository, pushes it and prints
# the image's digest URI (the only line on stdout).
set -euo pipefail

usage() { echo "usage: MEE_SOURCE_REVISION=<40 hex> $0 [--push]" >&2; exit 2; }

PUSH=0
case "${1:-}" in
  "") ;;
  --push) PUSH=1 ;;
  *) usage ;;
esac
[[ $# -le 1 ]] || usage

: "${MEE_SOURCE_REVISION:?40-hex commit to build}"

ROOT="$(git rev-parse --show-toplevel)"
# shellcheck source=scripts/aws-safety.sh
source "$ROOT/scripts/aws-safety.sh"
[[ "$MEE_SOURCE_REVISION" =~ ^[0-9a-f]{40}$ ]] \
  || aws_safety_fail "MEE_SOURCE_REVISION must be 40 hex"
git -C "$ROOT" cat-file -e "${MEE_SOURCE_REVISION}^{commit}"

REGION=us-east-1
REPOSITORY_NAME=dat432-mee-runtime/dba-agent
LOCAL_IMAGE="dat432-mee-runtime:$MEE_SOURCE_REVISION"
NOGATEWAY=mee-runtime-nogateway
CHECK=mee-runtime-check
SMOKE_PORT=18080
TMP_ROOT="${TMPDIR:-/tmp}"
TMP_ROOT="${TMP_ROOT%/}"
WORK=""

cleanup() {
  finch rm -f "$NOGATEWAY" "$CHECK" >/dev/null 2>&1 || true
  if [[ -n "$WORK" && "$WORK" == "$TMP_ROOT"/mee-image-* ]]; then
    rm -rf -- "$WORK"
  fi
}
trap cleanup EXIT

container_field() { finch inspect -f "$2" "$1"; }

remove_stale_containers() {
  finch rm -f "$NOGATEWAY" "$CHECK" >/dev/null 2>&1 || true
}

assert_check_running() {
  if [[ "$(container_field "$CHECK" '{{.State.Running}}')" != true ]]; then
    finch logs "$CHECK" >&2 || true
    aws_safety_fail "$CHECK is not running, so port $SMOKE_PORT answered from another process"
  fi
}

check_no_gateway_exit() {
  finch run -d --name "$NOGATEWAY" "$LOCAL_IMAGE" >/dev/null
  local _
  for _ in $(seq 1 60); do
    [[ "$(container_field "$NOGATEWAY" '{{.State.Running}}')" == false ]] && break
    sleep 1
  done
  if [[ "$(container_field "$NOGATEWAY" '{{.State.Running}}')" != false ]]; then
    finch logs "$NOGATEWAY" >&2 || true
    aws_safety_fail "the image kept running for 60 s without a Gateway URL"
  fi
  local code
  code="$(container_field "$NOGATEWAY" '{{.State.ExitCode}}')"
  if [[ "$code" == 0 ]]; then
    finch logs "$NOGATEWAY" >&2 || true
    aws_safety_fail "the image exited 0 without a Gateway URL"
  fi
  echo "smoke 1: no Gateway URL -> exit code $code" >&2
}

check_ping_and_401() {
  local url="http://127.0.0.1:$SMOKE_PORT" _
  local gateway_url="https://smoke-test.gateway.bedrock-agentcore.us-east-1.amazonaws.com/mcp"
  finch run -d --name "$CHECK" \
    -e "AGENTEATS_GATEWAY_URL=$gateway_url" \
    -p "127.0.0.1:$SMOKE_PORT:8080" "$LOCAL_IMAGE" >/dev/null
  for _ in $(seq 1 30); do
    curl --fail --silent "$url/ping" >/dev/null && break
    sleep 1
  done
  if ! curl --fail --silent "$url/ping" >/dev/null; then
    finch logs "$CHECK" >&2 || true
    aws_safety_fail "/ping did not answer"
  fi
  assert_check_running
  echo "smoke 2: /ping answered" >&2
  local status
  status="$(curl --silent --output /dev/null --write-out '%{http_code}' \
    -H 'Content-Type: application/json' -d '{"scenario":"friday","arm":"baseline"}' \
    "$url/invocations")"
  if [[ "$status" != 401 ]]; then
    finch logs "$CHECK" >&2 || true
    aws_safety_fail "an unauthenticated invocation returned $status, not 401"
  fi
  assert_check_running
  echo "smoke 3: unauthenticated POST /invocations -> 401" >&2
  finch stop "$CHECK" >/dev/null
}

build_local_image() {
  WORK="$(mktemp -d "$TMP_ROOT/mee-image-XXXXXX")"
  git -C "$ROOT" archive "$MEE_SOURCE_REVISION" | tar -x -C "$WORK"
  # The Runtime's closed context, as its Dockerfile-specific ignore file defines it.
  cp "$WORK/agents/agentcore-runtime/Dockerfile.dockerignore" "$WORK/.dockerignore"
  finch build --platform linux/arm64 -f "$WORK/agents/agentcore-runtime/Dockerfile" \
    -t "$LOCAL_IMAGE" "$WORK" >&2
  local arch
  arch="$(finch image inspect "$LOCAL_IMAGE" --format '{{.Architecture}}')"
  [[ "$arch" == arm64 ]] || aws_safety_fail "the image is architecture '$arch', not arm64"
}

push_image() {
  local repository="$1" remote="$1:$MEE_SOURCE_REVISION" digest
  finch tag "$LOCAL_IMAGE" "$remote" >&2
  aws ecr get-login-password --region "$REGION" \
    | finch login --username AWS --password-stdin "${repository%%/*}" >&2
  finch push "$remote" >&2
  digest="$(aws ecr describe-images --region "$REGION" --repository-name "$REPOSITORY_NAME" \
    --image-ids imageTag="$MEE_SOURCE_REVISION" \
    --query 'imageDetails[0].imageDigest' --output text)"
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || aws_safety_fail "no digest for the pushed image"
  echo "$repository@$digest"
}

REPOSITORY=""
if [[ "$PUSH" == 1 ]]; then
  : "${EXPECTED_AWS_ACCOUNT_ID:?12-digit account ID}"
  require_aws_account "$EXPECTED_AWS_ACCOUNT_ID"
  REPOSITORY="$(python3 -c \
    'import json,sys; print(json.load(open(sys.argv[1]))["EcrRepositoryUri"])' \
    "$ROOT/.local/managed-evaluation/runtime-outputs.json")"
  require_expected_value EXPECTED_REPOSITORY \
    "$EXPECTED_AWS_ACCOUNT_ID.dkr.ecr.$REGION.amazonaws.com/$REPOSITORY_NAME" \
    EcrRepositoryUri "$REPOSITORY"
fi

START=$SECONDS
remove_stale_containers
build_local_image
echo "build: $((SECONDS - START)) s" >&2
check_no_gateway_exit
check_ping_and_401
IMAGE_ID="$(finch image inspect "$LOCAL_IMAGE" --format '{{.Id}}')"
echo "revision $MEE_SOURCE_REVISION, local image $IMAGE_ID, smoke checks passed" >&2

if [[ "$PUSH" == 1 ]]; then
  push_image "$REPOSITORY"
fi
