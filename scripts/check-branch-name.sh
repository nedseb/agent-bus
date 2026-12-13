#!/usr/bin/env bash
set -euo pipefail

# Check a branch name against the convention described in CONTRIBUTING.md.
# Usage: ./scripts/check-branch-name.sh <branch>

branch="${1:?usage: check-branch-name.sh <branch>}"
[[ "$branch" == detached ]] && exit 0 # rebase in progress

if [[ ! "$branch" =~ ^(feat|fix|docs|refactor|perf|test|style|ci|build|chore)/[a-z0-9]+([.-][a-z0-9]+)*$ ]]; then
  echo "Branch name not allowed: $branch" >&2
  echo "Expected <type>/<kebab-case>, for example: fix/wake-retry-delay" >&2
  exit 1
fi
