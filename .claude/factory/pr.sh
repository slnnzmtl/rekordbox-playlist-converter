#!/usr/bin/env bash
# Push this branch and open its pull request, or update the one it has.
# Usage: pr.sh <reviewed-commit> <title> <body-file>     (from the branch's checkout)
# Refuses unless: the tree is clean, the branch holds the latest master, check.py
# passed on this exact commit, the diff is the one that was reviewed, and the
# body has every section of PR.md. Never merges.
set -euo pipefail

fail() { echo "No pull request: $*" >&2; exit 1; }
[[ $# == 3 ]] || fail "usage: pr.sh <reviewed-commit> <title> <body-file>"
TITLE="$2" BODY="$3"
HERE="$(cd "$(dirname "$0")" && pwd)"
BRANCH="$(git symbolic-ref --quiet --short HEAD)" || fail "no branch is checked out."
HEAD="$(git rev-parse HEAD)"
REVIEWED="$(git rev-parse --quiet --verify "$1^{commit}")" || fail "$1 is not a commit."
# What a branch changes, whatever master it sits on. Verbatim, because the
# default ignores whitespace, which means something in Python.
patch_id() { git diff "$(git merge-base origin/master "$1")" "$1" | git patch-id --verbatim | cut -d' ' -f1; }

[[ "$BRANCH" != master ]] || fail "this is master."
[[ -z "$(git status --porcelain)" ]] || fail "there are uncommitted changes."
git fetch --quiet origin master
git merge-base --is-ancestor origin/master HEAD || fail "master moved. Run 'git merge origin/master', then check.py again."
[[ -n "$(patch_id HEAD)" ]] || fail "the branch changes nothing."
RECORD="$(git rev-parse --path-format=absolute --git-common-dir)/factory-tests/$HEAD"
[[ -f "$RECORD" ]] || fail "check.py has not passed on ${HEAD:0:10}."
[[ "$(patch_id "$REVIEWED")" == "$(patch_id HEAD)" ]] || fail "the diff changed since ${REVIEWED:0:10} was reviewed. Send the reviewer the new commits."
while IFS= read -r HEADING; do
  grep -qxF -- "$HEADING" "$BODY" || fail "the body lacks the section '$HEADING' (see PR.md)."
done < <(grep '^## ' "$HERE/PR.md")
! grep -qF -- '<!--' "$BODY" || fail "the body still has comments from PR.md: fill those parts in."
grep -qF -- "${HEAD:0:10}" "$BODY" || fail "the body's test results are not from ${HEAD:0:10}. Paste them from $RECORD."

# The remote may use an old name of the repository, which only redirects reads.
SLUG="$(git remote get-url origin | sed -E 's#\.git$##; s#.*[:/]([^/:]+/[^/]+)$#\1#')"
REPO="$(gh api "repos/$SLUG" --jq .full_name)"
git push --quiet -u origin "$BRANCH"
OPEN="$(gh api -X GET "repos/$REPO/pulls" -f state=open -f base=master -f "head=${REPO%%/*}:$BRANCH" --jq '.[0].number // empty')"
if [[ -n "$OPEN" ]]; then
  gh api -X PATCH "repos/$REPO/pulls/$OPEN" -f title="$TITLE" -F body=@"$BODY" --jq '"Updated " + .html_url'
else
  gh api -X POST "repos/$REPO/pulls" -f base=master -f head="$BRANCH" -f title="$TITLE" -F body=@"$BODY" --jq '"Opened " + .html_url'
fi
