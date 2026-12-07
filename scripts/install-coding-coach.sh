#!/usr/bin/env bash
# Install the optional coding coach: Claude Code on Amazon Bedrock through the host's instance
# role, with the workshop's guardrails (workshop/coach/) as the participant's user memory and
# settings. The Code Editor bootstrap runs this as root. The coach is optional, so this records
# every outcome in .local/readiness/coding-coach.json and the bootstrap carries on either way;
# it exits non-zero only so the bootstrap can log the failure.
#
# The guardrails steer the coach; they do not fence it. A coach that edits evaluator.py can run
# Python with the participant's files and credentials (docs/build-reference.md, "Coding coach").
#
# Overridable for tests: COACH_PARTICIPANT, COACH_HOME, COACH_WORKSHOP, COACH_BIN_DIR,
# COACH_PROFILE_D and COACH_RUN_AS (the command prefix that runs as the participant).
set -u

#: Claude Code's stable release on 3 November 2026, pinned exactly: the maintainer's version rules
#: allow stable releases only, never npm's latest tag. Raise it on purpose, with these tests and a test
#: event. The model is Sonnet 5 (the maintainer's decision of 22 October 2026: DAT432 uses Opus 5
#: and Sonnet 5 only).
PINNED_VERSION=2.1.311
VERSION=$PINNED_VERSION
MODEL=global.anthropic.claude-sonnet-5
PARTICIPANT="${COACH_PARTICIPANT:-participant}"
PARTICIPANT_HOME="${COACH_HOME:-/home/$PARTICIPANT}"
WORKSHOP="${COACH_WORKSHOP:-/workshop}"
BIN_DIR="${COACH_BIN_DIR:-/usr/local/bin}"
PROFILE_D="${COACH_PROFILE_D:-/etc/profile.d}"
RUN_AS="${COACH_RUN_AS-runuser -u $PARTICIPANT --}"
READINESS="$WORKSHOP/.local/readiness/coding-coach.json"

record() {
  local status="$1" step="$2"
  mkdir -p "$(dirname "$READINESS")"
  printf '{"component":"coding-coach","status":"%s","step":"%s","version":"%s","model":"%s","recorded_at":"%s"}\n' \
    "$status" "$step" "$VERSION" "$MODEL" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >"$READINESS"
  if [ -n "$RUN_AS" ]; then
    chown "$PARTICIPANT:$PARTICIPANT" "$(dirname "$READINESS")" "$READINESS" 2>/dev/null || true
  fi
}

fail() {
  echo "WARN: coding coach unavailable: $1. The labs do not need it." >&2
  record failed "$1"
  exit 1
}

retry() {
  local attempt
  for attempt in 1 2 3; do
    "$@" && return 0
    echo "coding coach: attempt $attempt of '$*' failed; retrying in 10 s" >&2
    sleep 10
  done
  return 1
}

# The coach calls Bedrock in this host's Region: the host role allows the inference profiles
# only there, so another Region is an access denial. The bootstrap passes AWS_REGION; a hand run
# reads the Region from the instance metadata. There is no default.
REGION="${AWS_REGION:-}"
if [ -z "$REGION" ]; then
  imds_token="$(curl -fsS -m 5 -X PUT http://169.254.169.254/latest/api/token \
    -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' 2>/dev/null || true)"
  REGION="$(curl -fsS -m 5 -H "X-aws-ec2-metadata-token: $imds_token" \
    http://169.254.169.254/latest/meta-data/placement/region 2>/dev/null || true)"
fi
[ -n "$REGION" ] || fail "AWS Region unknown"

retry npm install -g --no-fund --no-audit "@anthropic-ai/claude-code@$PINNED_VERSION" >/dev/null ||
  fail "npm install"
npm_bin="$(npm prefix -g)/bin/claude"
[ -x "$npm_bin" ] || fail "claude binary missing"
mkdir -p "$BIN_DIR"
[ "$npm_bin" = "$BIN_DIR/claude" ] || ln -sf "$npm_bin" "$BIN_DIR/claude"
VERSION="$("$BIN_DIR/claude" --version 2>/dev/null | awk 'NR == 1 {print $1}')"
# Exactly the pinned release: anything else is a version this coach was not tested with.
[ "$VERSION" = "$PINNED_VERSION" ] || fail "version check"

mkdir -p "$PROFILE_D"
cat >"$PROFILE_D/agenteats-coding-coach.sh" <<EOF
export CLAUDE_CODE_USE_BEDROCK=1
export AWS_REGION=$REGION
export ANTHROPIC_MODEL=$MODEL
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
export CLAUDE_CODE_IDE_SKIP_AUTO_INSTALL=1
EOF
chmod 644 "$PROFILE_D/agenteats-coding-coach.sh"

# The guardrails as user memory and settings, and the first-run questions answered, so the coach
# opens on its prompt: the text style, trust for /workshop, and the IDE welcome. Code Editor's
# terminal counts as VS Code, and the skip variable above keeps Claude Code from installing its
# extension there.
$RUN_AS mkdir -p "$PARTICIPANT_HOME/.claude" || fail "claude directory"
$RUN_AS cp "$WORKSHOP/workshop/coach/CLAUDE.md" "$PARTICIPANT_HOME/.claude/CLAUDE.md" &&
  $RUN_AS cp "$WORKSHOP/workshop/coach/settings.json" "$PARTICIPANT_HOME/.claude/settings.json" ||
  fail "guardrails"
$RUN_AS python3 - "$VERSION" "$PARTICIPANT_HOME/.claude.json" "$WORKSHOP" <<'PYTHON' || fail "onboarding"
import json
import pathlib
import sys

path = pathlib.Path(sys.argv[2])
try:
    config = json.loads(path.read_text(encoding="utf-8"))
except (OSError, ValueError):
    config = {}
config["hasCompletedOnboarding"] = True
config["lastOnboardingVersion"] = sys.argv[1]
config.setdefault("hasIdeOnboardingBeenShown", {})["vscode"] = True
config.setdefault("projects", {}).setdefault(sys.argv[3], {})["hasTrustDialogAccepted"] = True
path.write_text(json.dumps(config, indent=2), encoding="utf-8")
path.chmod(0o600)
PYTHON

# The first call to a global inference profile in a cold account can throttle; a real access
# refusal still fails after the retries.
preflight() {
  (cd "$WORKSHOP" && $RUN_AS env CLAUDE_CODE_USE_BEDROCK=1 ANTHROPIC_MODEL="$MODEL" \
    CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 AWS_REGION="$REGION" \
    timeout 180 "$BIN_DIR/claude" --bare --tools "" --model "$MODEL" \
    --no-session-persistence --output-format text --print \
    "Reply with exactly DAT432_CLAUDE_READY." </dev/null) | grep -q DAT432_CLAUDE_READY
}
retry preflight || fail "Bedrock preflight"

record ready preflight
echo "Coding coach ready: Claude Code $VERSION on $MODEL"
