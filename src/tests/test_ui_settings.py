#!/usr/bin/env python3
"""Format, quality, output folder, and when Convert can run."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from ui_convert import ConvertCase, NOTHING_TICKED, open_library, tick
import converter_manifest
from gui_prefs import default_config_path, load_preferences, save_preferences
from ui_app import App
from ui.settings import CHECKING, READY

EMPTY_XML = (
    '<?xml version="1.0"?><DJ_PLAYLISTS Version="1.0.0"><COLLECTION Entries="0"/>'
    '<PLAYLISTS><NODE Type="0" Name="ROOT" Count="0"/></PLAYLISTS></DJ_PLAYLISTS>'
)
TWO = {("", "One"): ("1", "2"), ("", "Two"): ("2",)}


class SettingsCase(ConvertCase):
    def setUp(self) -> None:
        super().setUp()
        self.xml = self.folder / "rekordbox.xml"
        self.xml.write_text(EMPTY_XML, encoding="utf-8")
        self.output.mkdir()

    @property
    def convert(self) -> dict:
        return self.app.state["convert"]

    def start(self, ticked=TWO) -> None:
        self.app.start()
        self.app.app.settings.set_output_dir(self.output)
        open_library(self.app, self.xml, ticked)

    def broken_folder(self) -> Path:
        folder = self.folder / "broken"
        folder.mkdir()
        converter_manifest.manifest_path(folder).write_text("{not json", encoding="utf-8")
        return folder


class ChoicesTests(SettingsCase):
    def test_first_launch_shows_the_defaults(self) -> None:
        self.app.start()
        self.assertEqual(self.convert["format"], "wav")
        self.assertEqual((self.convert["bitDepth"], self.convert["sampleRate"]), ("24", "48000"))

    def test_choices_are_stored_at_once_and_come_back(self) -> None:
        self.start()
        self.app.do("setFormat", value="aiff")
        self.app.do("setBitDepth", value="16")
        self.app.do("setSampleRate", value="44100")
        saved = load_preferences()
        self.assertEqual(
            (saved["output_format"], saved["bit_depth"], saved["sample_rate"]),
            ("aiff", "16", "44100"),
        )
        again = App().start().state["convert"]
        self.assertEqual(
            (again["format"], again["bitDepth"], again["sampleRate"]), ("aiff", "16", "44100")
        )

    def test_a_choice_does_not_store_the_output_folder(self) -> None:
        """It may be a stand-in for a saved folder in Documents."""
        self.start()
        self.app.do("setFormat", value="aiff")
        self.assertFalse(load_preferences().get("library_dir"))

    def test_the_lists_hear_about_other_limits(self) -> None:
        self.start()
        calls: list[tuple[int, int]] = []
        settings = self.app.app.settings
        self.app.app.library.limits_changed = lambda: calls.append(  # type: ignore[method-assign]
            (settings.max_bit_depth, settings.max_sample_rate)
        )
        self.app.do("setBitDepth", value="16")
        self.app.do("setSampleRate", value="44100")
        self.app.do("setFormat", value="aiff")
        self.assertEqual(calls, [(16, 48000), (16, 44100)])

    def test_nothing_changes_while_the_library_loads(self) -> None:
        self.start()
        self.app.app.library.loading = True
        self.app.do("setFormat", value="aiff")
        self.app.do("changeOutput")
        self.assertEqual(self.convert["format"], "wav")
        self.assertEqual(self.host.asked, [])

    def test_preferences_that_cannot_be_saved_are_mentioned(self) -> None:
        self.start()
        folder = default_config_path().parent
        folder.mkdir(parents=True, exist_ok=True)
        default_config_path().unlink(missing_ok=True)
        default_config_path().mkdir()  # a folder cannot be replaced by a file
        self.addCleanup(default_config_path().rmdir)
        self.app.do("setFormat", value="aiff")
        self.assertEqual(self.app.state["notice"]["text"], "Couldn’t save preferences")
        self.assertEqual(self.convert["format"], "aiff")


class OutputFolderTests(SettingsCase):
    def test_a_saved_folder_is_used_at_launch(self) -> None:
        save_preferences(library_dir=self.output)
        self.app = App().start()
        self.assertEqual(self.app.app.settings.output_dir, self.output)
        self.assertEqual(self.app.app.settings.import_file, self.output / "rekordbox-import.xml")

    def test_a_chosen_folder_is_used_and_stored(self) -> None:
        self.start()
        other = self.folder / "other"
        other.mkdir()
        self.host.answers = [other]
        self.app.do("changeOutput")
        self.assertEqual(self.host.asked, [("Choose the output folder", str(self.output))])
        self.assertEqual(self.convert["output"], str(other))
        self.assertEqual(load_preferences()["library_dir"], str(other))
        self.assertTrue(self.convert["enabled"])

    def test_a_folder_that_cannot_be_stored_is_used_all_the_same(self) -> None:
        self.start()
        other = self.folder / "other"
        other.mkdir()
        self.host.answers = [other]
        with patch("ui.prefs.save_preferences", side_effect=OSError("read-only")):
            self.app.do("changeOutput")
        self.assertEqual(self.app.state["notice"]["text"], "Couldn’t save preferences")
        self.assertEqual(self.convert["output"], str(other))
        self.assertTrue(self.convert["enabled"])

    def test_no_choice_changes_nothing(self) -> None:
        self.start()
        self.host.answers = [None]
        self.app.do("changeOutput")
        self.assertEqual(self.convert["output"], str(self.output))
        self.assertFalse(load_preferences().get("library_dir"))

    def test_only_one_folder_dialog_at_a_time(self) -> None:
        self.start()
        waiting = []
        self.host.choose_folder = lambda *args: waiting.append(args)  # type: ignore[method-assign]
        self.app.do("changeOutput")
        self.app.do("changeOutput")
        self.assertEqual(len(waiting), 1)
        waiting[0][2](None)
        self.app.settle()
        self.app.do("changeOutput")
        self.assertEqual(len(waiting), 2)

    def test_a_folder_of_another_kind_is_refused_with_a_way_out(self) -> None:
        self.start()
        self.host.answers = [self.broken_folder(), self.output]
        self.app.do("changeOutput")
        plain, details = self.convert["outputError"].split("\n")
        self.assertIn("Choose another folder.", plain)
        self.assertIn(".json", details)
        self.assertFalse(self.convert["enabled"])
        self.assertFalse(self.convert["canManage"])
        self.assertEqual(self.convert["button"], "Convert")
        self.assertEqual(
            self.convert["reason"],
            {"text": "Choose a usable output folder.", "tone": "error", "action": "changeOutput"},
        )
        self.app.do("changeOutput")
        self.assertEqual(self.convert["outputError"], "")
        self.assertTrue(self.convert["enabled"])

    def test_the_result_for_an_earlier_folder_is_dropped(self) -> None:
        self.start()
        settings = self.app.app.settings
        settings.set_output_dir(self.broken_folder())
        settings.set_output_dir(self.output)
        self.app.settle()
        self.assertEqual(self.convert["outputError"], "")
        self.assertFalse(settings.checking)
        assert settings.opened is not None

    def test_a_slow_check_is_mentioned_and_a_quick_one_is_not(self) -> None:
        self.start()
        go = threading.Event()
        self.addCleanup(go.set)
        really = converter_manifest.open_library

        def slowly(folder: Path) -> converter_manifest.OpenLibraryResult:
            go.wait(10)
            return really(folder)

        with patch.object(converter_manifest, "open_library", slowly):
            self.app.app.settings.recheck()
            self.app.step()
            self.assertEqual(self.convert["reason"]["text"], "")
            self.assertEqual(self.convert["button"], "Convert 2 tracks", "it keeps its words")
            self.assertFalse(self.convert["enabled"])
            self.app.now += 1
            self.app.step()
            self.assertEqual(self.convert["reason"]["text"], CHECKING)
            go.set()
            self.app.settle()
        self.assertEqual(self.convert["reason"]["text"], READY)

    def test_manage_needs_an_import_file_and_a_manifest(self) -> None:
        self.start()
        self.assertFalse(self.convert["canManage"])
        (self.output / "rekordbox-import.xml").write_text(EMPTY_XML, encoding="utf-8")
        self.app.app.settings.recheck()
        self.app.settle()
        self.assertFalse(self.convert["canManage"])
        converter_manifest.save_manifest_tracks({}, self.output)
        self.app.app.settings.recheck()
        self.app.settle()
        self.assertTrue(self.convert["canManage"])

    def test_copy_and_show_the_import_file(self) -> None:
        self.start()
        self.app.do("copyImportPath")
        self.assertEqual(self.host.copied, [str(self.output / "rekordbox-import.xml")])
        self.assertEqual(self.app.state["notice"]["text"], "Path copied")
        self.app.do("revealImport")
        self.assertEqual(self.host.revealed, [self.output / "rekordbox-import.xml"])

    def test_the_copied_path_is_whole_where_the_window_shortens_it(self) -> None:
        self.start()
        self.app.app.settings.set_output_dir(Path.home() / "converted")
        self.app.settle()
        self.assertEqual(self.convert["importFile"], "~/converted/rekordbox-import.xml")
        self.app.do("copyImportPath")
        self.assertEqual(self.host.copied, [str(Path.home() / "converted" / "rekordbox-import.xml")])

    def test_nothing_to_show_before_the_folder_exists(self) -> None:
        self.start()
        self.app.app.settings.set_output_dir(self.folder / "new")
        self.app.settle()
        self.assertFalse(self.convert["canReveal"])
        self.assertTrue(self.convert["enabled"], "Convert makes the folder")


class ConvertButtonTests(SettingsCase):
    def test_no_library(self) -> None:
        self.app.start()
        self.assertEqual(
            self.convert["reason"],
            {"text": "Choose a Rekordbox XML export first.", "tone": "plain", "action": ""},
        )
        self.assertEqual((self.convert["button"], self.convert["enabled"]), ("Convert", False))

    def test_counts_each_track_once(self) -> None:
        self.start()
        self.assertEqual((self.convert["button"], self.convert["enabled"]), ("Convert 2 tracks", True))
        self.assertEqual(self.convert["reason"]["text"], READY)
        tick(self.app, {("", "One"): ("1",)})
        self.assertEqual(self.convert["button"], "Convert 1 track")

    def test_loading(self) -> None:
        self.start()
        self.app.app.library.loading = True
        tick(self.app, "Loading")
        self.assertEqual(self.convert["reason"]["text"], "Loading XML…")
        self.assertEqual((self.convert["button"], self.convert["enabled"]), ("Convert", False))

    def test_a_library_that_did_not_load(self) -> None:
        self.start()
        self.app.app.library.error = "not well-formed"
        tick(self.app, "x")
        self.assertEqual(
            self.convert["reason"],
            {
                "text": "That XML did not load: choose another, or reload to retry.",
                "tone": "error", "action": "reload",
            },
        )
        self.assertFalse(self.convert["enabled"])

    def test_the_reason_of_the_lists_comes_before_that_of_the_folder(self) -> None:
        self.start(NOTHING_TICKED)
        self.assertEqual(
            self.convert["reason"], {"text": NOTHING_TICKED, "tone": "warn", "action": ""}
        )
        self.app.app.settings.set_output_dir(self.broken_folder())
        self.app.settle()
        self.assertEqual(self.convert["reason"]["text"], NOTHING_TICKED)


if __name__ == "__main__":
    unittest.main()
