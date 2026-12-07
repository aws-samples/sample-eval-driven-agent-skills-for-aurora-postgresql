#!/usr/bin/env bash
# upload_skills.sh -- upload/refresh skill FOLDERS into your AWS DevOps Agent agent space as
# `skill` assets, targeted to the right agent type.
#
# You point it at a skill FOLDER (a directory containing SKILL.md, plus optional references/ and
# assets/) OR a PARENT folder holding several such skill folders. Each skill folder is zipped and
# sent via the Asset API (`aws devops-agent create-asset` / `update-asset`). For a zip upload the
# service reads `name` and `description` from the SKILL.md frontmatter, so this script only sets
# `agent_types` (and `status`) in metadata. It is CONVERGENT: a skill that already exists (matched
# by its frontmatter `name` via list-assets) is UPDATED in place; otherwise it is CREATED.
#
# Agent-type targeting (UI name -> Asset API value) is defined in SKILL_AGENT_TYPES below, keyed by
# the skill folder's basename:
#   On-demand -> CHAT, Incident Triage -> INCIDENT_TRIAGE, Incident RCA -> INCIDENT_RCA,
#   Incident Mitigation -> INCIDENT_MITIGATION, Evaluation -> PREVENTION,
#   Release testing -> RELEASE_TESTING.  Anything unlisted defaults to GENERIC (all agent types).
#
# Prereqs: aws, jq, zip, python3 + the python3 `boto3` module; AGENTSPACE_ID + APG_REGION in the
# credentials for the account that owns the agent space with aidevops:CreateAsset/UpdateAsset/
# ListAssets (see README_agentspace.md / DevOps Agent "Managing assets").
#
# Usage:
#   ./scripts/upload_skills.sh                          # upload the env file's APG_SKILLS folders
#   ./scripts/upload_skills.sh environment.env.example  # upload that env file's APG_SKILLS folders
#   ./scripts/upload_skills.sh skills/aurora_incident_rca   # a single skill FOLDER (overrides default)
#   ./scripts/upload_skills.sh example_skills           # a PARENT folder (all skill folders in it)
#   ./scripts/upload_skills.sh skills example_skills    # multiple paths
#   ./scripts/upload_skills.sh myenv.env example_skills # a different env file + explicit folder(s)
#   ./scripts/upload_skills.sh --dry-run                # show what would happen, call nothing
#   ./scripts/upload_skills.sh --only aurora_incident_rca,aurora_incident_triage
#
# Positional args: an optional env file FIRST (only when it ends in .env or is an existing file --
# a directory is never taken as the env file), then zero or more skill-folder PATHS. With NO path
# given, the default upload set is the env file's APG_SKILLS entries that exist as local skill
# folders (bare NAME entries are skipped); if APG_SKILLS is empty it falls back to the six
# governed aurora_* folders under skills/. Flags: --dry-run, --only <csv of skill folder
# basenames> (filters the set). On an aidevops AccessDenied error the script prints the IAM policy
# needed to fix it.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"

# --- env file (optional first positional; only when it looks like an env file, not a skill dir) ---
ENV_FILE="environment.env"
if [ "$#" -gt 0 ] && [ "${1#-}" = "$1" ]; then
  case "$1" in
    *.env) ENV_FILE="$1"; shift ;;                       # explicit env file
    *) if [ -f "$1" ] && [ ! -d "$1" ]; then ENV_FILE="$1"; shift; fi ;;  # a file (not a dir) -> env file
  esac
fi
ENV_ARG="$ENV_FILE"   # as the user typed it (for reprinting example commands)
case "$ENV_FILE" in /*) : ;; *) ENV_FILE="$HERE/$ENV_FILE" ;; esac
[ -f "$ENV_FILE" ] || { echo "ERROR: env file not found: $ENV_FILE" >&2; exit 1; }
# shellcheck disable=SC1090
source "$ENV_FILE"

# --- flags + positional skill-folder PATHS ---
# Remaining positional args are skill FOLDER paths to upload. Each path is either a single skill
# folder (contains SKILL.md) or a PARENT folder holding skill subdirectories (each with SKILL.md).
# With no path given, the DEFAULT is the six governed aurora_* skill folders under skills/ (the
# example_* and apg_* skills are NOT uploaded by default; pass them explicitly to include them).
DRY_RUN=0
ONLY=""
declare -a INPUT_PATHS=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --dry-run) DRY_RUN=1; shift ;;
    --only) ONLY="${2:-}"; shift 2 ;;
    --only=*) ONLY="${1#--only=}"; shift ;;
    -*) echo "ERROR: unknown argument: $1" >&2; exit 1 ;;
    *) INPUT_PATHS+=("$1"); shift ;;
  esac
done
if [ "${#INPUT_PATHS[@]}" -eq 0 ]; then
  # Default set comes from the ENV FILE's APG_SKILLS (comma-separated skill folder paths / names)
  # -- the same list the agent loads -- so `upload_skills.sh <env-file>` uploads exactly the skills
  # that env file configures. Only PATH-style entries that exist as skill folders are uploaded;
  # bare NAME entries (agent-space references, no local folder) are skipped for upload. If
  # APG_SKILLS is empty, fall back to the six governed aurora_* folders under skills/.
  if [ -n "${APG_SKILLS:-}" ]; then
    IFS=',' read -r -a _apg_skills <<< "${APG_SKILLS}"
    for _s in "${_apg_skills[@]}"; do
      _s="$(printf '%s' "$_s" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
      [ -n "$_s" ] || continue
      # Accept a folder path (dir with SKILL.md) or a direct SKILL.md path; skip bare names.
      if [ -f "$HERE/$_s/SKILL.md" ] || [ -f "$HERE/$_s" ]; then
        INPUT_PATHS+=("$_s")
      else
        echo "  note: APG_SKILLS entry '${_s}' is not a local skill folder; skipping for upload" >&2
      fi
    done
  fi
  if [ "${#INPUT_PATHS[@]}" -eq 0 ]; then
    for _d in \
      skills/aurora_change_risk_classification \
      skills/aurora_incident_triage \
      skills/aurora_incident_rca \
      skills/aurora_remediation_approval_policy \
      skills/aurora_environment_policy \
      skills/aurora_post_change_verification; do
      [ -f "$HERE/$_d/SKILL.md" ] && INPUT_PATHS+=("$_d")
    done
  fi
  [ "${#INPUT_PATHS[@]}" -gt 0 ] || { echo "ERROR: no skills to upload (APG_SKILLS empty and no default aurora_* skills found)." >&2; exit 1; }
fi

# --- prereqs ---
missing=0
for tool in aws jq zip python3; do
  command -v "$tool" >/dev/null 2>&1 || { echo "  MISS $tool (required)" >&2; missing=1; }
done
# Boto3 is used to submit create/update with raw zip bytes (avoids CLI base64/blob EOCD issues).
python3 -c 'import boto3' >/dev/null 2>&1 || { echo "  MISS python3 'boto3' module (pip install boto3)" >&2; missing=1; }
[ "$missing" -eq 1 ] && { echo "ERROR: install the missing required tools first." >&2; exit 1; }

: "${AGENTSPACE_ID:?AGENTSPACE_ID is not set in $ENV_FILE}"
: "${APG_REGION:?APG_REGION is not set in $ENV_FILE}"

# --- skill -> agent_types map (Asset API values). Unlisted skills default to GENERIC. ---
# Keyed by the skill DIRECTORY name under skills/.
declare -A SKILL_AGENT_TYPES=(
  [aurora_change_risk_classification]="CHAT"
  [aurora_incident_triage]="INCIDENT_TRIAGE"
  [aurora_incident_rca]="INCIDENT_RCA"
  [aurora_remediation_approval_policy]="INCIDENT_MITIGATION"
  [aurora_environment_policy]="PREVENTION"
  [aurora_post_change_verification]="RELEASE_TESTING"
)

# Turn a comma-separated agent-type string into a JSON array, e.g. CHAT -> ["CHAT"].
# Read the frontmatter `name:` from a SKILL.md (required for zip uploads / matching existing).
skill_name_from_frontmatter() {
  python3 - "$1" <<'PY'
import sys, re
text = open(sys.argv[1], encoding="utf-8").read()
name = ""
if text.startswith("---"):
    end = text.find("\n---", 3)
    if end != -1:
        block = text[3:end]
        m = re.search(r"(?m)^\s*name\s*:\s*(.+?)\s*$", block)
        if m:
            name = m.group(1).strip().strip('"').strip("'")
print(name)
PY
}

# --- discover skills to process from the input path(s) ---
# Each INPUT_PATH is resolved to one or more skill dirs: if it directly contains SKILL.md it IS a
# skill folder; otherwise it is treated as a PARENT and its immediate subdirectories that contain
# SKILL.md are used. Paths are relative to the repo root ($HERE) unless absolute.
declare -a SKILL_DIRS=()
_add_skill_dir() {  # $1 = path relative to $HERE
  local rel="${1#./}"
  for existing in "${SKILL_DIRS[@]:-}"; do [ "$existing" = "$rel" ] && return 0; done
  SKILL_DIRS+=("$rel")
}
for _p in "${INPUT_PATHS[@]}"; do
  _pp="$_p"; case "$_pp" in /*) : ;; *) _pp="$HERE/$_p" ;; esac
  if [ ! -d "$_pp" ]; then
    echo "ERROR: skill path '$_p' is not a directory" >&2; exit 1
  fi
  # Path relative to $HERE for display/zip (strip the $HERE/ prefix when present).
  _rel="${_pp#"$HERE"/}"
  if [ -f "$_pp/SKILL.md" ]; then
    _add_skill_dir "$_rel"                                   # a single skill folder
  else
    _found=0
    while IFS= read -r d; do _add_skill_dir "${d#"$HERE"/}"; _found=1; done \
      < <(find "$_pp" -mindepth 1 -maxdepth 1 -type d -exec test -f '{}/SKILL.md' \; -print | sort)
    [ "$_found" -eq 1 ] || { echo "ERROR: no SKILL.md in '$_p' or any of its subdirectories" >&2; exit 1; }
  fi
done

# Optional --only filter (comma-separated skill DIRECTORY basenames) applied to the discovered set.
if [ -n "$ONLY" ]; then
  declare -a _filtered=()
  IFS=',' read -r -a _only_arr <<< "$ONLY"
  for rel in "${SKILL_DIRS[@]}"; do
    for _n in "${_only_arr[@]}"; do
      _n="$(printf '%s' "$_n" | sed 's/^[[:space:]]*//;s/[[:space:]]*$//')"
      [ -n "$_n" ] || continue
      [ "$(basename "$rel")" = "$_n" ] && _filtered+=("$rel")
    done
  done
  SKILL_DIRS=("${_filtered[@]:-}")
fi

[ "${#SKILL_DIRS[@]}" -gt 0 ] && [ -n "${SKILL_DIRS[0]:-}" ] \
  || { echo "No skills with a SKILL.md found for: ${INPUT_PATHS[*]}${ONLY:+ (only=$ONLY)}" >&2; exit 1; }

echo "== upload_skills =="
echo "  agent space : ${AGENTSPACE_NAME:-<unnamed>} (${AGENTSPACE_ID})"
echo "  region      : ${APG_REGION}"
echo "  source      : ${INPUT_PATHS[*]}"
echo "  skills      : ${#SKILL_DIRS[@]}   dry-run=${DRY_RUN}"
echo

# --- list existing skill assets once, so we can decide create vs update (match by name) ---
# Best-effort: an empty/failed listing just means everything is treated as create. Paginated via
# boto3 (maxResults is capped at 100 by the service; we page through all). Output is a JSON array
# of {assetId, metadata:{name}} objects that asset_id_for_name() searches.
EXISTING_JSON="$(python3 - "$APG_REGION" "$AGENTSPACE_ID" 2>/dev/null <<'PY' || echo '[]'
import sys, json, boto3
region, space_id = sys.argv[1], sys.argv[2]
client = boto3.client("devops-agent", region_name=region)
items, token = [], None
while True:
    kw = {"agentSpaceId": space_id, "assetType": "skill", "maxResults": 100}
    if token:
        kw["nextToken"] = token
    resp = client.list_assets(**kw)
    items.extend(resp.get("items") or resp.get("assets") or [])
    token = resp.get("nextToken")
    if not token:
        break
# Project to only the string fields we need -- other fields (createdAt/updatedAt) are datetimes
# that are not JSON-serializable and would truncate the output.
out = [{"assetId": a.get("assetId") or a.get("id"),
        "name": (a.get("metadata") or {}).get("name")}
       for a in items]
json.dump(out, sys.stdout)
PY
)"

asset_id_for_name() {
  printf '%s' "$EXISTING_JSON" \
    | jq -r --arg n "$1" '.[]? | select(.name==$n) | .assetId' \
    | head -n1
}

TMPDIR_ROOT="$(mktemp -d)"
trap 'rm -rf "$TMPDIR_ROOT"' EXIT
ERR_FILE="$TMPDIR_ROOT/aws.err"   # captures AWS CLI stderr per call so we can detect AccessDenied
ACCESS_DENIED=0                   # set when any create/update fails with an aidevops AccessDenied

rc=0
for rel in "${SKILL_DIRS[@]}"; do
  dir_name="$(basename "$rel")"
  skill_md="$HERE/$rel/SKILL.md"
  fm_name="$(skill_name_from_frontmatter "$skill_md")"
  agent_types="${SKILL_AGENT_TYPES[$dir_name]:-GENERIC}"

  if [ -z "$fm_name" ]; then
    echo "  ! $rel -> SKILL.md has NO 'name:' frontmatter; a zip upload needs it. SKIPPING." >&2
    rc=1; continue
  fi

  # Zip the skill directory contents (SKILL.md at the zip root, plus references/ assets/).
  zip_path="$TMPDIR_ROOT/${dir_name}.zip"
  ( cd "$HERE/$rel" && zip -q -r "$zip_path" . -x '.*' ) || { echo "  ! $rel -> zip failed" >&2; rc=1; continue; }

  existing_id="$(asset_id_for_name "$fm_name")"

  if [ "$DRY_RUN" -eq 1 ]; then
    if [ -n "$existing_id" ]; then
      echo "  DRY  update  name='${fm_name}'  agent_types=${agent_types}  (assetId=${existing_id})  <- ${rel}"
    else
      echo "  DRY  create  name='${fm_name}'  agent_types=${agent_types}  <- ${rel}"
    fi
    continue
  fi

  # Create/update via Boto3 with the RAW zip bytes. We deliberately do NOT hand a base64 string to
  # the AWS CLI via --cli-input-json: the zipFile member is a blob, and base64/blob handling there
  # is error-prone (it produced "Invalid zip archive: Could not find EOCD"). Boto3 takes the raw
  # bytes and serializes the blob correctly for the wire protocol.
  if [ -n "$existing_id" ]; then
    echo "  update  name='${fm_name}'  agent_types=${agent_types}  (assetId=${existing_id})"
  else
    echo "  create  name='${fm_name}'  agent_types=${agent_types}"
  fi
  if python3 - "$APG_REGION" "$AGENTSPACE_ID" "$zip_path" "$agent_types" "$existing_id" >/dev/null 2>"$ERR_FILE" <<'PY'
import sys, boto3
region, space_id, zip_path, agent_types_csv, existing_id = sys.argv[1:6]
agent_types = [t.strip() for t in agent_types_csv.split(",") if t.strip()]
with open(zip_path, "rb") as f:
    zip_bytes = f.read()
client = boto3.client("devops-agent", region_name=region)
content = {"zip": {"zipFile": zip_bytes}}   # RAW bytes; boto3 handles blob serialization
if existing_id:
    client.update_asset(
        agentSpaceId=space_id, assetId=existing_id,
        metadata={"agent_types": agent_types, "status": "ACTIVE"},
        content=content,
    )
else:
    client.create_asset(
        agentSpaceId=space_id, assetType="skill",
        metadata={"agent_types": agent_types, "status": "ACTIVE"},
        content=content,
    )
PY
  then
    echo "          OK"
  else
    echo "          FAILED" >&2
    sed 's/^/          /' "$ERR_FILE" >&2 || true
    grep -qi 'AccessDenied\|not authorized to perform: aidevops' "$ERR_FILE" && ACCESS_DENIED=1
    rc=1
  fi
done

echo
if [ "$rc" -eq 0 ]; then
  echo "Done. Skills are ${DRY_RUN:+(dry-run) }in agent space ${AGENTSPACE_ID}."
  echo "Verify in the Operator Web App (Knowledge > Skills) or: aws devops-agent list-assets \\"
  echo "  --region ${APG_REGION} --agent-space-id ${AGENTSPACE_ID} --asset-type skill"
else
  echo "Completed with errors (see FAILED/SKIPPING lines above)." >&2
fi

if [ "$ACCESS_DENIED" -eq 1 ]; then
  _acct="${APG_ACCOUNT_ID:-<account-id>}"
  _res="arn:aws:aidevops:${APG_REGION}:${_acct}:agentspace/${AGENTSPACE_ID}"
  cat >&2 <<EOF

============================================================================
HOW TO FIX: AccessDeniedException on aidevops:CreateAsset / UpdateAsset
============================================================================
Your caller identity is not authorized to manage assets in this agent space.
Uploading skills needs the Asset API actions on the agent-space resource:

  Actions : aidevops:CreateAsset, aidevops:UpdateAsset, aidevops:ListAssets
            (aidevops:ListAssetTypes is on "*")
  Resource: ${_res}

Attach an identity-based policy granting them to the principal you run as
(the IAM role/user in your AWS credentials -- check with:
   aws sts get-caller-identity ). Example policy (save as skills-assets-policy.json):

{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow",
      "Action": [
        "aidevops:CreateAsset", "aidevops:UpdateAsset", "aidevops:GetAsset",
        "aidevops:ListAssets", "aidevops:ListAssetVersions", "aidevops:DeleteAsset"
      ],
      "Resource": "${_res}" },
    { "Effect": "Allow", "Action": "aidevops:ListAssetTypes", "Resource": "*" }
  ]
}

Attach it (adjust to your principal), e.g. for an IAM role:
  aws iam put-role-policy --role-name <YOUR_ROLE> \\
    --policy-name DevOpsAgentSkillAssets \\
    --policy-document file://skills-assets-policy.json

Then re-run:  ./scripts/upload_skills.sh ${ENV_ARG:-<env-file>}
Docs: https://docs.aws.amazon.com/devopsagent/latest/userguide/about-aws-devops-agent-managing-assets.html
      (see "DevOps Agent IAM permissions" for the aidevops: namespace)
============================================================================
EOF
fi
exit "$rc"
