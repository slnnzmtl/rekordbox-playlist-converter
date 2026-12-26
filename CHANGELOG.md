# Changelog

## 2.2.0

The app has a completely new window, in light and dark. It now needs **macOS 12
or later**; on an older Mac, stay on 2.1.0. Output libraries and preferences
from 2.x keep working, files are converted exactly as in 2.1.0, and the command
line is unchanged. One thing to know before converting: ticked tracks that a
search hides are now converted too.

**New window**

- Playlists in a sidebar over the full height, tracks beside it, and format,
  quality, folder and **Convert** in one line below. It follows the Mac's light
  or dark setting.
- The library's name and the folder's name are menus: open another, reload,
  change the folder, show it in Finder, copy the path of the import file.
- Tick boxes for playlists and tracks. Clicking a playlist's name ticks it, a
  folder ticks everything in it, Shift-click ticks a range, and **Only this
  playlist** is in the right-click menu.
- Ticks stay while you search. Ticked tracks that a search hides are now
  converted too, and the window says how many are hidden.
- A track's format and quality are in one column, with an arrow when it will be
  reduced to your limit (“96 kHz → 48 kHz”). Files that were not found are
  counted beside the heading.
- Files on a drive that you connect or remove while the app is open are looked
  for again by themselves. Before, they stayed “File not found” until a reload.
- Everything works from the keyboard: arrows, Space, Command-A, Command-O
  (open), Command-R (reload), Command-F (search playlists, then tracks).
- File menu with Open…, Open Recent and Reload (was **Refresh**).
- The window's size and position, the divider and the sorting are kept after a
  restart.
- The XML and the output folder are chosen in the file dialog; their paths can
  no longer be typed.
- Welcome and **How to Use…** are a short guide in steps.
- **Search for Rekordbox XML…** says so when it finds nothing.
- **Send Anonymous Usage Statistics** in the Help menu is the new name of
  **Share anonymous usage analytics**. Your choice is kept.
- The guides say how to open the app on macOS 15 or later, where right-click →
  Open no longer works: **Open Anyway** in System Settings → Privacy & Security.

**Converting**

- Every track shows Waiting, Converting or Done, and one progress bar runs
  from start to finish with the time left.
- The preview starts with a plain summary, lists problems first, and filters
  by what will happen. The reason for each action is always there in full.
  Files changed outside the app ask for **Keep my file** or **Overwrite** in
  the list itself, and nothing is preselected.
- Convert is greyed out while it cannot run, with the reason above it.
- The report says what to do about each track with a problem, then shows the
  steps for Rekordbox with a **Copy path** button.

**Managing the converted library** (was **Edit**)

- What you remove stays visible, struck through, with **Undo** until you save.
- Buttons for removing playlists and tracks beside the right-click menu.
- When a playlist lists the same track twice, the line you remove is the one
  that goes. Before, it was always the first.
- Return no longer confirms moving files to the Trash, and a file in several
  playlists is counted once.

**Faster and safer**

- The XML is read in the background and selecting stays instant with 10,000
  tracks.
- **Reload** keeps searches and ticks; tracks added to a fully ticked playlist
  are ticked too.
- Return no longer confirms closing the window during a conversion or with
  unsaved changes.
- On the first start, macOS asks about Documents before the app looks for your
  XML, so the search no longer misses it.
- An output folder on a drive that is not connected is kept. Before, opening an
  XML without the drive stored the default folder over yours, so later
  conversions went there even with the drive back. The same holds for a folder
  in Documents that macOS does not let the app use.
- While another folder stands in for yours, the window says so and why. It
  becomes your folder only when you choose it or convert to it.

## 2.1.0

One bad track no longer stops a batch, changed files can be kept or
overwritten, and lowering the sample rate or bit depth sounds better. Output
libraries and preferences from 2.0.x keep working.

- A track that cannot be read or converted (MP3, damaged file, streaming entry)
  no longer stops the whole batch. The preview lists it with the reason, the
  rest converts, and the report shows it as failed. A track converted earlier
  keeps its place in the playlist.
- Starting a conversion into a large output folder is much faster: the check
  before writing took over two minutes at 4,000 files and is now instant.
- Edit mode: when saving fails, the import XML is restored and Save can be
  tried again. Audio that cannot be put back is kept, and the error says where.
- Edit mode works when the output folder's accented name is spelled
  differently in the XML and on disk.
- Preferences written by a newer version are left alone, and the app says so
  when a setting could not be saved. Unknown settings are kept, and a corrupt
  file is moved to `preferences.json.corrupt`.
- A converted file changed outside the app no longer blocks the whole run: choose
  **Keep my file** or **Overwrite** in the preview, or `--on-conflict` in the
  CLI. A kept file is never written to unless you choose Overwrite, and if that
  run is cancelled or fails, the app asks again next time. Version
  2.0.1 and older cannot open a library that has kept files.
- Copying a library to a FAT32 or exFAT drive no longer marks every file as
  changed.
- Better sound when the sample rate is lowered: high frequencies no longer fold
  back into the audible range. This takes a few seconds longer per hi-res track.
- 24-bit tracks converted to 16-bit are dithered, which removes distortion in
  quiet passages. 16-bit tracks that keep their sample rate are still copied
  exactly.
- Mono tracks are no longer 3 dB quieter than the original.
- These changes apply to new conversions; files you already converted stay as
  they are. The CLI `--force` option converts them again.
- The bundled ffmpeg is a fixed release (9.1) with verified checksums.
- Running the app from source with Tk 9 (Homebrew and newer Python builds) no
  longer crashes when background work updates the window.
- Only one conversion or edit can write to an output folder at a time; a second
  one gets a clear message. Temporary files left by a crash are removed at the
  next conversion or edit once they are an hour old.
- Tracks too long for a WAV or AIFF file (over 4 GB) are skipped with a reason
  before anything is converted.
- The free-space check counts files being replaced, so a rerun no longer asks
  for room for the whole library again. It also counts temporary copies.
- Files with several audio streams are converted from the first one, the one the
  quality shown in the preview is read from.
- Preparing several playlists reads each shared track once.
- Searching for a Rekordbox XML no longer follows linked folders, which could
  loop forever, lists each file once, and gives up after 30 seconds.
- Update check: prerelease versions sort correctly (`2.1.0-beta.2` before
  `2.1.0`).
- CLI: `--dry-run` exits with 1 when the conversion would be blocked, and the
  interactive mode reads the XML once.
- Progress saves during a conversion copy the manifest safely while other
  tracks finish.

## 2.0.1

Fixes for damaged sources, lost selections and XML loading. Output libraries and
preferences from 2.0.0 keep working.

- Damaged sources fail with a clear error instead of producing a short file
  that is then reused: FLAC/AIFF/WAV files cut short by more than 0.05 s and
  FLAC frames that do not decode are detected. A FLAC that does not store its
  length is judged by decode errors alone. Files converted by 2.0.0 are not
  re-checked.
- ffmpeg no longer reads the terminal, so a stray keypress cannot cut a track
  short, and heavy ffmpeg error output no longer hangs a track until timeout.
- 32/64-bit float sources convert at up to 24-bit (they dropped to 16-bit).
- A track whose source is missing keeps its place in the generated playlist
  while its converted file exists.
- New output names are capped so long artist/title pairs fit the filesystem
  limit. Files already converted under a longer name keep it.
- CLI: the default `./output` folder is accepted on first run.
- CLI on Windows: `file://localhost/C:/…` and UNC Locations are decoded
  (covered by unit tests only; not yet run on Windows).
- GUI: searching no longer shrinks the selection. Clearing a track search
  restores the picked tracks, playlists stay selected across searches, and
  adding a playlist keeps tracks picked in the others. Convert still acts on
  the highlighted rows; a plain click or right-click still replaces the whole
  selection. In Edit mode only playlists in view stay selected.
- GUI: two playlists with the same name in one folder no longer break loading.
  Later copies are labelled `#2`, and Convert asks you to rename one first.
- GUI: Return in the Rekordbox XML field loads that file, and Convert loads an
  edited path first instead of converting the previous file. A file that cannot
  be loaded is reported in a dialog.
- Closing the Welcome dialog without choosing now leaves analytics off (the
  checkbox is still checked by default).
- Analytics: reporting never blocks the window, an event is no longer resent in
  a loop when its queue file cannot be written, and only a plain version number
  is taken from the XML. Docs now mention the random install id.
- Update check: the download link always points at this project's releases.

## 2.0.0

First public release of the v2 workflow and **manifest v2**. Rollback: keep
the previous `.app` and output library; this release refuses unreleased v1
manifests (back up or recreate the **whole** output folder, or choose a new
empty folder).

Live import is **verified on macOS** with Rekordbox **6.8.5** and **7.2.18**. Packaged macOS app smoke for **2.0.0**
(`ae9de0e3da0e683ca2a89e95796ee32890ba8339`) is recorded as **pass**, including Help → Check for Updates… (recorded
up to date versus then-published GitHub latest v1.2.0). Evidence:
[docs/rekordbox-xml-import-checklist.md](docs/rekordbox-xml-import-checklist.md)
(empty cells = untested).

- Closing the window or using macOS Quit during a conversion asks to cancel,
  then quits after cancel finishes without a Done or error dialog; declining
  leaves the job running.
- The playlist/tracklist split stays at one-third playlist width, caps the
  playlist column, and restores that ratio when the window shrinks (it no
  longer collapses after a wide-window cap).
- The Done / Partial track table sizes the Track column to the longest
  playlist status header so the header is not clipped.
- Confirmation dialogs show **Yes** then **No** (Return still confirms; Escape
  and the window close control still decline).
- Convert no longer fails with **Output destination conflict since preview**
  when the output library already has a track under a different Unicode
  spelling of the same filename (NFC vs NFD, e.g. accented titles on external
  SSDs) than the planned destination—common after quitting mid-conversion;
  re-preparing alone could not clear it. Complements the 1.1.0 fix for NFC/NFD
  **source** path collisions; this is the **output** execute-inventory check.
- Output-folder validation no longer treats unrelated nested WAV/AIFF under a
  parent folder (for example Documents) as a leftover converter library; only
  root `rekordbox-import.xml` or files directly in `WAV/` / `AIFF/` count.
- First-launch welcome modal with a short how-to guide and opt-in checkbox for
  anonymous usage analytics (checked by default; creates preferences on
  dismiss). Documents/XML discovery waits until Welcome is closed (and until
  the full usage guide is closed if opened from Welcome) so the collection
  chooser cannot open on top of it.
- GUI and CLI share the same Done / Partial / Failed / Cancelled batch title;
  finish-table Failed Detail uses `source → dest: error` like the CLI Failed
  list; playlist accordion headers include missing-skipped counts.
- Done / Partial finish reports show a resizable track-status table grouped by
  playlist (status line as tree header, collapsed by default; wide Track column),
  with import steps below; reports without per-track results still use a
  scrollable line list.
- Conversion preview lists missing source files in the table (Missing /
  Source file is missing), disables Convert when there is nothing to convert,
  and shows about how much disk space audio writes need when space is OK.
- Opt-in anonymous usage analytics: Welcome checkbox (checked by default) or
  Help checkbutton or `--analytics on|off`; one `install` event on first
  opt-in, `conversion_completed` after successful writes (includes aggregate
  `input_file_types` source-extension counts), and `conversion_failed` after
  a failed job with a closed reason (`xml_parse` / `encode` / `config` /
  `unknown`); failed POSTs are queued in `analytics_queue.json` beside
  preferences and retried until success (held while opted out; HTTP 4xx drops
  that event so the queue can advance); privacy docs in README, USAGE, SECURITY.
- Preview Action for a first conversion (dest reserved, never written) is
  **Convert** / Not converted yet; **Recreate missing** remains when a prior
  complete or incomplete assignment’s file is gone. The Done report counts
  those first writes as converted/copied, not recreated.
- Conversion preview omits Destination and Write columns (Action + Reason
  remain; Format directory still shown in CLI dry-run).
- Save Import XML confirmation lists Unknown (no-playlist) tracks moved to Trash.
- Manifest V2 planning and checkpoints scale better for large output libraries:
  live dest-owner indexing, one disk inventory scan per batch, time-based
  ordered checkpoint persistence, and single-load library open with content
  fingerprints. Execute re-checks the fingerprint and dest inventory before
  the prebatch save; persist failures surface as `CliError`; periodic
  checkpoints are requested atomically; Import XML edit treats repeated Keys
  as a multiset. Public JSON schema and durability rules are unchanged.
- Preview shows input, format, action, classifier reason, quality, and size
  (GUI omits Destination and Write; CLI `--dry-run` also prints the Format
  directory). Convert is blocked on unresolved destination conflicts,
  insufficient disk space, or when there is nothing to convert. GUI and CLI
  `--dry-run` share the same labels.
- On a complete success rerun, generated `[WAV]`/`[AIFF]` playlist Keys are
  rewritten to the current source order (reorder, remove, insert, repeats).
  Missing, failed, and conflicted tracks are omitted from the generated
  playlist; the NODE is still created or refreshed from successful dests.
  When no track succeeded, the playlist NODE is left unchanged (or not
  created). Partial runs still title the report Partial. Mixed batches name
  which playlists were written and are safe to import.
- The conversion report counts converted, copied, PCM-rebuilt,
  metadata-refreshed, reused, recreated, missing, conflicting, and failed
  outputs; mixed batches keep successes visible.
- Automated Import XML round-trips cover ratings, BPM, key, comments, colour,
  supported TRACK attributes, unknown fields and children, memory/hot/loop
  marks, constant and variable-tempo grids, playlist order and repeated Keys,
  flat `[WAV]`/`[AIFF]` nodes, and metadata refresh of an existing collection
  entry (TrackID / Keys preserved) for WAV and AIFF from Rekordbox 6- and
  7-style PRODUCT versions.
- Failed encode lines include source and destination (`src → WAV/out.wav: …`).
- The GUI may contact GitHub Releases to check for updates (not gated by
  analytics). Optional analytics is documented above and in README / SECURITY.
- Manifest **v2** is the first released converter-library contract. Unreleased v1
  and unknown future versions are refused; leftover managed audio still causes
  folder validation to reject the library, so recreate the whole development
  output library or choose a new empty folder (deleting only
  `.rekordbox-converter-manifest.json` is not enough). Reruns classify explicit
  actions from source, metadata, output, and recipe signatures: reuse, refresh
  XML, update AIFF metadata, rewrite container, transcode, recreate missing,
  in-place skip, or conflict. Preview and execute share a frozen preflight
  Decision plus filesystem snapshots; execute does not reclassify before write.
  Mutating writes save incomplete first, then persist complete signatures after
  a successful replace. WAV/AIFF metadata freshness is committed only after
  Import XML succeeds. Mid-batch checkpoints and the final save keep unfinished
  mutations incomplete on disk so a crash cannot look like an external edit.
  Conflicts are not overwritten and keep existing Import XML / playlist keys.

- GUI **Unknown** playlist lists collection tracks that are not in any playlist.
- GUI tracklist shows artist and title without a file-extension suffix;
  track search still matches format and filename.
- GUI tracklist hover shows each track’s file path.
- GUI **Edit** mode for a generated Import XML: multi-select tracks, remove
  playlists or tracks from the draft, Save confirms pending actions then updates
  XML/manifest and moves owned audio to Trash, Cancel discards. Source Rekordbox
  XML stays read-only.
- App display name is **Simple Rekordbox Converter**. Selectable WAV/AIFF output with
  quality ceiling (defaults WAV / **24** / **48000**); never upconvert. Format-flat
  layout under `WAV|AIFF/<artist> - <track>`; sticky manifest keeps per-source
  destinations stable; deleting the manifest refuses the folder. Default output
  folder is `rekordbox-converter` (Documents when allowed). Import XML collection
  tracks refresh on rerun (same Location) while preserving TrackID / playlist keys.
- Batch convert encodes each unique source once; Import XML is
  `<wav-dir>/rekordbox-import.xml` (CLI `--output` override). GUI preview before
  write; CLI `--dry-run`. Success offers Reveal output folder. Track failures
  and filename collisions skip with warnings; cancel after encode still writes
  Import XML for successes.
- Unique-track and prepare (ffprobe) run up to **4** workers in parallel. Cancel
  stops in-flight encodes. GUI tracklist (Track / Format / Bit depth / Sample rate /
  Rating) drives selection; folder tree + dual search; off-thread output-folder
  validation; scrollable error/missing dialogs; centered window and dialogs.
- Preferences: `library_dir` (legacy `wav_dir` read-only); save failures show on the
  status line without aborting convert. Prepare rejects invalid format / bit depth /
  sample rate instead of silently coercing.
- Internal: `convert/` package (`plan` / `preview` / `prepare` / `write` /
  `format_policy` / `quality` / `paths` / `encode`) with shared
  `prepare_batch` + `execute_prepared`; `rb_playlist_to_wav` is CLI-only; tests
  import owning modules. GUI in `gui/` mixins behind `gui.runtime`; prepare thread
  uses `_PrepareHandoff` (no ephemeral `_convert_*` on the app). Workers /
  CDJ helpers / cancel pools cleaned up; `gui_prefs/` and typed playlist refs.

## 1.2.0

- Output WAVs are always **CDJ-safe**: 16-bit / 44.1 kHz / stereo `WAVE_FORMAT_PCM` with only `fmt ` and `data` chunks (no `WAVE_FORMAT_EXTENSIBLE`, no LIST/INFO metadata).
- Stop copying source WAVs as-is unless they already match that profile; re-encode extensible, non-44.1 kHz, non-stereo, or non-16-bit WAVs.
- Skip existing dest files only when they are already CDJ-safe (not merely any PCM WAV).
- Refuse in-place conversion when a playlist source path is the same as the dest and the file is not CDJ-safe (originals stay untouched).
- GUI remembers the last Rekordbox XML and limits auto-search to home plus Documents (with the existing Documents-access fallback).

## 1.1.1

- App icon from the new rpc-logo-white mark, inset to Apple's 824/1024 Dock grid and clipped to a macOS squircle (`.app` via `iconutil` or handmade ICNS, plus a 256px Tk window icon).
- GUI remembers the last WAV folder and Import XML path between launches.

## 1.1.0

- Help → Check for Updates (GitHub Releases) with an in-app notification modal.
- App version shown under the application title.
- Fix NFC/NFD source path collision detection on macOS.
- Share a single output root when converting multiple playlists in one run.
- Clearer GUI finish path when a run performs zero conversions.

## 1.0.0

First public release.

- CLI (`rb-converter.py`) converts Rekordbox playlist lossless tracks to WAV and writes an import XML with cues, beatgrid, rating, BPM, and tags preserved.
- macOS universal2 app (**Simple Rekordbox Converter**) with bundled static ffmpeg/ffprobe (ad-hoc signed).
- Supports Rekordbox 6 and 7 XML exports (FLAC, ALAC, AIFF; WAV copied as-is).
- Licensed under GPL-3.0-or-later.
