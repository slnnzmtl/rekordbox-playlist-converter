"""The words of the Welcome and How to Use dialogs.

They name the buttons and menu items of the window, so they change with it.
"""

from __future__ import annotations

from dataclasses import dataclass

from update_check import GITHUB_OWNER, GITHUB_REPO


@dataclass(frozen=True)
class GuideStep:
    """One step: a short bold title and its text. No title: a paragraph."""

    title: str
    body: str = ""


@dataclass(frozen=True)
class GuideSection:
    heading: str
    steps: tuple[GuideStep, ...]
    numbered: bool = True


@dataclass(frozen=True)
class Guide:
    title: str
    intro: str
    sections: tuple[GuideSection, ...]
    footer: str = ""
    links: tuple[tuple[str, str], ...] = ()  # text and address


WELCOME = Guide(
    title="Welcome to Simple Rekordbox Converter",
    intro=(
        "Makes WAV or AIFF copies of your Rekordbox playlists. Cues, loops, beatgrid, "
        "ratings and tags come along. Your originals are never touched."
    ),
    sections=(
        GuideSection(
            heading="",
            steps=(
                GuideStep(
                    "Export from Rekordbox",
                    "File → Export Collection in xml format. In Rekordbox 7, first turn on "
                    "Preferences → Advanced → rekordbox xml → Export BeatGrid information.",
                ),
                GuideStep(
                    "Convert here",
                    "Open that XML, tick the playlists you want, pick a format, then "
                    "Convert. You see a preview before anything is written.",
                ),
                GuideStep(
                    "Import into Rekordbox",
                    "Not with File → Import. Set Preferences → Advanced → Database → "
                    "Imported Library to this app’s rekordbox-import.xml, then drag the "
                    "[WAV] or [AIFF] playlist from the rekordbox xml pane into Playlists.",
                ),
            ),
        ),
    ),
    footer="The app checks GitHub for updates.",
)
STATISTICS_OFFER = "Help improve the app by sending anonymous usage statistics."
STATISTICS_PRIVACY = (
    "No track titles, artists, paths, playlist names, XML, or accounts are collected. "
    "Events carry a random install id. You can change this later in the Help menu."
)

USAGE = Guide(
    title="How to convert a playlist (Rekordbox 6 and 7)",
    intro=(
        "This app makes new WAV or AIFF copies of your playlists, with cues, loops, "
        "beatgrid, rating, BPM, key, comments, colour and tags, without touching your "
        "originals. In Rekordbox the new playlist is named “{your playlist} [WAV]” or "
        "“{your playlist} [AIFF]”. Menu names match Rekordbox 7; Rekordbox 6 is the same "
        "idea. Lossy files such as MP3 are skipped, and the new playlists are not in "
        "folders."
    ),
    sections=(
        GuideSection(
            heading="Export from Rekordbox",
            steps=(
                GuideStep(
                    "Let analysis finish",
                    "Wait until the tracks you care about are analysed.",
                ),
                GuideStep(
                    "Include the beatgrid (Rekordbox 7)",
                    "Preferences → Advanced → rekordbox xml → Export BeatGrid information.",
                ),
                GuideStep(
                    "Export",
                    "File → Export Collection in xml format. Save it on this Mac, for "
                    "example Documents/rekordbox/rekordbox.xml; avoid iCloud or Dropbox "
                    "for a large export.",
                ),
                GuideStep(
                    "After changes, export again",
                    "Then choose File → Reload in this app. Your ticks stay.",
                ),
            ),
        ),
        GuideSection(
            heading="Convert in this app",
            steps=(
                GuideStep(
                    "Open the XML export",
                    "File → Open…, or File → Search for Rekordbox XML… to find it.",
                ),
                GuideStep(
                    "Tick playlists and tracks",
                    "Tick a folder to tick every playlist in it. Untick any track you want "
                    "to leave out.",
                ),
                GuideStep(
                    "Choose format and quality",
                    "WAV or AIFF; up to 16 or 24-bit, 44.1 or 48 kHz. Files above this "
                    "limit are reduced. Files below it stay as they are.",
                ),
                GuideStep(
                    "Check the output folder",
                    "The new files and rekordbox-import.xml go there. Its menu changes the "
                    "folder or shows it in Finder.",
                ),
                GuideStep(
                    "Convert, review, confirm",
                    "If Convert is greyed out, the reason is shown above it. The preview "
                    "lists what happens to each file, and the space needed and free on "
                    "the disk. Cancel keeps the files that are already written.",
                ),
            ),
        ),
        GuideSection(
            heading="Import into Rekordbox",
            steps=(
                GuideStep(
                    "Not File → Import",
                    "Rekordbox reads this app’s XML through the rekordbox xml pane instead.",
                ),
                GuideStep(
                    "Show the rekordbox xml pane (once)",
                    "Preferences → View → Layout → Media Browser → rekordbox xml.",
                ),
                GuideStep(
                    "Point Rekordbox at this app’s XML",
                    "Preferences → Advanced → Database → rekordbox xml → Imported Library: "
                    "rekordbox-import.xml in the output folder, not your own export. "
                    "“Copy path” in this app copies where it is.",
                ),
                GuideStep(
                    "Import the playlist",
                    "rekordbox xml → Playlists → drag {your playlist} [WAV] or [AIFF] onto "
                    "Playlists, or right-click → Import Playlist. If asked whether to load "
                    "information from the library being imported, choose Yes.",
                ),
            ),
        ),
        GuideSection(
            heading="After the import",
            numbered=False,
            steps=(
                GuideStep(
                    "Don’t move the output folder",
                    "Rekordbox stores those paths. Analyse again only if waveforms are "
                    "missing.",
                ),
                GuideStep(
                    "New tracks later",
                    "Export the XML again, convert with the same output folder, refresh "
                    "Imported Library in Rekordbox, then import the new playlists.",
                ),
                GuideStep(
                    "Manage converted library…",
                    "Once something is converted, this button lets you remove playlists or "
                    "tracks from the converted library. Nothing changes until you save, "
                    "and your own Rekordbox XML is never changed.",
                ),
                GuideStep(
                    "Keep the hidden manifest",
                    "Deleting only .rekordbox-converter-manifest.json makes the folder "
                    "unusable: back up or recreate the whole output library, or choose a "
                    "new empty folder.",
                ),
            ),
        ),
        GuideSection(
            heading="Problems and privacy",
            numbered=False,
            steps=(
                GuideStep(
                    "Blocked by macOS",
                    "On macOS 15 or later, try to open the app, then click Open Anyway in "
                    "System Settings → Privacy & Security. On macOS 12 to 14, right-click "
                    "the app → Open. If you do not allow access to Documents, the app uses "
                    "the folder rekordbox-converter in your home folder.",
                ),
                GuideStep(
                    "The preview does not let you convert",
                    "Choose Keep my file or Overwrite for files changed outside this app, "
                    "free up disk space, or check that the original files still exist.",
                ),
                GuideStep(
                    "Network and statistics",
                    "The app asks GitHub for updates when it starts, and when you choose "
                    "Check for Updates… in the Help menu. Send Anonymous Usage Statistics in "
                    "the same menu is up to you: no titles, artists, paths, playlist names, "
                    "XML or accounts are sent.",
                ),
            ),
        ),
    ),
    links=(
        (
            "Screenshots and more on GitHub",
            f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/blob/master/USAGE.md",
        ),
    ),
)
