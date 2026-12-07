#!/usr/bin/env bash
# Open START_HERE.md once, on the first terminal, without stealing focus on later visits.
# No `set -e`: a failed step prints its own error, and the shell still opens.
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p my-work
welcome_marker=.local/code-editor-started
if [ ! -e "$welcome_marker" ] && command -v code >/dev/null 2>&1; then
  if code --reuse-window START_HERE.md >/dev/null 2>&1; then
    mkdir -p .local && touch "$welcome_marker"
  fi
fi
printf '\033[1;34mAgentEats workshop ready\033[0m\n'
printf 'Your terminal is in /workshop. Follow the current task in Workshop Studio.\n'
printf 'START_HERE.md maps each lab to its folder; your work goes to my-work/.\n\n'
exec bash -l
