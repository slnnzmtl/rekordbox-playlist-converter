#!/usr/bin/env bash
# Get a branch on the latest origin/master, with everything the checks need.
# Usage: start.sh <fix|feat|release>/<short-name>
#
# On a computer: a new branch in its own worktree under .claude/worktrees/.
# In a Claude cloud session: the session's own branch, in place, because that is
# the only branch such a session may push.
# Prints the folder to work in on the last line. Safe to run again after a failure
# in the cloud; on a computer, run setup.sh in the worktree instead.
set -euo pipefail

BRANCH="${1:?usage: start.sh <fix|feat|release>/<short-name>}"
[[ "$BRANCH" =~ ^(fix|feat|release)/[a-z0-9][a-z0-9.-]*$ ]] || {
  echo "The branch must look like fix/name, feat/name or release/1.2.3" >&2; exit 1; }
fail() { echo "Not started: $*" >&2; exit 1; }

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(dirname "$(git -C "$HERE" rev-parse --path-format=absolute --git-common-dir)")"
git -C "$ROOT" fetch --quiet origin master

if [[ "${CLAUDE_CODE_REMOTE:-}" == true ]]; then
  TREE="$ROOT"
  CURRENT="$(git -C "$TREE" symbolic-ref --quiet --short HEAD)" || fail "no branch is checked out."
  [[ "$CURRENT" != master ]] || fail "this session is on master; switch to the branch it was given."
  [[ -z "$(git -C "$TREE" status --porcelain)" ]] || fail "there are uncommitted changes in $TREE."
  git -C "$TREE" merge-base --is-ancestor HEAD origin/master || fail \
    "$CURRENT holds commits that are not on master (an earlier task?). Continue that task, or start this one in a new session."
  git -C "$TREE" merge --quiet --ff-only origin/master
else
  TREE="$ROOT/.claude/worktrees/${BRANCH//\//-}"
  if git -C "$ROOT" show-ref --quiet "refs/heads/$BRANCH" \
    || [[ -n "$(git -C "$ROOT" ls-remote --heads origin "refs/heads/$BRANCH")" ]]; then
    fail "branch $BRANCH already exists; continue it (git worktree list) or pick another name."
  fi
  [[ ! -e "$TREE" ]] || fail "$TREE already exists; see what it holds, or pick another name."
  git -C "$ROOT" worktree add --quiet --no-track -b "$BRANCH" "$TREE" origin/master
fi

echo "On $(git -C "$TREE" branch --show-current), based on $(git -C "$TREE" log -1 --format='%h %s')" >&2
bash "$HERE/setup.sh" "$TREE" >&2
echo "$TREE"
