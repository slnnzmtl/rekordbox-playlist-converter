"""Shell mixin: window chrome, browse, prefs, progress, Documents probe."""

from __future__ import annotations

import queue
import re
import sys
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk

from convert.quality import (
    coerce_bit_depth,
    coerce_output_format,
    coerce_sample_rate,
)
from gui import constants
from gui import dialogs as gui_dialogs
from gui import runtime
from gui.browser import (
    ACCEL_MODIFIER,
    SelectionControls,
    build_format_quality_controls,
    build_menubar,
    build_playlist_pane,
    build_progress_convert_row,
    build_status_row,
    build_tracklist_pane,
)
from gui.helpers import app_window_icon_path, progress_action_status_hint
from gui.layout import (
    ACTION_BUTTON_WIDTH,
    HoverTooltip,
    RowHoverTooltip,
    bind_wraplength,
    error_foreground,
    path_row,
    place_dialog_over_parent,
)
from gui.startup_probe import StartupProbeResult, run_startup_probe
from gui.types import PlaylistNodeKind
from gui_prefs import RECENT_XML_MAX, UiState, default_output_paths
from update_check import ReleaseInfo, UpdateCheckResult
from usage_guide import USAGE_GUIDE, WELCOME_GUIDE
from version import __version__


class ShellMixin:
    def _restore_saved_source_xml(self, saved: dict[str, str]) -> None:
        raw = saved.get("source_xml", "").strip()
        if not raw:
            return
        candidate = Path(raw).expanduser()
        if not self._documents_accessible and runtime.path_is_under_documents(candidate):
            return
        try:
            if not candidate.is_file():
                return
        except OSError:
            return
        self._adopt_source_xml(candidate)

    def _adopt_source_xml(self, path: Path) -> None:
        self.xml_var.set(str(path))
        self._load_playlists()

    @property
    def documents_accessible(self) -> bool:
        return self._documents_accessible

    def _xml_search_hits_if_needed(self) -> list[Path] | None:
        if self._has_saved_source_xml:
            return None
        return runtime.find_rekordbox_xml_via_child(Path.home())

    def _start_documents_probe(self) -> None:
        def worker() -> None:
            result = run_startup_probe(
                has_saved_source_xml=self._has_saved_source_xml,
                probe_documents=runtime.probe_path_via_child,
                find_xml=runtime.find_rekordbox_xml_via_child,
            )
            self._ui(lambda r=result: self._apply_startup_probe(r))

        runtime.threading.Thread(target=worker, daemon=True).start()

    def _apply_startup_probe(self, result: StartupProbeResult) -> None:
        if result.xml_search_hits is not None:
            self._apply_xml_search_hits(result.xml_search_hits)
        self._apply_documents_access(result.documents_accessible)

    def _apply_xml_search_hits(self, paths: list[Path]) -> None:
        if self.xml_var.get().strip():
            return
        if len(paths) == 1:
            self._adopt_source_xml(paths[0])
        elif len(paths) >= 2:
            self._show_xml_choice_modal(paths)

    def _show_xml_choice_modal(self, paths: list[Path]) -> None:
        def on_open(chosen: Path) -> None:
            self._adopt_source_xml(chosen)
            self._persist_output_preferences(include_source_xml=True)

        gui_dialogs.show_xml_choice_dialog(self.root, paths, on_open=on_open)

    def _place_dialog_over_app(self, dlg: tk.Toplevel) -> None:
        place_dialog_over_parent(dlg, self.root)

    def _apply_documents_access(self, override: bool | None) -> None:
        if override is None:
            accessible = False
        else:
            accessible = override
        self._documents_accessible = accessible
        if accessible:
            saved = runtime.load_preferences()
            docs_wav, docs_xml = default_output_paths(documents_accessible=True)
            startup_wav, _startup_output = runtime.resolve_startup_paths(
                saved,
                default_wav_dir=docs_wav,
                default_import_xml=docs_xml,
                documents_accessible=True,
            )
            self.library_dir_var.set(str(startup_wav))
            self._schedule_wav_dir_validation()
            if not self.xml_var.get().strip():
                self._restore_saved_source_xml(saved)

    def _apply_window_icon(self) -> tk.PhotoImage | None:
        path = app_window_icon_path()
        if not path.is_file():
            return None
        try:
            image = tk.PhotoImage(file=str(path))
            self.root.iconphoto(True, image)
            return image
        except tk.TclError:
            return None

    def _build(self) -> None:
        self._build_menubar()

        pad = {"padx": 10, "pady": 4}
        frm = ttk.Frame(self.root, padding=12)
        frm.grid(row=1, column=0, sticky="nsew")
        self.root.columnconfigure(0, weight=1)
        self.root.rowconfigure(1, weight=1)
        self.edit_banner = tk.Frame(self.root, background=constants.EDIT_BANNER_BG)
        self.edit_banner_label = tk.Label(
            self.edit_banner,
            text=constants.EDIT_BANNER,
            background=constants.EDIT_BANNER_BG,
            foreground=constants.EDIT_BANNER_FG,
        )
        self.edit_banner_label.pack(pady=8)
        self.edit_banner.grid(row=0, column=0, sticky="ew")
        self.edit_banner.grid_remove()
        bind_wraplength(self.edit_banner_label, self.edit_banner, inset=32)
        frm.columnconfigure(1, weight=1)
        frm.rowconfigure(1, weight=1)

        _, self.xml_entry, xml_btns = path_row(
            frm, row=0, label="Rekordbox XML", textvariable=self.xml_var, pad=pad
        )
        self.xml_entry.bind("<Return>", self._on_xml_entry_return, add="+")
        self.xml_browse_btn = ttk.Button(
            xml_btns,
            text="Browse…",
            width=ACTION_BUTTON_WIDTH,
            command=self._browse_xml,
        )
        self.xml_browse_btn.pack(side=tk.LEFT)
        self.refresh_btn = ttk.Button(
            xml_btns, text="Refresh", command=self._refresh_xml
        )
        self.refresh_btn.pack(side=tk.LEFT, padx=(4, 0))

        list_frame = ttk.Frame(frm)
        list_frame.grid(row=1, column=0, columnspan=3, sticky="nsew", **pad)
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)

        panes = ttk.Panedwindow(list_frame, orient=tk.HORIZONTAL)
        panes.grid(row=0, column=0, sticky="nsew")
        self.browser_panes = panes
        panes.bind("<Configure>", self._on_browser_panes_configure, add="+")
        panes.bind("<ButtonPress-1>", self._on_browser_sash_press, add="+")
        panes.bind("<ButtonRelease-1>", self._on_browser_sash_release, add="+")

        self.selection_buttons: list[ttk.Button] = []
        left, self.search_entry, self.playlist_tree = build_playlist_pane(
            panes,
            search_var=self.search_var,
            bind_search=self._playlist_search.bind,
            on_select=self._on_playlist_select,
            on_button1=self._on_playlist_button1,
            controls=SelectionControls(
                on_select_all=self._select_all_playlists,
                on_select_none=self._select_no_playlists,
                block_while_locked=self._block_while_locked,
                buttons=self.selection_buttons,
            ),
        )
        (
            right,
            self.track_search_entry,
            self.tracklist_tree,
            self.tracklist_hint,
        ) = build_tracklist_pane(
            panes,
            search_var=self.track_search_var,
            bind_search=self._track_search.bind,
            on_select=self._on_tracklist_select,
            on_button1=self._on_tracklist_button1,
            on_group_open=self._remember_tracklist_group_open,
            on_sort=self._on_tracklist_sort,
            header_selected_tag=constants.TRACKLIST_HEADER_SELECTED_TAG,
            header_selected_bg=constants.TRACKLIST_HEADER_SELECTED_BG,
            header_selected_fg=constants.TRACKLIST_HEADER_SELECTED_FG,
            controls=SelectionControls(
                on_select_all=self._select_all_tracks,
                on_select_none=self._select_no_tracks,
                block_while_locked=self._block_while_locked,
                buttons=self.selection_buttons,
            ),
            hint_var=self.tracklist_hint_var,
        )

        panes.add(left, weight=1)
        panes.add(right, weight=4)
        ttk.Label(list_frame, textvariable=self.selection_count_var).grid(
            row=1, column=0, sticky="w", pady=(4, 0)
        )
        self.edit_actions = ttk.Frame(list_frame)
        self.edit_remove_playlist_btn, self.edit_remove_track_btn, self.edit_trash_btn = (
            ttk.Button(self.edit_actions, text=text, command=command)
            for text, command in (
                ("Remove playlist", self._edit_remove_selected_playlists),
                ("Remove from playlist", self._edit_remove_selected_tracks_from_playlist),
                ("Move to Trash", self._edit_remove_selected_tracks_from_collection),
            )
        )
        for button in self.edit_actions.winfo_children():
            button.pack(side=tk.LEFT, padx=(0, 4))
        self.edit_actions.grid(row=2, column=0, sticky="w", pady=(4, 0))
        self.edit_actions.grid_remove()
        self._tracklist_path_tooltip = RowHoverTooltip(
            self.tracklist_tree, self._tracklist_hover_path
        )
        self._refresh_tracklist_preview()

        _, self.wav_dir_entry, wav_btns = path_row(
            frm, row=2, label="Output folder", textvariable=self.library_dir_var, pad=pad
        )
        self.wav_dir_browse_btn = ttk.Button(
            wav_btns,
            text="Browse…",
            width=ACTION_BUTTON_WIDTH,
            command=self._browse_wav_dir,
        )
        self.wav_dir_browse_btn.pack(side=tk.LEFT)
        self.wav_dir_error_label = ttk.Label(
            frm,
            textvariable=self.wav_dir_error_var,
            foreground=error_foreground(frm),
        )
        bind_wraplength(self.wav_dir_error_label, frm, inset=24)
        # Row 3 is used only while validation has a message (grid_remove otherwise).

        import_xml_label, self.import_xml_entry, import_btns = path_row(
            frm,
            row=4,
            label="Import XML",
            textvariable=self.output_var,
            pad=pad,
            entry_state="disabled",
            entry_cursor="hand2",
        )
        import_xml_label.configure(cursor="hand2")
        import_xml_label.bind("<Button-1>", self._copy_import_xml_path, add="+")
        self.import_xml_entry.bind(
            "<Button-1>", self._copy_import_xml_path, add="+"
        )
        HoverTooltip(self.import_xml_entry, "Click to copy the Import XML path")
        self.import_copy_btn = ttk.Button(
            import_btns,
            text="Copy path",
            command=self._copy_import_xml_path,
        )
        self.import_copy_btn.pack(side=tk.LEFT)
        self.import_reveal_btn = ttk.Button(
            import_btns,
            text="Reveal",
            command=self._reveal_import_xml,
        )
        self.import_reveal_btn.pack(side=tk.LEFT, padx=(4, 8))
        HoverTooltip(
            self.import_reveal_btn,
            "Show the Import XML (or its folder, before the first conversion)",
        )
        # One row down: beside the other two it would squeeze the middle column.
        manage = ttk.Frame(frm)
        manage.grid(row=5, column=2, sticky="e", **pad)
        self.import_edit_btn = ttk.Button(
            manage,
            text=constants.EDIT_BUTTON,
            command=self._enter_import_edit_mode,
        )
        self.import_save_btn = ttk.Button(
            import_btns,
            text="Save",
            width=ACTION_BUTTON_WIDTH,
            command=self._save_import_edit,
        )
        self.import_cancel_btn = ttk.Button(
            import_btns,
            text="Cancel",
            width=ACTION_BUTTON_WIDTH,
            command=self._cancel_import_edit,
        )
        self.import_edit_btn.pack(side=tk.LEFT)
        self.import_save_btn.pack(side=tk.LEFT)
        self.import_cancel_btn.pack(side=tk.LEFT, padx=(4, 0))
        self.import_save_btn.pack_forget()
        self.import_cancel_btn.pack_forget()
        self.import_edit_btn.pack_forget()
        self._sync_import_reveal_button()
        self.playlist_tree.bind(
            "<Button-3>", self._on_playlist_context_menu, add="+"
        )
        for key in ("<Up>", "<Down>"):
            self.playlist_tree.bind(key, self._on_playlist_arrow, add="+")
            self.tracklist_tree.bind(key, self._on_tracklist_arrow, add="+")
        # Right-click is Button-2 on macOS and Button-3 elsewhere.
        self.playlist_tree.bind(
            "<Button-2>", self._on_playlist_context_menu, add="+"
        )
        self.tracklist_tree.bind(
            "<Button-2>", self._on_tracklist_context_menu, add="+"
        )
        self.tracklist_tree.bind(
            "<Button-3>", self._on_tracklist_context_menu, add="+"
        )
        if sys.platform == "darwin":
            # Control-click is a right-click on macOS only; elsewhere it adds
            # to the selection and must reach the <Button-1> handlers.
            self.playlist_tree.bind(
                "<Control-Button-1>", self._on_playlist_context_menu, add="+"
            )
            self.tracklist_tree.bind(
                "<Control-Button-1>", self._on_tracklist_context_menu, add="+"
            )
        self._bind_import_edit_window_guards()

        (
            self.format_wav_radio,
            self.format_aiff_radio,
            self.bit_depth_combo,
            self.sample_rate_combo,
        ) = build_format_quality_controls(
            frm,
            pad=pad,
            format_var=self.format_var,
            bit_depth_var=self.bit_depth_var,
            sample_rate_var=self.sample_rate_var,
            bit_depth_labels=constants.BIT_DEPTH_LABELS,
            sample_rate_labels=constants.SAMPLE_RATE_LABELS,
            bit_depth_tooltip=constants.BIT_DEPTH_24_TOOLTIP,
            sample_rate_tooltip=constants.SAMPLE_RATE_48_TOOLTIP,
            on_persist=self._persist_output_preferences,
            on_bit_depth=self._on_bit_depth_selected,
            on_sample_rate=self._on_sample_rate_selected,
        )

        (
            self.progress,
            self.convert_btn,
            self.cancel_btn,
            self.convert_reason_label,
        ) = build_progress_convert_row(
            frm,
            pad=pad,
            on_convert=self._start_convert,
            on_cancel=self._request_cancel,
            reason_var=self.convert_reason_var,
        )
        build_status_row(
            frm,
            pad=pad,
            status_var=self.status_var,
            scan_status_var=self.scan_status_var,
        )

    def _build_menubar(self) -> None:
        actions = {
            "o": lambda: self._browse_xml(),
            "r": lambda: self._refresh_xml(),
            "f": lambda: self._find(),
        }
        run = {
            key: lambda k=key, a=action: self._run_menu_action(k, a, "menu")
            for key, action in actions.items()
        }
        self.recent_menu = build_menubar(
            self.root,
            on_open=run["o"],
            on_refresh=run["r"],
            on_find=run["f"],
            on_search_xml=self._search_rekordbox_xml,
            on_usage=self._show_usage_guide,
            on_updates=self._check_for_updates_manual,
            analytics_var=self.analytics_var,
            on_analytics_toggle=self._on_analytics_toggle,
        )
        for key, action in actions.items():
            for shown in (key, key.upper()):  # upper case: Caps Lock is on
                self.root.bind(
                    f"<{ACCEL_MODIFIER}-{shown}>",
                    lambda _e, k=key, a=action: self._run_menu_action(k, a, "key"),
                )
        self._fill_recent_menu()
        try:
            self.root.bind_all("<Command-?>", lambda _e: self._show_usage_guide())
            self.root.bind_all("<Command-Shift-/>", lambda _e: self._show_usage_guide())
        except tk.TclError:
            pass

    def _menu_actions_blocked(self) -> bool:
        return bool(
            self._selection_locked()
            or self._import_edit_active()
            or self.root.grab_current() is not None
        )

    def _run_menu_action(self, key: str, action: Callable[[], object], via: str) -> str:
        """Run a File menu action once per key press: macOS can run the menu
        item and the key binding for the same one, even after a dialog closed."""
        last_via, last = self._menu_action_done.get(key, (via, 0.0))
        repeated = (
            via != last_via
            and runtime.time.monotonic() - last < constants.MENU_REPEAT_SECONDS
        )
        if not (self._menu_action_running or repeated or self._menu_actions_blocked()):
            self._menu_action_running = True
            try:
                action()
            finally:
                self._menu_action_running = False
                self._menu_action_done[key] = via, runtime.time.monotonic()
        return "break"

    def _find(self) -> None:
        """Playlist search; from there, track search."""
        in_playlists = self.root.focus_get() is self.search_entry
        entry = self.track_search_entry if in_playlists else self.search_entry
        entry.focus_set()
        entry.selection_range(0, tk.END)

    def _fill_recent_menu(self) -> None:
        menu = self.recent_menu
        menu.delete(0, tk.END)
        if not self._recent_xml:
            menu.add_command(label="No recent files", state=tk.DISABLED)
            return
        home = str(Path.home())
        for path in self._recent_xml:
            shown = "~" + path[len(home) :] if path.startswith(home + "/") else path
            menu.add_command(
                label=shown,
                command=lambda p=path: self._menu_actions_blocked()
                or self._open_recent_xml(Path(p)),
            )
        menu.add_separator()
        menu.add_command(
            label="Clear Menu",
            command=lambda: self._menu_actions_blocked() or self._set_recent_xml(()),
        )

    def _set_recent_xml(self, paths: tuple[str, ...]) -> None:
        if paths == self._recent_xml:
            return
        self._recent_xml = paths
        self._fill_recent_menu()
        try:
            runtime.save_ui_state(self._current_ui_state())
        except OSError:
            pass  # still right in this window

    def _remember_recent_xml(self, path: Path) -> None:
        shown = str(path.resolve())  # as source_xml is stored
        others = [p for p in self._recent_xml if p != shown]
        self._set_recent_xml((shown, *others)[:RECENT_XML_MAX])

    def _open_recent_xml(self, path: Path) -> None:
        try:
            path.stat()
        except OSError as exc:
            if isinstance(exc, (FileNotFoundError, NotADirectoryError)):
                self._set_recent_xml(
                    tuple(p for p in self._recent_xml if p != str(path))
                )
                message = f"This file is no longer there:\n{path}"
            else:
                message = f"This file cannot be opened:\n{path}\n{exc.strerror}"
            runtime.show_centered_message(self.root, "Cannot open XML", message)
            return
        self._adopt_source_xml(path)
        self._persist_output_preferences(include_source_xml=True)

    def _on_analytics_toggle(self) -> None:
        wanted = self.analytics_var.get()
        try:
            if wanted:
                runtime.enable_analytics(surface="gui")
            else:
                runtime.disable_analytics()
        except OSError as exc:
            self.analytics_var.set(not wanted)
            runtime.show_centered_message(
                self.root, "Couldn’t save preferences", str(exc)
            )

    def _maybe_show_welcome(self, _attempts: int = 0) -> None:
        if runtime.default_config_path().is_file():
            self._run_deferred_startup()
            return
        # Wait until the main window is mapped. Showing a grab modal before
        # the first paint freezes the app on macOS aqua with an invisible dialog.
        try:
            viewable = bool(self.root.winfo_viewable())
        except tk.TclError:
            self._run_deferred_startup()
            return
        if not viewable and _attempts < 40:
            self.root.after(
                50, lambda: self._maybe_show_welcome(_attempts + 1)
            )
            return

        def on_result(action: str, analytics_opt_in: bool) -> None:
            if analytics_opt_in:
                self.analytics_var.set(True)
                self._on_analytics_toggle()
            else:
                try:
                    runtime.save_preferences(analytics="off")
                except OSError:
                    self.status_var.set("Couldn’t save preferences")
            if action == "guide":
                self._show_usage_guide()
            else:
                self._run_deferred_startup()

        gui_dialogs.show_welcome_dialog(
            self.root,
            WELCOME_GUIDE,
            on_result=on_result,
        )

    def _run_deferred_startup(self) -> None:
        """Documents probe/access + update check. Safe to call more than once."""
        if self._startup_done:
            return
        self._startup_done = True
        accessible = self._deferred_documents_accessible
        if accessible is None:
            # after_idle: listing Documents in-process during early init can
            # block the window on macOS TCC; same deferral is harmless later.
            self.root.after_idle(self._start_documents_probe)
        else:
            self._apply_documents_access(accessible)
        self._start_update_check(manual=False)

    def _search_rekordbox_xml(self) -> None:
        """File → Search for Rekordbox XML…: say it is searching and what it found."""
        if (
            self._xml_search_running
            or self._menu_actions_blocked()
        ):
            return
        self._xml_search_running = True
        self._xml_search_from = (self.xml_var.get(), self._xml_load_gen)
        self._cancel_copy_status_clear()
        self.status_var.set(constants.XML_SEARCHING)

        def worker() -> None:
            try:
                hits = runtime.find_rekordbox_xml_via_child(
                    Path.home(),
                    timeout_seconds=constants.XML_SEARCH_TIMEOUT_SECONDS,
                )
            except Exception:  # noqa: BLE001 — the menu item must work again
                hits = []
            self._ui(lambda: self._apply_xml_search(hits))

        runtime.threading.Thread(target=worker, daemon=True).start()

    def _apply_xml_search(self, hits: list[Path]) -> None:
        self._xml_search_running = False
        if self._busy or self._import_edit_active():
            return  # the user moved on; the status line is theirs now
        if self._copy_status_clear_id is not None:
            # The result matters more than "Copied path"; show it now.
            self._cancel_copy_status_clear()
            self._clear_copy_status(searching=True)
        waiting = self.status_var.get() == constants.XML_SEARCHING
        if self._xml_search_from != (self.xml_var.get(), self._xml_load_gen):
            # Another XML was chosen, or a conversion ran: leave both alone.
            if waiting:
                self._set_idle_status()
            return
        if not hits:
            if waiting:
                self.status_var.set(constants.XML_SEARCH_NONE)
            return
        if len(hits) >= 2:
            self._set_idle_status()
            self._show_xml_choice_modal(hits)
            return
        found = hits[0]
        if self._source_root is not None and found == self._loaded_xml_path:
            self.status_var.set(constants.XML_SEARCH_FOUND.format(path=found))
            return  # reloading would clear the selection
        self.xml_var.set(str(found))
        self._persist_output_preferences(include_source_xml=True)

        def done() -> None:
            if self._source_root is not None:
                self.status_var.set(constants.XML_SEARCH_FOUND.format(path=found))

        self._load_playlists(on_done=done)

    def _show_usage_guide(self) -> None:
        def on_closed() -> None:
            self._usage_window = None
            self._run_deferred_startup()

        self._usage_window = gui_dialogs.show_usage_guide_dialog(
            self.root,
            USAGE_GUIDE,
            existing=self._usage_window,
            on_closed=on_closed,
        )

    def _on_browser_sash_press(self, _event: object = None) -> None:
        self._sash_pressed_at = int(self.browser_panes.sashpos(0))

    def _on_browser_sash_release(self, _event: object = None) -> None:
        position = int(self.browser_panes.sashpos(0))
        if self._sash_pressed_at is not None and position != self._sash_pressed_at:
            self._user_sash = position
            fits = self._browser_sash_target(int(self.browser_panes.winfo_width()))
            if fits != position:
                self.browser_panes.sashpos(0, fits)
        self._sash_pressed_at = None

    def _close_window(self) -> None:
        """Every way of closing ends here: remember the layout, then go."""
        try:
            runtime.save_ui_state(self._current_ui_state())
        except OSError:
            pass  # the layout is not worth keeping the window open for
        self.root.destroy()

    def _current_ui_state(self) -> UiState:
        window = self._window_before
        found = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", self.root.geometry())
        full_screen = sys.platform == "darwin" and bool(
            self.root.attributes("-fullscreen")
        )
        if found and int(found[1]) > 1 and not full_screen:
            window = (int(found[1]), int(found[2]), int(found[3]), int(found[4]))
        return UiState(
            window=window,
            sash=self._user_sash,
            sort_column=self._tracklist_sort_column,
            sort_reverse=self._tracklist_sort_reverse,
            recent_xml=self._recent_xml,
        )

    def _browser_sash_target(self, width: int) -> int:
        if self._user_sash is not None:
            return min(self._user_sash, max(width - 200, 1))
        return min(
            round(width * constants.BROWSER_PLAYLIST_SASH_RATIO),
            constants.BROWSER_PLAYLIST_MAX_WIDTH,
            max(width - 200, 1),
        )

    def _on_browser_panes_configure(self, event: object = None) -> None:
        widget = getattr(event, "widget", None) or self.browser_panes
        try:
            width = int(widget.winfo_width())
        except tk.TclError:
            return
        if width <= 1:
            return
        # Recompute from the default ratio, not the current sash. A cap at
        # max width would otherwise shrink the ratio and collapse the playlist
        # after restore.
        if width == self._browser_panes_width:
            return
        try:
            self.browser_panes.sashpos(0, self._browser_sash_target(width))
        except tk.TclError:
            return
        self._browser_panes_width = width

    def _on_bit_depth_selected(self, _event: object = None) -> None:
        label = self.bit_depth_combo.get().strip()
        mapped = constants.BIT_DEPTH_FROM_LABEL.get(label)
        if mapped is None:
            return
        self.bit_depth_var.set(mapped)
        self._persist_output_preferences()

    def _on_sample_rate_selected(self, _event: object = None) -> None:
        label = self.sample_rate_combo.get().strip()
        mapped = constants.SAMPLE_RATE_FROM_LABEL.get(label)
        if mapped is None:
            return
        self.sample_rate_var.set(mapped)
        self._persist_output_preferences()

    def _on_wav_dir_changed(self) -> None:
        self._sync_import_xml_display()
        self._schedule_wav_dir_validation()

    def _resolved_output_paths(self) -> tuple[Path, Path]:
        wav_dir = Path(
            self.library_dir_var.get().strip() or str(constants.DEFAULT_WAV_DIR)
        ).expanduser()
        if not wav_dir.is_absolute():
            wav_dir = Path.home() / wav_dir
        return wav_dir, runtime.import_xml_path(wav_dir)

    def _sync_import_xml_display(self) -> None:
        _wav_dir, output = self._resolved_output_paths()
        self.output_var.set(str(output))

    def _reveal_import_xml(self) -> None:
        runtime.open_in_finder(self._resolved_output_paths()[1])

    def _sync_import_reveal_button(self) -> None:
        """Reveal works once the output folder exists."""
        wav_dir, _output = self._resolved_output_paths()
        try:
            usable = wav_dir.is_dir()
        except OSError:
            usable = False
        self.import_reveal_btn.configure(state=tk.NORMAL if usable else tk.DISABLED)

    def _copy_import_xml_path(self, _event: object = None) -> str | None:
        path = str(self._resolved_output_paths()[1])
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(path)
            self.root.update_idletasks()
        except tk.TclError:
            return "break"
        if not self._busy:
            if self._copy_status_clear_id is None:
                self._status_before_copy = self.status_var.get()
            self._cancel_copy_status_clear()
            self.status_var.set(f"Copied path: {path}")
            self._copy_status_clear_id = self.root.after(
                constants.CANCELLED_STATUS_CLEAR_MS, self._clear_copy_status
            )
        return "break"

    def _cancel_copy_status_clear(self) -> None:
        if self._copy_status_clear_id is not None:
            self.root.after_cancel(self._copy_status_clear_id)
            self._copy_status_clear_id = None

    def _clear_copy_status(self, *, searching: bool = False) -> None:
        self._copy_status_clear_id = None
        if self._busy:
            return
        if not self.status_var.get().startswith("Copied path:"):
            return
        before = self._status_before_copy
        stale = before in ("", "Cancelled.") or (
            before == constants.XML_SEARCHING and not searching
        )
        if stale:
            self._set_idle_status()
        else:
            self.status_var.set(before)

    def _persist_output_preferences(self, *, include_source_xml: bool = False) -> None:
        wav_dir, _output = self._resolved_output_paths()
        source_xml = None
        if include_source_xml:
            source_s = self.xml_var.get().strip()
            source_xml = Path(source_s).expanduser() if source_s else None
        fmt = coerce_output_format(self.format_var.get())
        depth = str(coerce_bit_depth(self.bit_depth_var.get()))
        rate = str(coerce_sample_rate(self.sample_rate_var.get()))
        try:
            runtime.save_preferences(
                wav_dir,
                source_xml=source_xml,
                output_format=fmt,
                bit_depth=depth,
                sample_rate=rate,
            )
        except OSError:
            if not self._busy:
                self.status_var.set("Couldn’t save preferences")

    def _browse_initial_dir(self, preferred: Path | None = None) -> str:
        """Pick a file-dialog start folder without stating Documents when denied."""
        if preferred is not None:
            preferred_s = str(preferred).strip()
            if preferred_s:
                preferred_path = Path(preferred_s).expanduser()
                if self._documents_accessible or not runtime.path_is_under_documents(
                    preferred_path
                ):
                    return str(preferred_path)
        if self._documents_accessible:
            return str(Path.home() / "Documents")
        return str(Path.home())

    def _browse_xml(self) -> None:
        if self._busy or self._import_edit_active():
            return
        current = self.xml_var.get().strip()
        preferred = Path(current).expanduser().parent if current else None
        path = runtime.filedialog.askopenfilename(
            title="Rekordbox XML export",
            initialdir=self._browse_initial_dir(preferred),
            filetypes=[("XML files", "*.xml"), ("All files", "*.*")],
        )
        if path:
            self._adopt_source_xml(Path(path))
            self._persist_output_preferences(include_source_xml=True)

    def _on_xml_entry_return(self, _event: object = None) -> str:
        if not self._busy and not self._import_edit_active():
            self._load_typed_xml()
        return "break"

    def _load_typed_xml(self) -> None:
        """Load the path typed in the XML field; say why when that fails."""

        def done() -> None:
            if self._source_root is not None:
                self._persist_output_preferences(include_source_xml=True)
            elif self._xml_load_error:
                runtime.show_centered_message(
                    self.root, "Cannot load XML", self._xml_load_error
                )

        self._load_playlists(on_done=done)

    def _refresh_xml(self) -> None:
        if self._selection_locked() or self._import_edit_active():
            return
        xml_s = self.xml_var.get().strip()
        if not xml_s:
            runtime.show_centered_message(
                self.root, "Missing XML", "Choose a Rekordbox XML export."
            )
            return
        # Same file again: keep both searches and what was selected.
        keep = None
        if (
            self._source_root is not None
            and Path(xml_s).expanduser() == self._loaded_xml_path
        ):
            keep = self._browser_view_state()
        self._load_playlists(keep=keep)

    def _set_xml_loading(self, loading: bool) -> None:
        """Show "Loading XML…" and keep the browser still while parsing."""
        if loading == self._xml_loading:
            return
        self._xml_loading = loading
        self._sync_selection_buttons()
        if not self._busy:
            state = tk.DISABLED if loading else tk.NORMAL
            for widget in (self.xml_entry, self.xml_browse_btn, self.refresh_btn):
                widget.configure(state=state)
            if loading:
                self.progress.configure(mode="indeterminate")
                self.progress.start(15)
            else:
                self.progress.stop()
                self.progress.configure(mode="determinate")
                self.progress["value"] = 0
        self._update_convert_enabled()
        self._set_idle_status()

    def _browse_wav_dir(self) -> None:
        if self._busy or self._import_edit_active():
            return
        current = self.library_dir_var.get().strip()
        path = runtime.filedialog.askdirectory(
            title="Audio output folder",
            initialdir=self._browse_initial_dir(
                Path(current) if current else constants.FALLBACK_WAV_DIR
            ),
        )
        if path:
            self.library_dir_var.set(path)
            self._persist_output_preferences()
            self._schedule_wav_dir_validation()

    def _debounce(self, attr: str, callback) -> None:
        prev = getattr(self, attr)
        if prev is not None:
            self.root.after_cancel(prev)

        def fire() -> None:
            setattr(self, attr, None)
            callback()

        setattr(self, attr, self.root.after(constants.SEARCH_DEBOUNCE_MS, fire))

    def _set_busy(self, busy: bool) -> None:
        if self._import_edit_active():
            return
        self._busy = busy
        edit_state = tk.DISABLED if busy else tk.NORMAL
        combo_state = "disabled" if busy else "readonly"
        tree_state = ("disabled",) if busy else ("!disabled",)
        self.xml_entry.configure(state=edit_state)
        self.wav_dir_entry.configure(state=edit_state)
        self.xml_browse_btn.configure(state=edit_state)
        self.wav_dir_browse_btn.configure(state=edit_state)
        self.search_entry.configure(state=edit_state)
        self.track_search_entry.configure(state=edit_state)
        self.format_wav_radio.configure(state=edit_state)
        self.format_aiff_radio.configure(state=edit_state)
        self.bit_depth_combo.configure(state=combo_state)
        self.sample_rate_combo.configure(state=combo_state)
        self.refresh_btn.configure(state=edit_state)
        self.playlist_tree.state(tree_state)
        self.tracklist_tree.state(tree_state)
        self._sync_selection_buttons()
        if busy:
            self._xml_search_from = None  # a search still running is out of date
            self._cancel_cancelled_clear()
            self._cancel_progress_anim()
            self._progress_target = 0.0
            self.progress["value"] = 0
            self.convert_btn.grid_remove()
            self.cancel_btn.configure(state=tk.NORMAL)
            self.cancel_btn.grid()
            self._sync_convert_button()
            self._sync_scan_indicator()
            self._update_import_edit_button()
        else:
            self.cancel_btn.grid_remove()
            self.cancel_btn.configure(state=tk.DISABLED)
            if not self._import_edit_active():
                self.convert_btn.grid()
            self._update_convert_enabled()
            self._sync_scan_indicator()
            self._update_import_edit_button()
            self._sync_import_reveal_button()
            self._resync_selection_after_lock()

    def _sync_selection_buttons(self) -> None:
        """All / None do nothing while converting or loading: say so."""
        state = tk.DISABLED if self._selection_locked() else tk.NORMAL
        for button in self.selection_buttons:
            button.configure(state=state)

    def _update_convert_enabled(self) -> None:
        self._sync_convert_button()
        if self._busy or self._import_edit_active():
            return
        self._update_import_edit_button()

    def _sync_convert_button(self) -> None:
        """Enable Convert, or disable it and say why in place of the idle bar."""
        if not hasattr(self, "convert_reason_label"):
            return  # still building the window
        reason = ""
        if not (self._busy or self._import_edit_active()):
            why = self._convert_block_reason()
            self.convert_btn.configure(state=tk.NORMAL if why is None else tk.DISABLED)
            reason = why or ""
        self.convert_reason_var.set(reason)
        if reason:
            self.progress.grid_remove()
            self.convert_reason_label.grid()
        else:
            self.convert_reason_label.grid_remove()
            self.progress.grid()

    def _set_wav_dir_error(self, message: str) -> None:
        self.wav_dir_error_var.set(message)
        if message:
            self.wav_dir_error_label.grid(
                row=3, column=1, columnspan=2, sticky="w", padx=10, pady=(0, 4)
            )
        else:
            self.wav_dir_error_label.grid_remove()

    def _schedule_wav_dir_validation(self) -> None:
        prev = self._wav_dir_validate_after_id
        if prev is not None:
            self.root.after_cancel(prev)
        self._wav_dir_checking = True
        self._wav_dir_valid = False
        self._set_wav_dir_error("")
        self._update_convert_enabled()

        def fire() -> None:
            self._wav_dir_validate_after_id = None
            self._start_wav_dir_validation()

        self._wav_dir_validate_after_id = self.root.after(
            constants.WAV_DIR_VALIDATE_DEBOUNCE_MS, fire
        )

    def _start_wav_dir_validation(self) -> None:
        wav_dir, _output = self._resolved_output_paths()
        self._wav_dir_validate_gen += 1
        gen = self._wav_dir_validate_gen
        self._wav_dir_checking = True
        self._wav_dir_valid = False
        # Do not show a temporary "Checking…" in the error row — it flickers
        # and then hides for valid folders. Convert stays disabled via
        # _wav_dir_checking until the result lands.
        self._update_convert_enabled()

        def worker() -> None:
            opened = runtime.converter_manifest.open_library(wav_dir)

            def on_ui() -> None:
                if gen != self._wav_dir_validate_gen:
                    return
                current_wav, _ = self._resolved_output_paths()
                if current_wav != wav_dir:
                    return
                self._wav_dir_checking = False
                if opened.error:
                    self._wav_dir_valid = False
                    self._cached_library_manifest = None
                    self._cached_library_fingerprint = None
                    self._cached_library_path = None
                    self._cached_library_gen = None
                    self._set_wav_dir_error(opened.error)
                else:
                    self._wav_dir_valid = True
                    self._cached_library_manifest = opened.manifest
                    self._cached_library_fingerprint = opened.fingerprint
                    self._cached_library_path = wav_dir
                    self._cached_library_gen = gen
                    self._set_wav_dir_error("")
                self._update_convert_enabled()
                self._sync_import_reveal_button()

            self._ui(on_ui)

        runtime.threading.Thread(target=worker, daemon=True).start()

    def _request_cancel(self) -> None:
        if not self._busy:
            return
        if self._prepared_conversion is not None and self._confirm_prepared is None:
            self._discard_prepared_conversion()
            return
        self._cancel_event.set()
        self.status_var.set("Cancelling…")
        self.cancel_btn.configure(state=tk.DISABLED)

    def _cancel_cancelled_clear(self) -> None:
        if self._cancelled_clear_id is not None:
            self.root.after_cancel(self._cancelled_clear_id)
            self._cancelled_clear_id = None

    def _set_idle_status(self) -> None:
        """Status line when nothing runs; the selection has its own counter."""
        if self._busy:
            return
        if self._xml_loading:
            self.status_var.set(constants.LOADING_XML)
            return
        if self._import_edit_active():
            self.status_var.set(constants.EDIT_STATUS)
            return
        if self._xml_search_running:
            self.status_var.set(constants.XML_SEARCHING)
            return
        playlist_count = sum(
            1
            for entry in self._playlist_entries
            if entry.kind == PlaylistNodeKind.PLAYLIST
        )
        if playlist_count:
            self.status_var.set(
                f"Loaded {playlist_count} playlist(s). Select and Convert."
            )
            return
        if self._source_root is not None:
            self.status_var.set("No playlists found in XML.")
            return
        self.status_var.set(
            self._xml_load_error or "Choose a Rekordbox XML export."
        )

    def _clear_cancelled_status(self) -> None:
        self._cancelled_clear_id = None
        if self._busy or self.status_var.get() != "Cancelled.":
            return
        self._animate_progress_to(0, snap=True)
        self._refresh_tracklist_preview()

    def _cancel_progress_anim(self) -> None:
        if self._progress_anim_id is not None:
            self.root.after_cancel(self._progress_anim_id)
            self._progress_anim_id = None

    def _animate_progress_to(self, pct: float, *, snap: bool = False) -> None:
        self._progress_target = max(0.0, min(100.0, float(pct)))
        if snap:
            self._cancel_progress_anim()
            self.progress["value"] = self._progress_target
            return
        if self._progress_anim_id is None:
            self._tick_progress_anim()

    def _tick_progress_anim(self) -> None:
        self._progress_anim_id = None
        cur = float(self.progress["value"])
        target = self._progress_target
        diff = target - cur
        if abs(diff) < 0.2:
            self.progress["value"] = target
            return
        # Ease toward target (~60fps); never overshoot.
        step = diff * 0.22
        if abs(step) < 0.35:
            step = 0.35 if diff > 0 else -0.35
        nxt = cur + step
        if (diff > 0 and nxt > target) or (diff < 0 and nxt < target):
            nxt = target
        self.progress["value"] = nxt
        self._progress_anim_id = self.root.after(16, self._tick_progress_anim)

    def _set_progress(
        self, current: int, total: int, *, action: str = "", name: str = ""
    ) -> None:
        overall = self._overall_progress
        if overall is not None and action:
            reading = overall.update(action, current, total, name)
            self._animate_progress_to(reading.percent)
            self.status_var.set(reading.status)
            return
        if total <= 0:
            pct = 100.0 if current else 0.0
        else:
            pct = min(100.0, 100.0 * current / total)
        self._animate_progress_to(pct)
        if action:
            self.status_var.set(
                progress_action_status_hint(action, current, total, name)
            )
        elif total > 0:
            self.status_var.set(f"Working… {current}/{total} ({int(pct)}%)")

    def _ui(self, fn) -> None:
        """Run *fn* on the window's thread; safe to call from any thread.

        Other threads must not call Tk at all: Tk 9 crashes when they do.
        """
        if runtime.threading.get_ident() != self._ui_thread_id:
            self._ui_queue.put(fn)
            return
        try:
            self.root.after(0, fn)
        except tk.TclError:
            pass

    def _drain_ui_queue(self) -> None:
        self.root.after(constants.UI_QUEUE_POLL_MS, self._drain_ui_queue)
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                return
            self._ui(fn)

    def _start_update_check(self, *, manual: bool) -> None:
        if self._update_check_running:
            return
        self._update_check_running = True

        def worker() -> None:
            result = runtime.check_for_update(__version__)

            def on_ui(r=result, m=manual) -> None:
                self._update_check_running = False
                self._handle_update_check_result(r, manual=m)

            self._ui(on_ui)

        runtime.threading.Thread(target=worker, daemon=True).start()

    def _check_for_updates_manual(self) -> None:
        self._start_update_check(manual=True)

    def _handle_update_check_result(
        self, result: UpdateCheckResult, *, manual: bool
    ) -> None:
        if result.is_error:
            if manual:
                runtime.show_centered_message(
                    self.root,
                    "Update check failed",
                    f"Could not check for updates:\n\n{result.message}",
                )
            return
        if result.is_up_to_date:
            if manual:
                runtime.show_centered_message(
                    self.root,
                    "No updates",
                    f"Simple Rekordbox Converter {__version__} is up to date.",
                )
            return
        if result.is_update_available and result.release is not None:
            if manual or not self._update_modal_shown:
                if not manual:
                    self._update_modal_shown = True
                self._show_update_available(result.release)

    def _show_update_available(self, release: ReleaseInfo) -> None:
        gui_dialogs.show_update_available_dialog(
            self.root,
            current_version=__version__,
            latest_version=release.version,
            release_notes=release.release_notes or "",
            html_url=release.html_url,
            open_url=runtime.webbrowser.open,
            place_over=self._place_dialog_over_app,
        )

