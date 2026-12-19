#!/usr/bin/env python3
"""2.2 browser behaviour: one rebuild per burst, counter, select all/none,
folder clicks, locked clicks, Refresh keeping state, and loading off-thread."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

_SRC = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _p in (_SRC, _TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from gui_tk import (
    app_patches,
    load_xml_inline,
    select_playlists_now,
    startup_patches,
    tk_available,
)
from gui_xml_fixtures import TRACKLIST_XML, write_xml

DARK = ("", "Dark forest")
MORNING = ("", "Morning")

FOLDER_XML = TRACKLIST_XML.replace(
    '<NODE Type="0" Name="ROOT" Count="2">',
    '<NODE Type="0" Name="ROOT" Count="1"><NODE Type="0" Name="Crates" Count="2">',
).replace("</NODE>\n  </PLAYLISTS>", "</NODE></NODE>\n  </PLAYLISTS>")
IN_CRATES = [("Crates", "Dark forest"), ("Crates", "Morning")]


class SelectionCounterTextTests(unittest.TestCase):
    def test_counter_text(self) -> None:
        from gui.tracklist import selection_counter_text as text

        self.assertEqual(text(0, 0, loaded=False), "")
        self.assertEqual(text(0, 0, loaded=True), "No tracks selected")
        self.assertEqual(text(1, 1, loaded=True), "1 track in 1 playlist selected")
        self.assertEqual(
            text(12, 3, loaded=True), "12 tracks in 3 playlists selected"
        )


@unittest.skipUnless(tk_available(), "_tkinter not available")
class BrowserUxTests(unittest.TestCase):
    def _app(self, xml: str = TRACKLIST_XML):
        import tkinter as tk
        from rb_converter_gui import ConverterApp

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.source = write_xml(self.dir, xml)
        patches = app_patches(
            **startup_patches(preferences={"source_xml": str(self.source)}),
            save_preferences=None,
        )
        patches.__enter__()
        self.addCleanup(patches.__exit__, None, None, None)
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(root.destroy)
        root.withdraw()
        return ConverterApp(root, documents_accessible=False)

    def _iid(self, app, pair) -> str:
        return next(
            i for i, m in app._playlist_iids.items() if (m[1], m[2]) == pair
        )

    def _picked(self, app) -> set[tuple[str, str]]:
        refs = (app._tracklist_iids.get(i) for i in app.tracklist_tree.selection())
        return {(r.name, r.key) for r in refs if r is not None}

    def _drain(self, app) -> None:
        app.root.update()

    # Coalescing

    def test_burst_of_selection_changes_rebuilds_once(self) -> None:
        app = self._app()
        tree = app.playlist_tree
        with patch.object(
            app, "_refresh_tracklist_preview", wraps=app._refresh_tracklist_preview
        ) as rebuild:
            for pick in ([DARK], [MORNING], [DARK, MORNING]):
                tree.selection_set([self._iid(app, p) for p in pick])
                app._on_playlist_select()
            self._drain(app)
        self.assertEqual(rebuild.call_count, 1)
        self.assertEqual(len(app.tracklist_tree.get_children("")), 2)

    def test_selection_the_app_set_itself_does_not_rebuild_again(self) -> None:
        """Tk reports a programmatic selection later; that must be a no-op."""
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, DARK))
        select_playlists_now(app)
        with patch.object(
            app, "_refresh_tracklist_preview", wraps=app._refresh_tracklist_preview
        ) as rebuild, patch.object(
            app, "_remember_track_selection", wraps=app._remember_track_selection
        ) as remember:
            self._drain(app)  # delivers both trees' <<TreeviewSelect>>
        rebuild.assert_not_called()
        remember.assert_not_called()

    def test_convert_lists_tracks_of_a_just_chosen_playlist(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, DARK))
        app._on_playlist_select()
        app._wav_dir_valid, app._wav_dir_checking = True, False
        with patch("gui.runtime.threading.Thread") as thread:
            app._start_convert()
        prepare = thread.call_args_list[-1].kwargs  # after the bit-depth scan
        self.assertEqual(prepare["target"], app._prepare_worker)
        handoff = prepare["args"][0]
        self.assertEqual(handoff.selected, (DARK,))

    # Counter and hints

    def test_counter_follows_selection_and_status_line_stays_free(self) -> None:
        app = self._app()
        self.assertEqual(app.selection_count_var.get(), "No tracks selected")
        app.playlist_tree.selection_set(
            [self._iid(app, DARK), self._iid(app, MORNING)]
        )
        select_playlists_now(app)
        self.assertEqual(
            app.selection_count_var.get(), "4 tracks in 2 playlists selected"
        )
        self.assertIn("Loaded 2 playlist(s)", app.status_var.get())

    def test_tracklist_hints(self) -> None:
        from gui import constants

        app = self._app()
        self.assertEqual(app.tracklist_hint_var.get(), constants.TRACKLIST_SELECT_HINT)
        app.playlist_tree.selection_set(self._iid(app, DARK))
        select_playlists_now(app)
        self.assertEqual(app.tracklist_hint_var.get(), "")
        app._track_search.set_text("zzz")
        app._refresh_tracklist_preview()
        self.assertEqual(app.tracklist_hint_var.get(), "No tracks match “zzz”.")
        app.xml_var.set("")
        app._load_playlists()
        self.assertEqual(
            app.tracklist_hint_var.get(), constants.TRACKLIST_FIRST_RUN_HINT
        )
        self.assertEqual(app.selection_count_var.get(), "")

    # Select all / none

    def test_select_all_and_none_for_playlists_and_tracks(self) -> None:
        app = self._app()
        self.assertEqual(app._select_all_playlists(), "break")
        app._flush_tracklist_refresh()
        self.assertEqual(app._selected_playlists(), [DARK, MORNING])
        app._select_no_tracks()
        self.assertEqual(self._picked(app), set())
        self.assertEqual(app.selection_count_var.get(), "No tracks selected")
        app._select_all_tracks()
        self.assertEqual(len(self._picked(app)), 5)
        app._select_no_playlists()
        app._flush_tracklist_refresh()
        self.assertEqual(app._selected_playlists(), [])

    def test_select_none_drops_tracks_hidden_by_the_search(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, DARK))
        select_playlists_now(app)
        app._track_search.set_text("revelation")
        app._refresh_tracklist_preview()
        app._select_no_tracks()
        app._track_search.set_text("")
        app._refresh_tracklist_preview()
        self.assertEqual(self._picked(app), set())

    def test_select_none_covers_playlists_hidden_by_the_track_search(self) -> None:
        app = self._app()
        app._track_search.set_text("zzz")
        app.playlist_tree.selection_set(self._iid(app, MORNING))
        select_playlists_now(app)
        app._select_no_tracks()
        app._track_search.set_text("")
        app._refresh_tracklist_preview()
        self.assertEqual(self._picked(app), set())

    def test_counter_leaves_out_the_unknown_playlist(self) -> None:
        """Convert skips the virtual "Unknown" playlist, so the count does."""
        orphan = TRACKLIST_XML.replace(
            '<COLLECTION Entries="3">',
            '<COLLECTION Entries="4"><TRACK TrackID="4" Name="Stray" '
            'Location="file://localhost/Users/me/music/stray.flac" '
            'Kind="FLAC File"/>',
        )
        app = self._app(orphan)
        unknown = ("", "Unknown")
        app.playlist_tree.selection_set(
            [self._iid(app, MORNING), self._iid(app, unknown)]
        )
        select_playlists_now(app)
        self.assertIn(("Unknown", "4"), self._picked(app))
        self.assertEqual(
            app.selection_count_var.get(), "2 tracks in 1 playlist selected"
        )

    def test_busy_lists_still_let_tab_and_shortcuts_through(self) -> None:
        """Only the Treeview's own selection keys are swallowed while busy."""
        app = self._app()
        for tree in (app.playlist_tree, app.tracklist_tree):
            bound = tree.bind()
            self.assertNotIn("<Key>", bound)
            self.assertIn("<Key-Home>", bound)
            self.assertNotIn("<Key-Tab>", bound)

    # Folders

    def test_folder_name_click_selects_playlists_inside(self) -> None:
        app = self._app(FOLDER_XML)
        tree = app.playlist_tree
        folder = tree.get_children("")[0]
        click = SimpleNamespace(x=40, y=1, state=0)
        with patch.object(tree, "identify_row", return_value=folder), patch.object(
            tree, "identify_element", return_value="text"
        ):
            self.assertEqual(app._on_playlist_button1(click), "break")
        app._flush_tracklist_refresh()
        self.assertEqual(app._selected_playlists(unique_names=False), IN_CRATES)
        self.assertTrue(tree.item(folder, "open"))
        self.assertEqual(len(app.tracklist_tree.get_children("")), 2)

    def test_folder_click_moves_keyboard_focus_to_the_list(self) -> None:
        app = self._app(FOLDER_XML)
        tree = app.playlist_tree
        folder = tree.get_children("")[0]
        for element in ("text", "Treeitem.indicator"):
            with self.subTest(element=element), patch.object(
                tree, "identify_row", return_value=folder
            ), patch.object(
                tree, "identify_element", return_value=element
            ), patch.object(tree, "focus_set") as focus_set:
                app._on_playlist_button1(SimpleNamespace(x=40, y=1, state=0))
            focus_set.assert_called_once_with()

    def test_control_click_opens_menus_only_on_macos(self) -> None:
        """Elsewhere Control-click adds to the selection, like any list."""
        app = self._app()
        expected = sys.platform == "darwin"
        for tree in (app.playlist_tree, app.tracklist_tree):
            self.assertEqual("<Control-Button-1>" in tree.bind(), expected)

    # Locked while busy or loading

    def test_clicks_and_keys_do_nothing_while_busy(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, DARK))
        select_playlists_now(app)
        app._busy = True
        click = SimpleNamespace(x=1, y=1, state=0)
        self.assertEqual(app._on_playlist_button1(click), "break")
        self.assertEqual(app._on_tracklist_button1(click), "break")
        self.assertEqual(app._on_playlist_arrow(click), "break")
        self.assertEqual(app._block_while_locked(click), "break")
        self.assertEqual(app._select_all_playlists(), "break")
        app._flush_tracklist_refresh()
        self.assertEqual(app._selected_playlists(), [DARK])

    def test_all_none_and_edit_are_unavailable_while_loading(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, DARK))
        select_playlists_now(app)
        self.assertEqual(len(app.selection_buttons), 4)
        with patch("gui.runtime.load_xml_in_background"):
            app._load_playlists()
            self.assertTrue(
                all(str(b.cget("state")) == "disabled" for b in app.selection_buttons)
            )
            self.assertNotIn(
                app.import_edit_btn, app.import_edit_btn.master.pack_slaves()
            )
        app._set_xml_loading(False)
        self.assertTrue(
            all(str(b.cget("state")) == "normal" for b in app.selection_buttons)
        )
        app._set_busy(True)
        self.assertTrue(
            all(str(b.cget("state")) == "disabled" for b in app.selection_buttons)
        )

    def test_search_typed_during_a_load_is_kept(self) -> None:
        app = self._app()
        app._track_search.set_text("bestial")
        pending: list = []
        with patch(
            "gui.runtime.load_xml_in_background",
            lambda path, on_loaded, *, ui: pending.append((path, on_loaded)),
        ):
            app._refresh_xml()
        app._playlist_search.set_text("morn")  # typed while it loads
        from gui import runtime

        path, done = pending[0]
        done(runtime.read_xml_outcome(path))
        self.assertEqual(app._playlist_search.query(), "morn")
        self.assertEqual(app._track_search.query(), "bestial")

    def test_selection_changed_while_busy_is_picked_up_afterwards(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, DARK))
        select_playlists_now(app)
        app._set_busy(True)
        app.playlist_tree.selection_set(self._iid(app, MORNING))
        app._on_playlist_select()
        app._set_busy(False)
        app._flush_tracklist_refresh()
        self.assertEqual(self._picked(app), {("Morning", "1"), ("Morning", "3")})

    # Refresh

    def test_refresh_keeps_searches_and_selection(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(
            [self._iid(app, DARK), self._iid(app, MORNING)]
        )
        select_playlists_now(app)
        app.tracklist_tree.selection_set(
            [
                i
                for i, r in app._tracklist_iids.items()
                if (r.name, r.key) != ("Dark forest", "1")
            ]
        )
        app._on_tracklist_select()
        app._playlist_search.set_text("morning")
        app._apply_playlist_filter()
        app._refresh_xml()
        self.assertEqual(app._playlist_search.query(), "morning")
        self.assertEqual(app._selected_playlists(), [DARK, MORNING])
        self.assertEqual(
            self._picked(app),
            {("Dark forest", "2"), ("Dark forest", "999"), ("Morning", "1"),
             ("Morning", "3")},
        )

    def test_refresh_selects_tracks_added_to_a_fully_chosen_playlist(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, MORNING))
        select_playlists_now(app)
        self.source.write_text(
            TRACKLIST_XML.replace(
                '<TRACK Key="3"/>', '<TRACK Key="3"/><TRACK Key="2"/>'
            ),
            encoding="utf-8",
        )
        app._refresh_xml()
        self.assertEqual(
            self._picked(app),
            {("Morning", "1"), ("Morning", "2"), ("Morning", "3")},
        )

    def test_refresh_selects_added_tracks_when_playlist_has_an_mp3(self) -> None:
        """An MP3 is never listed, so it must not make the playlist partial."""
        with_mp3 = TRACKLIST_XML.replace(
            '<COLLECTION Entries="3">',
            '<COLLECTION Entries="4"><TRACK TrackID="4" Name="Lossy" '
            'Location="file://localhost/Users/me/music/lossy.mp3" '
            'Kind="MP3 File"/>',
        ).replace('<TRACK Key="3"/>', '<TRACK Key="3"/><TRACK Key="4"/>')
        app = self._app(with_mp3)
        app.playlist_tree.selection_set(self._iid(app, MORNING))
        select_playlists_now(app)
        self.source.write_text(
            with_mp3.replace('<TRACK Key="4"/>', '<TRACK Key="4"/><TRACK Key="2"/>'),
            encoding="utf-8",
        )
        app._refresh_xml()
        self.assertEqual(
            self._picked(app),
            {("Morning", "1"), ("Morning", "2"), ("Morning", "3")},
        )

    def test_refresh_keeps_tracks_the_search_hides_in_a_full_playlist(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, DARK))
        select_playlists_now(app)
        app._track_search.set_text("revelation")
        app._refresh_tracklist_preview()
        app._refresh_xml()
        app._track_search.set_text("")
        app._refresh_tracklist_preview()
        self.assertEqual(
            self._picked(app),
            {("Dark forest", "1"), ("Dark forest", "2"), ("Dark forest", "999")},
        )

    def test_refresh_drops_playlists_that_are_gone(self) -> None:
        app = self._app()
        app.playlist_tree.selection_set(self._iid(app, DARK))
        select_playlists_now(app)
        self.source.write_text(
            TRACKLIST_XML.replace("Dark forest", "Night drive"), encoding="utf-8"
        )
        app._refresh_xml()
        self.assertEqual(app._selected_playlists(), [])

    # Loading off the window's thread

    def test_load_shows_loading_state_and_only_the_latest_result_applies(
        self,
    ) -> None:
        from gui import constants

        app = self._app()
        pending: list = []
        other = self.dir / "other.xml"
        other.write_text(
            TRACKLIST_XML.replace("Dark forest", "Night drive"), encoding="utf-8"
        )
        with patch(
            "gui.runtime.load_xml_in_background",
            lambda path, on_loaded, *, ui: pending.append((path, on_loaded)),
        ):
            app._load_playlists()  # same file: will finish last
            self.assertTrue(app._xml_loading)
            self.assertEqual(app.status_var.get(), constants.LOADING_XML)
            self.assertEqual(app.tracklist_hint_var.get(), constants.LOADING_XML)
            self.assertEqual(str(app.convert_btn.cget("state")), "disabled")
            self.assertEqual(app._on_playlist_button1(SimpleNamespace(y=1)), "break")
            app.xml_var.set(str(other))
            app._load_playlists()
        from gui import runtime

        newest_path, newest = pending[1]
        newest(runtime.read_xml_outcome(newest_path))
        stale_path, stale = pending[0]
        stale(runtime.read_xml_outcome(stale_path))
        self.assertFalse(app._xml_loading)
        self.assertIn("Night drive", {m[2] for m in app._playlist_iids.values()})

    def test_background_loader_reports_errors_on_the_window_thread(self) -> None:
        from gui import runtime

        delivered: list = []
        with tempfile.TemporaryDirectory() as tmp, patch(
            "gui.runtime.threading.Thread"
        ) as thread:
            runtime.load_xml_in_background(
                Path(tmp) / "no-such.xml", delivered.append, ui=lambda fn: fn()
            )
            thread.call_args.kwargs["target"]()  # the worker, run here
        self.assertEqual(len(delivered), 1)
        self.assertIsInstance(delivered[0], runtime.CliError)

    def test_typed_path_that_fails_to_load_explains_why(self) -> None:
        app = self._app()
        bad = self.dir / "bad.xml"
        bad.write_text("<not xml", encoding="utf-8")
        app.xml_var.set(str(bad))
        with patch("gui.runtime.show_centered_message") as message, patch(
            "gui.runtime.load_xml_in_background", load_xml_inline
        ):
            app._load_typed_xml()
        self.assertEqual(message.call_args.args[1], "Cannot load XML")
        self.assertFalse(app._xml_loading)

    # Placeholder

    def test_placeholder_is_grey_until_typed_over(self) -> None:
        from gui.layout import PLACEHOLDER_ENTRY_STYLE

        app = self._app()
        entry = app.search_entry
        self.assertEqual(str(entry.cget("style")), PLACEHOLDER_ENTRY_STYLE)
        app.search_var.set("dark")
        self.assertEqual(str(entry.cget("style")), "TEntry")
        app._playlist_search.set_text("")
        self.assertEqual(str(entry.cget("style")), PLACEHOLDER_ENTRY_STYLE)


if __name__ == "__main__":
    unittest.main()
