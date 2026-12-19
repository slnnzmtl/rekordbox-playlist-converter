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


class PreviewSummaryTests(unittest.TestCase):
    MB = 1024 * 1024

    def _item(self, action: str, kind: str = "none", size: int | None = None):
        from convert.models import ConversionPreviewItem

        return ConversionPreviewItem(
            relative_dest="x.wav",
            action=action,
            bit_depth=16,
            sample_rate=44100,
            size_bytes=size,
            write_kind=kind,
        )

    def _summary(self, items, free: int = 192 * 1024 * MB) -> str:
        from types import SimpleNamespace

        from convert.models import ConversionPreview
        from convert.preview import format_preview_plain_summary

        preview = ConversionPreview(
            selected=len(items), resolved=len(items), unique_outputs=len(items),
            duplicates=0, missing=0, items=items,
        )
        return format_preview_plain_summary(
            preview, Path("/"), disk_usage=lambda _p: SimpleNamespace(free=free)
        )

    def test_plain_summary(self) -> None:
        items = [
            self._item("transcode", "audio", 100 * self.MB),
            self._item("transcode", "audio", 44 * self.MB),
            self._item("reuse"),
            self._item("missing_source"),
        ]
        text = self._summary(items)
        self.assertTrue(
            text.startswith("2 files to convert, 1 already converted, 1 missing; "),
            text,
        )
        self.assertTrue(text.endswith("needed, 192 GB free"), text)

    def test_nothing_to_write_has_no_space_part(self) -> None:
        items = [self._item("reuse"), self._item("unreadable_source")]
        self.assertEqual(
            self._summary(items),
            "Nothing to convert, 1 already converted, 1 can’t be read",
        )

    def test_one_file_and_conflicts(self) -> None:
        items = [
            self._item("transcode", "audio", self.MB),
            self._item("external_modification_conflict"),
            self._item("update_metadata", "metadata"),
        ]
        text = self._summary(items)
        self.assertTrue(
            text.startswith(
                "1 file to convert, 1 tag update, 1 changed outside this app; "
            ),
            text,
        )

    def test_short_sizes(self) -> None:
        from convert.preview import format_size_short

        self.assertEqual(format_size_short(1000), "1 MB")
        self.assertEqual(format_size_short(144 * self.MB), "144 MB")
        self.assertEqual(format_size_short(1434 * self.MB), "1.4 GB")
        self.assertEqual(format_size_short(192 * 1024 * self.MB), "192 GB")


class ClampDialogTests(unittest.TestCase):
    SCREEN = (0, 0, 1024, 768)

    def test_fits_already(self) -> None:
        from gui.layout import clamp_dialog_rect

        self.assertEqual(
            clamp_dialog_rect(100, 100, 600, 400, self.SCREEN), (100, 100, 600, 400)
        )

    def test_too_big_shrinks_and_moves_on_screen(self) -> None:
        from gui.layout import SCREEN_MARGIN, clamp_dialog_rect

        x, y, w, h = clamp_dialog_rect(-128, -50, 1280, 900, self.SCREEN)
        self.assertEqual((w, h), (1024 - 2 * SCREEN_MARGIN, 768 - 2 * SCREEN_MARGIN))
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)
        self.assertLessEqual(x + w, 1024)
        self.assertLessEqual(y + h, 768)

    def test_off_the_main_screen_keeps_its_place(self) -> None:
        from gui.layout import clamp_dialog_rect

        self.assertEqual(
            clamp_dialog_rect(2000, 100, 600, 400, self.SCREEN, keep_position=False),
            (2000, 100, 600, 400),
        )


@unittest.skipUnless(tk_available(), "_tkinter not available")
class PlaceDialogTests(unittest.TestCase):
    def test_dialog_larger_than_the_screen_is_shrunk_to_fit(self) -> None:
        import tkinter as tk
        from unittest.mock import patch

        from gui.layout import place_dialog_over_parent

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(root.destroy)
        root.geometry("600x400+10+10")
        dlg = tk.Toplevel(root)
        dlg.geometry("1280x900")
        dlg.minsize(1100, 540)
        with patch.object(root, "winfo_screenwidth", return_value=1024), patch.object(
            root, "winfo_screenheight", return_value=768
        ):
            place_dialog_over_parent(dlg, root)
            dlg.update_idletasks()
        width, height = (int(v) for v in dlg.wm_geometry().split("+")[0].split("x"))
        self.assertLessEqual(width, 1024)
        self.assertLessEqual(height, 768)
        self.assertLessEqual(dlg.minsize()[0], width)


class GuideTextTests(unittest.TestCase):
    def test_guides_are_steps_with_titles(self) -> None:
        from usage_guide import USAGE_GUIDE, WELCOME_GUIDE, guide_as_text

        self.assertEqual(
            [step.title for step in WELCOME_GUIDE.sections[0].steps],
            ["Export from Rekordbox", "Convert here", "Import into Rekordbox"],
        )
        text = guide_as_text(WELCOME_GUIDE)
        self.assertIn("\n1. Export from Rekordbox\n   File → Export", text)
        self.assertGreaterEqual(len(USAGE_GUIDE.sections), 4)
        usage = guide_as_text(USAGE_GUIDE)
        self.assertIn("• Don’t move the output folder", usage)
        self.assertNotIn("v2.", usage)  # no version to go stale

    def test_menu_names_in_the_guide_exist(self) -> None:
        from usage_guide import USAGE_GUIDE, guide_as_text

        text = guide_as_text(USAGE_GUIDE)
        for name in (
            "File → Search for Rekordbox XML…",
            "Help → Check for Updates…",
            "Help → Share anonymous usage analytics",
        ):
            self.assertIn(name, text)


@unittest.skipUnless(tk_available(), "_tkinter not available")
class GuideRenderTests(unittest.TestCase):
    def test_render_uses_the_system_font_and_bold_steps(self) -> None:
        import tkinter as tk

        from gui.dialogs import render_guide
        from usage_guide import WELCOME_GUIDE

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(root.destroy)
        text = render_guide(root, WELCOME_GUIDE, height=10)
        self.assertNotIn("Menlo", str(text.cget("font")))
        self.assertEqual(str(text.cget("state")), "disabled")
        ranges = text.tag_ranges("step")
        steps = [
            text.get(ranges[i], ranges[i + 1]).strip()
            for i in range(0, len(ranges), 2)
        ]
        self.assertEqual(steps[0], "1. Export from Rekordbox")
        self.assertIn("bold", str(text.tag_cget("step", "font")))
        self.assertEqual(text.get("1.0", "1.end"), WELCOME_GUIDE.title)


@unittest.skipUnless(tk_available(), "_tkinter not available")
class ErrorColourTests(unittest.TestCase):
    def test_red_follows_the_window_background(self) -> None:
        import tkinter as tk
        from tkinter import ttk

        from gui.layout import (
            ERROR_FOREGROUND_DARK,
            ERROR_FOREGROUND_LIGHT,
            error_foreground,
        )

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(root.destroy)
        style = ttk.Style(root)
        style.configure("TFrame", background="#ffffff")
        self.assertEqual(error_foreground(root), ERROR_FOREGROUND_LIGHT)
        style.configure("TFrame", background="#1e1e1e")
        self.assertEqual(error_foreground(root), ERROR_FOREGROUND_DARK)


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


@unittest.skipUnless(tk_available(), "_tkinter not available")
class XmlSearchTests(_AppCase):
    def _search(self, app, hits):
        from unittest.mock import patch

        from gui_tk import run_inline_thread

        with patch(
            "gui.runtime.find_rekordbox_xml_via_child", return_value=hits
        ), patch("gui.runtime.threading.Thread", side_effect=run_inline_thread):
            app._search_rekordbox_xml()
            app.root.update()

    def test_none_found_says_so(self) -> None:
        from gui import constants

        app = self._app(None)
        self._search(app, [])
        self.assertEqual(app.status_var.get(), constants.XML_SEARCH_NONE)
        self.assertFalse(app._xml_search_running)

    def test_one_found_is_loaded_and_named(self) -> None:
        app = self._app(None)
        xml = write_xml(self.dir, TRACKLIST_XML)
        self._search(app, [xml])
        self.assertEqual(app.xml_var.get(), str(xml))
        self.assertIsNotNone(app._source_root)
        self.assertIn(str(xml), app.status_var.get())

    def test_shows_searching_and_ignores_a_second_request(self) -> None:
        from unittest.mock import patch

        from gui import constants

        app = self._app(None)
        with patch("gui.runtime.threading.Thread") as thread:
            app._search_rekordbox_xml()
            app._search_rekordbox_xml()
        self.assertEqual(thread.call_count, 1)
        self.assertEqual(app.status_var.get(), constants.XML_SEARCHING)

    def test_not_while_editing_or_busy(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch

        app = self._app(None)
        with patch("gui.runtime.threading.Thread") as thread:
            app._busy = True
            app._search_rekordbox_xml()
            app._busy = False
            app._import_edit_draft = SimpleNamespace(dirty=False)
            app._search_rekordbox_xml()
            app._import_edit_draft = None
        thread.assert_not_called()


@unittest.skipUnless(tk_available(), "_tkinter not available")
class MainWindowTouchesTests(_AppCase):
    def test_import_xml_copy_and_reveal_buttons(self) -> None:
        from unittest.mock import patch

        app = self._app()
        app.library_dir_var.set(str(self.dir))
        app._sync_import_reveal_button()
        self.assertEqual(str(app.import_reveal_btn.cget("state")), "normal")
        app.import_copy_btn.invoke()
        self.assertEqual(
            app.root.clipboard_get(), str(app._resolved_output_paths()[1])
        )
        with patch("gui.runtime.open_in_finder") as reveal:
            app.import_reveal_btn.invoke()
        reveal.assert_called_once_with(self.dir / "rekordbox-import.xml")
        app.library_dir_var.set(str(self.dir / "not-yet"))
        app._sync_import_reveal_button()
        self.assertEqual(str(app.import_reveal_btn.cget("state")), "disabled")

    def test_quality_helper_text_is_shown(self) -> None:
        from tkinter import ttk

        from gui.browser import QUALITY_HELPER_TEXT

        app = self._app()
        quality = app.bit_depth_combo.master
        labels = [
            str(w.cget("text"))
            for w in quality.winfo_children()
            if isinstance(w, ttk.Label)
        ]
        self.assertIn(QUALITY_HELPER_TEXT, labels)


if __name__ == "__main__":
    unittest.main()
