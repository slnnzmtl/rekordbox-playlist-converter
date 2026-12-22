"""Which playlists are ticked and, inside them, which tracks."""

from __future__ import annotations

from collections.abc import Collection, Iterable

from ui.catalog import Catalog, Node, Pair
from ui.messages import Tick


class Ticks:
    """Kept by name, so they fit the same library after it was read again.

    A playlist starts with all its tracks ticked, and one whose tracks are all
    ticked stays so when it gets new ones. Only a playlist without some of its
    tracks has a set in ``_picked``, also while it is not ticked itself.
    """

    def __init__(self) -> None:
        self._playlists: set[Pair] = set()
        self._picked: dict[Pair, set[str]] = {}

    def __contains__(self, node: Node) -> bool:
        """The playlist is in the track list. It may have no track ticked."""
        return node.pair in self._playlists

    def keys(self, node: Node) -> Collection[str]:
        """Keys of the ticked tracks, in no order; empty when *node* is not ticked."""
        if node not in self:
            return ()
        return self._picked.get(node.pair, node.ids.keys())

    def state(self, node: Node) -> Tick | None:
        if node not in self:
            return None
        picked = self._picked.get(node.pair)
        return "on" if picked is None else "some" if picked else None

    def add(self, node: Node) -> None:
        """Tick the playlist with the tracks it had, or with all."""
        self._playlists.add(node.pair)
        if not self._picked.get(node.pair, True):
            del self._picked[node.pair]  # it would look as if nothing happened

    def fill(self, node: Node) -> None:
        """Tick the playlist and every track in it."""
        self._playlists.add(node.pair)
        self._picked.pop(node.pair, None)

    def drop(self, node: Node) -> None:
        self._playlists.discard(node.pair)

    def set_tracks(self, node: Node, keys: Iterable[str], on: bool) -> None:
        picked = set(self.keys(node))
        picked = picked.union(keys) if on else picked.difference(keys)
        self._keep(node, picked)

    def clear(self) -> None:
        """Untick everything and forget what was picked."""
        self._playlists.clear()
        self._picked.clear()

    def fit(self, catalog: Catalog) -> None:
        """Forget what this newly read library no longer has."""
        self._playlists &= catalog.playlists.keys()
        picked, self._picked = self._picked, {}
        for pair, keys in picked.items():
            if node := catalog.playlists.get(pair):
                self._keep(node, keys & node.ids.keys())

    def _keep(self, node: Node, picked: set[str]) -> None:
        if len(picked) == len(node.ids):
            self._picked.pop(node.pair, None)
        else:
            self._picked[node.pair] = picked
