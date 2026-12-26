# How to use Simple Rekordbox Converter (macOS app v2.2.0)

Goal: new **WAV** or **AIFF** copies of a playlist, with cues, loops, beatgrid, rating, BPM, key, comments, colour, and tags, **without touching your originals**. The import playlist is named `{your playlist} [WAV]` or `{your playlist} [AIFF]`.

This guide is for the **packaged macOS app v2.2.0**. Menu names match **Rekordbox 7**; Rekordbox 6 is the same idea: export the collection, then use the **rekordbox xml** pane — never **File → Import**.

The pictures show made-up tracks. The app follows your Mac’s light or dark setting. Get the app from [GitHub Releases](https://github.com/slnnzmtl/rekordbox-playlist-converter/releases/tag/v2.2.0), or build this tree with `./scripts/build-macos-app.sh` (see [README.md](README.md)). Do not follow this guide against an older **v1.x** download.

---

## 1. Download, first launch, permissions, updates

1. Get **Simple Rekordbox Converter.app** (universal2) for **2.2.0** from [GitHub Releases](https://github.com/slnnzmtl/rekordbox-playlist-converter/releases/tag/v2.2.0), or build this repository (README → Build the .app).
2. **First launch.** The app is ad-hoc signed, so macOS (Gatekeeper) blocks the first start. On **macOS 15 or later**, try to open it once, then go to System Settings → **Privacy & Security**, scroll down and click **Open Anyway**. On **macOS 12 to 14**, right-click the `.app` → **Open**.
3. **Documents access.** macOS may ask for Documents access. If you decline, the app still opens and defaults to `~/rekordbox-converter` (choosing a folder in Documents yourself still works). With Documents allowed, the default output folder is `~/Documents/rekordbox-converter`.
4. **Welcome.** On first launch, read the short guide and choose whether to share anonymous usage analytics (the checkbox is **checked by default**; uncheck it to stay off; closing the dialog with Escape also leaves it off). **Get started**, or open the full in-app guide.

![Welcome on first launch](docs/images/macos-app-v4/welcome.png)

5. **Updates.** On launch the GUI may contact GitHub Releases. You can also use Help → **Check for Updates…**. That network call is separate from analytics. See [SECURITY.md](SECURITY.md).

Privacy details: [README.md](README.md#privacy) and [SECURITY.md](SECURITY.md).

---

## 2. Export your collection from Rekordbox

This app does not open Rekordbox’s internal database. It only reads an XML export.

1. Wait until analysis has finished on the tracks you care about.
2. **Rekordbox 7:** Preferences → Advanced → rekordbox xml → enable **Export BeatGrid information**.
3. **File → Export Collection in xml format**.
4. Save locally (for example `Documents/rekordbox/rekordbox.xml`). Avoid iCloud or Dropbox for a large export if you can.

**Reload:** after you change cues, grids, or playlists in Rekordbox, export again and choose **Reload** in the app (in the menu of the library’s name, or Command-R). Your ticks and searches stay.

---

## 3. Convert in the app

![Main window: library, playlists, tracks, format and folder](docs/images/macos-app-v4/main.png)

1. **Open the XML export:** **Open XML…** (later **Open another…** in the menu of the library’s name), or let **Find it for me** look in Documents and your home folder. The app remembers the last XML and output folder, and **File → Open Recent** lists the last eight.
2. **Tick playlists** on the left. Clicking the box or the name ticks or unticks it; a folder ticks every playlist in it; Shift-click ticks everything in between. **Only this playlist** is in the right-click menu. **Select all** and **Clear** are below the list.
3. **Untick tracks** you want to leave out. Ticks stay while you search, and ticked tracks that a search hides are converted too; the line beside **Tracks** says how many, and how many files were not found. **Source file** shows each file’s format and quality; “96 kHz → 48 kHz” means it will be reduced.
4. **Format and quality** at the bottom: WAV or AIFF, **up to** 16 or 24-bit and 44.1 or 48 kHz. These are limits, not targets: files above them are reduced, files below stay as they are.
5. **Save to:** the output folder. The import file is always `<output folder>/rekordbox-import.xml`; the menu of the folder’s name has **Change folder…**, **Show in Finder** and **Copy path of the import file**.
6. Click **Convert**. If it is greyed out, the reason is shown above it (no XML, nothing ticked, two ticked playlists with one name, or an output folder that cannot be used).

Shortcuts: Command-O opens a file, Command-R reloads, Command-F goes to the playlist search and then to the track search, Command-A ticks everything in the list you are in. In a list, the arrow keys move, Space ticks, and Left and Right close and open folders.

**Check before converting** then lists what would happen to every file. Nothing is written yet.

![Check before converting: actions, reasons, a missing file](docs/images/macos-app-v4/preview.png)

The first line sums it up, for example “157 files to convert, 1 missing. About 7.9 GB needed, 192 GB free.” What needs attention is listed first, and the buttons above the list show only one kind of row.

**Files changed outside this app** block Convert until you choose **Keep my file** or **Overwrite** for each, or for all. In the list, Left and Right switch between the two. A kept file is never written to, and the app asks again if its source or your settings change. Overwrite replaces it with a new conversion. Convert is also refused when disk space is insufficient or nothing can be converted.

| Action | Reason |
| --- | --- |
| Convert | Not converted yet; or the converted file is gone |
| Convert again | The source file changed; converted with another quality; the last conversion did not finish; a file is there, but not known to be complete; or a new version of the app writes files differently |
| Update tags | Details changed in Rekordbox (AIFF) |
| Skip | Already converted. Its details in the import file are still updated |
| Missing | Source file not found |
| Left out | The source file could not be read |
| Choose | Changed outside this app; or you kept your version, but the source or the settings changed |
| Keep / Overwrite | Your choice for such a file |

**What you get**

- Audio in `<output folder>/WAV/` or `…/AIFF/` as `<artist> - <track>`
- Hidden `.rekordbox-converter-manifest.json` (**version 2**)
- Import file `<output folder>/rekordbox-import.xml`
- Playlist inside that file named `{your playlist} [WAV]` or `[AIFF]`

Originals stay where they are. Re-run with the same output folder to refresh or add tracks.

---

## 4. Progress, cancel, finish report, Reveal

The track list shows **Waiting**, **Converting…** or **Done** for every track and follows along until you scroll; **Follow the conversion** brings it back. The bar at the bottom reads like “Converting 12 of 80 — <track> — about 3 min left”. **Cancel** keeps the files that are already written, and they are still added to the import file.

![Converting: a status for every track](docs/images/macos-app-v4/converting.png)

At the end the app says how many tracks were converted, lists each track with a problem and what to do about it, and shows the steps for Rekordbox with a **Copy path** button. **Show in Finder** opens the output folder.

![Finished, with one track that needs attention](docs/images/macos-app-v4/partial.png)

| Title | Meaning |
| --- | --- |
| 157 tracks converted | Everything worked |
| 155 of 157 tracks converted | Some are missing, failed, or changed meanwhile. The rest is ready to import |
| Nothing was converted | The report says why, for example a missing drive |
| Everything was converted already | Nothing had to be written |
| No tracks were converted | All of them failed or are missing |
| Cancelled | You cancelled and some track also had a problem. Without problems, a short note says how many were converted |
| The conversion stopped | Something stopped the whole run, for example a folder that could not be written; the reason is shown |

---

## 5. Bring it into Rekordbox

Do **not** use **File → Import**. Point Rekordbox at the **generated** Import XML, refresh, then copy the playlist into your library.

### Show the rekordbox xml pane (once)

1. **Preferences → View → Layout**.
2. Under **Media Browser**, check **rekordbox xml**.

### Point Rekordbox at this app’s XML

1. **Preferences → Advanced → Database**.
2. Under **rekordbox xml**, set **Imported Library** to `<output folder>/rekordbox-import.xml` — **not** your original collection export.
3. Close Preferences. You should see **rekordbox xml** in the browser tree.
4. If tracks do not show up, use the **refresh** control on the rekordbox xml library.

### Copy into your collection

1. Open **rekordbox xml** → **Playlists**.
2. Find `{your playlist} [WAV]` or `{your playlist} [AIFF]`.
3. Drag it onto **Playlists** in your main library, or right-click → **Import Playlist**.
4. Tracks only: **rekordbox xml → All Tracks**, select the audio rows, drag onto **Collection** (or right-click → **Import to Collection**).

If Rekordbox asks whether to load information from the library being imported, choose **Yes** so cues, loops, grid, BPM, key, comments, colour, and rating come across.

Play one track. Confirm it is on a disk Rekordbox can read.

### After import

- Analyze again only if waveforms are missing; cues and grid should already be there.
- **Do not move the output folder.** Rekordbox stores those paths.
- **New tracks later:** export XML again, convert with the same output folder, refresh **Imported Library**, then import the new rows.

---

## 6. Manage the converted library (safe removal)

When the output folder already holds a converted library, **Manage converted library…** appears at the bottom of the sidebar. It shows that **generated** library; your Rekordbox source XML stays read-only. A bar across the top says so while you are in it.

![Managing the converted library](docs/images/macos-app-v4/manage.png)

- Select tracks or playlists and click **Remove from playlist**, **Move to Trash…** or **Remove this playlist…**. Right-click has the same actions, and **Show in Finder** for a track file.
- What you remove stays in the list, struck through, with **Undo** beside it.
- Nothing changes on disk until **Save changes**. If files would go to the Trash, the app lists them first, and Return goes back instead of saving.
- **Cancel** leaves without changes; it asks first if there are any.
- After saving, tracks that are left in no playlist appear under **Unknown**.
- Converting and opening another library are locked meanwhile.

---

## 7. Troubleshooting and recovery

| Symptom | What to do |
| --- | --- |
| Gatekeeper blocks the app | macOS 15 or later: try to open it, then System Settings → Privacy & Security → **Open Anyway**. macOS 12 to 14: right-click → **Open**. (Ad-hoc signed build.) |
| Documents access denied | App still runs; default output is `~/rekordbox-converter`. **Save to → Change folder…** picks another. |
| “File not found” | Connect the drive the music is on; the app looks again by itself. If it stays, the file was moved or renamed: relocate it in Rekordbox, export again, and choose **Reload**. |
| “Your output folder … was not found” | It is on a drive that is not connected, or it was moved. Connect the drive and open the app again; your folder is kept until you choose another or convert to the one shown. |
| Convert disabled | The reason is shown above the button. |
| Blocked in preview | Choose **Keep my file** or **Overwrite** for files changed outside this app. Otherwise free disk space or fix missing sources, then convert again. |
| Help → Check for Updates… | Contacts GitHub Releases; may say up to date vs the latest **published** tag. See [SECURITY.md](SECURITY.md). |
| Folder refused / “unmanaged” | Do **not** delete only `.rekordbox-converter-manifest.json`. Back up or recreate the **whole** output library, or choose a new empty folder. |
| Old development v1 library | Refused the same way — no migration to manifest v2. Copy audio you need, then recreate the folder. |
| Mid-batch crash | Manifest v2 keeps unfinished writes incomplete; the next run can recreate or finish. |

**Compatibility evidence** (Rekordbox 6.8.5 / 7.2.18 on macOS; empty cells = untested): [docs/rekordbox-xml-import-checklist.md](docs/rekordbox-xml-import-checklist.md).

**Privacy / network:** [README.md](README.md#privacy), [SECURITY.md](SECURITY.md).

Live import is **verified on macOS** with Rekordbox **6.8.5** and **7.2.18**. This tool does not open Rekordbox’s database or write USB export media. MP3, AAC, and other lossy files are skipped. Generated playlists are **flat**.

In the app, **Help → How to Use…** shows the same click-path without screenshots.

---

## 8. CLI / Terminal (optional)

Most people should use the macOS app above. The CLI is for automation or non-macOS hosts.

You need Python 3.10+ and `ffmpeg` (`ffprobe` included). On a Mac with Homebrew:

```bash
brew install ffmpeg
# if needed:
brew install python@3.12
```

```bash
./rb-converter.py
```

You will be asked for the XML, playlists, output folder (default `./output`), format, and quality ceilings. Import XML is always `<that folder>/rekordbox-import.xml` (CLI `--output` can override).

CLI `--dry-run` prints the same conversion plan as the app’s preview, in more technical words. The files, cancelling, and manifest v2 recovery match the app.

```bash
./rb-converter.py \
  --xml ~/Documents/rekordbox/rekordbox.xml \
  --playlist "Dark forest duplicate" \
  --format aiff \
  --bit-depth 24 \
  --sample-rate 48000
```

| Option | Default | Meaning |
| --- | --- | --- |
| `--xml` | asked | Collection export |
| `--playlist` | asked | Exact playlist name |
| `--format` | `wav` | `wav` or `aiff` |
| `--bit-depth` | `24` | Max `16` or `24` (no upconvert) |
| `--sample-rate` | `48000` | Max `44100` or `48000` (no upconvert) |
| `--wav-dir` | `./output` | Shared library (`WAV\|AIFF/<artist> - <track>`) |
| `--output` | `<wav-dir>/rekordbox-import.xml` | Optional override |
| `--force` | off | Rebuild files that already match the profile |
| `--on-conflict` | stop | `keep` or `overwrite` converted files changed outside this app |
| `--dry-run` | off | Print the conversion plan; write nothing |
| `--analytics` | unset | `on` or `off`; persist consent (alone exits after saving) |
