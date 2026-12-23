"""The Rekordbox XML and what is ticked in it."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from convert.quality import coerce_bit_depth, coerce_sample_rate
from ui.catalog import Catalog, Limits, Pair, read_catalog
from ui.listing import Listing
from ui.part import Part, action
from ui.text import tidy

LOADING = "Loading XML…"
NEEDS_XML = "Choose a Rekordbox XML export first."
XML_FAILED = "That XML did not load: choose another, or reload to retry."
NEEDS_PLAYLIST = "Tick a playlist to convert."
UNKNOWN_ONLY = "“Unknown” lists tracks that are in no playlist; tick another playlist."
NEEDS_TRACK = "Tick at least one track."
AMBIGUOUS = (
    "Two playlists in one folder are named “{name}”: rename one in Rekordbox and export again."
)
DUPLICATE_NAMES = "Ticked playlists share a name: “{names}”. Tick only one of each."

# Columns that the Tk window could sort by, and what they are now.
_OLD_SORTS = {"format": "source", "bit_depth": "source", "sample_rate": "source"}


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

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        layout = app.prefs.layout
        self.listing = Listing(
            app,
            also=("convert",),
            limits=self._limits(),
            sort=_OLD_SORTS.get(layout.sort_column, layout.sort_column or ""),
            reverse=layout.sort_reverse,
        )
        self._on_screen = self.listing
        self._load_number = 0

    @property
    def known(self) -> bool:
        """There is a library to show, or one that is loading or did not load."""
        return self.path is not None

    # --- loading --------------------------------------------------------------

    def load(self, path: Path, done: Callable[[], object] | None = None) -> None:
        """Replace the library. *done* runs when it is shown or has failed, but
        not when another load took its place meanwhile."""
        self.root = None
        self.listing.waiting = LOADING
        self.listing.reset()
        self._load(path, done, keep=False)

    @action("reloadLibrary")
    def reload(self) -> None:
        """Read the file again; searches, ticks and folds stay."""
        if self.path is not None and not self.app.locked and not self.app.manage.active:
            self._load(self.path, None, keep=True)

    @action("lookAgain")
    def look_again(self) -> None:
        """Files may have come or gone: a drive was connected, for example."""
        for listing in {self.listing, self._on_screen}:
            listing.look_again()

    def _load(self, path: Path, done: Callable[[], object] | None, *, keep: bool) -> None:
        self._load_number += 1
        number = self._load_number
        listing = self.listing
        self.path, self.loading, self.error = path, True, ""
        typed = listing.playlist_query, listing.track_query

        def loaded(catalog: Catalog | None, error: str = "") -> None:
            if number != self._load_number:
                return
            self.loading, self.error = False, error
            self.root = catalog.root if catalog else None
            listing.waiting = ""
            if catalog and not keep:
                # Another library starts without a search, but what was typed
                # while it loaded was meant for it.
                if listing.playlist_query == typed[0]:
                    listing.search_playlists("")
                if listing.track_query == typed[1]:
                    listing.search_tracks("")
            listing.set_catalog(catalog)
            self._changed()
            if done is not None:
                done()

        self._changed()
        self.app.work(lambda: read_catalog(path), loaded, lambda exc: loaded(None, str(exc)))

    def _changed(self) -> None:
        self.app.touch("app", "library", "convert", *self.sections())

    # --- for the other parts -----------------------------------------------------

    def selection(self) -> Selection | str:
        """What is ticked, or the reason why that cannot be converted."""
        if self.path is None:
            return NEEDS_XML
        if self.loading:
            return LOADING
        if self.error:
            return XML_FAILED
        ticked = list(self.listing.ticked())
        if not ticked:
            return NEEDS_PLAYLIST
        real = [(node, tracks) for node, tracks in ticked if not node.virtual]
        if not real:
            return UNKNOWN_ONLY
        chosen = [(node, tracks) for node, tracks in real if tracks]
        if not chosen:
            return NEEDS_TRACK
        for node, _tracks in chosen:
            if node.ambiguous:
                return AMBIGUOUS.format(name=node.ambiguous)
        # Two folders can hold playlists of one name, but the output has no folders.
        names = Counter(node.pair[1] for node, _tracks in chosen)
        if twice := sorted(name for name, n in names.items() if n > 1):
            return DUPLICATE_NAMES.format(names="”, “".join(twice))
        return Selection(
            tuple(node.pair for node, _tracks in chosen),
            {node.pair: tuple(t.key for t in tracks) for node, tracks in chosen},
        )

    def row_id(self, pair: Pair, key: str) -> str:
        """The TrackRow id of a track in a playlist, for "statuses". Only good
        for the library that is loaded now; "" when it has no such track."""
        catalog = self.listing.catalog
        node = catalog.playlists.get(pair) if catalog else None
        return node.ids.get(key, "") if node else ""

    def _limits(self) -> Limits:
        settings, saved = self.app.settings, self.app.prefs.saved
        return (
            coerce_bit_depth(getattr(settings, "max_bit_depth", saved.get("bit_depth"))),
            coerce_sample_rate(getattr(settings, "max_sample_rate", saved.get("sample_rate"))),
        )

    def limits_changed(self) -> None:
        """Settings has another bit depth or sample rate."""
        self.listing.set_limits(self._limits())

    def show(self, listing: Listing | None) -> None:
        """Draw another library in the lists, and send their clicks to it.

        None goes back to this one, as it was left.
        """
        self._on_screen = listing or self.listing
        self.app.touch(*self.sections())

    # --- drawing ------------------------------------------------------------------

    def sections(self) -> dict[str, Callable[[], Any]]:
        def of_list(name: str) -> Callable[[], Any]:
            return lambda: self._on_screen.sections()[name]()

        return {
            "library": self._library_section,
            **{name: of_list(name) for name in self._on_screen.sections()},
            "playlists": lambda: {
                **self._on_screen.sections()["playlists"](), "width": self.app.prefs.layout.sash
            },
        }

    def _library_section(self) -> dict[str, Any]:
        catalog = self.listing.catalog
        return {
            "name": self.path.name if self.path else "",
            "folder": tidy(self.path.parent) if self.path else "",
            "playlists": len(catalog.real_playlists) if catalog else 0,
            "loading": self.loading,
            "error": self.error,
            "searching": self.searching,
            "message": self.message,
        }

    # --- clicks, for whichever library is on screen ----------------------------------
    # A row of a library that is gone has an id that no longer exists.

    @action("searchPlaylists")
    def search_playlists(self, query: str) -> None:
        self._on_screen.search_playlists(query)

    @action("searchTracks")
    def search_tracks(self, query: str) -> None:
        self._on_screen.search_tracks(query)

    @action("foldPlaylist")
    def fold_playlist(self, id: str, open: bool) -> None:
        self._on_screen.fold_playlist(id, open)

    @action("foldGroup")
    def fold_group(self, id: str, open: bool) -> None:
        self._on_screen.fold_group(id, open)

    @action("tickPlaylist")
    def tick_playlist(self, id: str, through: bool = False, on: bool | None = None) -> None:
        if not self.app.locked:
            self._on_screen.tick_playlist(id, through=through, on=on)

    @action("tickOnly")
    def tick_only(self, id: str) -> None:
        if not self.app.locked:
            self._on_screen.tick_only(id)

    @action("tickAllPlaylists")
    def tick_all_playlists(self) -> None:
        if not self.app.locked:
            self._on_screen.tick_all_playlists()

    @action("clearPlaylists")
    def clear_playlists(self) -> None:
        if not self.app.locked:
            self._on_screen.clear_playlists()

    @action("tickTrack")
    def tick_track(self, id: str, through: bool = False) -> None:
        if not self.app.locked:
            self._on_screen.tick_track(id, through=through)

    @action("tickAllTracks")
    def tick_all_tracks(self) -> None:
        if not self.app.locked:
            self._on_screen.tick_all_tracks()

    @action("clearTracks")
    def clear_tracks(self) -> None:
        if not self.app.locked:
            self._on_screen.clear_tracks()

    @action("sortTracks")
    def sort_tracks(self, column: str) -> None:
        if self.app.locked:
            return
        listing = self._on_screen
        listing.sort_by(column)
        if listing is self.listing:
            self.app.prefs.change_layout(
                sort_column=listing.sort or None, sort_reverse=listing.reverse
            )

    @action("movePlaylistDivider")
    def move_divider(self, width: int | None) -> None:
        """None: back to the default."""
        self.app.prefs.change_layout(sash=None if width is None else max(0, int(width)))
        self.app.touch("playlists")
