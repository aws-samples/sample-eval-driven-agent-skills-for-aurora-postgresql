#!/usr/bin/env bash

# Shared fail-closed guards for scripts that can mutate AWS resources.

aws_safety_fail() {
  echo "error: $*" >&2
  return 1
}

require_positive_integer() {
  local name="$1"
  local value="$2"
  if [[ ! "$value" =~ ^[1-9][0-9]*$ ]]; then
    aws_safety_fail "$name must be a positive integer, got '$value'"
    return 1
  fi
}

require_expected_value() {
  local expected_name="$1"
  local expected_value="$2"
  local actual_name="$3"
  local actual_value="$4"
  if [[ -z "$expected_value" ]]; then
    aws_safety_fail "$expected_name is required as an explicit target confirmation"
    return 1
  fi
  if [[ "$expected_value" != "$actual_value" ]]; then
    aws_safety_fail "$actual_name '$actual_value' does not match $expected_name '$expected_value'"
    return 1
  fi
}

require_aws_account() {
  local expected_account="$1"
  if [[ ! "$expected_account" =~ ^[0-9]{12}$ ]]; then
    aws_safety_fail "EXPECTED_AWS_ACCOUNT_ID must be a 12-digit account id"
    return 1
  fi

  local actual_account
  if ! actual_account="$(aws sts get-caller-identity --query Account --output text)"; then
    aws_safety_fail "could not resolve the current AWS caller account"
    return 1
  fi
  if [[ "$actual_account" != "$expected_account" ]]; then
    aws_safety_fail "AWS caller account '$actual_account' does not match EXPECTED_AWS_ACCOUNT_ID '$expected_account'"
    return 1
  fi
}
