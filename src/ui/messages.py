"""What Python and the page send each other.

Python -> page: a patch, ``{"set": {section: value}, "merge": {section: {key:
value or None}}}``. A section in SECTIONS is replaced whole. One in MAPS is a
dictionary that can be large, so only its changed keys travel; None removes one.

Page -> Python: ``send(action, payload)``. The payload's keys are the arguments
of the handler registered with ``@action(name)``. Python never trusts that a row,
dialog or button still exists: a click can be older than the state.

Texts are finished sentences made in Python; the page only lays them out and
sets them as text, never as HTML.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, TypedDict

Tone = Literal["plain", "warn", "error"]
Tick = Literal["on", "some"]  # a key that is absent is not ticked
# finished: "done" (written), "same" (nothing to do), "failed", "missing"
RowStatus = Literal["waiting", "converting", "done", "same", "failed", "missing"]


class App(TypedDict):
    version: str
    # empty: no library to show; main; manage: the converted library is open
    screen: Literal["empty", "main", "manage"]
    # Why lists and settings do not react, or "" when they do.
    locked: Literal["", "loading", "converting", "saving"]
    mac: bool  # says "Finder" and "Trash"


class Library(TypedDict):
    name: str  # file name, "" without a library
    folder: str  # shown with ~
    playlists: int
    loading: bool
    error: str  # why the XML did not load
    searching: bool  # looking for an XML
    message: str  # result of that search, or ""


class PlaylistRow(TypedDict):
    id: str
    kind: Literal["folder", "playlist"]
    name: str
    depth: int
    count: int  # tracks it can convert; 0 for a folder
    open: bool


class Playlists(TypedDict):
    query: str
    rows: list[PlaylistRow]  # in order, without those in closed folders
    hint: str  # instead of rows
    summary: str  # "3 of 11"
    width: int | None  # of the list in pixels; None is the default


class TrackRow(TypedDict):
    """A line of a playlist. Its id is unique in the whole list."""

    n: int  # place in the playlist, from 1
    title: str
    format: str  # "FLAC"
    source: str  # "24-bit · 96 kHz"
    note: str  # what it is reduced to, "48 kHz"; or what is wrong with it
    short: str  # source and note where there is little room, "96 → 48 kHz"
    rating: int  # 0-5
    path: str  # tooltip
    missing: bool  # the file is not there, the note says so
    twin: str  # id of an earlier row with the same track; that one has the status


class TrackGroup(TypedDict):
    """One ticked playlist and which of its tracks to show."""

    name: str
    count: str  # "16 tracks, 1 not convertible"
    open: bool
    rows: list[str]  # keys of "trackRows", in order


class Tracks(TypedDict):
    query: str
    order: list[str]  # keys of the "groups" map
    sort: str  # "" is playlist order, else "track", "source" or "rating"
    reverse: bool
    hint: str  # instead of groups
    summary: str  # "159 selected"
    hidden: str  # "3 hidden by the search", of those selected
    missing: int  # how many of those selected are known to have no file
    scanning: bool


class Reason(TypedDict):
    text: str
    tone: Tone
    action: str  # button to offer beside it: "", "changeOutput" or "reload"


class Convert(TypedDict):
    format: Literal["wav", "aiff"]
    bitDepth: Literal["16", "24"]
    sampleRate: Literal["44100", "48000"]
    output: str  # shown with ~
    outputError: str  # details may follow on a second line, for the tooltip
    outputNote: str  # why it is not the folder the user has saved
    importFile: str  # shown with ~
    canReveal: bool
    hasConverted: bool  # there is a converted library in it
    canManage: bool  # and it can be opened now
    button: str  # "Convert 159 tracks"
    enabled: bool
    reason: Reason


class Run(TypedDict):
    """The bar while preparing and converting; None when nothing runs."""

    percent: float
    title: str  # "Converting 12 of 159"
    detail: str  # file name
    left: str  # "about 6 min left"
    hint: str  # what Cancel does
    cancelling: bool


class Manage(TypedDict):
    folder: str  # shown with ~
    changes: str  # "1 change waiting", "" without any; "Saving…"
    canSave: bool
    selected: str  # "2 tracks selected"
    removePlaylist: str  # the button, "Remove 2 playlists…"
    canRemovePlaylist: bool
    canRemoveTracks: bool
    canTrash: bool
    unknown: str  # PlaylistRow id of the tracks that are in no playlist, or ""
    # The lists themselves are the sections every screen uses. "marks" has the
    # rows that wait for Save.


class Mark(TypedDict):
    text: str  # "To Trash on save"
    trash: bool  # a file goes to the Trash
    undo: str  # id for the "undoChange" action, "" when there is no button


class Dialog(TypedDict):
    """An open dialog; the page shows the last one of the list on top.

    The page answers with ``dialogAnswer(id, answer, data)``. What *props* holds
    belongs to the kind, and is written down where Python opens it.
    """

    id: int
    kind: str
    title: str
    props: dict[str, Any]


class Notice(TypedDict):
    """A short message that goes away by itself; None when there is none."""

    text: str
    tone: Tone


SECTIONS: dict[str, Any] = {
    "app": App,
    "library": Library,
    "playlists": Playlists,
    "tracks": Tracks,
    "convert": Convert,
    "run": Run,
    "manage": Manage,
    "dialogs": list[Dialog],
    "notice": Notice,
}

MAPS: dict[str, Any] = {
    "playlistTicks": Tick,  # by PlaylistRow id
    "groups": TrackGroup,  # by Tracks.order
    "groupTicks": Tick,  # by the same key
    # By TrackRow id: every row shown since the library was loaded, so that
    # search, sort and ticks only send ids.
    "trackRows": TrackRow,
    "trackTicks": Tick,  # by TrackRow id
    "statuses": RowStatus,  # by TrackRow id, while and after converting
    "marks": Mark,  # by TrackRow id and PlaylistRow id, only in manage
}


class Patch(TypedDict, total=False):
    set: dict[str, Any]
    merge: dict[str, dict[str, Any]]


def map_changes(old: Mapping[str, Any], new: Mapping[str, Any]) -> dict[str, Any]:
    """Keys to change so that *old* becomes *new*; None removes a key."""
    changed = {k: v for k, v in new.items() if k not in old or old[k] != v}
    changed.update({k: None for k in old if k not in new})
    return changed


def apply_patch(state: dict[str, Any], patch: Patch) -> None:
    """What the page does with a patch (core.js has the same in JavaScript)."""
    state.update(patch.get("set", {}))
    for section, changes in patch.get("merge", {}).items():
        target = state.setdefault(section, {})
        for key, value in changes.items():
            if value is None:
                target.pop(key, None)
            else:
                target[key] = value
