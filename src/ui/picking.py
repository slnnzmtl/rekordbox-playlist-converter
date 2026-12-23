"""The two lists while managing: ticks there mean "act on these"."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Collection, Iterable
from typing import Any

from ui.catalog import Catalog, Node, Track
from ui.listing import Listing, Summary
from ui.messages import Tick
from ui.ticks import Ticks


def by_line(catalog: Catalog) -> Catalog:
    """The same library, but each line of a playlist has a key of its own.

    So of a track that is twice in a playlist, one line can be ticked alone.
    """
    return Catalog(catalog.root, [
        dataclasses.replace(node, tracks=tuple(t._replace(key=t.id) for t in node.tracks))
        for node in catalog.nodes
    ])


class _Picks(Ticks):
    """A ticked playlist is one that is open. Its tracks start unticked, and are
    forgotten when it is closed: nothing out of sight may be acted on."""

    def keys(self, node: Node) -> Collection[str]:
        return self._picked.get(node.pair, ()) if node in self else ()

    def state(self, node: Node) -> Tick | None:
        return "on" if node in self else None

    def add(self, node: Node) -> None:
        self._playlists.add(node.pair)

    fill = add

    def drop(self, node: Node) -> None:
        super().drop(node)
        self._picked.pop(node.pair, None)

    def _keep(self, node: Node, picked: set[str]) -> None:
        self._picked[node.pair] = picked


class Picking(Listing):
    nothing_ticked = "Choose a playlist to see its converted tracks."
    no_tracks = "There are no tracks in this playlist."

    def __init__(self, app: Any, gone: Callable[[], Collection[str]]) -> None:
        """*gone*: rows that wait for Save; they cannot be ticked."""
        super().__init__(app, also=("manage",))
        self.ticks = _Picks()
        self._gone = gone

    def tickable(self, tracks: list[Track]) -> list[Track]:
        gone = self._gone()
        return [t for t in tracks if t.id not in gone]

    # The buttons say what is in view.

    def search_playlists(self, query: str) -> None:
        super().search_playlists(query)
        self.app.touch("manage")

    def search_tracks(self, query: str) -> None:
        super().search_tracks(query)
        self.app.touch("manage")

    # --- what a button acts on ----------------------------------------------------

    def open_playlists(self) -> list[Node]:
        """Without those that a search hides."""
        return [n for n in self._match() if n.kind == "playlist" and n in self.ticks]

    def picked(self) -> list[str]:
        """Ticked rows, without those that a search hides."""
        return [
            track.id for node, tracks in self._shown_groups()
            for track in tracks if track.id in self.ticks.keys(node)
        ]

    def pick_only(self, id: str) -> None:
        """Tick this row and no other one."""
        for group in self._shown_groups():
            if tracks := [t for t in self.tickable(group.tracks) if t.id == id]:
                self.clear_tracks()
                self.ticks.set_tracks(group.node, [t.key for t in tracks], True)
                self._changed(only_tracks=True)

    def unpick(self, rows: Iterable[str]) -> None:
        rows = set(rows)
        for node in self._chosen():
            self.ticks.set_tracks(node, rows.intersection(self.ticks.keys(node)), False)
        self._changed(only_tracks=True)

    def _summary(self) -> Summary:
        return {"summary": "", "hidden": "", "missing": 0}  # the screen says it in its own words
