"""The dialog "Check before converting": what would happen to every file.

props of the dialog "preview":
  summary   "157 files to convert, 1 missing. About 7.9 GB needed, 192 GB free."
  filters   [{id, text, count}], the first one shows everything
  rows      [PreviewRow], problems first
  conflicts what to do about files changed outside this app, "" without any
  block     why Convert cannot run, or ""
  hint      what Convert will leave alone
  button    "Convert 157 tracks"
Answers: "keep" and "overwrite" (data: rows, a list of ids, or none for all),
"convert", and "back" or "cancel".
"""

from __future__ import annotations

import unicodedata
import xml.etree.ElementTree as ET
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypedDict

from convert.models import (
    MISSING_SOURCE_FILE_PREFIX,
    ConversionPreviewItem,
    Plan,
    PlannedTrack,
    PreparedConversion,
    unique_unreadable,
)
from convert.paths import source_key
from convert.preview import (
    conflict_indexes,
    files_to_write,
    format_preview_plain_summary,
    format_size_short,
    preview_block_message,
)
from convert.rerun import CONFLICT_ACTIONS
from rekordbox_xml import collection_indexes, decode_location
from ui.library import Pair, Selection
from ui.text import count, tidy

LOST = ("missing_source", "unreadable_source")
UNDECIDED = "external_modification_conflict"


class PreviewRow(TypedDict):
    id: int  # place in PreparedConversion.preview.items
    track: str
    path: str  # tooltip
    action: str
    reason: str
    result: str  # "AIFF · 16-bit · 44.1 kHz"
    note: str  # "Reduced from 24-bit · 48 kHz"
    size: str
    groups: list[str]  # filters that show it, besides "all"
    problem: bool
    choice: str  # "keep", "overwrite", "ask", or "" when there is no choice


# --- tracks and their names ---------------------------------------------------------


def track_label(el: ET.Element, fallback: str) -> str:
    """"Artist - Title", as in the track list."""
    artist = (el.get("Artist") or "").strip()
    title = (el.get("Name") or "").strip()
    return " - ".join(part for part in (artist, title) if part) or fallback


def path_key(path: Path | str) -> str:
    """Macs spell accents in two ways; this is one of them."""
    return unicodedata.normalize("NFC", str(path))


def missing_paths(plans: list[Plan]) -> list[Path]:
    """Source files that are not there, each one once, in playlist order."""
    found = dict.fromkeys(
        warning.removeprefix(MISSING_SOURCE_FILE_PREFIX)
        for plan in plans
        for warning in plan.warnings
    )
    return [Path(text) for text in found]


Place = tuple[Pair, str]  # a playlist and the key of a track in it


@dataclass(frozen=True)
class Tracks:
    """How the files of a conversion belong to the rows of the window."""

    names: Mapping[str, str]  # path_key -> "Artist - Title"
    items: Sequence[Sequence[Place]]  # as PreparedConversion.items
    missing: Sequence[Place]
    unreadable: Sequence[Place]

    def name(self, path: Path) -> str:
        return self.names.get(path_key(path)) or path.name or str(path)


def match_tracks(prepared: PreparedConversion, selection: Selection) -> Tracks:
    """Find the rows of every file; a file can be in many playlists."""
    index = {source_key(item.source_path): i for i, item in enumerate(prepared.items)}
    lost = {path_key(path) for path in missing_paths(prepared.plans)}
    names: dict[str, str] = {}
    items: list[list[Place]] = [[] for _ in prepared.items]
    missing: list[Place] = []
    unreadable: list[Place] = []
    # All playlists come from one library.
    by_id, by_location = collection_indexes(prepared.plans[0].source_root)
    for pair, plan in zip(selection.playlists, prepared.plans):
        planned = {id(track.source_el): track.source_path for track in plan.tracks}
        for key in selection.keys[pair]:
            el = by_id.get(key)
            if el is None:
                el = by_location.get(key)
            if el is None:
                continue
            path = planned.get(id(el)) or decode_location(el.get("Location", ""))
            if path is not None:
                names.setdefault(path_key(path), track_label(el, path.name))
            if id(el) in planned:
                items[index[source_key(planned[id(el)])]].append((pair, key))
            elif path is not None and path_key(path) in lost:
                missing.append((pair, key))
            else:
                unreadable.append((pair, key))
    return Tracks(names, items, missing, unreadable)


# --- words ---------------------------------------------------------------------------

_AGAIN = "Convert again"
_ACTIONS = {
    "recreate_missing": "Convert",
    "transcode": _AGAIN,
    "rewrite_container": _AGAIN,
    "update_metadata": "Update tags",
    "reuse": "Skip",
    "in_place_noop": "Skip",
    "refresh_xml": "Skip",
    "keep_modified": "Keep",
    "overwrite_modified": "Overwrite",
    UNDECIDED: "Choose",
    "missing_source": "Missing",
    "unreadable_source": "Left out",
}
_REASONS = {
    "not_converted": "Not converted yet",
    "dest_missing": "The converted file is gone",
    "external_modification": "Changed outside this app",
    "kept_modified": "You kept your version, but the source or the settings changed",
    "incomplete": "The last conversion did not finish",
    "unverified": "A file is there, but not known to be complete",
    "source_changed": "The source file changed",
    "recipe_changed": "Converted with another quality",
    "revision_changed": "This version of the app writes files differently",
    "metadata_changed": "Details changed in Rekordbox",
    "unchanged": "Already converted",
    "in_place": "The source is the converted file",
    "source_missing": "Source file not found",
}


def quality(bits: int | None, rate: int | None) -> str:
    """"24-bit · 48 kHz"."""
    parts = [f"{bits}-bit"] if bits else []
    if rate:
        parts.append(f"{rate / 1000:g} kHz")
    return " · ".join(parts)


def _reduced_from(item: PlannedTrack) -> str:
    more_bits = item.source_bits is not None and item.source_bits > item.bit_depth
    higher = item.source_rate is not None and item.source_rate > item.sample_rate
    if not (more_bits or higher):
        return ""
    return "Reduced from " + quality(item.source_bits, item.source_rate)


def _reason(item: ConversionPreviewItem) -> str:
    if item.action == "refresh_xml":
        return "Already converted, only its details changed in Rekordbox"
    return _REASONS.get(item.reason_code) or item.reason


def _groups(item: ConversionPreviewItem) -> list[str]:
    groups = []
    if item.action in LOST or item.action in CONFLICT_ACTIONS:
        groups.append("attention")
    if files_to_write([item]):
        groups.append("write")
    elif item.action not in LOST and item.action not in CONFLICT_ACTIONS:
        groups.append("same")
    return groups


def _row(
    index: int, item: ConversionPreviewItem, path: Path, planned: PlannedTrack | None, tracks: Tracks
) -> PreviewRow:
    writes = bool(files_to_write([item]))
    choice = ""
    if item.action in CONFLICT_ACTIONS:
        choice = {"keep_modified": "keep", "overwrite_modified": "overwrite"}.get(item.action, "ask")
    result = note = ""
    if planned is not None and writes:
        result = f"{planned.output_format.upper()} · {quality(item.bit_depth, item.sample_rate)}"
        note = _reduced_from(planned) if item.write_kind == "audio" else ""
    return {
        "id": index,
        "track": tracks.name(path),
        "path": tidy(path),
        "action": _ACTIONS.get(item.action, item.action),
        "reason": _reason(item),
        "result": result,
        "note": note,
        "size": format_size_short(item.size_bytes) if writes and item.size_bytes else "",
        "groups": _groups(item),
        "problem": item.action in LOST or item.action == UNDECIDED,
        "choice": choice,
    }


# --- the dialog ------------------------------------------------------------------------


def preview_props(prepared: PreparedConversion, tracks: Tracks) -> dict[str, Any]:
    """Asks the disk how much is free, so it may take a moment."""
    preview = prepared.preview
    # In the same order as build_conversion_preview() puts them.
    paths = [
        *(item.source_path for item in prepared.items),
        *missing_paths(prepared.plans),
        *(track.source_path for track in unique_unreadable(prepared.plans)),
    ]
    rows = [
        _row(i, item, paths[i], prepared.items[i] if i < len(prepared.items) else None, tracks)
        for i, item in enumerate(preview.items)
    ]
    # A choice changes a row, but must not move it.
    rows.sort(key=lambda row: "attention" not in row["groups"])
    writes = files_to_write(preview.items)
    return {
        "summary": _summary(prepared),
        "filters": _filters(rows),
        "rows": rows,
        "conflicts": _conflicts(prepared),
        "block": block_reason(prepared),
        "hint": _hint(prepared, writes),
        "button": _button(prepared, writes),
    }


def _button(prepared: PreparedConversion, writes: int) -> str:
    if writes:
        return f"Convert {count(writes, 'track')}"
    return "Update import file" if prepared.items else "Convert"


def _summary(prepared: PreparedConversion) -> str:
    text = format_preview_plain_summary(prepared.preview, prepared.library_dir)
    return text.replace("; about ", ". About ") + "."


def _filters(rows: list[PreviewRow]) -> list[dict[str, Any]]:
    filters = [{"id": "all", "text": "All", "count": len(rows)}]
    for name, text in (
        ("write", "To convert"), ("same", "Already converted"), ("attention", "Needs attention"),
    ):
        number = sum(1 for row in rows if name in row["groups"])
        if number:
            filters.append({"id": name, "text": text, "count": number})
    return filters


def _conflicts(prepared: PreparedConversion) -> str:
    number = len(conflict_indexes(prepared.preview))
    if not number:
        return ""
    which = "it" if number == 1 else "each, or for all"
    was = "was" if number == 1 else "were"
    return f"{count(number, 'converted file')} {was} changed outside this app. Choose for {which}:"


def block_reason(prepared: PreparedConversion) -> str:
    """Why nothing can be converted now, or "". Looks at the disk again."""
    undecided = sum(1 for item in prepared.preview.items if item.action == UNDECIDED)
    if undecided:
        return (
            f"Choose “Keep my file” or “Overwrite” for {count(undecided, 'changed file')} first."
        )
    if not prepared.items:
        return "None of these tracks can be converted."
    return preview_block_message(prepared.preview, prepared.library_dir) or ""


def _hint(prepared: PreparedConversion, writes: int) -> str:
    if not prepared.items:
        return "Reconnect the drive or fix the paths in Rekordbox, then export again."
    items = prepared.preview.items
    missing = sum(1 for item in items if item.action == "missing_source")
    lost = missing + sum(1 for item in items if item.action == "unreadable_source")
    replaced = sum(1 for item in items if item.action == "overwrite_modified")
    parts = []
    if lost == 1:
        parts.append(f"The {'missing' if missing else 'unreadable'} track is left out.")
    elif lost:
        kind = "missing" if missing == lost else "missing or unreadable"
        parts.append(f"The {lost:,} {kind} tracks are left out.")
    if replaced:
        parts.append(f"{count(replaced, 'changed file')} will be replaced.")
    if not writes:
        parts.append("No audio is written, only the import file for Rekordbox is brought up to date.")
    elif lost and writes + lost == len(items):
        parts.append("Everything else converts, and your originals are not touched.")
    else:
        parts.append("Your originals are not touched.")
    return " ".join(parts)
