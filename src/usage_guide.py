"""In-app guides for the Simple Rekordbox Converter GUI, as structured text.

The Welcome and How to Use dialogs render these with bold headings and
numbered steps; ``guide_as_text`` gives the same content as plain text.
"""

from __future__ import annotations

from dataclasses import dataclass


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


def guide_as_text(guide: Guide) -> str:
    """Plain-text rendering: numbered steps, indented bodies."""
    lines = [guide.title, "", guide.intro]
    for section in guide.sections:
        lines.append("")
        if section.heading:
            lines += [section.heading, ""]
        number = 0
        for step in section.steps:
            if step.title and section.numbered:
                number += 1
                lines.append(f"{number}. {step.title}")
            elif step.title:
                lines.append(f"• {step.title}")
            if step.body:
                indent = "   " if step.title else ""
                lines.append(f"{indent}{step.body}")
    if guide.footer:
        lines += ["", guide.footer]
    return "\n".join(lines).strip() + "\n"


WELCOME_GUIDE = Guide(
    title="Welcome to Simple Rekordbox Converter",
    intro=(
        "Makes WAV or AIFF copies of a Rekordbox playlist, with cues, loops, "
        "beatgrid, rating, BPM, key, comments, colour and tags, without "
        "touching your originals."
    ),
    sections=(
        GuideSection(
            heading="",
            steps=(
                GuideStep(
                    "Export from Rekordbox",
                    "File → Export Collection in xml format. In Rekordbox 7, "
                    "first turn on Preferences → Advanced → rekordbox xml → "
                    "Export BeatGrid information.",
                ),
                GuideStep(
                    "Convert here",
                    "Choose that XML, select playlists, check the output folder "
                    "and format, then Convert. Review the preview and confirm.",
                ),
                GuideStep(
                    "Import into Rekordbox",
                    "Not File → Import. Set Preferences → Advanced → Database → "
                    "Imported Library to this app’s rekordbox-import.xml, then "
                    "drag the [WAV] or [AIFF] playlist from the rekordbox xml "
                    "pane into Playlists.",
                ),
            ),
        ),
    ),
    footer=(
        "The app checks GitHub for updates. Every step in detail: "
        "Help → How to Use…"
    ),
)

USAGE_GUIDE = Guide(
    title="How to convert a playlist (Rekordbox 6 and 7)",
    intro=(
        "This app makes new WAV or AIFF copies of a playlist, with cues, loops, "
        "beatgrid, rating, BPM, key, comments, colour and tags, without "
        "touching your originals. The import playlist is named "
        "“{your playlist} [WAV]” or “{your playlist} [AIFF]”. Menu names "
        "match Rekordbox 7; Rekordbox 6 is the same idea. Lossy files are "
        "skipped, and generated playlists are flat."
    ),
    sections=(
        GuideSection(
            heading="Export your collection from Rekordbox",
            steps=(
                GuideStep(
                    "Let analysis finish",
                    "Wait until the tracks you care about are analysed.",
                ),
                GuideStep(
                    "Include the beatgrid (Rekordbox 7)",
                    "Preferences → Advanced → rekordbox xml → Export BeatGrid "
                    "information.",
                ),
                GuideStep(
                    "Export",
                    "File → Export Collection in xml format. Save it on this "
                    "Mac, for example Documents/rekordbox/rekordbox.xml; avoid "
                    "iCloud or Dropbox for a large export.",
                ),
                GuideStep(
                    "After changes, export again",
                    "Then click Refresh in this app, or choose File → Refresh.",
                ),
            ),
        ),
        GuideSection(
            heading="Convert in this app",
            steps=(
                GuideStep(
                    "Choose the XML export",
                    "Browse… next to Rekordbox XML, or File → Search for "
                    "Rekordbox XML… to find it.",
                ),
                GuideStep(
                    "Select playlists and tracks",
                    "Click a folder’s name to select every playlist in it. "
                    "The line under the lists counts what is selected.",
                ),
                GuideStep(
                    "Check the output folder",
                    "Import XML is always <output folder>/rekordbox-import.xml.",
                ),
                GuideStep(
                    "Choose Format and Max. quality",
                    "WAV or AIFF; 16 or 24-bit, 44.1 or 48 kHz. These are "
                    "maximums: 16-bit stays 16-bit, 44.1 kHz stays 44.1 kHz.",
                ),
                GuideStep(
                    "Convert, review, confirm",
                    "If Convert is greyed out, the reason is shown beside it. "
                    "The preview lists each file’s action, quality and size, "
                    "and what is needed and free on the disk. Cancel keeps "
                    "the files already written.",
                ),
            ),
        ),
        GuideSection(
            heading="Bring it into Rekordbox",
            steps=(
                GuideStep(
                    "Not File → Import",
                    "Rekordbox reads this app’s XML through the rekordbox xml "
                    "pane instead.",
                ),
                GuideStep(
                    "Show the rekordbox xml pane (once)",
                    "Preferences → View → Layout → Media Browser → rekordbox xml.",
                ),
                GuideStep(
                    "Point Rekordbox at this app’s XML",
                    "Preferences → Advanced → Database → rekordbox xml → "
                    "Imported Library: <output folder>/rekordbox-import.xml "
                    "(not your own export). The Done dialog has a button that "
                    "copies this path.",
                ),
                GuideStep(
                    "Import the playlist",
                    "rekordbox xml → Playlists → drag {your playlist} [WAV] or "
                    "[AIFF] onto Playlists, or right-click → Import Playlist. "
                    "If asked whether to load information from the library "
                    "being imported, choose Yes.",
                ),
            ),
        ),
        GuideSection(
            heading="After import",
            numbered=False,
            steps=(
                GuideStep(
                    "Don’t move the output folder",
                    "Rekordbox stores those paths. Analyse again only if "
                    "waveforms are missing.",
                ),
                GuideStep(
                    "New tracks later",
                    "Export the XML again, convert with the same output folder, "
                    "refresh Imported Library, then import the new rows.",
                ),
                GuideStep(
                    "Manage converted library",
                    "With an Import XML and its manifest in the output folder, "
                    "this button appears below Import XML. Remove playlists "
                    "or tracks, then Save or Cancel. Your own Rekordbox XML is "
                    "never changed.",
                ),
                GuideStep(
                    "Keep the hidden manifest",
                    "Deleting only .rekordbox-converter-manifest.json makes "
                    "the folder unusable: back up or recreate the whole output "
                    "library, or choose a new empty folder.",
                ),
            ),
        ),
        GuideSection(
            heading="Troubleshooting and privacy",
            numbered=False,
            steps=(
                GuideStep(
                    "Blocked by macOS",
                    "The app is ad-hoc signed: right-click it → Open. If you "
                    "decline Documents access, it uses ~/rekordbox-converter.",
                ),
                GuideStep(
                    "Preview won’t convert",
                    "Choose Keep my file or Overwrite for files changed "
                    "outside this app, free up disk space, or check that the "
                    "sources still exist.",
                ),
                GuideStep(
                    "Network and analytics",
                    "Help → Check for Updates… contacts GitHub Releases. "
                    "Anonymous usage analytics is optional (Help → Share "
                    "anonymous usage analytics): no titles, artists, paths, "
                    "playlist names, XML or accounts are sent.",
                ),
            ),
        ),
    ),
    footer="Screenshots and more detail: USAGE.md in the project on GitHub.",
)
