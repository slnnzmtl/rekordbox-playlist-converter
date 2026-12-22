"""The Rekordbox XML and what is ticked in it."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from ui.part import Part

Pair = tuple[str, str]  # folder and shown name of a playlist


@dataclass(frozen=True)
class Selection:
    """What Convert would convert, in playlist order."""

    playlists: tuple[Pair, ...]
    keys: Mapping[Pair, tuple[str, ...]]  # track keys, in playlist order


class Library(Part):
    path: Path | None = None  # chosen, also while loading or when it failed
    root: ET.Element | None = None  # once loaded
    loading = False
    error = ""
    # The search for an XML belongs to startup.py, which sets these two and
    # touches "library".
    searching = False
    message = ""

    @property
    def known(self) -> bool:
        """There is a library to show, or one that is loading or did not load."""
        return self.path is not None

    def load(self, path: Path, done: Callable[[], object] | None = None) -> None:
        """Replace the library. *done* runs when it is shown or has failed."""

    def selection(self) -> Selection | str:
        """What is ticked, or the reason why that cannot be converted."""
        return "Choose a Rekordbox XML export first."

    def limits_changed(self) -> None:
        """The highest bit depth or sample rate in Settings is another one."""

    def row_id(self, pair: Pair, key: str) -> str:
        """The TrackRow id of a track in a playlist, for "statuses"."""
        return f"{pair[0]}\n{pair[1]}\n{key}"
