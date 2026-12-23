"""What a Rekordbox XML holds, in the form the lists need.

Reading one is slow, so it happens on a worker. The result never changes; what
is ticked, searched or sorted belongs to listing.py.
"""

from __future__ import annotations

import itertools
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import NamedTuple

from cli_error import CliError
from convert.format_policy import SUPPORTED_LOSSLESS_EXT
from convert.paths import target_from_stream
from preview_bit_depth import read_preview_bit_depth
from rekordbox_xml import (
    UNKNOWN_PLAYLIST_NAME,
    collection_indexes,
    decode_location,
    iter_playlist_nodes,
    load_dj_playlists,
    playlist_label,
    unknown_playlist_node,
    unreferenced_collection_track_ids,
)
from ui.text import tidy

Pair = tuple[str, str]  # folder and shown name of a playlist
Limits = tuple[int, int]  # highest bit depth and sample rate to write

_catalog_numbers = itertools.count(1)


class Song(NamedTuple):
    """A track of the collection, however many playlists it is in."""

    title: str  # "Artist - Name"
    format: str  # "FLAC", "" when the XML does not say
    rate: int  # Hz, 0 when the XML does not say
    rating: int  # 0-5
    path: Path | None
    listed: bool  # False for formats that are never converted, like MP3


class Track(NamedTuple):
    """A line of a playlist."""

    id: str
    key: str
    n: int  # place in the playlist, from 1; gaps where unlisted files are
    song: Song | None  # None: the collection has no such track
    search: str


class FileFacts(NamedTuple):
    """What only the file itself can tell."""

    bits: int | None
    missing: bool


@dataclass(frozen=True, eq=False)
class Node:
    """A folder or a playlist."""

    id: str
    kind: str  # "folder" or "playlist"
    pair: Pair  # unique among the playlists, and among the folders
    name: str  # as shown
    folders: tuple[str, ...]  # ids of the folders around it, outermost first
    tracks: tuple[Track, ...] = ()
    skipped: int = 0  # lines that are not in *tracks*, as nothing converts them
    virtual: bool = False  # "Unknown": tracks that are in no playlist
    # Name in the XML when another playlist of the folder has the same one.
    # The converter cannot tell the two apart.
    ambiguous: str = ""

    @cached_property
    def search(self) -> str:
        label = playlist_label(*self.pair)
        return f"{self.name} {label} ({len(self.tracks)} tracks)".casefold()

    @cached_property
    def ids(self) -> Mapping[str, str]:
        """Track key -> id of its first line."""
        ids: dict[str, str] = {}
        for track in self.tracks:
            ids.setdefault(track.key, track.id)
        return ids


class Catalog:
    """Folders and playlists in the order of Rekordbox's tree."""

    def __init__(self, root: ET.Element, nodes: Iterable[Node]) -> None:
        self.root = root
        self.nodes = tuple(nodes)
        self.playlists = {n.pair: n for n in self.nodes if n.kind == "playlist"}
        self.folders = {n.pair: n for n in self.nodes if n.kind == "folder"}
        self.by_id = {n.id: n for n in self.nodes}

    @property
    def real_playlists(self) -> list[Node]:
        return [n for n in self.playlists.values() if not n.virtual]

    def track(self, id: str) -> tuple[Node, Track] | None:
        node = self.by_id.get(id.rpartition(".")[0])
        found = next((t for t in node.tracks if t.id == id), None) if node else None
        return (node, found) if node and found else None


def read_catalog(path: Path) -> Catalog:
    """Read the XML at *path*; the CliError says why that failed."""
    if not path.is_file():
        raise CliError(f"The file is not there: {tidy(path)}")
    try:
        return catalog_of(load_dj_playlists(path))
    except CliError as exc:
        raise CliError(str(exc).replace(str(path), tidy(path))) from exc
    except Exception as exc:  # a broken file must end in a sentence
        raise CliError(f"Could not read {tidy(path)}: {exc}") from exc


def catalog_of(root: ET.Element) -> Catalog:
    # The number keeps ids of different libraries apart, so a late click can
    # never hit a row of another one.
    prefix = str(next(_catalog_numbers))
    songs: dict[int, Song] = {}
    by_id, by_location = collection_indexes(root)

    def tracks_of(node: ET.Element, node_id: str) -> tuple[tuple[Track, ...], int]:
        entries = node.findall("TRACK")
        found = tuple(listed(node, entries, node_id))
        return found, len(entries) - len(found)

    def listed(node: ET.Element, entries: list[ET.Element], node_id: str) -> Iterable[Track]:
        by_key = by_location if node.get("KeyType", "0") == "1" else by_id
        for n, entry in enumerate(entries, start=1):
            key = entry.get("Key") or ""
            if not key:
                continue  # nothing to convert, and nothing to call it by
            element = by_key.get(key)
            song = None
            if element is not None:
                song = songs.get(id(element))
                if song is None:
                    song = songs[id(element)] = _song(element)
                if not song.listed:
                    continue
            yield Track(f"{node_id}.{n}", key, n, song, _search_text(song))

    walked = [(kind, folder, name, node, False) for kind, folder, name, node in iter_playlist_nodes(root)]
    orphans = unreferenced_collection_track_ids(root)
    if orphans and not any(w[:3] == ("playlist", "", UNKNOWN_PLAYLIST_NAME) for w in walked):
        walked.append(("playlist", "", UNKNOWN_PLAYLIST_NAME, unknown_playlist_node(orphans), True))

    # Rekordbox allows the same name twice in one folder. Later ones get a
    # number, so that each row lists its own tracks.
    taken = {(kind, folder, name) for kind, folder, name, _node, _virtual in walked}
    seen: set[tuple[str, str, str]] = set()
    names: list[str] = []
    ambiguous: dict[tuple[str, str, str], str] = {}
    for kind, folder, name, _node, _virtual in walked:
        shown = name
        if (kind, folder, name) in seen:
            copy_no = 2
            while (kind, folder, f"{name} #{copy_no}") in taken:
                copy_no += 1
            shown = f"{name} #{copy_no}"
            taken.add((kind, folder, shown))
            ambiguous[(kind, folder, name)] = ambiguous[(kind, folder, shown)] = name
        seen.add((kind, folder, shown))
        names.append(shown)

    nodes: list[Node] = []
    around: dict[str, tuple[str, ...]] = {"": ()}  # folder path -> ids down to it
    for number, (kind, folder, name, node, virtual) in enumerate(walked):
        node_id, shown = f"{prefix}.{number}", names[number]
        folders = around.get(folder, ())
        if kind == "folder":
            around[playlist_label(folder, name)] = (*folders, node_id)
            nodes.append(Node(node_id, kind, (folder, shown), name, folders))
        else:
            nodes.append(Node(
                node_id, kind, (folder, shown), shown, folders,
                *tracks_of(node, node_id), virtual,
                ambiguous.get((kind, folder, shown), ""),
            ))
    return Catalog(root, nodes)


def _song(track: ET.Element) -> Song:
    artist, name = track.get("Artist") or "", track.get("Name") or ""
    location = track.get("Location") or ""
    path = decode_location(location) if location else None
    kind = (track.get("Kind") or "").strip()
    return Song(
        title=(f"{artist} - {name}" if artist else name) or (path.name if path else "Untitled"),
        format=kind.removesuffix("File").strip(),
        rate=_number(track.get("SampleRate")),
        rating=min(5, max(0, _number(track.get("Rating")) // 51)),
        path=path,
        listed=path is None or path.suffix.casefold() in SUPPORTED_LOSSLESS_EXT,
    )


def _number(text: str | None) -> int:
    try:
        return int(float(text or 0))
    except (ValueError, OverflowError):
        return 0


MISSING_TITLE = "(missing track)"


def _search_text(song: Song | None) -> str:
    if song is None:
        return MISSING_TITLE
    return " ".join([song.title, song.format, song.path.name if song.path else ""]).casefold()


# --- the file behind a track ----------------------------------------------------


def look_at(path: Path) -> FileFacts:
    try:
        if not path.is_file():
            return FileFacts(None, True)
    except OSError:  # not allowed to look: that is no reason to call it missing
        return FileFacts(None, False)
    try:
        return FileFacts(read_preview_bit_depth(path), False)
    except Exception:  # a damaged header only costs the bit depth
        return FileFacts(None, False)


def look_again_at(path: Path, known: FileFacts) -> FileFacts:
    """The same for a file that was there before, without reading it again."""
    try:
        return known if path.is_file() else FileFacts(None, True)
    except OSError:
        return known


def rate_text(rate: int) -> str:
    return f"{rate / 1000:g} kHz"


def source_text(song: Song | None, facts: FileFacts | None) -> str:
    """"24-bit · 48 kHz", with what is known of it."""
    if song is None:
        return ""
    bits = facts.bits if facts else None
    known = (f"{bits}-bit" if bits else "", rate_text(song.rate) if song.rate else "")
    return " · ".join(part for part in known if part)


def note_text(song: Song | None, facts: FileFacts | None, limits: Limits) -> tuple[str, str]:
    """What is special about converting the track: ("48 kHz", "96 → 48 kHz")
    when that is all the limits change, or what is wrong and ""."""
    if song is None:
        return "Not in the collection", ""
    if song.path is None:
        return "No file is known", ""
    if facts and facts.missing:
        return "File not found", ""
    bits, rate = facts.bits if facts and facts.bits else 0, song.rate
    if bits <= limits[0] and rate <= limits[1]:
        return "", ""
    new_bits, new_rate = target_from_stream(
        {"bits_per_raw_sample": str(bits), "sample_rate": str(rate)},
        max_bit_depth=limits[0], max_sample_rate=limits[1],
    )
    fewer, slower = bits > new_bits, rate > new_rate
    if fewer and slower:
        both = f"{new_bits}-bit · {rate_text(new_rate)}"
        return both, f"→ {both}"
    if fewer:
        return f"{new_bits}-bit", f"{bits} → {new_bits}-bit"
    return rate_text(new_rate), f"{rate_text(rate).removesuffix(' kHz')} → {rate_text(new_rate)}"
