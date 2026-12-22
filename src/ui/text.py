"""Small wording helpers shared by the parts."""

from __future__ import annotations

from pathlib import Path

from version import __version__

TITLE = f"Simple Rekordbox Converter {__version__}"  # of the window


def tidy(path: Path | str) -> str:
    """The path as people read it: the home folder is ~."""
    text, home = str(path), str(Path.home())
    if text == home:
        return "~"
    return "~" + text[len(home) :] if text.startswith(home + "/") else text


def count(number: int, one: str, many: str | None = None) -> str:
    """"1 track", "2 tracks", "1,234 tracks"."""
    return f"{number:,} {one if number == 1 else many or one + 's'}"
