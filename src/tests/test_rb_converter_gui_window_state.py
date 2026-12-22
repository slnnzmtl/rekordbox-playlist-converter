#!/usr/bin/env python3
"""Window, divider, track sort and recent XML files survive a restart."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

_SRC = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _p in (_SRC, _TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from gui_prefs import UiState, default_config_path, load_ui_state, save_ui_state
from gui_prefs import load_preferences, save_preferences
from gui_tk import app_patches, startup_patches, tk_available
from gui_xml_fixtures import TRACKLIST_XML, write_xml

SCREEN = (0, 25, 1440, 900)


class UiStateFileTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "preferences.json"

    def test_round_trip_beside_the_settings(self) -> None:
        save_preferences(output_format="aiff", config_path=self.path)
        state = UiState(
            window=(900, 600, -40, 30), sash=320, sort_column="track",
            sort_reverse=True, recent_xml=("/a.xml", "/b.xml"),
        )
        save_ui_state(state, config_path=self.path)
        self.assertEqual(load_ui_state(self.path), state)
        self.assertEqual(load_preferences(self.path)["output_format"], "aiff")
        # Settings saved later, also by 2.1.0, keep it.
        save_preferences(output_format="wav", config_path=self.path)
        self.assertEqual(load_ui_state(self.path), state)
        self.assertEqual(json.loads(self.path.read_text())["version"], 1)

    def test_nothing_is_saved_before_the_settings_file_exists(self) -> None:
        save_ui_state(UiState(sash=300), config_path=self.path)
        self.assertFalse(self.path.exists())

    def test_bad_values_are_ignored(self) -> None:
        for bad in (
            {"window": [900, "x", 0, 0], "sash": -5, "sort": [7, True],
             "recent_xml": "text"},
            {"window": [0, 0, 0, 0], "sash": True, "sort": "track",
             "recent_xml": [1, "", None]},
            {"window": [10**9, 600, 0, 0], "sash": 1.5, "sort": [["track"], 1]},
            ["not an object"],
        ):
            with self.subTest(bad=bad):
                self.path.write_text(json.dumps({"version": 1, "ui": bad}))
                self.assertEqual(load_ui_state(self.path), UiState())

    def test_a_newer_file_is_left_alone(self) -> None:
        text = json.dumps({"version": 2, "ui": {"sash": 1}})
        self.path.write_text(text)
        with self.assertRaises(OSError):
            save_ui_state(UiState(sash=300), config_path=self.path)
        self.assertEqual(self.path.read_text(), text)


class RestoredGeometryTests(unittest.TestCase):
    def _fit(self, *window: int) -> str:
        from gui.layout import restored_window_geometry

        return restored_window_geometry(window, SCREEN)

    def test_a_window_on_the_screen_is_kept(self) -> None:
        self.assertEqual(self._fit(900, 600, 100, 80), "900x600+100+80")

    def test_too_big_is_shrunk(self) -> None:
        self.assertEqual(self._fit(3000, 2000, 0, 25), "1440x875+0+25")

    def test_partly_outside_is_moved_in(self) -> None:
        self.assertEqual(self._fit(900, 600, -100, 500), "900x600+0+300")

    def test_off_the_screen_is_centred(self) -> None:
        self.assertEqual(self._fit(900, 600, 2000, 100), "900x600+270+162")
        self.assertEqual(self._fit(900, 600, -1800, 100), "900x600+270+162")


@unittest.skipUnless(tk_available(), "_tkinter not available")
class WindowStateTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.config = default_config_path()
        self.config.parent.mkdir(parents=True, exist_ok=True)
        self.config.unlink(missing_ok=True)  # another test may have left one
        self.addCleanup(self.config.unlink, missing_ok=True)
        save_preferences(output_format="wav")

    def _app(self, *, show: bool = False):
        import tkinter as tk
        from rb_converter_gui import ConverterApp

        source = write_xml(self.dir, TRACKLIST_XML)
        patches = app_patches(
            **startup_patches(
                preferences={"source_xml": str(source)},
                load_ui_state={"new": load_ui_state},
                save_ui_state={"new": save_ui_state},
            ),
            save_preferences=None,
        )
        patches.__enter__()
        self.addCleanup(patches.__exit__, None, None, None)
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")

        def destroy() -> None:
            try:
                root.destroy()
            except tk.TclError:
                pass

        self.addCleanup(destroy)
        if not show:
            root.withdraw()
        app = ConverterApp(root, documents_accessible=False)
        root.update()
        return app

    def _drag_sash(self, app, to: int) -> None:
        panes = app.browser_panes
        start = panes.sashpos(0)
        panes.event_generate("<ButtonPress-1>", x=start + 1, y=20)
        panes.sashpos(0, to)
        panes.event_generate("<ButtonRelease-1>", x=to + 1, y=20)
        app.root.update()

    def test_everything_is_back_after_a_restart(self) -> None:
        app = self._app(show=True)
        app.root.geometry("800x600+60+50")
        app.root.update()
        self._drag_sash(app, 333)
        app._on_tracklist_sort("track")
        app._on_tracklist_sort("track")
        app._on_import_edit_close()

        again = self._app(show=True)
        size = again.root.geometry().split("+")[0]
        self.assertEqual(size, "800x600")
        self.assertEqual(again.browser_panes.sashpos(0), 333)
        self.assertEqual(again._tracklist_sort_column, "track")
        self.assertTrue(again._tracklist_sort_reverse)

    def test_a_divider_at_the_left_edge_is_kept(self) -> None:
        save_ui_state(UiState(sash=0))
        self.assertEqual(load_ui_state().sash, 0)

    def test_a_divider_dragged_too_far_right_goes_where_a_restart_puts_it(self) -> None:
        app = self._app(show=True)
        app.root.geometry("900x600+0+0")
        app.root.update()
        width = app.browser_panes.winfo_width()
        self._drag_sash(app, width - 60)
        self.assertEqual(app.browser_panes.sashpos(0), width - 200)

    def test_a_dragged_divider_stays_when_the_window_is_resized(self) -> None:
        app = self._app(show=True)
        app.root.geometry("1000x600+0+0")
        app.root.update()
        self._drag_sash(app, 420)
        app.root.geometry("900x600+0+0")
        app.root.update()
        self.assertEqual(app.browser_panes.sashpos(0), 420)
        app.root.geometry("560x600+0+0")  # not enough room for it
        app.root.update()
        self.assertLess(app.browser_panes.sashpos(0), 420)
        app.root.geometry("1000x600+0+0")
        app.root.update()
        self.assertEqual(app.browser_panes.sashpos(0), 420)

    def test_an_untouched_divider_follows_the_width(self) -> None:
        app = self._app(show=True)
        app.root.geometry("1000x600+0+0")
        app.root.update()
        wide = app.browser_panes.sashpos(0)
        app.root.geometry("700x600+0+0")
        app.root.update()
        self.assertLess(app.browser_panes.sashpos(0), wide)
        app._on_import_edit_close()
        self.assertIsNone(load_ui_state().sash)

    def test_an_unknown_sort_column_is_ignored(self) -> None:
        save_ui_state(UiState(sort_column="nope", sort_reverse=True))
        app = self._app()
        self.assertIsNone(app._tracklist_sort_column)
        self.assertTrue(app.tracklist_tree.winfo_exists())

    def test_saved_when_closing_cancels_a_conversion(self) -> None:
        app = self._app()
        app._on_tracklist_sort("rating")
        app._set_busy(True)
        app._on_import_edit_close()
        app._finish_cancelled()
        self.assertEqual(load_ui_state().sort_column, "rating")

    def test_a_failed_save_does_not_block_closing(self) -> None:
        import tkinter as tk

        app = self._app()
        with patch("gui.runtime.save_ui_state", side_effect=OSError("read-only")):
            app._on_import_edit_close()
        with self.assertRaises(tk.TclError):
            app.root.winfo_exists()

    def test_closing_before_welcome_was_answered_saves_nothing(self) -> None:
        app = self._app()
        self.config.unlink()
        app._on_import_edit_close()
        self.assertFalse(self.config.exists())


if __name__ == "__main__":
    unittest.main()
