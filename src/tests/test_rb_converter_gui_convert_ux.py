#!/usr/bin/env python3
"""2.2 convert flow: Convert says why it is disabled, progress, preview
summary, the Done hand-off, guides and the smaller main-window touches."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import sys
import tempfile
import unittest
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _p in (_SRC, _TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from gui_tk import app_patches, select_playlists_now, startup_patches, tk_available
from gui_xml_fixtures import TRACKLIST_XML, write_xml

DARK = ("", "Dark forest")
MORNING = ("", "Morning")
ORPHAN_XML = TRACKLIST_XML.replace(
    '<COLLECTION Entries="3">',
    '<COLLECTION Entries="4"><TRACK TrackID="4" Name="Stray" '
    'Location="file://localhost/Users/me/music/stray.flac" Kind="FLAC File"/>',
)


class _AppCase(unittest.TestCase):
    def _app(self, xml: str | None = TRACKLIST_XML):
        import tkinter as tk
        from rb_converter_gui import ConverterApp

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        prefs = {}
        if xml is not None:
            self.source = write_xml(self.dir, xml)
            prefs["source_xml"] = str(self.source)
        patches = app_patches(
            **startup_patches(preferences=prefs), save_preferences=None
        )
        patches.__enter__()
        self.addCleanup(patches.__exit__, None, None, None)
        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(root.destroy)
        root.withdraw()
        app = ConverterApp(root, documents_accessible=False)
        app._wav_dir_valid, app._wav_dir_checking = True, False
        app._update_convert_enabled()
        return app

    def _pick(self, app, *pairs) -> None:
        iids = [
            iid
            for iid, meta in app._playlist_iids.items()
            if (meta[1], meta[2]) in pairs
        ]
        app.playlist_tree.selection_set(iids)
        select_playlists_now(app)


@unittest.skipUnless(tk_available(), "_tkinter not available")
class ConvertReasonTests(_AppCase):
    def _reason(self, app) -> tuple[str, str]:
        return str(app.convert_btn.cget("state")), app.convert_reason_var.get()

    def test_each_reason_in_turn(self) -> None:
        from gui import constants

        app = self._app(ORPHAN_XML)
        self.assertEqual(
            self._reason(app), ("disabled", constants.CONVERT_NEEDS_PLAYLIST)
        )
        self._pick(app, ("", "Unknown"))
        self.assertEqual(
            self._reason(app), ("disabled", constants.CONVERT_UNKNOWN_ONLY)
        )
        self._pick(app, DARK)
        self.assertEqual(self._reason(app), ("normal", ""))
        app._select_no_tracks()
        self.assertEqual(
            self._reason(app), ("disabled", constants.CONVERT_NEEDS_TRACK)
        )
        app._select_all_tracks()
        app._wav_dir_valid = False
        app._update_convert_enabled()
        self.assertEqual(
            self._reason(app), ("disabled", constants.CONVERT_BAD_OUTPUT_FOLDER)
        )

    def test_no_xml(self) -> None:
        from gui import constants

        app = self._app(None)
        self.assertEqual(self._reason(app), ("disabled", constants.CONVERT_NEEDS_XML))
        app.xml_var.set(str(self.dir / "typed.xml"))
        # Typed, not loaded yet: Convert loads it.
        self.assertEqual(self._reason(app), ("normal", ""))

    def test_reason_takes_the_place_of_the_idle_progress_bar(self) -> None:
        app = self._app()
        self.assertTrue(app.convert_reason_label.winfo_manager())
        self.assertFalse(app.progress.winfo_manager())
        self._pick(app, DARK)
        self.assertFalse(app.convert_reason_label.winfo_manager())
        self.assertTrue(app.progress.winfo_manager())

    def test_busy_hides_the_reason(self) -> None:
        app = self._app()
        app._set_busy(True)
        self.assertEqual(app.convert_reason_var.get(), "")
        self.assertTrue(app.progress.winfo_manager())

    def test_edit_mode_hides_the_reason(self) -> None:
        app = self._app()
        from types import SimpleNamespace

        app._import_edit_draft = SimpleNamespace(dirty=False)
        try:
            app._sync_import_edit_chrome()
            self.assertEqual(app.convert_reason_var.get(), "")
        finally:
            app._import_edit_draft = None

    def test_while_loading_convert_is_disabled_without_a_reason(self) -> None:
        from unittest.mock import patch

        app = self._app()
        self._pick(app, DARK)
        with patch("gui.runtime.load_xml_in_background"):
            app._load_playlists()
        self.assertEqual(self._reason(app), ("disabled", ""))


@unittest.skipUnless(tk_available(), "_tkinter not available")
class ProgressTests(_AppCase):
    def test_bar_never_goes_back_from_prepare_to_write(self) -> None:
        from convert.progress import OverallProgress

        app = self._app()
        app._overall_progress = OverallProgress(1)
        targets: list[float] = []
        steps = [("prepare", i, 3) for i in range(1, 4)]
        steps += [("preview", i, 2) for i in range(1, 3)]
        steps += [("convert", i, 2) for i in range(1, 3)]
        for action, current, total in steps:
            if action == "convert" and current == 1:
                app._overall_progress.start_write()
            app._set_progress(current, total, action=action, name="t.wav")
            targets.append(app._progress_target)
        self.assertEqual(targets, sorted(targets))
        self.assertEqual(targets[-1], 100.0)
        self.assertEqual(app.status_var.get(), "Converting 2 of 2 — t.wav")


if __name__ == "__main__":
    unittest.main()
