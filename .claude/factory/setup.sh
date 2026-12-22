#!/usr/bin/env bash
# Install what check.py needs into a checkout: .venv with Tk and the code
# checkers, plus ffmpeg and (on Linux) a virtual display.
# Usage: setup.sh [checkout]      (start.sh runs it; safe to run again)
set -euo pipefail

TREE="$(cd "${1:-.}" && git rev-parse --show-toplevel)"
PY="$TREE/.venv/bin/python"
has_tk() { "$1" -c 'import sys, tkinter; assert sys.version_info >= (3, 10)' >/dev/null 2>&1; }
# A Linux Python without its venv package leaves a .venv that has no pip.
usable() { has_tk "$PY" && "$PY" -m pip --version >/dev/null 2>&1; }

if ! usable; then
  # Without Tk the window tests skip and the run still looks green.
  [[ ! -e "$TREE/.venv" ]] || { echo "$TREE/.venv has no Tk or no pip. Remove it and run this again." >&2; exit 1; }
  for BASE in /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3 python3.13 python3.12 python3; do
    if command -v "$BASE" >/dev/null && has_tk "$BASE" && "$BASE" -m venv --clear "$TREE/.venv" && usable; then break; fi
  done
  if ! usable; then
    command -v uv >/dev/null || { echo "No Python 3.10+ with Tk found, and no uv to fetch one." >&2; exit 1; }
    uv venv --quiet --seed --clear --managed-python --python 3.13 "$TREE/.venv"
  fi
fi
"$PY" -m pip install --quiet --disable-pip-version-check -r "$TREE/requirements.txt" -r "$TREE/requirements-dev.txt"
# The browser that the page tests use. Claude's cloud machines have it already.
if ! "$PY" -c 'import os; from playwright.sync_api import sync_playwright as s
with s() as p: assert os.path.exists(p.chromium.executable_path)' 2>/dev/null; then
  "$PY" -m playwright install chromium
fi

MISSING=()
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || MISSING+=(ffmpeg)
if [[ "$(uname -s)" == Linux ]]; then
  command -v Xvfb >/dev/null || MISSING+=(xvfb)
  command -v import >/dev/null || MISSING+=(imagemagick)
fi
if ((${#MISSING[@]})); then
  if [[ "${CLAUDE_CODE_REMOTE:-}" == true ]]; then
    SUDO=""; [[ "$(id -u)" == 0 ]] || SUDO=sudo
    $SUDO apt-get update -qq
    $SUDO apt-get install -y -qq --no-install-recommends "${MISSING[@]}" >/dev/null
  else
    echo "Install first: ${MISSING[*]}" >&2; exit 1
  fi
fi
echo "Ready: $("$PY" -V), Tk $("$PY" -c 'import tkinter; print(tkinter.TkVersion)'), $(ffmpeg -version | head -1 | cut -d' ' -f1-3)"
