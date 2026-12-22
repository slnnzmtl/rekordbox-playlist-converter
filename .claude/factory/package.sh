#!/usr/bin/env bash
# Build, zip and check the macOS app for a release. Needs a Mac.
# Usage: package.sh <version>     (from a clean checkout of what will be released)
# Leaves the app, the zip and commit.txt in output/release-<version>/ of the main checkout.
set -euo pipefail

VERSION="${1:?usage: package.sh <version>}"
fail() { echo "Not packaged: $*" >&2; exit 1; }
[[ "$(uname -s)" == Darwin ]] || fail "the app can only be built on a Mac."
TREE="$(git rev-parse --show-toplevel)"
ROOT="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"
[[ "$TREE" != "$ROOT" ]] || fail "run this from a worktree; the build replaces dist/ and .venv/."
cd "$TREE"
[[ -z "$(git status --porcelain)" ]] || fail "there are uncommitted changes."
grep -qxF "__version__ = \"$VERSION\"" src/version.py || fail "src/version.py is not at $VERSION."
OUT="$ROOT/output/release-$VERSION"
[[ ! -e "$OUT" ]] || fail "$OUT already exists; look at it, and move it away if it is outdated."

# Saves four downloads; the build checks that it is the pinned release.
[[ -e vendor/ffmpeg || ! -d "$ROOT/vendor/ffmpeg" ]] || { mkdir -p vendor; cp -R "$ROOT/vendor/ffmpeg" vendor/; }
./scripts/build-macos-app.sh
.venv/bin/python scripts/smoke-macos-app.py

NAME="Simple Rekordbox Converter.app"
ZIP="$OUT/Simple-Rekordbox-Converter-macos-universal2.zip"
mkdir -p "$OUT"
ditto "dist/$NAME" "$OUT/$NAME"
ditto -c -k --sequesterRsrc --keepParent "$OUT/$NAME" "$ZIP"

# Check what people will download, not what was zipped.
CHECK="$(mktemp -d)"
trap 'rm -rf "$CHECK"' EXIT
ditto -x -k "$ZIP" "$CHECK"
codesign --verify --deep --strict "$CHECK/$NAME"
.venv/bin/python scripts/smoke-macos-app.py "$CHECK/$NAME"

git rev-parse HEAD > "$OUT/commit.txt"
echo "App:     $OUT/$NAME"
echo "Zip:     $ZIP"
echo "SHA-256: $(shasum -a 256 "$ZIP" | cut -d' ' -f1)"
echo "Commit:  $(cat "$OUT/commit.txt")"
