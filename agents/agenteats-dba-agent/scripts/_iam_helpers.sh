#!/usr/bin/env bash
# _iam_helpers.sh -- shared helpers for the role-creation scripts.
#
# Not executable on its own; `source`d by scripts/create_*_role.sh. Its job is to make the
# scripts degrade gracefully when the caller lacks IAM write permissions (a common case: an
# assumed role with read-only access is not authorized for iam:CreateRole / iam:PutRolePolicy
# / iam:UpdateAssumeRolePolicy). Instead of dying on a raw AccessDenied, the wrappers below catch
# the failure and print a complete manual runbook -- console steps, the exact (comment-stripped)
# JSON to paste, and the equivalent CLI a teammate with permissions can run -- then exit 0 so the
# instructions are the last thing on screen.
#
# Functions:
#   iam_render_template <src.json>            -> stdout: the template with its placeholders filled
#   iam_clean_json <src.json>                 -> stdout: rendered JSON, "Comment" keys removed
#   iam_ensure_role <role> <trust.json> <desc> -> create the role, or update its trust if it exists
#   iam_put_role_policy <role> <policy-name> <perms.json>
#   iam_role_arn <role>                        -> stdout: the role ARN (best-effort)
#
# On any IAM mutation failure, the wrappers call _iam_manual_runbook and `exit 0`.

set -euo pipefail

# --- account / identity resolution (best-effort; never fatal) -------------------------------

# Echo the target account id: prefer APG_ACCOUNT_ID from environment.env, else the caller's
# account via STS, else empty. Used only to render example ARNs in the manual runbook.
_iam_account_id() {
  if [ -n "${APG_ACCOUNT_ID:-}" ]; then
    printf '%s' "$APG_ACCOUNT_ID"
    return 0
  fi
  aws sts get-caller-identity --query Account --output text 2>/dev/null || printf ''
}

# --- template rendering (added in this repository; see PROVENANCE.json) ---------------------

# The examples/ policies carry ${VAR} placeholders named after environment.env variables.
# iam_render_template fills each one from the sourced env file. It fails, naming the variable,
# when a needed value is unset or holds characters that do not belong in an ARN, and it fails
# when any ${...} is left over, so IAM never receives an unrendered policy. APG_SECRET_NAME
# defaults to the name part of APG_SECRET_ARN, which must then be a COMPLETE ARN: the name
# followed by the 6-character random suffix Secrets Manager appends. A partial ARN (missing that
# suffix) is rejected rather than silently truncated -- stripping a trailing "-XXXXXX" shape from
# a name that never had a random suffix would scope the policy to the wrong secret name and no
# error would say so. Set APG_SECRET_NAME explicitly if your secret's name is not derivable from a
# complete ARN. Matching by name keeps the policy valid for a secret that is deleted and
# re-created under the same name.
IAM_TEMPLATE_VARS="APG_ACCOUNT_ID APG_REGION APG_SECRET_NAME DATA_API_CLUSTER_ARN RUNTIME_NAME"

# _iam_secret_name_from_arn <arn> -> stdout: the name part, only for a COMPLETE secret ARN (one
# ending in Secrets Manager's 6-character random suffix). Any other shape is an error: silently
# stripping "-??????" from a partial ARN or a bare name would scope the policy to a different,
# wrong secret name with no warning.
_iam_secret_name_from_arn() {
  local arn="$1" name
  case "$arn" in
    arn:aws:secretsmanager:*:secret:*-??????)
      name="${arn##*:secret:}"
      printf '%s' "${name%-??????}"
      return 0 ;;
    *)
      echo "ERROR: APG_SECRET_ARN='${arn}' is not a complete Secrets Manager ARN ending in its" >&2
      echo "       6-character random suffix (arn:aws:secretsmanager:<region>:<account>:secret:" >&2
      echo "       <name>-XXXXXX). Set APG_SECRET_NAME explicitly instead if you only have the" >&2
      echo "       name." >&2
      return 1 ;;
  esac
}

# _iam_template_value <var-name> -> stdout: the validated value of that variable.
_iam_template_value() {
  local name="$1" value
  value="${!name:-}"
  if [ "$name" = "APG_SECRET_NAME" ] && [ -z "$value" ] && [ -n "${APG_SECRET_ARN:-}" ]; then
    value="$(_iam_secret_name_from_arn "$APG_SECRET_ARN")" || return 1
  fi
  case "$value" in
    "")
      echo "ERROR: the examples/ IAM templates need ${name}; set it in your env file." >&2
      return 1 ;;
    *[!A-Za-z0-9:/_.*+=@,-]*)
      echo "ERROR: ${name}='${value}' has characters that do not belong in an IAM ARN." >&2
      return 1 ;;
  esac
  if [ "$name" = "APG_ACCOUNT_ID" ] && ! printf '%s' "$value" | grep -Eq '^[0-9]{12}$'; then
    echo "ERROR: APG_ACCOUNT_ID='${value}' is not a 12-digit AWS account id." >&2
    return 1
  fi
  if [ "$name" = "DATA_API_CLUSTER_ARN" ] \
      && ! printf '%s' "$value" | grep -Eq '^arn:aws:rds:[a-z0-9-]+:[0-9]{12}:cluster:[A-Za-z0-9-]+$'
  then
    echo "ERROR: DATA_API_CLUSTER_ARN='${value}' is not an RDS cluster ARN" >&2
    echo "       (arn:aws:rds:<region>:<account>:cluster:<name>)." >&2
    return 1
  fi
  if [ "$name" = "APG_REGION" ]; then
    case "$value" in
      *'*'*)
        echo "ERROR: APG_REGION='${value}' must not contain '*'; set an exact AWS region." >&2
        return 1 ;;
    esac
  fi
  printf '%s' "$value"
}

# iam_render_template <src.json> -> stdout: the template with every placeholder replaced.
iam_render_template() {
  local src="$1" text name placeholder value
  text="$(cat "$src")" || return 1
  for name in $IAM_TEMPLATE_VARS; do
    placeholder="\${${name}}"
    case "$text" in *"$placeholder"*) ;; *) continue ;; esac
    value="$(_iam_template_value "$name")" || return 1
    text="${text//"$placeholder"/$value}"
  done
  case "$text" in
    *'${'*)
      echo "ERROR: ${src} has a placeholder this script cannot fill:" >&2
      printf '%s\n' "$text" | grep -n '\${' >&2
      return 1 ;;
  esac
  printf '%s\n' "$text"
}

# --- JSON cleaning --------------------------------------------------------------------------

# Render the template, then strip the human-friendly "Comment" keys (top-level and
# per-statement) that AWS IAM rejects, and re-serialize. Falls back to the rendered text if jq is
# unavailable (the example files are valid IAM JSON except for the Comment keys, so a missing jq
# only means the Comment lines remain -- which we note in the runbook).
iam_clean_json() {
  local src="$1" rendered
  rendered="$(iam_render_template "$src")" || return 1
  if command -v jq >/dev/null 2>&1; then
    printf '%s\n' "$rendered" \
      | jq 'del(.Comment) | (if has("Statement") then .Statement |= map(del(.Comment)) else . end)'
  else
    printf '%s\n' "$rendered"
  fi
}

# --- the manual runbook ---------------------------------------------------------------------

# Print copy/paste instructions for creating the role by hand, then exit 0.
#   $1 role name
#   $2 path to a cleaned trust-policy JSON file
#   $3 role description
#   $4 inline policy name
#   $5 path to a cleaned permissions JSON file (may be empty -> trust-only role)
#   $6 the AWS error text that triggered this (for context)
_iam_manual_runbook() {
  local role="$1" trust_file="$2" desc="$3" policy_name="$4" perms_file="$5" err="${6:-}"
  local account region
  account="$(_iam_account_id)"
  region="${APG_REGION:-us-west-2}"
  local expected_arn="arn:aws:iam::${account:-<ACCOUNT_ID>}:role/${role}"

  cat >&2 <<EOF

================================================================================
  Could not create/update the IAM role automatically.
================================================================================
Reason:
  ${err:-<the AWS CLI call failed; see the error above>}

Your current identity lacks the IAM write permissions this script needs
(iam:CreateRole, iam:PutRolePolicy, iam:UpdateAssumeRolePolicy). Below is
everything needed to create the role manually -- either ask someone with IAM
admin to run the CLI commands, or create it yourself in the IAM console.

Target role : ${role}
Expected ARN: ${expected_arn}
Region      : ${region}
--------------------------------------------------------------------------------
OPTION A -- IAM console
--------------------------------------------------------------------------------
  1. IAM -> Roles -> Create role -> Custom trust policy.
  2. Paste the TRUST POLICY below into "Custom trust policy".
  3. Skip attaching managed policies -> Next -> name it exactly:
       ${role}
     and create the role.
EOF

  if [ -n "$perms_file" ]; then
    cat >&2 <<EOF
  4. Open the new role -> Add permissions -> Create inline policy -> JSON tab.
  5. Paste the PERMISSIONS POLICY below, name it exactly:
       ${policy_name}
     and create it.
EOF
  fi

  cat >&2 <<EOF
--------------------------------------------------------------------------------
OPTION B -- AWS CLI (run as a principal with IAM write access)
--------------------------------------------------------------------------------
  # 1. Create the role with its trust policy:
  aws iam create-role \\
    --role-name ${role} \\
    --description "${desc}" \\
    --assume-role-policy-document '$(iam_clean_json "$trust_file" | tr -d '\n' | sed "s/'/'\\\\''/g")'
EOF

  if [ -n "$perms_file" ]; then
    cat >&2 <<EOF

  # 2. Attach the inline permissions policy:
  aws iam put-role-policy \\
    --role-name ${role} \\
    --policy-name ${policy_name} \\
    --policy-document '$(iam_clean_json "$perms_file" | tr -d '\n' | sed "s/'/'\\\\''/g")'
EOF
  fi

  cat >&2 <<EOF

  # (If the role already exists, update its trust policy instead of create-role:)
  aws iam update-assume-role-policy \\
    --role-name ${role} \\
    --policy-document '$(iam_clean_json "$trust_file" | tr -d '\n' | sed "s/'/'\\\\''/g")'
--------------------------------------------------------------------------------
TRUST POLICY  (copy/paste)
--------------------------------------------------------------------------------
$(iam_clean_json "$trust_file")
EOF

  if [ -n "$perms_file" ]; then
    cat >&2 <<EOF
--------------------------------------------------------------------------------
PERMISSIONS POLICY  (inline policy name: ${policy_name})
--------------------------------------------------------------------------------
$(iam_clean_json "$perms_file")
EOF
  fi

  if ! command -v jq >/dev/null 2>&1; then
    cat >&2 <<'EOF'
--------------------------------------------------------------------------------
NOTE: jq is not installed, so the JSON above may still contain "Comment" fields.
      IAM rejects those -- delete every "Comment": "..." line before pasting.
EOF
  fi

  cat >&2 <<EOF
--------------------------------------------------------------------------------
Once the role exists, set its ARN in environment.env and re-run the deploy step:
  ${expected_arn}
================================================================================
EOF
  # Exit 0: the manual runbook IS the successful outcome of this run. A non-zero
  # exit would bury the instructions under a shell error trace.
  exit 0
}

# --- wrappers that either succeed or fall back to the runbook -------------------------------

# iam_ensure_role <role> <trust.json> <desc> [perms.json] [policy-name]
# Creates the role (or updates its trust policy if it already exists). On any failure, prints the
# manual runbook and exits. When the optional perms.json / policy-name are given, a create-time
# failure renders the COMPLETE runbook (trust + permissions) -- the caller who cannot CreateRole
# almost certainly cannot PutRolePolicy either, so they need both in one shot. Also stashes the
# args so a later iam_put_role_policy failure can render the full runbook.
iam_ensure_role() {
  local role="$1" trust="$2" desc="$3" perms="${4:-}" policy_name="${5:-}"
  local trust_clean perms_clean="" err
  trust_clean="$(mktemp)"
  iam_clean_json "$trust" > "$trust_clean"
  if [ -n "$perms" ]; then
    perms_clean="$(mktemp)"
    iam_clean_json "$perms" > "$perms_clean"
  fi

  # Remember for a possible later perms-step failure.
  _IAM_LAST_ROLE="$role"
  _IAM_LAST_TRUST_CLEAN="$trust_clean"
  _IAM_LAST_DESC="$desc"

  if aws iam get-role --role-name "$role" >/dev/null 2>&1; then
    echo "  NOTE: role '${role}' already exists -> updating its trust policy (idempotent)."
    if ! err="$(aws iam update-assume-role-policy --role-name "$role" \
        --policy-document "file://${trust_clean}" 2>&1)"; then
      _iam_manual_runbook "$role" "$trust_clean" "$desc" "$policy_name" "$perms_clean" "$err"
    fi
  else
    if ! err="$(aws iam create-role --role-name "$role" \
        --assume-role-policy-document "file://${trust_clean}" \
        --description "$desc" 2>&1)"; then
      _iam_manual_runbook "$role" "$trust_clean" "$desc" "$policy_name" "$perms_clean" "$err"
    fi
    echo "  created."
  fi
}

# iam_put_role_policy <role> <policy-name> <perms.json>
# Attaches (or overwrites) the inline permissions policy. put-role-policy is idempotent: it
# creates the named inline policy or replaces its document, so re-running converges. On failure,
# prints the manual runbook (trust + perms) and exits.
iam_put_role_policy() {
  local role="$1" policy_name="$2" perms="$3"
  local perms_clean err
  perms_clean="$(mktemp)"
  iam_clean_json "$perms" > "$perms_clean"

  # Report whether we are creating or updating the inline policy (idempotent either way).
  if aws iam get-role-policy --role-name "$role" --policy-name "$policy_name" >/dev/null 2>&1; then
    echo "  NOTE: inline policy '${policy_name}' already exists -> overwriting it (idempotent)."
  fi
  if ! err="$(aws iam put-role-policy --role-name "$role" \
      --policy-name "$policy_name" \
      --policy-document "file://${perms_clean}" 2>&1)"; then
    # Prefer the trust file stashed by iam_ensure_role so the runbook is complete.
    local trust_clean="${_IAM_LAST_TRUST_CLEAN:-}" desc="${_IAM_LAST_DESC:-}"
    _iam_manual_runbook "$role" "$trust_clean" "$desc" "$policy_name" "$perms_clean" "$err"
  fi
  echo "  inline permissions policy attached."
}

# iam_role_arn <role> -- echo the role ARN (best-effort; empty on failure).
iam_role_arn() {
  aws iam get-role --role-name "$1" --query 'Role.Arn' --output text 2>/dev/null || printf ''
}
