# Contributing

Thanks for helping improve this tool.

## Setup

- **CLI / tests:** Python 3.10+, and `ffmpeg` on your `PATH` (needed for conversion tests that invoke ffmpeg when available).
- **macOS `.app`:** python.org universal2 Python 3.12+ with Tk. See [README.md](README.md).

```bash
git clone https://github.com/slnnzmtl/rekordbox-playlist-converter.git
cd rekordbox-playlist-converter
python3 -m unittest discover -s src/tests -v
```

## Build the macOS app

```bash
./scripts/build-macos-app.sh
```

Check that the result opens (CI does the same on every push to `master` and every PR):

```bash
python3 scripts/smoke-macos-app.py
```

The version comes from `src/version.py`.

The `.app` icon is `assets/app.icns`, built from `assets/rpc-logo-white.png`. The generator insets the mark to Apple's 824/1024 Dock grid, clips it to a macOS squircle, writes the 256px Tk window icon, and uses `iconutil` on macOS (or a handmade PNG+ARGB `.icns` elsewhere) so Finder list view still gets `ic04`/`ic05`:

```bash
python3 scripts/make-app-icns.py
```

Do not commit `dist/`, `build/`, `vendor/`, or `.venv/` (they are gitignored).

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
