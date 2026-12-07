#!/usr/bin/env bash
# Stage an AgentCore build context: the vendored DBA agent plus the three canonical DAT432
# skills, with an environment.env generated from the caller's environment.
#
# The upstream deploy script edits its Dockerfile and writes deployment files in its own
# directory, so it runs from this staged copy, never from agents/agenteats-dba-agent.
#
# Usage: stage_build.sh <new-directory>
# Required environment: AWS_REGION, ACCOUNT_ID, APG_SECRET_ARN (the read-only secret from
# probe.py provision), EXECUTION_ROLE_ARN, AGENTSPACE_INVOKE_ROLE_ARN, AGENTSPACE_ID, and
# AURORA_CLUSTER_ARN (new: the only cluster the execution role may reach over the Data API).
# The IAM example templates are rendered by the agent's own scripts/_iam_helpers.sh for
# ACCOUNT_ID, AWS_REGION, the probe's secret, AURORA_CLUSTER_ARN and the agenteats_dba_agent
# runtime name.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
OUT="${1:?usage: stage_build.sh <new-directory>}"
[ ! -e "$OUT" ] || { echo "ERROR: $OUT already exists; stage into a new directory." >&2; exit 1; }
: "${AWS_REGION:?}" "${ACCOUNT_ID:?}" "${APG_SECRET_ARN:?}" "${EXECUTION_ROLE_ARN:?}"
: "${AGENTSPACE_INVOKE_ROLE_ARN:?}" "${AGENTSPACE_ID:?}" "${AURORA_CLUSTER_ARN:?}"
RUNTIME="agenteats_dba_agent"
AGENT_TREE="agents/agenteats-dba-agent"

mkdir -p "$OUT"
# Copy only what git would publish from the vendored tree (tracked, or untracked and not
# ignored): a developer's local environment*.env, *.deployed.env, uv.lock or
# .bedrock_agentcore* must never enter a build the toolkit uploads to CodeBuild. PROVENANCE.json
# is provenance metadata for this repository, not part of the agent, so it stays out too.
while IFS= read -r -d '' path; do
  rel="${path#"$AGENT_TREE"/}"
  case "$rel" in
    PROVENANCE.json | __pycache__/* | */__pycache__/*) continue ;;
  esac
  mkdir -p "$OUT/$(dirname "$rel")"
  cp "$REPO/$path" "$OUT/$rel"
done < <(git -C "$REPO" ls-files -z --cached --others --exclude-standard -- "$AGENT_TREE")

stage_skill() {
  local source="$1" name
  name="$(sed -n 's/^name: *//p' "$source/SKILL.md" | head -1)"
  [ -n "$name" ] || { echo "ERROR: $source/SKILL.md has no name" >&2; exit 1; }
  mkdir -p "$OUT/skills/$name"
  cp "$source/SKILL.md" "$OUT/skills/$name/SKILL.md"
  printf 'skills/%s' "$name"
}

render_templates() {
  local template
  # shellcheck disable=SC1091
  source "$OUT/scripts/_iam_helpers.sh"
  for template in "$OUT"/examples/iam_role_*.json; do
    APG_ACCOUNT_ID="$ACCOUNT_ID" APG_REGION="$AWS_REGION" APG_SECRET_ARN="$APG_SECRET_ARN" \
      DATA_API_CLUSTER_ARN="$AURORA_CLUSTER_ARN" RUNTIME_NAME="$RUNTIME" \
      iam_render_template "$template" > "$template.rendered"
    mv "$template.rendered" "$template"
  done
  if grep -l '\${' "$OUT"/examples/iam_role_*.json; then
    echo "ERROR: unrendered placeholders remain in the IAM templates above." >&2
    exit 1
  fi
}

render_templates
SKILLS="$(stage_skill "$REPO/experiments/scenarios/live-midweek/comparison/skill")"
SKILLS="$SKILLS,$(stage_skill "$REPO/experiments/scenarios/skills/friday")"
SKILLS="$SKILLS,$(stage_skill "$REPO/experiments/scenarios/skills/superbowl")"

cat > "$OUT/environment.env" <<EOF
export APG_REGION="${AWS_REGION}"
export APG_ACCOUNT_ID="${ACCOUNT_ID}"
export APG_MODEL_ID="global.anthropic.claude-opus-5"
export APG_SECRET_ARN="${APG_SECRET_ARN}"
export APG_SKILLS="${SKILLS}"
export APG_LOG_LEVEL="INFO"
export APG_BEDROCK_READ_TIMEOUT="300"
export APG_PRINT_QUERIES="1"
export APG_APPLY="0"
export APG_ENABLE_OTEL="1"
export RUNTIME_NAME="${RUNTIME}"
export AGENT_NAME="${RUNTIME}"
export AWS_SERVICE="bedrock-agentcore"
export EXECUTION_ROLE_ARN="${EXECUTION_ROLE_ARN}"
export AGENTSPACE_INVOKE_ROLE_NAME="${AGENTSPACE_INVOKE_ROLE_ARN##*/}"
export AGENTSPACE_INVOKE_ROLE_ARN="${AGENTSPACE_INVOKE_ROLE_ARN}"
export AGENTSPACE_ID="${AGENTSPACE_ID}"
export AGENTSPACE_NAME="agenteats-workshop"
export AGENT_RUNTIME_ARN="\${AGENT_RUNTIME_ARN:-}"
EOF
echo "Staged $OUT with skills: $SKILLS"
