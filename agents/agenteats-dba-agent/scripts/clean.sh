#!/usr/bin/env bash
# clean.sh -- strip this folder down to exactly what belongs in a source
# repo: hand-written source, documentation, and configuration. Removes every generated /
# temporary / build / deploy artifact so the folder is ready to merge to GitHub.
#
# It removes:
#   * Python build output ........ build/ dist/ wheels/ *.egg-info/ __pycache__/ *.py[co]
#   * virtual environments ....... .venv/ venv/ env/ (.python-version stays -- it's source)
#   * uv artifacts ............... uv.lock, .uv_cache
#   * generated build inputs ..... requirements.txt
#   * deploy outputs ............. *.deployed.env
#   * editor / OS scratch ........ *.swp *.swo *~ *.bak *.orig *.tmp *.log .DS_Store
#   * test/coverage caches ....... .pytest_cache/ .mypy_cache/ .ruff_cache/ .coverage htmlcov/
#
# What it KEEPS (everything importable into a repo):
#   * source ...... src/, main.py, __init__.py / __main__.py
#   * docs ........ README*.md, SKILL.md, LICENSE, skills/
#   * config ...... pyproject.toml, environment.env, Dockerfile, .dockerignore, .gitignore,
#                   .python-version, examples/*.json, scripts/*.sh
#
# Usage:
#   ./scripts/clean.sh            # remove the artifacts, then list what remains
#   ./scripts/clean.sh --dry-run  # show what WOULD be removed, delete nothing
#   ./scripts/clean.sh -n         # same as --dry-run
set -euo pipefail

# Resolve the repo root (this script lives in scripts/, so root is one level up).
HERE="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")/.." && pwd)"
cd "$HERE"

DRY_RUN=0
case "${1:-}" in
  -n | --dry-run) DRY_RUN=1 ;;
  "") ;;
  *)
    echo "usage: $0 [--dry-run|-n]" >&2
    exit 2
    ;;
esac

# Directories (anywhere in the tree) that are pure build/temp artifacts.
DIR_NAMES=(
  __pycache__
  .venv venv env
  build dist wheels
  .pytest_cache .mypy_cache .ruff_cache
  htmlcov
  .uv_cache
)

# Glob patterns for files (anywhere in the tree) that are generated/scratch.
FILE_GLOBS=(
  '*.egg-info'   # matched as dir too, handled below
  '*.py[co]'
  '*.swp' '*.swo' '*~' '*.bak' '*.orig' '*.tmp' '*.log'
  '.DS_Store'
  '*.deployed.env'
)

# Specific top-level files that are regenerated on demand.
TOP_LEVEL_FILES=(
  uv.lock
  requirements.txt
  .coverage
)

removed_any=0

remove() {
  # remove <path>
  local path="$1"
  [ -e "$path" ] || [ -L "$path" ] || return 0
  removed_any=1
  if [ "$DRY_RUN" -eq 1 ]; then
    echo "would remove: $path"
  else
    echo "removing:     $path"
    rm -rf -- "$path"
  fi
}

echo "== Cleaning build/temp artifacts in $HERE =="
[ "$DRY_RUN" -eq 1 ] && echo "(dry run -- nothing will be deleted)"

# 1. Directories by name, recursively (prune so we don't descend into them). Also prune the
#    big env/vcs trees first: once .venv is removed wholesale there's no value listing every
#    __pycache__ nested inside it.
for name in "${DIR_NAMES[@]}"; do
  while IFS= read -r -d '' d; do
    remove "$d"
  done < <(
    find . \
      \( -type d \( -name .venv -o -name venv -o -name env -o -name .git \) -a ! -name "$name" -prune \) \
      -o \( -type d -name "$name" -prune -print0 \) 2>/dev/null || true
  )
done

# 2. *.egg-info directories (belt-and-braces; some layouts make it a dir).
while IFS= read -r -d '' d; do
  remove "$d"
done < <(
  find . \
    \( -type d \( -name .venv -o -name venv -o -name env -o -name .git \) -prune \) \
    -o \( -type d -name '*.egg-info' -prune -print0 \) 2>/dev/null || true
)

# 3. Files by glob, recursively. Prune the big artifact dirs (.venv, .git, build, ...) so we
#    don't enumerate the thousands of files inside a tree we already remove wholesale above.
PRUNE_ARGS=(
  -type d \(
  -name .venv -o -name venv -o -name env
  -o -name .git
  -o -name build -o -name dist -o -name wheels
  -o -name __pycache__
  -o -name .pytest_cache -o -name .mypy_cache -o -name .ruff_cache
  \) -prune
)
for glob in "${FILE_GLOBS[@]}"; do
  while IFS= read -r -d '' f; do
    remove "$f"
  done < <(find . "${PRUNE_ARGS[@]}" -o -type f -name "$glob" -print0 2>/dev/null || true)
done

# 4. Specific top-level regenerated files.
for f in "${TOP_LEVEL_FILES[@]}"; do
  remove "$HERE/$f"
done

echo
if [ "$removed_any" -eq 0 ]; then
  echo "Already clean -- no artifacts found."
else
  [ "$DRY_RUN" -eq 1 ] && echo "Dry run complete." || echo "Done."
fi

echo
echo "Remaining top-level entries (what will be imported into the repo):"
ls -A1 "$HERE"
