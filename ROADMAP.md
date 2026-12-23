# Roadmap

Based on the December 2026 audit of **2.0.0** (conversion core, XML/CLI, GUI
code, and the v2.0.0 screenshots). Items marked **(reproduced)** were confirmed
by running code; the rest come from reading the source.

## 2.0.1 — Data integrity

Bugs that silently produce wrong audio, a wrong selection, or a blocked first run.

**Wrong output without warning**

- [x] Fail on ffmpeg decode errors and verify output duration against the
      source. Today only the exit code is checked, so a truncated or corrupt
      FLAC yields a short file that is marked complete and reused
      (`src/convert/encode.py:184`). **(reproduced)**
- [x] Pass `stdin=subprocess.DEVNULL` and `-nostdin` to every ffmpeg/ffprobe
      call; a stray `q` in the terminal ends an encode early with exit 0
      (`src/convert/encode.py:162`, `src/cdj_aiff.py:475`,
      `src/ffmpeg_tools.py:113`). **(reproduced)**
- [x] Treat float sources (`flt`, `fltp`, `dbl`) as 24-bit instead of falling
      through to 16-bit (`src/convert/paths.py:171`). **(reproduced)**
- [x] Keep a track in the generated playlist when its source is missing but
      the manifest-owned output still exists (`src/xml_output.py:260`,
      `src/convert/plan.py:172`). **(reproduced)**
- [x] Keep track and playlist selection in a model independent of visible
      rows. Searching then clearing currently shrinks the selection, so
      Convert processes fewer tracks than the user chose
      (`src/gui/playlists.py:139`, `:546`). **(reproduced)**

**Hangs and blocked runs**

- [x] Drain ffmpeg pipes while waiting; a noisy corrupt file deadlocks until
      the 600 s timeout (`src/ffmpeg_tools.py:69`). **(reproduced)**
- [x] Give duplicate playlist names unique tree ids; two same-named playlists
      in one folder raise `TclError` with no dialog
      (`src/gui/playlists.py:177`). **(reproduced)**
- [x] Resolve relative output paths before the writability check; the CLI's
      default `./output` is refused on first run
      (`src/converter_manifest.py:673`). **(reproduced)**
- [x] Cap output filename stems at about 240 UTF-8 bytes
      (`src/convert/paths.py:112`). **(reproduced)**
- [x] Make the XML path field read-only or load on Return; pasting a path
      and pressing Convert converts the previously loaded file
      (`src/gui/convert_flow.py:146`).
- [x] Fix the `<<Button-3>>` typo so the playlist context menu works beyond
      Tk 8.6 on macOS (`src/gui/shell.py:256`).

**Privacy, updates, hygiene**

- [x] Analytics (box stays checked by default; closing the dialog now means no):
      default the Welcome box to unchecked, or treat Escape/close
      as off (`src/gui/dialogs.py:589`, `:625`); correct SECURITY.md about
      the persistent install id; validate the XML product version before
      sending (`src/analytics.py:58`).
- [x] Never flush the analytics queue synchronously on the Tk thread
      (`src/analytics.py:396`). **(reproduced)**
- [x] Require the update check's `html_url` to be this project's releases page
      (`src/update_check.py`). The audit also called the repo name stale; that
      was wrong. `rekordbox-playlist-converter` is the live name, and only a
      local `origin` using `rekordbox-track-converter` is redirected.
- [x] Remove the committed `.cursor/debug-*.log` files and ignore them.
- [x] Windows: decode `file://localhost/C:/…` and UNC Locations
      (`src/rekordbox_xml.py`). Unit-tested only.
- [x] Docs: new pictures for the guide, with the current privacy wording.
- [ ] Windows: run the CLI once on a real Windows machine, or soften the
      README claim until 3.0.

## 2.1 — Resilience and scale

- [x] Demote unsupported or unprobeable tracks to per-item rows instead of
      aborting the batch (`src/convert/plan.py:244`,
      `src/convert/prepare.py:190`).
- [x] In-app conflict resolution (adopt or overwrite) for outputs changed
      outside the app; tolerate coarse mtimes on exFAT/FAT32
      (`src/convert/rerun.py:212`, `src/convert/preview.py:345`).
- [x] Cache one directory listing for the pre-run inventory check; it is
      O(n²) today, 143 s at 4,000 files (`src/convert/write.py:847`).
      **(reproduced)**
- [x] Batch-level ffprobe cache across playlists (`src/convert/plan.py:295`).
- [x] Rerun-aware disk estimate that subtracts files being replaced
      (`src/convert/preview.py:266`).
- [x] Sweep stale temp files at library open; add a library lock file.
- [x] Take manifest snapshots under the stats lock
      (`src/convert/write.py:346`, `:384`).
- [x] Edit mode: roll back the XML when the manifest write fails with
      nothing staged; re-fingerprint after rollback; NFC-normalise both
      sides of the library-root check (`src/import_edit.py:141`, `:717`,
      `:746`). **(reproduced)**
- [x] XML discovery: do not follow symlinks, dedupe hits, add a startup
      timeout (`src/gui_prefs/xml_discovery.py:59`). **(reproduced)**
- [x] Preferences: refuse to overwrite a newer version, keep unknown keys,
      back up corrupt files (`src/gui_prefs/storage.py:59`). **(reproduced)**
- [x] Update check: compare prerelease segments (`src/update_check.py:96`).
- [x] Audio quality: pin and checksum the bundled ffmpeg, dither on 24→16,
      keep mono at full level. A tuned ffmpeg resampler measures the same as
      libsoxr at 24 bits, so no custom ffmpeg build is needed.
- [x] Pre-flight the 4 GB RIFF and FAT32 limits with a clear message.
- [x] CLI: non-zero exit for a blocked `--dry-run`; send the completion
      event before exit; parse the XML once in wizard mode.
- [x] CI: macOS runner, Python 3.13, ruff and mypy, a build-and-smoke job;
      derive the spec version from `src/version.py`.

## 2.2 — UX

- [x] Persistent "N tracks in M playlists selected" counter, Select
      all/none, Cmd-A, folder-level selection.
- [x] Empty states: tracklist hint and a three-step first-run guide.
- [x] Disable Convert with a reason instead of a modal error.
- [x] Plain preview summary ("2 files to convert, 1 missing; 144 MB needed,
      192 GB free"); highlight Missing rows.
- [x] Done dialog as the import hand-off: numbered Rekordbox steps, "Copy
      Import XML path", failed and missing groups expanded.
- [x] Replace the monospace Welcome/How-to text with a short stepped guide.
- [x] Edit mode: visible banner, rename to "Manage converted library…",
      context-menu actions as buttons, safe default on destructive confirms.
- [x] Import XML row: explicit Copy path and Reveal buttons.
- [x] Open Recent, Cmd-O / Cmd-R / Cmd-F. (Drag-and-drop XML: dropped.)
- [x] Persist window geometry, sash position, and sort column; stop
      resetting a user-dragged sash.
- [x] One monotonic progress bar with count, current file, and ETA; a
      "Loading XML…" state with parsing off the UI thread.
- [x] Clamp dialogs to the screen and lower the 1100 px preview minimum
      (`src/gui/layout.py:177`).
- [x] Block tree clicks while busy, or re-sync selection afterwards
      (`src/gui/shell.py:602`).
- [x] Coalesce tracklist rebuilds into one idle refresh; selecting 300
      playlists froze 4.5 s (`src/gui/playlists.py:198`). **(reproduced)**
- [x] Preserve search text and selection on Refresh; grey placeholder style
      (`src/gui/playlists.py:124`).
- [x] Feedback for File → Search for Rekordbox XML…, including "none
      found"; guard it in Edit mode (`src/gui/shell.py:378`).
- [x] Inline "never upsamples" helper text beside Max. quality.
- [x] Theme-aware error colour; text or icons alongside colour for status.
- [x] New window: an HTML page in macOS's web engine instead of Tk, in light
      and dark, with tick boxes, a status for every track, and Undo while
      managing the converted library.
- [ ] New window: try it on macOS 12 and with a second display.

## 3.0 — Reach

- [ ] Windows: path decoding, UNC paths, reserved filenames, platform
      config directories, CI runner, then the GUI.
- [ ] Developer ID signing, hardened runtime, and notarization in place of
      ad-hoc signing.
- [ ] Source relocation and orphan cleanup: match moved sources instead of
      re-converting everything as `… (2)` (`src/converter_manifest.py:880`).
- [ ] WAV metadata and richer ID3 for AIFF (BPM, key, comment, label,
      remixer); skip `Year="0"` / `TrackNumber="0"`.
- [ ] Optional preserved playlist folder hierarchy in the import XML.
- [ ] Optional content hash for freshness.
- [ ] CLI: `--yes`, `--quiet`, `--json`, multiple `--playlist`, documented
      exit codes.
