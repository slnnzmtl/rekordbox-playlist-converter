"""What is to be removed from the converted library, before it is saved.

The library as it was loaded never changes here. What each row says and what
Save writes both follow from the list of changes, so any of them can be taken
back at any time. How a change ends is decided by import_edit.py; ``_fate``
repeats its rules for one track, so that a click does not have to run it.
"""

from __future__ import annotations

import copy
import dataclasses
import itertools
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal, NamedTuple

from converter_manifest import ConverterManifest
from import_edit import (
    ACTION_MOVE_TO_TRASH,
    ImportEditDraft,
    preview_save,
    remove_playlist,
    remove_track_from_collection,
    remove_track_from_playlist,
)
from rekordbox_xml import UNKNOWN_PLAYLIST_NAME, decode_location, playlist_label
from ui.catalog import Catalog, Node
from ui.messages import Mark
from ui.text import count

REMOVED = "Removed on save"
TO_TRASH = "To Trash on save"

Kind = Literal["line", "track", "playlist"]
_change_numbers = itertools.count(1)


@dataclass(frozen=True)
class Change:
    id: str  # never used twice, so a late Undo cannot hit another change
    kind: Kind
    target: str  # id of a row, key of a track or id of a playlist


class Line(NamedTuple):
    """A track in a playlist, which may be in it more than once."""

    row: str
    node: Node
    key: str


class Fate(NamedTuple):
    """How a track ends."""

    lines: frozenset[str]  # rows that stay
    trashed: bool  # it leaves the library, and its file goes to the Trash


class Step(NamedTuple):
    """A change in the words of import_edit.py."""

    kind: Kind
    folder: str = ""
    name: str = ""
    key: str = ""
    occurrence: int = 0


class PreviewRow(NamedTuple):
    track: str
    change: str
    playlist: str
    trash: bool


class Edits:
    def __init__(self, catalog: Catalog, on_disk: frozenset[str]) -> None:
        """*on_disk*: keys of the tracks whose converted file is there."""
        self.changes: tuple[Change, ...] = ()
        self.marks: dict[str, Mark] = {}  # by row and by playlist
        self.waiting = 0  # changes, without those that another one includes
        self.on_disk = on_disk
        self._catalog = catalog
        self._known = frozenset(t.get("TrackID") or "" for t in catalog.root.iterfind("COLLECTION/TRACK"))
        self._lines: dict[str, Line] = {}
        self._lines_of: dict[str, list[Line]] = {}
        for node in catalog.playlists.values():
            for track in node.tracks:
                line = Line(track.id, node, track.key)
                self._lines[line.row] = line
                self._lines_of.setdefault(line.key, []).append(line)

    # --- what can be changed -----------------------------------------------------

    def lines(self, rows: Iterable[str]) -> list[str]:
        """Those of *rows* that can be taken out of their playlist."""
        return [r for r in self._staying(rows) if not self._lines[r].node.virtual]

    def tracks(self, rows: Iterable[str]) -> list[str]:
        """Keys of the tracks in *rows* that can go to the Trash."""
        keys = dict.fromkeys(self._lines[r].key for r in self._staying(rows))
        return [key for key in keys if key in self._known]

    def playlists(self, nodes: Iterable[Node]) -> list[str]:
        """Ids of those of *nodes* that are playlists and can be removed."""
        return [
            n.id for n in nodes
            if n.kind == "playlist" and not n.virtual and n.id not in self.marks
        ]

    def keys(self, rows: Iterable[str]) -> set[str]:
        return {self._lines[r].key for r in rows if r in self._lines}

    def lost(self) -> list[str]:
        """Playlists with a line whose track the import file does not know.
        import_edit.py refuses to write that again."""
        return list(dict.fromkeys(
            playlist_label(*line.node.pair) for line in self._lines.values()
            if line.key not in self._known and line.row not in self.marks
        ))

    def _staying(self, rows: Iterable[str]) -> list[str]:
        return [r for r in rows if r in self._lines and r not in self.marks]

    # --- changing ------------------------------------------------------------------

    def remove_lines(self, rows: Iterable[str]) -> None:
        self._add("line", self.lines(rows))

    def trash(self, rows: Iterable[str]) -> None:
        self._add("track", self.tracks(rows))

    def remove_playlists(self, nodes: Iterable[Node]) -> None:
        self._add("playlist", self.playlists(nodes))

    def _add(self, kind: Kind, targets: list[str]) -> None:
        self.changes += tuple(Change(str(next(_change_numbers)), kind, t) for t in targets)
        self._follow()

    def undo(self, id: str) -> None:
        self.changes = tuple(c for c in self.changes if c.id != id)
        self._follow()

    def set_on_disk(self, keys: frozenset[str]) -> None:
        self.on_disk = keys
        self._follow()

    # --- what follows ----------------------------------------------------------------

    def _follow(self) -> None:
        touching: dict[str, list[Change]] = {}  # by track, in order
        for change in self.changes:
            for key in self._keys(change):
                touching.setdefault(key, []).append(change)
        fates = {key: self._fate(key, changes) for key, changes in touching.items()}

        def matters(change: Change) -> bool:
            """Would its track end differently without this change?"""
            (key,) = self._keys(change)
            others = [c for c in touching[key] if c is not change]
            return self._fate(key, others) != fates[key]

        self.waiting = sum(c.kind == "playlist" or matters(c) for c in self.changes)
        self.marks = {}
        removed = {c.target: c for c in self.changes if c.kind == "playlist"}
        for key, fate in fates.items():
            trash = fate.trashed and key in self.on_disk
            by = {c.target: c.id for c in touching[key] if c.kind != "playlist"}
            for line in self._lines_of.get(key, ()):
                if line.row in fate.lines or (line.node.virtual and not fate.trashed):
                    continue
                # The bigger change comes back first. In a removed playlist only
                # the playlist itself can.
                undo = "" if line.node.id in removed else by.get(key) or by.get(line.row, "")
                self.marks[line.row] = {
                    "text": TO_TRASH if trash else REMOVED, "trash": trash, "undo": undo
                }
        for id, change in removed.items():
            files = sum(fates[k].trashed and k in self.on_disk for k in self._keys(change))
            more = f", {count(files, 'file')} to the Trash" if files else ""
            self.marks[id] = {"text": REMOVED + more, "trash": files > 0, "undo": change.id}

    def _keys(self, change: Change) -> Iterable[str]:
        """The tracks it touches."""
        if change.kind == "track":
            return (change.target,)
        if change.kind == "line":
            return (self._lines[change.target].key,)
        return self._catalog.by_id[change.target].ids

    def _fate(self, key: str, changes: list[Change]) -> Fate:
        lines = {l.row: l.node.id for l in self._lines_of.get(key, ()) if not l.node.virtual}
        trashed = False
        for change in changes:
            if change.kind == "line":
                lines.pop(change.target, None)
            elif change.kind == "track":
                lines, trashed = {}, True
            else:
                left = {row: node for row, node in lines.items() if node != change.target}
                if lines and not left and key in self._known:
                    trashed = True  # no other playlist has it
                lines = left
        return Fate(frozenset(lines), trashed)

    # --- saving --------------------------------------------------------------------

    def steps(self) -> tuple[Step, ...]:
        """The changes for ``applied``, which may run on another thread."""
        steps = []
        gone: set[str] = set()
        for change in self.changes:
            if change.kind == "line":
                line = self._lines[change.target]
                same = [
                    l.row for l in self._lines_of[line.key]
                    if l.node is line.node and l.row not in gone
                ]
                steps.append(Step("line", *line.node.pair, line.key, same.index(line.row)))
                gone.add(line.row)
            elif change.kind == "track":
                steps.append(Step("track", key=change.target))
            else:
                steps.append(Step("playlist", *self._catalog.by_id[change.target].pair))
        return tuple(steps)


def files_on_disk(root: ET.Element) -> frozenset[str]:
    """Keys of the tracks whose file exists. Slow: it looks for every file."""
    found = set()
    for track in root.iterfind("COLLECTION/TRACK"):
        path = decode_location(track.get("Location") or "")
        try:
            there = path is not None and path.is_file()
        except OSError:  # not allowed to look: that is no reason to call it missing
            there = True
        if there:
            found.add(track.get("TrackID") or "")
    return frozenset(found)


def applied(untouched: ImportEditDraft, steps: Iterable[Step]) -> ImportEditDraft:
    """A copy of *untouched* with the changes made to it.

    It keeps the fingerprints of the files as they were first read, so Save
    still notices when something else has changed them since.
    """
    draft = dataclasses.replace(
        untouched,
        root=copy.deepcopy(untouched.root),
        manifest=ConverterManifest(tracks=copy.deepcopy(untouched.manifest.tracks)),
        trash_relative_dests=set(),
        dirty=False,
    )
    for step in steps:
        if step.kind == "line":
            remove_track_from_playlist(
                draft, folder=step.folder, name=step.name, track_id=step.key,
                occurrence=step.occurrence,
            )
        elif step.kind == "track":
            remove_track_from_collection(draft, track_id=step.key)
        else:
            remove_playlist(draft, folder=step.folder, name=step.name)
    return draft


def preview(draft: ImportEditDraft, steps: Iterable[Step]) -> list[PreviewRow]:
    """What Save will do, line by line; whole playlists first."""
    rows = [
        PreviewRow("Whole playlist", "Remove playlist", playlist_label(s.folder, s.name), False)
        for s in steps if s.kind == "playlist"
    ]
    for row in preview_save(draft):
        trash, change = row.action == ACTION_MOVE_TO_TRASH, row.action
        if row.playlist == UNKNOWN_PLAYLIST_NAME and not trash:
            change = "Remove"  # it is in no playlist, and its file is gone
        rows.append(PreviewRow(row.track, change, row.playlist, trash))
    return rows
