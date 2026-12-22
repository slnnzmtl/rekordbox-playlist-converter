"""Playlists / tracklist mixin."""

from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from gui import constants
from gui import runtime
from gui import tracklist as gui_tracklist
from gui.types import PlaylistEntry, PlaylistNodeKind, TrackLeafRef
from preview_bit_depth import (
    PREVIEW_BIT_DEPTH_BATCH,
    PREVIEW_BIT_DEPTH_YIELD_S,
    cached_preview_bit_depth,
    peek_cached_preview_bit_depth,
)


# Tk event.state bits that add to a selection: Shift, plus Command (Mod1) on
# macOS or Control elsewhere. Control-click on macOS is a right-click, and Mod1
# is Num Lock on Windows.
_EXTEND_MODIFIERS = 0x1 | (0x8 if sys.platform == "darwin" else 0x4)


def _extends_selection(event: object) -> bool:
    return bool(int(getattr(event, "state", 0) or 0) & _EXTEND_MODIFIERS)


@dataclass(frozen=True)
class BrowserViewState:
    """What Refresh keeps: both searches and the selection."""

    playlist_query: str = ""
    track_query: str = ""
    playlists: tuple[tuple[str, str], ...] = ()
    # (folder, name) -> chosen keys; a playlist whose every track was chosen is
    # left out, so tracks added to it since come back selected too.
    tracks: dict[tuple[str, str], frozenset[str]] = field(default_factory=dict)


class PlaylistsMixin:
    def _selection_locked(self) -> bool:
        """Clicks and keys must not change the selection while this holds."""
        return bool(self._busy or self._xml_loading)

    def _request_tracklist_refresh(self) -> None:
        """Rebuild the tracklist once, after the pending events have run.

        Selecting many playlists fires several <<TreeviewSelect>> events, and
        each rebuild of a large tracklist takes a noticeable time.
        """
        if self._tracklist_refresh_pending:
            return
        self._tracklist_refresh_pending = True
        self.root.after_idle(self._flush_tracklist_refresh)

    def _flush_tracklist_refresh(self) -> None:
        """Run a requested rebuild now; nothing happens if none is pending."""
        if self._tracklist_refresh_pending:
            self._refresh_tracklist_preview()

    def _on_playlist_search_typed(self) -> None:
        if self._playlist_search.query().casefold() != self._playlist_filter_query:
            self._apply_playlist_filter()

    def _on_track_search_typed(self) -> None:
        if self._track_search.query().casefold() != self._track_filter_query:
            self._refresh_tracklist_preview()

    def _clear_playlist_tree(self) -> None:
        self.playlist_tree.delete(*self.playlist_tree.get_children())
        self._playlist_iids = {}
        self._playlist_selection_seen = frozenset()
    def _active_view_root(self):
        root = getattr(self, "_view_root", None)
        if root is not None:
            return root
        return self._source_root

    def _paint_playlist_tree(
        self, root, *, select: list[tuple[str, str]] | None = None
    ) -> None:
        """Populate playlist entries/tree from *root* without changing `_source_root`.

        *select* is ``(folder, name)`` playlist rows to restore after rebuild.
        """
        keep = (
            list(select)
            if select is not None
            else self._selected_playlists(unique_names=False)
        )
        self._playlist_entries = []
        self._collection_indexes_cache = None
        with self._preview_bit_depth_lock:
            self._preview_bit_depth_cache.clear()
        if root is None:
            self._clear_playlist_tree()
            self._hidden_playlist_selection = []
            self._refresh_tracklist_preview()
            return
        self._view_root = root
        self._collection_indexes_cache = runtime.collection_indexes(root)
        nodes = runtime.iter_playlist_nodes(root)
        by_id, by_location = self._collection_indexes_cache
        taken = {(folder, name) for kind, folder, name, _n in nodes if kind == "playlist"}
        seen: set[tuple[str, str]] = set()
        self._ambiguous_playlists = {}
        for kind, folder, name, node in nodes:
            if kind == "playlist":
                if (folder, name) in seen:
                    # Rekordbox allows same-named playlists in one folder. Label
                    # later copies so each row lists its own tracks.
                    original, copy_no = name, 2
                    while (folder, f"{original} #{copy_no}") in taken:
                        copy_no += 1
                    name = f"{original} #{copy_no}"
                    taken.add((folder, name))
                    self._ambiguous_playlists[(folder, original)] = original
                    self._ambiguous_playlists[(folder, name)] = original
                seen.add((folder, name))
            count = (
                runtime.playlist_preview_track_count(
                    node,
                    by_id,
                    by_location,
                    supported_ext=runtime.SUPPORTED_LOSSLESS_EXT,
                )
                if kind == "playlist"
                else 0
            )
            self._playlist_entries.append(
                PlaylistEntry.from_walk(kind, folder, name, count, node)
            )
        existing_unknown = any(
            kind == "playlist"
            and folder == ""
            and name == runtime.UNKNOWN_PLAYLIST_NAME
            for kind, folder, name, _node in nodes
        )
        orphan_ids = runtime.unreferenced_collection_track_ids(root)
        if orphan_ids and not existing_unknown:
            unknown_node = runtime.unknown_playlist_node(orphan_ids)
            unknown_count = runtime.playlist_preview_track_count(
                unknown_node,
                by_id,
                by_location,
                supported_ext=runtime.SUPPORTED_LOSSLESS_EXT,
            )
            self._playlist_entries.append(
                PlaylistEntry.from_walk(
                    "playlist",
                    "",
                    runtime.UNKNOWN_PLAYLIST_NAME,
                    unknown_count,
                    unknown_node,
                    virtual=True,
                )
            )
        self._apply_playlist_filter(select=keep)

    def _load_playlists(
        self,
        *,
        keep: BrowserViewState | None = None,
        on_done: Callable[[], None] | None = None,
    ) -> None:
        """Read the XML in xml_var on a worker thread, then show its playlists.

        *keep* restores searches and selection (Refresh); *on_done* runs on the
        window's thread once the result is shown, whether or not it loaded.
        """
        if self._import_edit_active():
            return
        self._xml_load_gen += 1
        gen = self._xml_load_gen
        self._clear_playlist_tree()
        self._playlist_entries = []
        self._hidden_playlist_selection = []
        self._track_selection.clear()
        self._source_root = None
        self._loaded_xml_path = None
        self._xml_load_error = ""
        self._view_root = None
        self._collection_indexes_cache = None
        # Clear under the same lock used by peek/fill so a probe worker cannot
        # race a load that resets the cache.
        with self._preview_bit_depth_lock:
            self._preview_bit_depth_cache.clear()
        xml_s = self.xml_var.get().strip()
        path = Path(xml_s).expanduser() if xml_s else None
        if path is not None and not path.is_file():
            self._xml_load_error = f"XML not found: {path}"
            self._failed_xml_path = path
        if path is None or self._xml_load_error:
            self._set_xml_loading(False)
            self._refresh_tracklist_preview()
            if on_done is not None:
                on_done()
            return
        self._set_xml_loading(True)
        self._refresh_tracklist_preview()
        typed = (self._playlist_search.query(), self._track_search.query())
        runtime.load_xml_in_background(
            path,
            lambda outcome: self._apply_loaded_xml(
                gen, path, outcome, keep=keep, on_done=on_done, typed=typed
            ),
            ui=self._ui,
        )

    def _apply_loaded_xml(
        self,
        gen: int,
        path: Path,
        outcome: object,
        *,
        keep: BrowserViewState | None,
        on_done: Callable[[], None] | None,
        typed: tuple[str, str] = ("", ""),
    ) -> None:
        """Show a finished load. *typed* holds both searches as they were when
        it started: text typed into a box since then is left alone."""
        if gen != self._xml_load_gen:
            return  # a later load replaced this one
        self._set_xml_loading(False)
        if self._import_edit_active():
            return
        if isinstance(outcome, BaseException):
            self._xml_load_error = str(outcome)
            self._failed_xml_path = path
            self._sync_convert_button()
            self._refresh_tracklist_preview()
        else:
            self._source_root = outcome
            self._loaded_xml_path = path
            self._remember_recent_xml(path)
            keep = keep or BrowserViewState()
            for search, wanted, before in (
                (self._playlist_search, keep.playlist_query, typed[0]),
                (self._track_search, keep.track_query, typed[1]),
            ):
                if search.query() == before:
                    search.set_text(wanted)
            self._track_selection = {
                pair: set(keys) for pair, keys in keep.tracks.items()
            }
            self._paint_playlist_tree(outcome, select=list(keep.playlists))
            self._prune_track_selection()
        if on_done is not None:
            on_done()

    def _browser_view_state(self) -> BrowserViewState:
        self._remember_track_selection()
        tracks: dict[tuple[str, str], frozenset[str]] = {}
        for pair, keys in self._track_selection.items():
            if keys != self._listed_track_keys(*pair):
                tracks[pair] = frozenset(keys)
        return BrowserViewState(
            playlist_query=self._playlist_search.query(),
            track_query=self._track_search.query(),
            playlists=tuple(self._selected_playlists(unique_names=False)),
            tracks=tracks,
        )

    def _listed_track_keys(self, folder: str, name: str) -> set[str]:
        """Keys of the playlist's tracks the tracklist lists, with no search.

        Files it cannot convert (MP3 and so on) are never listed, so they can
        never be selected either.
        """
        node = self._playlist_node(folder, name)
        view_root = self._active_view_root()
        if node is None or view_root is None:
            return set()
        if self._collection_indexes_cache is None:
            self._collection_indexes_cache = runtime.collection_indexes(view_root)
        by_id, by_location = self._collection_indexes_cache
        by_key = by_location if node.get("KeyType", "0") == "1" else by_id
        return {
            key
            for t in node.findall("TRACK")
            if (key := t.get("Key") or "")
            and runtime.track_included_in_playlist_preview(
                by_key.get(key), supported_ext=runtime.SUPPORTED_LOSSLESS_EXT
            )
        }

    def _prune_track_selection(self) -> None:
        """Drop kept track keys the reloaded playlists no longer contain."""
        for pair, keys in self._track_selection.items():
            keys &= self._listed_track_keys(*pair)

    @staticmethod
    def _playlist_iid(kind: str, folder: str, name: str) -> str:
        return gui_tracklist.playlist_iid(
            kind, folder, name, playlist_label=runtime.playlist_label
        )

    @staticmethod
    def _playlist_row_text(kind: str, name: str, count: int) -> str:
        return gui_tracklist.playlist_row_text(kind, name, count)

    def _apply_playlist_filter(
        self, *, select: list[tuple[str, str]] | None = None
    ) -> None:
        keep_sel = (
            select
            if select is not None
            else self._selected_playlists(unique_names=False)
        )
        query = self._playlist_search.query().casefold()
        self._playlist_filter_query = query
        self._clear_playlist_tree()

        if query:
            keep: set[tuple[str, str, str]] = set()
            for entry in self._playlist_entries:
                if entry.kind != PlaylistNodeKind.PLAYLIST:
                    continue
                label = runtime.playlist_label(entry.folder, entry.name)
                display = f"{label} ({entry.count} tracks)"
                haystack = f"{entry.name} {label} {display}".casefold()
                if query not in haystack:
                    continue
                keep.add((entry.kind.value, entry.folder, entry.name))
                parts = [p for p in entry.folder.split(" / ") if p] if entry.folder else []
                for i in range(len(parts)):
                    anc_folder = " / ".join(parts[:i]) if i else ""
                    keep.add(("folder", anc_folder, parts[i]))
            visible = [
                entry
                for entry in self._playlist_entries
                if (entry.kind.value, entry.folder, entry.name) in keep
            ]
        else:
            visible = list(self._playlist_entries)

        folder_iid_by_path: dict[str, str] = {"": ""}
        for entry in visible:
            kind = entry.kind.value
            folder = entry.folder
            name = entry.name
            count = entry.count
            base_iid = iid = self._playlist_iid(kind, folder, name)
            copy_no = 1
            while iid in self._playlist_iids:  # same folder name twice
                copy_no += 1
                iid = f"{base_iid}#{copy_no}"
            parent_path = folder
            parent_iid = folder_iid_by_path.get(parent_path, "")
            text = self._playlist_row_text(kind, name, count)
            self.playlist_tree.insert(parent_iid, tk.END, iid=iid, text=text, open=False)
            self._playlist_iids[iid] = (kind, folder, name)
            if kind == "folder":
                child_path = runtime.playlist_label(folder, name)
                folder_iid_by_path[child_path] = iid

        if query:
            for iid, (kind, _folder, _name) in self._playlist_iids.items():
                if kind == "folder":
                    self.playlist_tree.item(iid, open=True)

        self._select_playlist_rows(keep_sel)
        self._refresh_tracklist_preview()

    def _select_playlist_rows(self, pairs: list[tuple[str, str]]) -> None:
        wanted = set(pairs)
        shown = {
            (meta[1], meta[2])
            for meta in self._playlist_iids.values()
            if meta[0] == "playlist"
        }
        known = {
            (entry.folder, entry.name)
            for entry in self._playlist_entries
            if entry.kind == PlaylistNodeKind.PLAYLIST
        }
        # Edit mode can trash files, so it only ever acts on rows in view.
        self._hidden_playlist_selection = [
            pair
            for pair in pairs
            if pair in known
            and pair not in shown
            and not self._import_edit_active()
        ]
        iids = [
            iid
            for iid, meta in self._playlist_iids.items()
            if meta[0] == "playlist" and (meta[1], meta[2]) in wanted
        ]
        self.playlist_tree.selection_set(iids)
        # Tk reports this change later; _on_playlist_select then ignores it.
        self._playlist_selection_seen = frozenset(iids)
        for iid in iids:
            parent = self.playlist_tree.parent(iid)
            while parent:
                self.playlist_tree.item(parent, open=True)
                parent = self.playlist_tree.parent(parent)

    def _shown_playlist_pairs(self, parent: str = "") -> list[tuple[str, str]]:
        """Playlists listed under *parent* (the whole tree by default)."""
        pairs: list[tuple[str, str]] = []
        for iid in self.playlist_tree.get_children(parent):
            meta = self._playlist_iids.get(iid)
            if meta is None:
                continue
            if meta[0] == "playlist":
                pairs.append((meta[1], meta[2]))
            else:
                pairs.extend(self._shown_playlist_pairs(iid))
        return pairs

    def _choose_playlists(self, pairs: list[tuple[str, str]]) -> None:
        self._select_playlist_rows(pairs)
        self._request_tracklist_refresh()

    def _select_all_playlists(self) -> str:
        """Select every listed playlist, keeping those hidden by the search."""
        if not self._selection_locked():
            kept = self._selected_playlists(unique_names=False)
            self._choose_playlists(kept + self._shown_playlist_pairs())
        return "break"

    def _select_no_playlists(self) -> str:
        if not self._selection_locked():
            self._choose_playlists([])
        return "break"

    def _select_all_tracks(self) -> str:
        if not self._selection_locked():
            self.tracklist_tree.selection_set(list(self._tracklist_iids))
            self._on_tracklist_select()
        return "break"

    def _select_no_tracks(self) -> str:
        """Clear the track selection, tracks hidden by the search included."""
        if not self._selection_locked():
            # Every selected playlist, also those not listed yet because the
            # search hides all their tracks: they would start fully selected.
            for pair in self._selected_playlists(unique_names=False):
                self._track_selection[pair] = set()
            self.tracklist_tree.selection_set(())
            self._on_tracklist_select()
        return "break"

    def _on_playlist_button1(self, event: object) -> str | None:
        """A folder's arrow opens it; its name selects the playlists inside."""
        if self._selection_locked():
            return "break"
        tree = self.playlist_tree
        y = getattr(event, "y", None)
        if y is None:
            return None
        row = tree.identify_row(y)
        if not row:
            return None
        meta = self._playlist_iids.get(row)
        if meta is None:
            return None
        if meta[0] != "folder":
            self._forget_hidden_playlists(event)
            return None
        # "break" skips the class binding that would move keyboard focus here,
        # and Cmd-A or the arrow keys should act on this list next.
        tree.focus_set()
        x = getattr(event, "x", None)
        if x is not None and tree.identify_element(x, y) == "Treeitem.indicator":
            tree.item(row, open=not bool(tree.item(row, "open")))
            return "break"
        inside = self._shown_playlist_pairs(row)
        if _extends_selection(event):
            inside = self._selected_playlists(unique_names=False) + inside
        tree.focus(row)
        self._choose_playlists(inside)
        return "break"

    def _forget_hidden_playlists(self, event: object = None) -> None:
        """A plain click means "only this one", filtered-out playlists included."""
        if self._hidden_playlist_selection and not _extends_selection(event):
            self._hidden_playlist_selection = []
            self._request_tracklist_refresh()

    def _on_playlist_arrow(self, event: object) -> str | None:
        if self._selection_locked():
            return "break"
        if self.playlist_tree.focus():
            self._forget_hidden_playlists(event)
        return None

    def _on_tracklist_arrow(self, event: object) -> str | None:
        if self._selection_locked():
            return "break"
        if self.tracklist_tree.focus():
            self._forget_hidden_tracks(event)
        return None

    def _block_while_locked(self, _event: object = None) -> str | None:
        """Swallow tree keys and clicks while converting or loading."""
        return "break" if self._selection_locked() else None

    def _on_playlist_select(self, _event: object = None) -> None:
        if self._selection_locked():
            return
        tree = self.playlist_tree
        current = tree.selection()
        keep = [
            iid
            for iid in current
            if (meta := self._playlist_iids.get(iid)) is not None
            and meta[0] == "playlist"
        ]
        if len(keep) != len(current):
            tree.selection_set(keep)
        # Tk also reports selections this app set itself, after the fact, and
        # each would rebuild the tracklist again.
        if frozenset(keep) == self._playlist_selection_seen:
            return
        self._playlist_selection_seen = frozenset(keep)
        self._request_tracklist_refresh()

    def _resync_selection_after_lock(self) -> None:
        """Pick up a selection made while clicks were blocked."""
        if frozenset(self.playlist_tree.selection()) != self._playlist_selection_seen:
            self._on_playlist_select()
        else:
            self._on_tracklist_select()

    def _on_tracklist_button1(self, event: object) -> str | None:
        """Expand/collapse on a playlist group must not change selection."""
        if self._selection_locked():
            return "break"
        tree = self.tracklist_tree
        y = getattr(event, "y", None)
        x = getattr(event, "x", None)
        if y is None or x is None:
            return None
        row = tree.identify_row(y)
        if not row:
            return None
        if row not in self._tracklist_group_iids:
            self._forget_hidden_tracks(event)
            return None
        element = tree.identify("element", x, y)
        display = tree.cget("displaycolumns")
        if display in ("", "#all") or display == ("#all",):
            display_cols = list(tree.cget("columns"))
        else:
            display_cols = list(display)
        clicked = gui_tracklist.tracklist_display_column_id(
            tree.identify_column(x), display_cols
        )
        if element != "Treeitem.indicator" and clicked != "twisty":
            self._forget_hidden_tracks(event)
            return None
        is_open = not bool(tree.item(row, "open"))
        tree.item(row, open=is_open)
        self._set_tracklist_group_open(row, is_open)
        return "break"

    def _shown_track_keys(self) -> dict[tuple[str, str], set[str]]:
        shown: dict[tuple[str, str], set[str]] = {}
        for ref in self._tracklist_iids.values():
            shown.setdefault((ref.folder, ref.name), set()).add(ref.key)
        return shown

    def _forget_hidden_tracks(self, event: object = None) -> None:
        """A plain click replaces the selection, filtered-out tracks included."""
        if _extends_selection(event):
            return
        shown = self._shown_track_keys()
        # Playlists without a search match have no entry yet; give them an empty
        # one, or they would come back fully selected when the search clears.
        for pair in self._selected_playlists(unique_names=False):
            self._track_selection[pair] = self._track_selection.get(
                pair, set()
            ) & shown.get(pair, set())

    def _remember_track_selection(self) -> None:
        """Record shown rows' selection; leave filtered-out tracks as they were."""
        picked: dict[tuple[str, str], set[str]] = {}
        for iid in self.tracklist_tree.selection():
            ref = self._tracklist_iids.get(iid)
            if ref is not None:
                picked.setdefault((ref.folder, ref.name), set()).add(ref.key)
        for pair, shown in self._shown_track_keys().items():
            hidden = self._track_selection.get(pair, set()) - shown
            self._track_selection[pair] = hidden | picked.get(pair, set())

    def _set_tracklist_group_open(self, group_iid: str, is_open: bool) -> None:
        key = self._tracklist_group_iids.get(group_iid)
        if key is None:
            return
        self._tracklist_group_open[key] = is_open
        values = list(self.tracklist_tree.item(group_iid, "values"))
        twisty_idx = gui_tracklist.TRACKLIST_VALUE_COLUMNS.index("twisty")
        if twisty_idx < len(values):
            values[twisty_idx] = gui_tracklist.tracklist_twisty_mark(is_open=is_open)
            self.tracklist_tree.item(group_iid, values=values)

    def _remember_tracklist_group_open(self, _event: object = None) -> None:
        iid = self.tracklist_tree.focus()
        if iid in self._tracklist_group_iids:
            self._set_tracklist_group_open(
                iid, bool(self.tracklist_tree.item(iid, "open"))
            )

    def _on_tracklist_select(self, _event: object = None) -> None:
        if self._selection_locked():
            return
        preview = self.tracklist_tree
        selected = list(preview.selection())
        leaf_iids: list[str] = []
        remapped = False
        for iid in selected:
            if iid in self._tracklist_iids:
                leaf_iids.append(iid)
                continue
            remapped = True
            for child in preview.get_children(iid):
                if child in self._tracklist_iids:
                    leaf_iids.append(child)
        seen: set[str] = set()
        unique_leaves: list[str] = []
        for iid in leaf_iids:
            if iid not in seen:
                seen.add(iid)
                unique_leaves.append(iid)
        if remapped or set(selected) != set(unique_leaves):
            preview.selection_set(unique_leaves)
        if frozenset(unique_leaves) == self._tracklist_selection_seen:
            return  # Tk reporting a selection this app set itself
        self._tracklist_selection_seen = frozenset(unique_leaves)
        self._remember_track_selection()
        self._sync_tracklist_header_highlights()
        self._update_selection_counter()

    def _sync_tracklist_header_highlights(self) -> None:
        """Darker blue on playlist group rows when any of their tracks are selected."""
        preview = self.tracklist_tree
        active = {
            group
            for iid in preview.selection()
            if (group := self._tracklist_leaf_group.get(iid)) is not None
        }
        # Only touch rows whose state changed: a large tracklist has hundreds.
        for group_iid in active ^ self._tracklist_highlighted:
            tags = (
                (constants.TRACKLIST_HEADER_TAG, constants.TRACKLIST_HEADER_SELECTED_TAG)
                if group_iid in active
                else (constants.TRACKLIST_HEADER_TAG,)
            )
            preview.item(group_iid, tags=tags)
        self._tracklist_highlighted = active

    def _tracklist_selection_counts(self) -> tuple[int, int]:
        """(unique tracks, playlists) among the selected rows: what Convert uses."""
        unique_keys: set[str] = set()
        playlists: set[tuple[str, str]] = set()
        virtual = {
            (entry.folder, entry.name)
            for entry in self._playlist_entries
            if entry.virtual
        }
        for iid in self.tracklist_tree.selection():
            meta = self._tracklist_iids.get(iid)
            if meta is None or not meta.key or (meta.folder, meta.name) in virtual:
                continue  # Convert skips "Unknown", so the count does too
            playlists.add((meta.folder, meta.name))
            unique_keys.add(meta.key)
        return len(unique_keys), len(playlists)

    def _update_selection_counter(self) -> None:
        tracks, playlists = self._tracklist_selection_counts()
        self.selection_count_var.set(
            gui_tracklist.selection_counter_text(
                tracks, playlists, loaded=self._active_view_root() is not None
            )
        )
        self._sync_convert_button()
        self._sync_edit_action_buttons()

    def _show_tracklist_hint(self, text: str) -> None:
        """Text over the empty tracklist; an empty string removes it."""
        self.tracklist_hint_var.set(text)
        if text:
            self.tracklist_hint.place(
                in_=self.tracklist_tree, relx=0.5, rely=0.4, anchor="center"
            )
        else:
            self.tracklist_hint.place_forget()

    def _tracklist_hover_path(self, iid: str) -> str | None:
        path = self._tracklist_paths.get(iid)
        if path is None:
            return None
        return str(path)

    def _playlist_entry(self, folder: str, name: str):
        for entry in self._playlist_entries:
            if (
                entry.kind == PlaylistNodeKind.PLAYLIST
                and entry.folder == folder
                and entry.name == name
            ):
                return entry
        return None

    def _playlist_node(self, folder: str, name: str):
        entry = self._playlist_entry(folder, name)
        return None if entry is None else entry.node

    def _playlist_is_virtual(self, folder: str, name: str) -> bool:
        entry = self._playlist_entry(folder, name)
        return False if entry is None else entry.virtual

    @staticmethod
    def _track_preview_row(track) -> tuple[str, str, str, str, str]:
        """Return (label, format, bit_depth, sample_rate, rating) from a TRACK.

        Bit depth is always — here; file headers are filled asynchronously.
        """
        return gui_tracklist.track_preview_row(track)

    def _sync_scan_indicator(self) -> None:
        if self._busy or not self._preview_scan_active:
            self.scan_status_var.set("")
            return
        self.scan_status_var.set(constants.SCANNING_BIT_DEPTH)

    def _set_preview_scan_active(self, active: bool) -> None:
        self._preview_scan_active = active
        self._sync_scan_indicator()

    def _refresh_tracklist_preview(self) -> None:
        self._tracklist_refresh_pending = False
        try:
            hint = self._rebuild_tracklist()
        finally:
            self._update_selection_counter()
        self._show_tracklist_hint(hint)
        self._set_idle_status()

    def _empty_tracklist(self) -> None:
        self._tracklist_group_open.clear()
        self._track_selection.clear()
        self._set_preview_scan_active(False)
        self.tracklist_tree.configure(
            displaycolumns=gui_tracklist.tracklist_display_columns(show_missing=False)
        )

    def _rebuild_tracklist(self) -> str:
        """Paint the selected playlists' tracks; return the hint for no rows."""
        # Rows are about to go; a pending <<TreeviewSelect>> would arrive too late.
        self._remember_track_selection()
        self._tracklist_tech_gen += 1
        gen = self._tracklist_tech_gen
        self.tracklist_tree.delete(*self.tracklist_tree.get_children())
        self._tracklist_iids = {}
        self._tracklist_paths = {}
        self._tracklist_group_iids = {}
        self._tracklist_leaf_group = {}
        self._tracklist_highlighted = set()
        self._tracklist_selection_seen = frozenset()
        view_root = self._active_view_root()
        if view_root is None:
            self._empty_tracklist()
            if self._xml_loading:
                return constants.LOADING_XML
            return constants.TRACKLIST_FIRST_RUN_HINT
        selected = self._selected_playlists(unique_names=False)
        if not selected:
            self._empty_tracklist()
            return constants.TRACKLIST_SELECT_HINT
        selected_keys = set(selected)
        for pair in list(self._track_selection):
            if pair not in selected_keys:
                del self._track_selection[pair]
        for key in list(self._tracklist_group_open):
            if key not in selected_keys:
                del self._tracklist_group_open[key]
        query = self._track_search.query().casefold()
        self._track_filter_query = query
        if self._collection_indexes_cache is None:
            self._collection_indexes_cache = runtime.collection_indexes(view_root)
        by_id, by_location = self._collection_indexes_cache
        painted = 0
        paths: list[Path] = []
        seen_paths: set[Path] = set()
        editing = self._import_edit_active()
        any_missing = False
        for folder, name in selected:
            node = self._playlist_node(folder, name)
            if node is None:
                continue
            key_type = node.get("KeyType", "0")
            matched: list[
                tuple[str, tuple[str, ...], Path | None]
            ] = []
            for playlist_index, entry in enumerate(node.findall("TRACK"), start=1):
                key = entry.get("Key") or ""
                track = None
                if key:
                    if key_type == "1":
                        track = by_location.get(key)
                    else:
                        track = by_id.get(key)
                label, fmt, depth, rate, rating = self._track_preview_row(track)
                loc = (track.get("Location") or "") if track is not None else ""
                path = runtime.decode_location(loc) if loc else None
                status = ""
                if editing:
                    missing = track is None or path is None or not path.is_file()
                    if missing:
                        status = "!"
                if query and query not in gui_tracklist.track_search_haystack(
                    label, fmt, path
                ):
                    continue
                if not runtime.track_included_in_playlist_preview(
                    track, supported_ext=runtime.SUPPORTED_LOSSLESS_EXT
                ):
                    continue
                if status == "!":
                    any_missing = True
                if path is not None:
                    hit, bits = peek_cached_preview_bit_depth(
                        path,
                        self._preview_bit_depth_cache,
                        lock=self._preview_bit_depth_lock,
                    )
                    if hit:
                        depth = str(bits) if bits is not None else "—"
                    elif path not in seen_paths:
                        seen_paths.add(path)
                        paths.append(path)
                matched.append(
                    (
                        key,
                        (
                            status,
                            str(playlist_index),
                            "",
                            label,
                            fmt,
                            depth,
                            rate,
                            rating,
                        ),
                        path,
                    )
                )
            if not matched:
                continue
            group_key = (folder, name)
            is_open = self._tracklist_group_open.setdefault(group_key, True)
            group_text = f"{name} ({len(matched)} tracks)"
            group_values = gui_tracklist.tracklist_group_values(
                group_text, is_open=is_open
            )
            group_iid = self.tracklist_tree.insert(
                "",
                tk.END,
                text="",
                open=is_open,
                values=group_values,
                tags=(constants.TRACKLIST_HEADER_TAG,),
            )
            self._tracklist_group_iids[group_iid] = group_key
            painted += 1
            for key, values, path in matched:
                leaf_iid = self.tracklist_tree.insert(
                    group_iid, tk.END, text="", values=values
                )
                self._tracklist_iids[leaf_iid] = TrackLeafRef(
                    folder=folder, name=name, key=key
                )
                self._tracklist_leaf_group[leaf_iid] = group_iid
                if path is not None:
                    self._tracklist_paths[leaf_iid] = path
        self.tracklist_tree.configure(
            displaycolumns=gui_tracklist.tracklist_display_columns(
                show_missing=any_missing
            )
        )
        if not painted:
            self._set_preview_scan_active(False)
            if query:
                return constants.TRACKLIST_NO_MATCH_HINT.format(
                    query=self._track_search.query()
                )
            return constants.TRACKLIST_NO_TRACKS_HINT
        # A newly listed playlist starts with every track selected, those the
        # search hides included, so a search (or a Refresh during one) never
        # drops them.
        for pair in self._shown_track_keys():
            if pair not in self._track_selection:
                self._track_selection[pair] = self._listed_track_keys(*pair)
        chosen = [
            iid
            for iid, ref in self._tracklist_iids.items()
            if ref.key in self._track_selection[(ref.folder, ref.name)]
        ]
        self.tracklist_tree.selection_set(chosen)
        # Tk reports this change later; _on_tracklist_select then ignores it.
        self._tracklist_selection_seen = frozenset(chosen)
        self._sync_tracklist_header_highlights()
        if self._tracklist_sort_column is not None:
            self._apply_tracklist_sort()
        if paths:
            self._set_preview_scan_active(True)
            worker = runtime.threading.Thread(
                target=lambda: self._fill_preview_bit_depths(gen, paths),
                daemon=True,
            )
            self._preview_probe_thread = worker
            worker.start()
        else:
            self._set_preview_scan_active(False)
        return ""

    def _on_tracklist_sort(self, column: str) -> None:
        if self._tracklist_sort_column == column:
            self._tracklist_sort_reverse = not self._tracklist_sort_reverse
        else:
            self._tracklist_sort_column = column
            self._tracklist_sort_reverse = False
        self._apply_tracklist_sort()

    def _tracklist_sort_key(self, iid: str, column: str):
        preview = self.tracklist_tree
        return gui_tracklist.tracklist_sort_key(
            preview.item(iid, "text"),
            list(preview.item(iid, "values")),
            column,
        )

    def _apply_tracklist_sort(self) -> None:
        column = self._tracklist_sort_column
        if column is None:
            return
        preview = self.tracklist_tree
        reverse = self._tracklist_sort_reverse
        for group_iid in preview.get_children(""):
            leaves = list(preview.get_children(group_iid))
            ordered = gui_tracklist.order_tracklist_leaves(
                leaves,
                column=column,
                reverse=reverse,
                sort_key=self._tracklist_sort_key,
            )
            for index, iid in enumerate(ordered):
                preview.move(iid, group_iid, index)

    def _fill_preview_bit_depths(self, gen: int, paths: list[Path]) -> None:
        batch: dict[Path, str] = {}

        def flush() -> None:
            if not batch or gen != self._tracklist_tech_gen:
                batch.clear()
                return
            snapshot = dict(batch)
            batch.clear()
            self._ui(lambda b=snapshot, g=gen: self._apply_preview_bit_depths(g, b))

        for path in paths:
            if gen != self._tracklist_tech_gen:
                return
            try:
                bits = cached_preview_bit_depth(
                    path,
                    self._preview_bit_depth_cache,
                    lock=self._preview_bit_depth_lock,
                )
            except Exception:
                continue
            if bits is not None:
                batch[path] = str(bits)
            if len(batch) >= PREVIEW_BIT_DEPTH_BATCH:
                flush()
                runtime.time.sleep(PREVIEW_BIT_DEPTH_YIELD_S)
        flush()
        if gen == self._tracklist_tech_gen:
            self._ui(lambda g=gen: self._finish_preview_bit_depth_scan(g))

    def _finish_preview_bit_depth_scan(self, gen: int) -> None:
        if gen != self._tracklist_tech_gen:
            return
        self._set_preview_scan_active(False)

    def _apply_preview_bit_depths(self, gen: int, depths: dict[Path, str]) -> None:
        if gen != self._tracklist_tech_gen or not depths:
            return
        for iid, path in self._tracklist_paths.items():
            depth = depths.get(path)
            if depth is None:
                continue
            values = list(self.tracklist_tree.item(iid, "values"))
            bit_depth_idx = gui_tracklist.TRACKLIST_VALUE_COLUMNS.index("bit_depth")
            if bit_depth_idx >= len(values):
                continue
            values[bit_depth_idx] = depth
            self.tracklist_tree.item(iid, values=values)
        if self._tracklist_sort_column == "bit_depth":
            self._apply_tracklist_sort()

    def _selected_playlists(self, *, unique_names: bool = True) -> list[tuple[str, str]]:
        chosen: list[tuple[str, str]] = []
        seen: set[tuple[str, str]] = set()

        def add_playlist(folder: str, name: str) -> None:
            entry = (folder, name)
            if entry not in seen:
                seen.add(entry)
                chosen.append(entry)

        def collect_from_iid(iid: str) -> None:
            meta = self._playlist_iids.get(iid)
            if meta is None:
                return
            kind, folder, name = meta
            if kind == "playlist":
                add_playlist(folder, name)

        for iid in self.playlist_tree.selection():
            collect_from_iid(iid)
        if self._hidden_playlist_selection:
            for pair in self._hidden_playlist_selection:
                add_playlist(*pair)
            order = {
                (entry.folder, entry.name): index
                for index, entry in enumerate(self._playlist_entries)
            }
            chosen.sort(key=lambda pair: order.get(pair, len(order)))

        if unique_names:
            names = [name for _folder, name in chosen]
            dupe_error = runtime.duplicate_playlist_name_error(names)
            if dupe_error is not None:
                raise runtime.CliError(dupe_error)
        return chosen
