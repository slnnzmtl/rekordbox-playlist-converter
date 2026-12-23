"""Two lists that belong together: playlists, and the tracks of those ticked.

A Listing knows one library, what is ticked, searched, sorted and folded in it,
and how to draw that as the sections "playlists" and "tracks" with their maps.
It does not care which library: the main window has one, "Manage" another.
Library.show() decides which of them is on screen.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple, TypedDict

from ui.catalog import (
    MISSING_TITLE,
    Catalog,
    FileFacts,
    Limits,
    Node,
    Pair,
    Track,
    look_again_at,
    look_at,
    note_text,
    source_text,
)
from ui.messages import Playlists, Tick, TrackGroup, TrackRow, Tracks
from ui.text import count
from ui.ticks import Ticks

if TYPE_CHECKING:
    from ui.controller import Controller

SORTS = ("track", "source", "rating")
# Files are looked at in portions of this many seconds. After each the rows that
# need it change, and the worker can stop when the user has moved on.
PORTION_SECONDS = 0.15


class Summary(TypedDict):  # of the section "tracks"
    summary: str
    hidden: str
    missing: int


class Group(NamedTuple):
    """A ticked playlist and its tracks that match the search, in order."""

    node: Node
    tracks: list[Track]


class Listing:
    # Shown instead of tracks. Another screen may word them its own way.
    nothing_ticked = "Tick a playlist to see its tracks."
    no_tracks = "The ticked playlists have no tracks to convert."

    def __init__(
        self,
        app: Controller,
        *,
        also: tuple[str, ...] = (),
        limits: Limits | None = None,
        sort: str = "",
        reverse: bool = False,
    ) -> None:
        """*also*: sections of others that depend on the ticks. Without
        *limits* no row says that its file will be reduced."""
        self.app = app
        self.catalog: Catalog | None = None
        self.ticks = Ticks()
        self.playlist_query = ""
        self.track_query = ""
        self.sort = sort if sort in SORTS else ""
        self.reverse = reverse if self.sort else False
        self.waiting = ""  # what to say while there is no library
        self._also = also
        self._limits: Limits = limits or (10**6, 10**9)
        self._closed_folders: set[Pair] = set()
        # A search opens every folder; these were closed again since.
        self._closed_in_search: set[Pair] = set()
        self._closed_groups: set[Pair] = set()
        # The row clicked last, where a Shift-click starts from.
        self._last_playlist = ""
        self._last_track = ""
        self._forget_library()

    # --- the library ----------------------------------------------------------

    def _forget_library(self) -> None:
        self._facts: dict[Path, FileFacts] = {}
        self._looking = False
        self._scanning = False  # looking at files for the first time
        # Files to look at once more; a new set for each look_again().
        self._outdated: set[Path] = set()
        self._drawn: set[Node] = set()  # playlists whose rows exist
        self._rows: dict[str, TrackRow] = {}
        self._rows_of_file: dict[Path, list[tuple[Node, Track]]] = {}
        self._matching: list[Node] | None = None
        self._groups: list[Group] | None = None

    def set_catalog(self, catalog: Catalog | None) -> None:
        """Show another library, or the same one read again.

        Ticks, folds and searches stay, as far as the names still exist.
        """
        self.catalog = catalog
        self._forget_library()
        if catalog is not None:
            self.ticks.fit(catalog)
            self._closed_folders &= catalog.folders.keys()
            self._closed_in_search &= catalog.folders.keys()
        self._changed()

    def reset(self) -> None:
        """Back to the start: no library, nothing ticked, everything open."""
        self.ticks.clear()
        self._closed_folders.clear()
        self._closed_groups.clear()
        self.set_catalog(None)

    def set_limits(self, limits: Limits) -> None:
        """Files above these are said to be reduced."""
        if limits != self._limits:
            self._limits = limits
            for lines in self._rows_of_file.values():
                self._draw_rows(lines)
            self.app.touch("trackRows")

    def _changed(self, *, only_tracks: bool = False) -> None:
        """The ticks changed and, without *only_tracks*, maybe the rows too."""
        if not only_tracks:
            self._groups = None
            for node in self._chosen():
                if node not in self._drawn:
                    self._add_rows(node)
            self._look_at_files()
            self.app.touch("groups", "trackRows")
        self.app.touch("playlists", "playlistTicks", "tracks", "groupTicks", "trackTicks", *self._also)

    # --- which rows show --------------------------------------------------------

    def _match(self) -> list[Node]:
        """Playlists that match the search and the folders around them."""
        if self._matching is None:
            nodes = self.catalog.nodes if self.catalog else ()
            query = self.playlist_query.casefold()
            if query:
                found = [n for n in nodes if n.kind == "playlist" and query in n.search]
                keep = {n.id for n in found}.union(*(n.folders for n in found))
                nodes = tuple(n for n in nodes if n.id in keep)
            self._matching = list(nodes)
        return self._matching

    @property
    def _closed(self) -> set[Pair]:
        return self._closed_in_search if self.playlist_query else self._closed_folders

    def _shown_nodes(self) -> list[Node]:
        """The rows of the playlist list."""
        shown: list[Node] = []
        closed: set[str] = set()
        for node in self._match():
            if closed.isdisjoint(node.folders):
                shown.append(node)
                if node.kind == "folder" and node.pair in self._closed:
                    closed.add(node.id)
        return shown

    def _inside(self, node: Node) -> list[Node]:
        """The playlist itself, or those of a folder that match the search."""
        if node.kind == "playlist":
            return [node]
        return [n for n in self._match() if n.kind == "playlist" and node.id in n.folders]

    def _chosen(self) -> list[Node]:
        nodes = self.catalog.playlists.values() if self.catalog else ()
        return [n for n in nodes if n in self.ticks]

    def _shown_groups(self) -> list[Group]:
        if self._groups is None:
            query = self.track_query.casefold()
            groups = []
            for node in self._chosen():
                tracks = [t for t in node.tracks if query in t.search]
                if tracks:
                    groups.append(Group(node, self._sorted(tracks)))
            self._groups = groups
        return self._groups

    def _sorted(self, tracks: list[Track]) -> list[Track]:
        if not self.sort:
            return tracks
        if self.sort == "track":
            return sorted(tracks, key=_title, reverse=self.reverse)
        # Lines without a track come last, whichever way it is sorted.
        known = [t for t in tracks if t.song is not None]
        by = _rating if self.sort == "rating" else self._source
        return sorted(known, key=by, reverse=self.reverse) + [t for t in tracks if t.song is None]

    def _source(self, track: Track) -> tuple[str, int, int]:
        song = track.song
        assert song is not None
        facts = self._facts.get(song.path) if song.path else None
        return song.format.casefold(), (facts.bits or 0) if facts else 0, song.rate

    # --- searching, folding, sorting ---------------------------------------------

    def search_playlists(self, query: str) -> None:
        if query.casefold() != self.playlist_query.casefold():
            self._matching = None
            self._closed_in_search.clear()
        self.playlist_query = query
        self.app.touch("playlists", "playlistTicks")

    def search_tracks(self, query: str) -> None:
        self.track_query = query
        self._groups = None
        self.app.touch("tracks", "groups", "groupTicks")

    def fold_playlist(self, id: str, open: bool) -> None:
        node = self._node(id)
        if node is not None and node.kind == "folder":
            (self._closed.discard if open else self._closed.add)(node.pair)
            self.app.touch("playlists")

    def fold_group(self, id: str, open: bool) -> None:
        node = self._node(id)
        if node is not None and node in self.ticks:
            (self._closed_groups.discard if open else self._closed_groups.add)(node.pair)
            self.app.touch("groups")

    def sort_by(self, column: str) -> None:
        """A click on a column's head: up, down, and back to the playlist's order."""
        if column not in SORTS:
            return
        if self.sort != column:
            self.sort, self.reverse = column, False
        elif not self.reverse:
            self.reverse = True
        else:
            self.sort, self.reverse = "", False
        self._groups = None
        self.app.touch("tracks", "groups")

    # --- ticking playlists ----------------------------------------------------------

    def _node(self, id: str) -> Node | None:
        """The row, unless the click came too late for it."""
        return self.catalog.by_id.get(id) if self.catalog else None

    def tick_playlist(self, id: str, *, through: bool = False, on: bool | None = None) -> None:
        """Turn a playlist, or all in a folder, on or off.

        *through* does the same to the rows between it and the last one clicked.
        *on* asks for one of the two, and then for all tracks.
        """
        node = self._node(id)
        shown = self._shown_nodes()
        if node is None or node not in shown:
            return
        targets = self._inside(node)
        full = on is True
        if on is None:
            on = not all(self.ticks.state(n) for n in targets)
        if through and (last := self._node(self._last_playlist)) in shown:
            ends = sorted((shown.index(node), shown.index(last)))  # type: ignore[arg-type]
            for row in shown[ends[0] : ends[1] + 1]:
                # The playlists of an open folder are rows of their own.
                if row.kind == "playlist" or row.pair in self._closed:
                    targets += self._inside(row)
        for target in targets:
            if not on:
                self._drop(target)
            elif full:
                self.ticks.fill(target)
            else:
                self.ticks.add(target)
        self._last_playlist = id
        self._changed()

    def _drop(self, node: Node) -> None:
        self.ticks.drop(node)
        self._closed_groups.discard(node.pair)  # comes back open

    def tick_only(self, id: str) -> None:
        """Nothing but this playlist, or those in this folder."""
        node = self._node(id)
        targets = self._inside(node) if node else []
        if targets:
            for other in self._chosen():
                if other not in targets:
                    self._drop(other)
            for target in targets:
                self.ticks.add(target)
            self._last_playlist = id
            self._changed()

    def tick_all_playlists(self) -> None:
        """All that match the search; the ticks it hides stay."""
        for node in self._match():
            if node.kind == "playlist":
                self.ticks.add(node)
        self._changed()

    def clear_playlists(self) -> None:
        self.ticks.clear()
        self._closed_groups.clear()
        self._changed()

    # --- ticking tracks ----------------------------------------------------------------

    def tick_track(self, id: str, *, through: bool = False) -> None:
        """Turn a track, or those shown of a playlist, on or off."""
        rows = {row: (group, track) for group in self._shown_groups() for row, track in self._lines(group)}
        if id not in rows:
            return
        group, track = rows[id]
        wanted = self.tickable([track] if track else group.tracks)
        ticked = self.ticks.keys(group.node)
        on = not all(t.key in ticked for t in wanted)
        self.ticks.set_tracks(group.node, [t.key for t in wanted], on)
        if through and self._last_track in rows:
            ids = list(rows)
            ends = sorted((ids.index(id), ids.index(self._last_track)))
            between: dict[str, tuple[Node, list[str]]] = {}
            for row in ids[ends[0] : ends[1] + 1]:
                group, track = rows[row]
                if track is None and group.node.pair not in self._closed_groups:
                    continue  # its tracks are rows of their own
                _node, keys = between.setdefault(group.node.id, (group.node, []))
                keys += [t.key for t in self.tickable([track] if track else group.tracks)]
            for node, keys in between.values():
                self.ticks.set_tracks(node, keys, on)
        self._last_track = id
        self._changed(only_tracks=True)

    def tickable(self, tracks: list[Track]) -> list[Track]:
        """Those of *tracks* whose box can be ticked; here all of them."""
        return tracks

    def _lines(self, group: Group) -> Iterator[tuple[str, Track | None]]:
        yield group.node.id, None
        if group.node.pair not in self._closed_groups:
            for track in group.tracks:
                yield track.id, track

    def tick_all_tracks(self) -> None:
        """All that match the search; the ticks it hides stay."""
        for node, tracks in self._shown_groups():
            self.ticks.set_tracks(node, [t.key for t in self.tickable(tracks)], True)
        self._changed(only_tracks=True)

    def clear_tracks(self) -> None:
        for node in self._chosen():
            self.ticks.set_tracks(node, node.ids, False)
        self._changed(only_tracks=True)

    def ticked(self) -> Iterator[tuple[Node, list[Track]]]:
        """What is ticked, searched for or not, in the library's own order."""
        for node in self._chosen():
            keys = self.ticks.keys(node)
            yield node, [t for t in node.tracks if t.key in keys]

    # --- what only the files can tell ---------------------------------------------------

    def _add_rows(self, node: Node) -> None:
        self._drawn.add(node)
        lines = [(node, track) for track in node.tracks]
        for line in lines:
            song = line[1].song
            if song is not None and song.path is not None:
                self._rows_of_file.setdefault(song.path, []).append(line)
        self._draw_rows(lines)

    def _draw_rows(self, lines: Iterable[tuple[Node, Track]]) -> None:
        for node, track in lines:
            song = track.song
            path = song.path if song else None
            facts = self._facts.get(path) if path else None
            first = node.ids[track.key]
            note, short = note_text(song, facts, self._limits)
            self._rows[track.id] = {
                "n": track.n,
                "title": song.title if song else MISSING_TITLE,
                "format": song.format if song else "",
                "source": source_text(song, facts),
                "note": note,
                "short": short,
                "rating": song.rating if song else 0,
                "path": str(path) if path else "",
                "missing": path is None or (facts is not None and facts.missing),
                "twin": "" if first == track.id else first,
            }

    def look_again(self) -> None:
        """Files may have come or gone, as with a drive. What was known stays on
        screen until something else is found."""
        self._outdated = set(self._rows_of_file)
        self._look_at_files()

    def _look_at_files(self) -> None:
        """Look at the files of ticked playlists: at new ones, then once more at
        those that may have changed."""
        if self._looking or self.catalog is None:
            return
        # A new dict whenever the library is shown anew, even the same one.
        known_now = self._facts
        outdated = self._outdated
        paths = {
            t.song.path: self._facts.get(t.song.path)
            for node in self._chosen() for t in node.tracks if t.song and t.song.path
        }
        new = {path: known for path, known in paths.items() if known is None}
        todo = new | {path: known for path, known in paths.items() if path in outdated}
        self._scanning = bool(new)
        if not todo:
            return
        self._looking = True

        def done(found: dict[Path, FileFacts]) -> None:
            if known_now is not self._facts:
                return  # shown anew meanwhile, and that started its own
            self._looking = False
            # Not self._outdated: what was asked for meanwhile is still to do.
            outdated.difference_update(found)
            changed = [path for path, facts in found.items() if facts != self._facts.get(path)]
            self._facts.update(found)
            for path in changed:
                self._draw_rows(self._rows_of_file[path])
            if changed and self.sort == "source":
                self._groups = None
            self._look_at_files()
            self.app.touch("tracks")
            if changed:
                self.app.touch("groups", "trackRows")

        self.app.work(lambda: _look_at_some(todo), done)

    # --- drawing ---------------------------------------------------------------------------

    def sections(self) -> dict[str, Callable[[], Any]]:
        return {
            "playlists": self._playlists_section,
            "playlistTicks": self._playlist_ticks,
            "tracks": self._tracks_section,
            "groups": self._groups_section,
            "groupTicks": self._group_ticks,
            "trackRows": lambda: self._rows,
            "trackTicks": self._track_ticks,
        }

    def _playlists_section(self) -> Playlists:
        hint = self.waiting
        if self.catalog is not None:
            hint = "There are no playlists in this file."
            if self.playlist_query:
                hint = f"No playlists match “{self.playlist_query}”."
        rows = self._shown_nodes()
        real = self.catalog.real_playlists if self.catalog else []
        on = sum(self.ticks.state(n) is not None for n in real)
        return {
            "query": self.playlist_query,
            "rows": [
                {
                    "id": n.id,
                    "kind": n.kind,  # type: ignore[typeddict-item]
                    "name": n.name,
                    "depth": len(n.folders),
                    "count": len(n.tracks),
                    "open": n.kind == "folder" and n.pair not in self._closed,
                }
                for n in rows
            ],
            "hint": "" if rows else hint,
            "summary": f"{on:,} of {len(real):,}" if real else "",
            "width": None,
        }

    def _playlist_ticks(self) -> dict[str, Tick]:
        ticks: dict[str, Tick] = {}
        inside: dict[str, set[Tick | None]] = {}
        for node in self._match():
            if node.kind == "playlist":
                state = self.ticks.state(node)
                if state:
                    ticks[node.id] = state
                for folder in node.folders:
                    inside.setdefault(folder, set()).add(state)
        for folder, states in inside.items():
            if states != {None}:
                ticks[folder] = "on" if states == {"on"} else "some"
        return ticks

    def _tracks_section(self) -> Tracks:
        return {
            "query": self.track_query,
            "order": [g.node.id for g in self._shown_groups()],
            "sort": self.sort,
            "reverse": self.reverse,
            "hint": self._tracks_hint(),
            **self._summary(),
            "scanning": self._scanning,
        }

    def _tracks_hint(self) -> str:
        if self.catalog is None:
            return self.waiting
        if self._shown_groups():
            return ""
        chosen = self._chosen()
        if not chosen:
            return self.nothing_ticked
        if self.track_query and any(n.tracks for n in chosen):
            return f"No tracks match “{self.track_query}”."
        return self.no_tracks

    def _summary(self) -> Summary:
        """Counts what Convert would take: each track once, without "Unknown"."""
        if not self._chosen():
            return {"summary": "", "hidden": "", "missing": 0}
        keys: set[str] = set()
        gone: set[str] = set()
        rows = 0
        for node in self._chosen():
            if node.virtual:
                continue
            ticked = self.ticks.keys(node)
            rows += len(ticked)
            for key in set(ticked) - keys:
                row = self._rows[node.ids[key]]
                if row["missing"] and row["path"]:  # else there is no file to look for
                    gone.add(row["path"])
            keys.update(ticked)
        if not keys:
            return {"summary": "No tracks selected", "hidden": "", "missing": 0}
        hidden = 0
        if self.track_query:
            shown = {t.key for g in self._shown_groups() if not g.node.virtual for t in g.tracks}
            hidden = len(keys - shown)
        # More rows are ticked than files are made when playlists share tracks.
        tracks = " different tracks" if rows > len(keys) else ""
        return {
            "summary": f"{len(keys):,}{tracks} selected",
            "hidden": f"{hidden:,} hidden by the search" if hidden else "",
            "missing": len(gone),
        }

    def _groups_section(self) -> dict[str, TrackGroup]:
        return {
            node.id: {
                "name": node.name,
                "count": (
                    count(len(tracks), "track")
                    + (f", {node.skipped:,} not convertible" if node.skipped else "")
                    if len(tracks) == len(node.tracks)
                    else f"{len(tracks):,} of {count(len(node.tracks), 'track')}"
                ),
                "open": node.pair not in self._closed_groups,
                "rows": [t.id for t in tracks],
            }
            for node, tracks in self._shown_groups()
        }

    def _group_ticks(self) -> dict[str, Tick]:
        ticks: dict[str, Tick] = {}
        for node, tracks in self._shown_groups():
            keys = self.ticks.keys(node)
            if len(keys) == len(node.ids):
                ticks[node.id] = "on"
                continue
            tracks = self.tickable(tracks)
            on = sum(t.key in keys for t in tracks)
            if on:
                ticks[node.id] = "on" if on == len(tracks) else "some"
        return ticks

    def _track_ticks(self) -> dict[str, Literal["on"]]:
        return {t.id: "on" for _node, tracks in self.ticked() for t in tracks}


def _title(track: Track) -> str:
    return (track.song.title if track.song else MISSING_TITLE).casefold()


def _rating(track: Track) -> int:
    return track.song.rating if track.song else 0


def _look_at_some(paths: Mapping[Path, FileFacts | None]) -> dict[Path, FileFacts]:
    found: dict[Path, FileFacts] = {}
    end = time.monotonic() + PORTION_SECONDS
    for path, known in paths.items():
        found[path] = look_at(path) if known is None or known.bits is None else look_again_at(path, known)
        if time.monotonic() > end:
            break
    return found
