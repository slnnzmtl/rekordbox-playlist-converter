#!/usr/bin/env python3
"""File menu: Open, Open Recent, Refresh, Find and their shortcuts."""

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

from gui_prefs import (
    default_config_path,
    load_ui_state,
    save_preferences,
    save_ui_state,
)
from gui_tk import app_patches, startup_patches, tk_available
from gui_xml_fixtures import TRACKLIST_XML


@unittest.skipUnless(tk_available(), "_tkinter not available")
class FileMenuTests(unittest.TestCase):
    def setUp(self) -> None:
        import tkinter as tk
        from rb_converter_gui import ConverterApp

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        config = default_config_path()
        config.parent.mkdir(parents=True, exist_ok=True)
        config.unlink(missing_ok=True)  # another test may have left one
        self.addCleanup(config.unlink, missing_ok=True)
        save_preferences(output_format="wav")
        self.first = self._xml("first")
        patches = app_patches(
            **startup_patches(
                preferences={"source_xml": str(self.first)},
                load_ui_state={"new": load_ui_state},
                save_ui_state={"new": save_ui_state},
            ),
            save_preferences=None,
        )
        self.mocks = patches.__enter__()
        self.addCleanup(patches.__exit__, None, None, None)
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(self.root.destroy)
        self.app = ConverterApp(self.root, documents_accessible=False)
        self.root.update()

    def _xml(self, name: str) -> Path:
        path = self.dir / f"{name}.xml"
        path.write_text(TRACKLIST_XML, encoding="utf-8")
        return path

    def _file_menu(self):
        bar = self.root.nametowidget(self.root.cget("menu"))
        return self.root.nametowidget(bar.entrycget(0, "menu"))

    def _labels(self, menu) -> list[str]:
        if menu.index("end") is None:
            return []
        return [
            menu.entrycget(i, "label")
            for i in range(menu.index("end") + 1)
            if menu.type(i) != "separator"
        ]

    def _recent_menu(self):
        menu = self._file_menu()
        return self.root.nametowidget(menu.entrycget("Open Recent", "menu"))

    def test_menu_items_and_shortcuts_shown(self) -> None:
        menu = self._file_menu()
        self.assertEqual(
            self._labels(menu),
            ["Open…", "Open Recent", "Refresh", "Find", "Search for Rekordbox XML…"],
        )
        for label, key in (("Open…", "O"), ("Refresh", "R"), ("Find", "F")):
            self.assertTrue(menu.entrycget(label, "accelerator").endswith(f"-{key}"))

    def test_open_loads_the_chosen_file(self) -> None:
        second = self._xml("second")
        with patch(
            "gui.runtime.filedialog.askopenfilename", return_value=str(second)
        ):
            self._file_menu().invoke("Open…")
        self.assertEqual(self.app._loaded_xml_path, second)

    def test_recent_newest_first_without_repeats_and_at_most_eight(self) -> None:
        paths = [self._xml(f"n{i}") for i in range(9)]
        for path in (*paths, paths[3]):
            self.app._adopt_source_xml(path)
        wanted = [3, 8, 7, 6, 5, 4, 2, 1]
        self.assertEqual(
            self.app._recent_xml, tuple(str(paths[i]) for i in wanted)
        )
        self.assertEqual(self._labels(self._recent_menu())[-1], "Clear Menu")
        self.assertEqual(len(self._labels(self._recent_menu())), 9)
        self.assertEqual(load_ui_state().recent_xml, self.app._recent_xml)

    def test_a_file_that_does_not_load_is_not_recent(self) -> None:
        bad = self.dir / "bad.xml"
        bad.write_text("<broken", encoding="utf-8")
        self.app._adopt_source_xml(bad)
        self.assertEqual(self.app._recent_xml, (str(self.first),))

    def test_a_file_reached_through_a_link_is_listed_once(self) -> None:
        link = self.dir / "link"
        try:
            link.symlink_to(self.dir, target_is_directory=True)
        except OSError:
            self.skipTest("no symlinks here")
        self.app._adopt_source_xml(link / "first.xml")
        self.assertEqual(self.app._recent_xml, (str(self.first),))

    def test_choosing_a_recent_file_loads_it(self) -> None:
        self.app._adopt_source_xml(self._xml("second"))
        self._recent_menu().invoke(1)
        self.assertEqual(self.app._loaded_xml_path, self.first)

    def test_a_recent_file_that_is_gone_leaves_the_list(self) -> None:
        second = self._xml("second")
        self.app._adopt_source_xml(second)
        self.first.unlink()
        self._recent_menu().invoke(1)
        self.mocks["show_centered_message"].assert_called_once()
        self.assertIn(str(self.first), self.mocks["show_centered_message"].call_args[0][2])
        self.assertEqual(self.app._recent_xml, (str(second),))
        self.assertEqual(self.app._loaded_xml_path, second)
        self.assertIsNotNone(self.app._source_root)

    def test_clear_menu(self) -> None:
        self._recent_menu().invoke("Clear Menu")
        self.assertEqual(self.app._recent_xml, ())
        self.assertEqual(self._labels(self._recent_menu()), ["No recent files"])
        self.assertEqual(load_ui_state().recent_xml, ())

    def test_find_goes_to_playlists_then_tracks(self) -> None:
        with patch.object(self.root, "focus_get", return_value=None):
            with patch.object(self.app.search_entry, "focus_set") as focus:
                self.app._find()
        focus.assert_called_once()
        with patch.object(
            self.root, "focus_get", return_value=self.app.search_entry
        ), patch.object(self.app.track_search_entry, "focus_set") as focus:
            self.app._find()
        focus.assert_called_once()

    def test_keys_run_the_actions_once(self) -> None:
        from gui.browser import ACCEL_MODIFIER

        self.root.focus_force()
        self.root.update()
        for key, name in (("o", "_browse_xml"), ("r", "_refresh_xml"), ("f", "_find")):
            with self.subTest(key=key), patch.object(self.app, name) as action:
                self.app._menu_action_done.clear()
                self.app.root.event_generate(f"<{ACCEL_MODIFIER}-{key}>")
                # macOS may run the menu item for the same key press as well.
                self._file_menu().invoke({"o": "Open…", "r": "Refresh", "f": "Find"}[key])
                action.assert_called_once()

    def test_pressing_find_twice_quickly_reaches_the_track_search(self) -> None:
        from gui.browser import ACCEL_MODIFIER

        self.root.focus_force()
        self.root.update()
        with patch.object(self.app, "_find") as find:
            for _ in range(2):
                self.root.event_generate(f"<{ACCEL_MODIFIER}-f>")
        self.assertEqual(find.call_count, 2)

    def test_search_does_nothing_behind_a_dialog(self) -> None:
        import tkinter as tk

        dialog = tk.Toplevel(self.root)
        self.root.update()
        dialog.grab_set()
        with patch("gui.runtime.find_rekordbox_xml_via_child") as search:
            self._file_menu().invoke("Search for Rekordbox XML…")
        search.assert_not_called()
        self.assertFalse(self.app._xml_search_running)

    def test_nothing_happens_while_busy_loading_editing_or_in_a_dialog(self) -> None:
        import tkinter as tk

        menu, recent = self._file_menu(), self._recent_menu()
        before = self.app._recent_xml

        def try_all(state: str) -> None:
            with self.subTest(state=state), patch.object(
                self.app, "_browse_xml"
            ) as browse, patch.object(self.app, "_refresh_xml") as refresh, patch.object(
                self.app, "_find"
            ) as find, patch.object(self.app, "_open_recent_xml") as opened:
                for label in ("Open…", "Refresh", "Find"):
                    menu.invoke(label)
                recent.invoke(0)
                recent.invoke("Clear Menu")
                for action in (browse, refresh, find, opened):
                    action.assert_not_called()
                self.assertEqual(self.app._recent_xml, before)

        self.app._busy = True
        try_all("busy")
        self.app._busy = False
        self.app._xml_loading = True
        try_all("loading")
        self.app._xml_loading = False
        self.app._import_edit_draft = SimpleNamespace(dirty=False)
        try_all("editing")
        self.app._import_edit_draft = None
        dialog = tk.Toplevel(self.root)
        self.root.update()
        dialog.grab_set()
        try_all("dialog")


if __name__ == "__main__":
    unittest.main()
