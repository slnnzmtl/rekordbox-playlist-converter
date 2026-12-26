# Contributing

Thanks for helping improve this tool.

## Setup

- **CLI / tests:** Python 3.10+, and `ffmpeg` on your `PATH` (needed for conversion tests that invoke ffmpeg when available).
- **Tests of the app's window:** `pip install -r requirements-dev.txt`, then
  `python3 -m playwright install chromium`. They run on every system; without
  Playwright the ones that need a browser are skipped.
- **macOS `.app`:** python.org universal2 Python 3.12+. See [README.md](README.md).

```bash
git clone https://github.com/slnnzmtl/rekordbox-playlist-converter.git
cd rekordbox-playlist-converter
python3 -m unittest discover -s src/tests -v
```

## Build the macOS app

```bash
./scripts/build-macos-app.sh
```

Check that the result opens and works (CI does the same on every push to `master` and every PR). The app opens, checks its own page, menu and close guard, and quits. It takes the focus while it does:

```bash
python3 scripts/smoke-macos-app.py
```

The version comes from `src/version.py`.

The `.app` icon is `assets/app.icns`, built from `assets/rpc-logo-white.png`. The generator insets the mark to Apple's 824/1024 Dock grid, clips it to a macOS squircle, and uses `iconutil` on macOS (or a handmade PNG+ARGB `.icns` elsewhere) so Finder list view still gets `ic04`/`ic05`:

```bash
python3 scripts/make-app-icns.py
```

Do not commit `dist/`, `build/`, `vendor/`, or `.venv/` (they are gitignored).

## The app's window

The window is an HTML page in macOS's web engine, through
[pywebview](https://pywebview.flowrl.com/). Python holds all state; the page only
draws it.

| Where | What |
| --- | --- |
| `src/ui/controller.py`, `part.py`, `loop.py` | one thread that handles every click, answer and timer in turn |
| `src/ui/messages.py` | what Python and the page tell each other |
| `src/ui/library.py`, `conversion.py`, `manage.py`, … | one file for each area, without window code |
| `src/ui/desktop.py`, `mac.py` | the only files that touch pywebview and AppKit |
| `src/ui/web/` | the page: plain HTML, CSS and JavaScript, no build step |

`src/tests/ui_app.py` has a pretend window for tests of the logic and a real
browser for tests of the page. The command line needs none of this and has no
Python dependencies.

## With Claude Code

Four commands in `.claude/skills/` take a task from the latest `master` to an
open pull request with its test results, an independent review and the fixes.
None of them merges. Type the command, or ask in your own words ("fix …",
"build …") and Claude starts the one that fits.

| Command | For |
| --- | --- |
| `/patch <what is wrong>` | a bug with a known cause, or a small change |
| `/debug <what you saw>` | a symptom whose cause is unknown |
| `/feature <item or idea>` | a roadmap item or new behaviour; you agree the brief first |
| `/release [version]` | a version: the pull request, then, after merging, publishing on your word |

The shared steps are in [.claude/factory/PIPELINE.md](.claude/factory/PIPELINE.md).

## Pull requests

- Keep changes focused; match existing style in `src/`.
- Add or update tests under `src/tests/` when behavior changes.
- Run the unittest suite before opening a PR, and the code checks CI runs:
  `pip install -r requirements-dev.txt`, then `ruff check .` and `mypy`.
- After Import XML or library-layout changes, update
  [docs/rekordbox-xml-import-checklist.md](docs/rekordbox-xml-import-checklist.md)
  only from recorded human Rekordbox / packaged-app runs. Empty cells mean
  **untested**, not supported. Do not invent version numbers, pass/fail, or
  hardware claims in CI or agent runs.
- This project is GPL-3.0-or-later; by contributing you agree your changes are licensed under the same terms.
