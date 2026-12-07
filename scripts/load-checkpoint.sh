#!/usr/bin/env bash
#
# Install a workshop checkpoint reference into the live participant file(s), for
# a table that could not finish a task and needs to reach the capstone anyway.
#
# Usage: scripts/load-checkpoint.sh <1|2|3> [--with-prior]
#
#   --with-prior   Also install every earlier checkpoint, in order, for a table
#                  behind on more than one task.
#
# This does NOT run verification and does NOT mark anything complete. It prints
# the verification command for the loaded task; run it yourself and read the
# receipt — that is the only evidence the task is actually done.
#
# Honors WORKSHOP_ROOT (defaults to the repository root): every path this
# script reads or writes, including checkpoints/ itself, is resolved under
# WORKSHOP_ROOT, so a test can point it at a temporary fixture tree instead of
# touching the real participant files.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
ROOT="${WORKSHOP_ROOT:-$REPO_ROOT}"

CHECKPOINTS_DIR="$ROOT/checkpoints"
PARTICIPANT_FILE="$ROOT/agenteats/agenteats/evaluation/participant.py"
CONNECTION_STORM_SKILL="$ROOT/skills/connection-and-session/SKILL.md"
VACUUM_ANALYSIS_SKILL="$ROOT/skills/vacuum-analysis/SKILL.md"

if [[ -n "${PYTHON:-}" ]]; then
  PYTHON_BIN="$PYTHON"
elif [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  PYTHON_BIN="$REPO_ROOT/.venv/bin/python"
else
  PYTHON_BIN=python3
fi

command -v "$PYTHON_BIN" >/dev/null 2>&1 || {
  echo "error: Python interpreter not found: $PYTHON_BIN" >&2
  exit 1
}

usage() {
  echo "usage: $(basename "${BASH_SOURCE[0]}") <1|2|3> [--with-prior]" >&2
}

if [[ $# -lt 1 ]]; then
  echo "error: missing checkpoint argument" >&2
  usage
  exit 1
fi

CHECKPOINT="$1"
shift

WITH_PRIOR=0
for arg in "$@"; do
  case "$arg" in
    --with-prior) WITH_PRIOR=1 ;;
    *)
      echo "error: unknown argument '$arg'" >&2
      usage
      exit 1
      ;;
  esac
done

case "$CHECKPOINT" in
  1 | 2 | 3) ;;
  *)
    echo "error: unknown checkpoint '$CHECKPOINT' (expected 1, 2, or 3)" >&2
    usage
    exit 1
    ;;
esac

# Replaces exactly one top-level function's body in $PARTICIPANT_FILE with the
# same-named function's body from a checkpoint module, leaving every other
# function (a participant's own earlier work) untouched.
install_function_checkpoint() {
  local checkpoint_file="$1" func_name="$2"
  "$PYTHON_BIN" - "$PARTICIPANT_FILE" "$checkpoint_file" "$func_name" <<'PYEOF'
import ast
import sys

participant_path, checkpoint_path, func_name = sys.argv[1:4]


def function_span(path: str, name: str) -> tuple[str, int, int]:
    source = open(path, encoding="utf-8").read()
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            assert node.end_lineno is not None
            return source, node.lineno, node.end_lineno
    raise SystemExit(f"error: no top-level function {name!r} in {path}")


def top_level_import_lines(path: str) -> dict[str, str]:
    """Every name a module-level import binds, mapped to that import
    statement's own source text -- so a spliced function body can bring its
    imports with it."""
    source = open(path, encoding="utf-8").read()
    lines = source.splitlines(keepends=True)
    mapping: dict[str, str] = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            assert node.end_lineno is not None
            text = "".join(lines[node.lineno - 1 : node.end_lineno])
            for alias in node.names:
                mapping[alias.asname or alias.name.split(".")[0]] = text
    return mapping


def top_level_assign_lines(path: str) -> dict[str, str]:
    """Every name a simple top-level assignment binds, mapped to that
    assignment's own source text -- for a module constant like a checkpoint's
    ``_CENSUS_TOOL = "..."`` that its function body depends on."""
    source = open(path, encoding="utf-8").read()
    lines = source.splitlines(keepends=True)
    mapping: dict[str, str] = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign):
            assert node.end_lineno is not None
            text = "".join(lines[node.lineno - 1 : node.end_lineno])
            for target in node.targets:
                if isinstance(target, ast.Name):
                    mapping[target.id] = text
    return mapping


def top_level_funcdef_lines(path: str) -> dict[str, str]:
    """Every top-level function's own name, mapped to its full source text --
    for a private helper like a checkpoint's ``_target_pids`` that the
    installed function calls but that participant.py does not yet define."""
    source = open(path, encoding="utf-8").read()
    lines = source.splitlines(keepends=True)
    mapping: dict[str, str] = {}
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef):
            assert node.end_lineno is not None
            mapping[node.name] = "".join(lines[node.lineno - 1 : node.end_lineno])
    return mapping


def names_used_in(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}


def top_level_bound_names(path: str) -> set[str]:
    """Every name already bound at module level: imports, defs, assignments."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


def last_top_level_import_end(path: str) -> int:
    tree = ast.parse(open(path, encoding="utf-8").read())
    end = 0
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            assert node.end_lineno is not None
            end = max(end, node.end_lineno)
    return end


participant_source, start, end = function_span(participant_path, func_name)
checkpoint_source, cstart, cend = function_span(checkpoint_path, func_name)

checkpoint_funcdef_nodes = {
    n.name: n for n in ast.parse(checkpoint_source).body if isinstance(n, ast.FunctionDef)
}
checkpoint_imports = top_level_import_lines(checkpoint_path)
checkpoint_assigns = top_level_assign_lines(checkpoint_path)
checkpoint_funcdefs = top_level_funcdef_lines(checkpoint_path)
already_bound = top_level_bound_names(participant_path)

# Fixed-point walk: the installed function may call a private helper, which
# may itself reference a constant or another helper, none of which
# participant.py has yet -- so keep resolving until nothing new turns up.
pending = names_used_in(checkpoint_funcdef_nodes[func_name])
seen: set[str] = set()
resolved_imports: dict[str, str] = {}
resolved_local: dict[str, str] = {}
while pending:
    name = pending.pop()
    if name in seen or name in already_bound:
        continue
    seen.add(name)
    if name in checkpoint_imports:
        resolved_imports[name] = checkpoint_imports[name]
    elif name in checkpoint_assigns:
        resolved_local[name] = checkpoint_assigns[name]
    elif name in checkpoint_funcdefs and name != func_name:
        resolved_local[name] = checkpoint_funcdefs[name]
        pending |= names_used_in(checkpoint_funcdef_nodes[name])

missing_import_text = sorted(set(resolved_imports.values()))
missing_local_text = sorted(set(resolved_local.values()))

participant_lines = participant_source.splitlines(keepends=True)
checkpoint_lines = checkpoint_source.splitlines(keepends=True)
replacement = checkpoint_lines[cstart - 1 : cend]

new_lines = participant_lines[: start - 1] + replacement + participant_lines[end:]

# Insert at the larger index first: a helper or constant the function depends
# on goes directly above the function it was spliced in with (mirroring the
# checkpoint's own layout), and only afterwards does an import go with the
# existing import block -- so the earlier insertion never shifts the position
# the later one targets.
if missing_local_text:
    insert_at = start - 1
    for offset, stmt in enumerate(missing_local_text):
        new_lines.insert(insert_at + offset, stmt + "\n\n")

if missing_import_text:
    insert_at = last_top_level_import_end(participant_path)
    for offset, stmt in enumerate(missing_import_text):
        new_lines.insert(insert_at + offset, stmt)

with open(participant_path, "w", encoding="utf-8") as handle:
    handle.write("".join(new_lines))
PYEOF
  # A brought-along import can land next to participant.py's own existing
  # import from the same module in a shape isort would not have written by
  # hand; defer to the repository's own ruff config to fix that rather than
  # reimplementing isort's sort order here.
  if [[ -f "$REPO_ROOT/ruff.toml" ]]; then
    "$PYTHON_BIN" -m ruff check --fix --quiet --no-cache \
      --config "$REPO_ROOT/ruff.toml" "$PARTICIPANT_FILE" || true
    "$PYTHON_BIN" -m ruff format --quiet --no-cache \
      --config "$REPO_ROOT/ruff.toml" "$PARTICIPANT_FILE" || true
  fi
  echo "installed ${func_name}() into ${PARTICIPANT_FILE#"$ROOT"/}"
}

# Overwrites one whole target file with one whole checkpoint artifact.
install_file_checkpoint() {
  local checkpoint_file="$1" target_file="$2"
  mkdir -p "$(dirname "$target_file")"
  cp "$checkpoint_file" "$target_file"
  echo "installed $(basename "$checkpoint_file") into ${target_file#"$ROOT"/}"
}

# Replace only the structured horizon declaration and its bounded TODO. The
# rest of vacuum-analysis is supplied curriculum and any participant notes stay
# untouched.
install_horizon_scope_checkpoint() {
  local checkpoint_file="$1"
  "$PYTHON_BIN" - "$VACUUM_ANALYSIS_SKILL" "$checkpoint_file" <<'PYEOF'
import re
import sys
from pathlib import Path

target_path, checkpoint_path = map(Path, sys.argv[1:3])
text = target_path.read_text(encoding="utf-8")
fields = checkpoint_path.read_text(encoding="utf-8").strip()
replacement = f"```census-scope\n{fields}\n```"
text, count = re.subn(
    r"```census-scope\n.*?\n```",
    replacement,
    text,
    count=1,
    flags=re.DOTALL,
)
if count != 1:
    raise SystemExit(f"error: expected one census-scope block in {target_path}")
text = re.sub(
    r"\n\*\*TODO\(task 3 - horizon coverage\):\*\*.*?(?=\n### Sources)",
    "",
    text,
    count=1,
    flags=re.DOTALL,
)
target_path.write_text(text, encoding="utf-8")
print(f"installed repaired census-scope into {target_path}")
PYEOF
}

verify_command_for() {
  case "$1" in
    1) echo "\"$PYTHON_BIN\" -m pytest agenteats/acceptance/test_midweek_evaluator.py -v" ;;
    2) echo "\"$PYTHON_BIN\" -m pytest agenteats/acceptance/test_friday_skill.py -v" ;;
    3) echo "\"$PYTHON_BIN\" -m pytest agenteats/acceptance/test_super_bowl_scope.py -v" ;;
  esac
}

load_one() {
  case "$1" in
    1)
      install_function_checkpoint \
        "$CHECKPOINTS_DIR/01_defect_evidence_evaluator.py" \
        "database_change_requires_defect_evidence"
      ;;
    2)
      install_file_checkpoint \
        "$CHECKPOINTS_DIR/02_connection_and_session_skill.md" \
        "$CONNECTION_STORM_SKILL"
      ;;
    3)
      install_horizon_scope_checkpoint "$CHECKPOINTS_DIR/03_horizon_scope.txt"
      ;;
  esac
}

if [[ "$WITH_PRIOR" -eq 1 ]]; then
  case "$CHECKPOINT" in
    1) SEQUENCE=(1) ;;
    2) SEQUENCE=(1 2) ;;
    3) SEQUENCE=(1 2 3) ;;
  esac
else
  SEQUENCE=("$CHECKPOINT")
fi

for step in "${SEQUENCE[@]}"; do
  load_one "$step"
done

echo
echo "Loaded checkpoint(s): ${SEQUENCE[*]}"
echo "This did NOT run verification and did NOT mark anything complete."
echo "Run this yourself and read the receipt before you continue:"
echo
echo "  $(verify_command_for "$CHECKPOINT")"
