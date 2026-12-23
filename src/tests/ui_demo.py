"""An invented library with real short audio files, for screenshots and tests."""

from __future__ import annotations

import subprocess
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import quoteattr

# title: (extension, bits, rate, stars); None as bits: the file does not exist
TRACKS: dict[str, tuple[str, int | None, int, int]] = {
    "Demo Artist - First Light": ("flac", 16, 44100, 5),
    "Demo Artist - Second Wind": ("flac", 24, 48000, 3),
    "Nora Vale - Slow Machines (Extended Mix)": ("wav", 16, 44100, 0),
    "Nora Vale - Static Bloom": ("aiff", 16, 44100, 4),
    "The Lanterns - Harbour": ("flac", 24, 96000, 0),
    "The Lanterns - A Rather Long Title That Has To Be Cut Off Somewhere (Live at the Old Pier, 2019)": ("wav", 24, 48000, 2),
    "Osk - Gone Missing": ("flac", None, 44100, 1),
}
# Folder names end with "/"; a playlist lists numbers of TRACKS.
PLAYLISTS: list = [
    ("Summer tour/", [
        ("Warm up/", [("Early doors", [0, 1, 2]), ("Second hour", [3, 4])]),
        ("Peak time", [1, 5, 6, 0]),
        ("Closing", [2, 3]),
    ]),
    ("Radio show", [0, 4, 5]),
]


def make_audio(path: Path, bits: int, rate: int, seconds: float = 0.5) -> None:
    codec = {"flac": ["-sample_fmt", "s16" if bits == 16 else "s32"],
             "wav": ["-c:a", f"pcm_s{bits}le"], "aiff": ["-c:a", f"pcm_s{bits}be"]}
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=duration={seconds}:sample_rate={rate}",
         "-ac", "2", *codec[path.suffix[1:]], str(path)],
        check=True,
    )


def demo_library(folder: Path) -> Path:
    """Write the audio files and rekordbox.xml into *folder*; return the XML."""
    folder.mkdir(parents=True, exist_ok=True)
    tracks = []
    for number, (label, (ext, bits, rate, stars)) in enumerate(TRACKS.items(), 1):
        path = folder / f"track {number}.{ext}"
        if bits is not None:
            make_audio(path, bits, rate)
        artist, title = label.split(" - ", 1)
        tracks.append(
            f'<TRACK TrackID="{number}" Name={quoteattr(title)} Artist={quoteattr(artist)}'
            f' Location="file://localhost{quote(str(path))}" Kind="{ext.upper()} File"'
            f' SampleRate="{rate}" TotalTime="1" Rating="{stars * 51}"/>'
        )

    def nodes(entries: list) -> str:
        out = ""
        for name, inside in entries:
            if name.endswith("/"):
                out += f'<NODE Name={quoteattr(name[:-1])} Type="0" Count="{len(inside)}">{nodes(inside)}</NODE>'
            else:
                keys = "".join(f'<TRACK Key="{i + 1}"/>' for i in inside)
                out += f'<NODE Name={quoteattr(name)} Type="1" KeyType="0" Entries="{len(inside)}">{keys}</NODE>'
        return out

    xml = folder / "rekordbox.xml"
    xml.write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<DJ_PLAYLISTS Version="1.0.0">'
        '<PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>'
        f'<COLLECTION Entries="{len(tracks)}">{"".join(tracks)}</COLLECTION>'
        f'<PLAYLISTS><NODE Type="0" Name="ROOT" Count="{len(PLAYLISTS)}">{nodes(PLAYLISTS)}</NODE></PLAYLISTS>'
        "</DJ_PLAYLISTS>\n",
        encoding="utf-8",
    )
    return xml
