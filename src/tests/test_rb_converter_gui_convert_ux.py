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

    def test_only_the_xml_entry_changes_counts_as_converted(self) -> None:
        self.assertEqual(
            self._summary([self._item("refresh_xml", "metadata")]),
            "Nothing to convert, 1 already converted",
        )

    def test_a_kept_file_is_named_as_kept(self) -> None:
        self.assertEqual(
            self._summary([self._item("reuse"), self._item("keep_modified")]),
            "Nothing to convert, 1 already converted, 1 kept as you changed it",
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


@unittest.skipUnless(tk_available(), "_tkinter not available")
class DialogOnScreenTests(unittest.TestCase):
    """Buttons stay inside the dialog and the dialog on the screen."""

    LONG = "\n".join(f"• change number {i} " + "with many words " * 6 for i in range(60))

    def _root(self, geometry: str = "600x400+10+10", screen=(1024, 640)):
        import tkinter as tk
        from unittest.mock import patch

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(root.destroy)
        root.geometry(geometry)
        root.update()
        for name, value in zip(("winfo_screenwidth", "winfo_screenheight"), screen):
            # Children ask Tk itself, so patch the class.
            patcher = patch.object(tk.Misc, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        return root

    def _inspect(self, root, show, seen: dict) -> None:
        """Run modal *show* and note where its buttons end before closing it."""
        import tkinter as tk

        def buttons(widget):
            for child in widget.winfo_children():
                if child.winfo_class() == "TButton":
                    yield child
                yield from buttons(child)

        def look() -> None:
            dlg = [w for w in root.winfo_children() if isinstance(w, tk.Toplevel)][-1]
            dlg.update()
            seen["height"] = dlg.winfo_height()
            seen["bottoms"] = {
                str(b.cget("text")): b.winfo_rooty() - dlg.winfo_rooty() + b.winfo_height()
                for b in buttons(dlg)
            }
            dlg.destroy()

        root.after(300, look)
        show()

    def _assert_reachable(self, seen: dict, *names: str) -> None:
        self.assertLessEqual(seen["height"], 640)
        for name in names:
            self.assertLessEqual(seen["bottoms"][name], seen["height"], name)

    def test_message_buttons_with_any_length_of_text(self) -> None:
        from gui.dialogs import show_centered_message

        root = self._root()
        for text in ("word " * 100, "/a/long/path" * 40, self.LONG):
            seen: dict = {}
            self._inspect(root, lambda t=text: show_centered_message(root, "T", t), seen)
            self._assert_reachable(seen, "OK")

    def test_update_buttons_with_long_notes(self) -> None:
        from gui.dialogs import show_update_available_dialog
        from gui.layout import place_dialog_over_parent

        root = self._root()
        seen: dict = {}
        self._inspect(
            root,
            lambda: show_update_available_dialog(
                root, current_version="1", latest_version="2",
                release_notes=self.LONG, html_url="", open_url=lambda _u: None,
                place_over=lambda dlg: place_dialog_over_parent(dlg, root),
            ),
            seen,
        )
        self._assert_reachable(seen, "Later", "View release")

    def test_done_buttons_with_many_playlists_named(self) -> None:
        from convert.models import FinishResultGroup, FinishResultRow
        from gui.dialogs import show_done_dialog
        from gui.layout import place_dialog_over_parent

        root = self._root()
        names = ", ".join(f"Some playlist with a long name {i}" for i in range(59))
        row = FinishResultRow(track="a", status="Converted", detail="")
        seen: dict = {}

        def place(dlg) -> None:
            dlg.geometry("640x420")  # the smallest it can be made
            place_dialog_over_parent(dlg, root)

        self._inspect(
            root,
            lambda: show_done_dialog(
                root, "", output_folder=Path("/"), reveal=lambda _p: None,
                on_open_guide=lambda: None, place_over=place,
                result_groups=[FinishResultGroup(header="G", rows=[row])],
                guidance=f"Import into Rekordbox:\n3. Safe to import: {names}",
                on_copy_import_path=lambda: None,
            ),
            seen,
        )
        self._assert_reachable(seen, "OK", "Reveal output folder")

    def _placed_x(self, window_x: int) -> int:
        from types import SimpleNamespace
        from unittest.mock import patch

        import tkinter as tk
        from gui.layout import place_dialog_over_parent

        root = self._root(screen=(1400, 900))
        dlg = tk.Toplevel(root)
        dlg.geometry("980x500")  # macOS shrinks a window wider than its screen
        dlg.update()
        self.assertEqual(dlg.winfo_width(), 980)
        parent = SimpleNamespace(
            winfo_exists=lambda: True, update_idletasks=lambda: None,
            winfo_rootx=lambda: window_x, winfo_rooty=lambda: 50,
            winfo_width=lambda: 900, winfo_height=lambda: 650,
            winfo_screenwidth=lambda: 1400, winfo_screenheight=lambda: 900,
        )
        with patch.object(dlg, "geometry") as geometry:
            place_dialog_over_parent(dlg, parent)
        return int(geometry.call_args.args[0].split("+", 1)[1].split("+")[0])

    def test_window_a_little_off_the_left_edge_gets_its_dialog_on_screen(self) -> None:
        self.assertEqual(self._placed_x(-20), 0)

    def test_window_mostly_on_a_second_display_keeps_its_dialog_there(self) -> None:
        self.assertEqual(self._placed_x(1300), 1300 + (900 - 980) // 2)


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

    def test_an_xml_that_did_not_load_is_the_reason(self) -> None:
        from gui import constants

        app = self._app(None)
        app.xml_var.set(str(self.dir / "gone.xml"))
        app._load_playlists()
        self.assertEqual(self._reason(app), ("disabled", constants.CONVERT_XML_FAILED))
        app.xml_var.set(str(self.dir / "other.xml"))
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
                app._overall_progress.start_write(2)
            app._set_progress(current, total, action=action, name="t.wav")
            targets.append(app._progress_target)
        self.assertEqual(targets, sorted(targets))
        self.assertEqual(targets[-1], 100.0)
        self.assertEqual(app.status_var.get(), "Converting 2 of 2 — t.wav")


    def test_confirming_the_preview_starts_the_time_left(self) -> None:
        from types import SimpleNamespace
        from unittest.mock import patch

        from convert.progress import OverallProgress

        app = self._app()
        now = [0.0]
        app._overall_progress = OverallProgress(1, clock=lambda: now[0])
        kinds = [("reuse", "none")] * 70 + [("transcode", "audio")] * 10
        items = [SimpleNamespace(action=a, write_kind=k) for a, k in kinds]
        app._prepared_conversion = SimpleNamespace(
            preview=SimpleNamespace(items=items), library_dir=self.dir
        )
        with patch("gui.runtime.preview_block_message", return_value=None), patch(
            "gui.runtime.threading.Thread"
        ):
            app._confirm_prepared_conversion()
        for done in range(1, 71):
            app._set_progress(done, 80, action="skip", name="t.wav")
        now[0] = 90.0
        for done in range(71, 74):
            app._set_progress(done, 80, action="convert", name="t.wav")
        self.assertIn("about 4 min left", app.status_var.get())  # 7 files, 30 s each


@unittest.skipUnless(tk_available(), "_tkinter not available")
class PreviewResolveTests(unittest.TestCase):
    def test_summary_follows_the_choice(self) -> None:
        import tkinter as tk
        from tkinter import ttk

        from convert.models import ConversionPreviewItem
        from gui.dialogs import show_conversion_preview_dialog

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(root.destroy)
        item = ConversionPreviewItem(
            relative_dest="x.wav",
            action="external_modification_conflict",
            bit_depth=16,
            sample_rate=44100,
        )
        dlg = show_conversion_preview_dialog(
            root, summary="before", items=[item], action_labels={},
            bit_depth_labels={}, sample_rate_labels={}, info_message=None,
            block_message=None, on_back=lambda: None, on_convert=lambda: None,
            place_over=lambda _dlg: None, conflicts=[0],
            on_resolve=lambda _picked, _choice: ([item], None, None),
            summarize=lambda: "after",
        )

        def texts(widget: tk.Misc) -> dict[str, tk.Misc]:
            found = {}
            for child in widget.winfo_children():
                if isinstance(child, (ttk.Label, ttk.Button)):
                    found[str(child.cget("text"))] = child
                found.update(texts(child))
            return found

        texts(dlg)["Keep my file"].invoke()
        self.assertIn("after", texts(dlg))
        self.assertNotIn("before", texts(dlg))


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

    def _search_while(self, app, hits, meanwhile) -> None:
        """Search; *meanwhile* runs before the result comes in."""
        from unittest.mock import patch

        with patch("gui.runtime.threading.Thread"):
            app._search_rekordbox_xml()
        meanwhile()
        app._apply_xml_search(hits)

    def test_result_does_not_replace_an_xml_chosen_meanwhile(self) -> None:
        app = self._app(None)
        mine = write_xml(self.dir, TRACKLIST_XML)
        self._search_while(
            app, [self.dir / "found.xml"], lambda: app._adopt_source_xml(mine)
        )
        self.assertEqual(app.xml_var.get(), str(mine))
        self.assertIsNotNone(app._source_root)
        self.assertIn("Loaded", app.status_var.get())

    def test_result_does_not_replace_a_conversion_report(self) -> None:
        app = self._app()

        def convert() -> None:
            app._set_busy(True)
            app._set_busy(False)
            app.status_var.set("Done.")

        for hits in ([], [self.dir / "found.xml"]):
            self._search_while(app, hits, convert)
            self.assertEqual(app.status_var.get(), "Done.")
            self.assertEqual(app.xml_var.get(), str(self.source))

    def test_searching_stays_on_show_while_selecting(self) -> None:
        from gui import constants

        app = self._app()
        seen: list[str] = []
        self._search_while(
            app, [], lambda: (self._pick(app, DARK), seen.append(app.status_var.get()))
        )
        self.assertEqual(seen, [constants.XML_SEARCHING])
        self.assertEqual(app.status_var.get(), constants.XML_SEARCH_NONE)

    def test_result_shows_after_copying_the_path_meanwhile(self) -> None:
        from gui import constants

        app = self._app()
        app._copy_import_xml_path()  # a copy just before does not matter either
        self._search_while(app, [], app._copy_import_xml_path)
        self.assertEqual(app.status_var.get(), constants.XML_SEARCH_NONE)
        app._clear_copy_status()
        self.assertEqual(app.status_var.get(), constants.XML_SEARCH_NONE)

    def test_finding_the_loaded_xml_keeps_the_selection(self) -> None:
        app = self._app()
        self._pick(app, DARK)
        self._search(app, [Path(app.xml_var.get())])
        self.assertEqual(app._selected_playlists(unique_names=False), [DARK])
        self.assertIn(str(self.source), app.status_var.get())

    def test_a_failing_search_can_be_repeated(self) -> None:
        from unittest.mock import patch

        from gui import constants
        from gui_tk import run_inline_thread

        app = self._app(None)
        with patch(
            "gui.runtime.find_rekordbox_xml_via_child", side_effect=ValueError
        ), patch("gui.runtime.threading.Thread", side_effect=run_inline_thread):
            app._search_rekordbox_xml()
            app.root.update()
        self.assertFalse(app._xml_search_running)
        self.assertEqual(app.status_var.get(), constants.XML_SEARCH_NONE)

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

    def test_reveal_works_after_the_first_conversion_makes_the_folder(self) -> None:
        app = self._app()
        library = self.dir / "new-library"
        app.library_dir_var.set(str(library))
        app._sync_import_reveal_button()
        app._set_busy(True)
        library.mkdir()
        app._set_busy(False)
        self.assertEqual(str(app.import_reveal_btn.cget("state")), "normal")

    def test_copying_the_path_brings_the_last_status_back(self) -> None:
        app = self._app()
        app.status_var.set("Done. Point Rekordbox here")
        app._copy_import_xml_path()
        app._copy_import_xml_path()
        self.assertTrue(app.status_var.get().startswith("Copied path:"))
        app._clear_copy_status()
        self.assertEqual(app.status_var.get(), "Done. Point Rekordbox here")

    def test_copying_the_path_does_not_bring_cancelled_back(self) -> None:
        app = self._app()
        app.status_var.set("Cancelled.")
        app._copy_import_xml_path()
        app._clear_copy_status()
        self.assertIn("Loaded", app.status_var.get())

    def test_menu_names_in_the_guide_are_in_the_menu(self) -> None:
        import tkinter as tk

        from usage_guide import USAGE_GUIDE, guide_as_text

        app = self._app()
        bar = app.root.nametowidget(app.root.cget("menu"))
        names = set()
        for i in range(bar.index("end") + 1):
            menu = app.root.nametowidget(bar.entrycget(i, "menu"))
            for j in range(menu.index("end") + 1):
                if menu.type(j) != tk.SEPARATOR:
                    names.add(f"{bar.entrycget(i, 'label')} → {menu.entrycget(j, 'label')}")
        guide = guide_as_text(USAGE_GUIDE)
        for name in (
            "File → Search for Rekordbox XML…",
            "Help → Check for Updates…",
            "Help → Share anonymous usage analytics",
        ):
            self.assertIn(name, names)
            self.assertIn(name, guide)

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
