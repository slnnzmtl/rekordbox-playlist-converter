#!/usr/bin/env python3
"""Opening an XML: the file dialog, recent files and the search from the window."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_ui_startup import DOCUMENTS, FALLBACK, StartCase
from ui_app import App

from gui_prefs import load_preferences, load_ui_state
from ui.text import tidy


class OpeningCase(StartCase):
    def opened(self, *names: str, **saved) -> App:
        """Started, with these XML files opened one after the other."""
        app = self.app(**saved).start()
        for name in names:
            self.open(app, self.xml(name))
        return app

    def open(self, app: App, path: Path | None) -> None:
        app.host.answers.append(path)
        app.do("openLibrary")

    def recent(self, app: App) -> list[str]:
        """Names of the files in the menu."""
        items = app.menu_item("File", "Open Recent").items
        return [Path(i.title).stem for i in items if i is not None and i.action == "openRecent"]


class FileDialogTests(OpeningCase):
    def test_loads_the_file_and_remembers_it(self) -> None:
        app = self.opened("a")
        path = self.dir / "a.xml"
        self.assertEqual(app.app.library.path, path)
        self.assertEqual(load_preferences()["source_xml"], str(path))
        self.assertEqual(load_ui_state().recent_xml, (str(path),))

    def test_keeps_the_folder_in_use_as_the_folder_for_next_time(self) -> None:
        app = self.app()
        app.host.documents = False
        app.start()
        self.open(app, self.xml("a"))
        self.assertEqual(load_preferences()["library_dir"], str(app.app.settings.output_dir))

    def test_a_stand_in_folder_is_never_stored(self) -> None:
        """Before the answer about Documents the window shows another folder."""
        app = self.app(library_dir=DOCUMENTS / "mine")
        self.gate(app)
        app.app.send("ready")
        app.step()
        app.host.answers = [self.xml("a")]
        app.app.send("openLibrary")
        self.run_until(app, lambda: app.app.library.root is not None)
        self.assertEqual(load_preferences()["library_dir"], str(DOCUMENTS / "mine"))

    def test_cancelling_changes_nothing(self) -> None:
        app = self.opened("a")
        self.open(app, None)
        self.assertEqual(app.app.library.path, self.dir / "a.xml")
        self.open(app, self.xml("b"))  # and it can be opened again
        self.assertEqual(app.app.library.path, self.dir / "b.xml")

    def test_starts_beside_the_open_file(self) -> None:
        app = self.app().start()
        self.open(app, None)
        self.open(app, self.xml("a"))
        self.open(app, None)
        self.assertEqual([f for _t, f in app.host.asked], [str(DOCUMENTS)] * 2 + [str(self.dir)])

    def test_only_one_at_a_time(self) -> None:
        app = self.app().start()
        waiting = []
        app.host.choose_file = lambda _title, _folder, done: waiting.append(done)
        for action in ("openLibrary", "openLibrary", "findLibrary", "openGuide"):
            app.do(action)
        self.assertEqual(len(waiting), 1)
        self.assertIsNone(app.dialog)
        waiting[0](self.xml("a"))  # on whatever thread the system likes
        app.settle()
        self.assertEqual(app.app.library.path, self.dir / "a.xml")

    def test_a_file_chosen_after_a_conversion_began_is_dropped(self) -> None:
        app = self.opened("a")
        waiting = []
        app.host.choose_file = lambda _title, _folder, done: waiting.append(done)
        app.do("openLibrary")
        with patch.object(type(app.app.conversion), "busy", True):
            waiting[0](self.xml("b"))
            app.settle()
        self.assertEqual(app.app.library.path, self.dir / "a.xml")


class SavedFolderTests(OpeningCase):
    """The user's output folder cannot be used now, so another one stands in."""

    def setUp(self) -> None:
        super().setUp()
        self.mine = self.dir / "USB" / "library"  # its drive is not connected

    def saved(self) -> str:
        return load_preferences()["library_dir"]

    def note(self, app: App) -> str:
        return app.state["convert"].get("outputNote", "")

    def test_opening_an_xml_keeps_the_folder_on_a_drive_that_is_away(self) -> None:
        def dialog(app: App) -> None:
            self.open(app, self.xml("a"))

        def recent(app: App) -> None:
            app.app.prefs.change_layout(recent_xml=(str(self.xml("a")),))
            app.do("openRecent", path=str(self.dir / "a.xml"))

        def search(app: App) -> None:
            app.host.exports = [self.xml("a")]
            app.do("findLibrary")

        for way in (dialog, recent, search):
            with self.subTest(way.__name__):
                app = self.app(library_dir=self.mine).start()
                self.assertEqual(app.app.settings.output_dir, DOCUMENTS / "rekordbox-converter")
                way(app)
                self.assertEqual(app.app.library.path, self.dir / "a.xml")
                self.assertEqual(load_preferences()["source_xml"], str(self.dir / "a.xml"))
                self.assertEqual(self.saved(), str(self.mine))

    def test_the_folder_is_used_again_once_the_drive_is_back(self) -> None:
        self.open(self.app(library_dir=self.mine).start(), self.xml("a"))
        self.mine.mkdir(parents=True)
        app = App().start()
        self.assertEqual(app.app.settings.output_dir, self.mine)
        self.assertEqual(self.note(app), "")

    def test_opening_an_xml_keeps_a_folder_that_macos_does_not_allow(self) -> None:
        for broken in (False, True):
            with self.subTest(broken=broken):
                app = self.app(library_dir=DOCUMENTS / "mine")
                app.host.documents = False
                if broken:
                    app.host.probe_documents = Mock(side_effect=OSError("no child"))
                app.start()
                self.assertEqual(app.app.settings.output_dir, FALLBACK)
                self.open(app, self.xml("a"))
                self.assertEqual(self.saved(), str(DOCUMENTS / "mine"))
                self.assertIn("~/Documents/mine", self.note(app))
                self.assertIn("macOS", self.note(app))

    def test_the_window_says_why_another_folder_is_shown(self) -> None:
        app = self.app(library_dir=self.mine).start()
        self.assertIn(tidy(self.mine), self.note(app))
        self.assertIn("drive", self.note(app))

    def test_nothing_is_said_while_macos_asks_or_without_a_saved_folder(self) -> None:
        app = self.app(library_dir=DOCUMENTS / "mine")
        self.gate(app)
        app.app.send("ready")
        app.step()
        self.assertEqual(self.note(app), "")
        self.config.unlink()
        self.assertEqual(self.note(self.app().start()), "")

    def test_a_folder_that_is_chosen_is_stored(self) -> None:
        """Also when it is the one that stands in."""
        for folder in (self.dir, DOCUMENTS / "rekordbox-converter"):
            with self.subTest(folder=folder.name):
                app = self.app(library_dir=self.mine).start()
                app.host.answers.append(folder)
                app.do("changeOutput")
                self.assertEqual(self.saved(), str(folder))
                self.assertEqual(self.note(app), "")
                self.open(app, self.xml("a"))
                self.assertEqual(self.saved(), str(folder))

    def test_a_link_from_the_old_place_to_the_default_is_no_stand_in(self) -> None:
        default = DOCUMENTS / "rekordbox-converter"
        default.mkdir()
        app = self.app(library_dir=self.mine)
        self.mine.parent.mkdir()
        self.mine.symlink_to(default, target_is_directory=True)
        app.start()
        self.assertEqual(app.app.settings.output_dir, default)
        self.assertEqual(self.note(app), "")


class RecentTests(OpeningCase):
    def test_newest_first_without_repeats_and_at_most_eight(self) -> None:
        app = self.opened(*(f"n{i}" for i in range(9)), "n3")
        self.assertEqual(self.recent(app), ["n3", "n8", "n7", "n6", "n5", "n4", "n2", "n1"])

    def test_a_file_that_does_not_load_is_not_recent(self) -> None:
        app = self.opened("a")
        bad = self.dir / "bad.xml"
        bad.write_text("<broken", encoding="utf-8")
        self.open(app, bad)
        self.assertEqual(self.recent(app), ["a"])

    def test_a_file_that_loads_at_the_second_try_is_recent(self) -> None:
        app = self.app().start()
        bad = self.dir / "bad.xml"
        bad.write_text("<broken", encoding="utf-8")
        self.open(app, bad)
        app.app.library.load(self.xml("bad"))  # what Reload does
        app.settle()
        self.assertEqual(self.recent(app), ["bad"])

    def test_a_file_reached_through_a_link_is_listed_once(self) -> None:
        app = self.opened("a")
        (self.dir / "link").symlink_to(self.dir, target_is_directory=True)
        self.open(app, self.dir / "link" / "a.xml")
        self.assertEqual(self.recent(app), ["a"])

    def test_the_xml_of_last_time_is_recent(self) -> None:
        app = self.app(source_xml=self.xml("a")).start()
        self.assertEqual(self.recent(app), ["a"])

    def test_choosing_one_loads_and_remembers_it(self) -> None:
        app = self.opened("a", "b")
        app.choose_menu("File", "Open Recent", tidy(self.dir / "a.xml"))
        self.assertEqual(app.app.library.path, self.dir / "a.xml")
        self.assertEqual(load_preferences()["source_xml"], str(self.dir / "a.xml"))
        self.assertEqual(self.recent(app), ["a", "b"])

    def test_one_that_is_gone_is_said_and_leaves_the_list(self) -> None:
        app = self.opened("a", "b")
        root = app.app.library.root
        (self.dir / "a.xml").unlink()
        app.choose_menu("File", "Open Recent", tidy(self.dir / "a.xml"))
        self.assertIn("no longer there", app.dialog["props"]["text"])
        self.assertIn("a.xml", app.dialog["props"]["text"])
        self.assertEqual(self.recent(app), ["b"])
        self.assertIs(app.app.library.root, root)

    def test_one_that_cannot_be_read_is_said_and_stays(self) -> None:
        app = self.opened("a", "b")
        with patch.object(Path, "stat", side_effect=PermissionError(1, "Not permitted")):
            app.choose_menu("File", "Open Recent", tidy(self.dir / "a.xml"))
        self.assertIn("Not permitted", app.dialog["props"]["text"])
        self.assertEqual(self.recent(app), ["b", "a"])

    def test_a_slow_one_does_not_replace_what_was_opened_since(self) -> None:
        app = self.opened("a", "b")
        go, real = threading.Event(), Path.stat
        self.addCleanup(go.set)

        def slow(path, **kwargs):
            if path.name == "a.xml":
                go.wait(20)
            return real(path, **kwargs)

        with patch.object(Path, "stat", slow):
            app.app.send("openRecent", {"path": str(self.dir / "a.xml")})
            app.step()
            app.host.answers = [self.xml("c")]
            app.app.send("openLibrary")
            self.run_until(app, lambda: app.app.library.root is not None
                           and app.app.library.path == self.dir / "c.xml")
            go.set()
            app.settle()
        self.assertEqual(app.app.library.path, self.dir / "c.xml")

    def test_only_what_the_menu_lists_can_be_opened(self) -> None:
        app = self.opened("a")
        app.do("openRecent", path=str(self.xml("b")))
        self.assertEqual(app.app.library.path, self.dir / "a.xml")

    def test_clear_menu(self) -> None:
        app = self.opened("a")
        app.choose_menu("File", "Open Recent", "Clear Menu")
        self.assertEqual(load_ui_state().recent_xml, ())
        self.assertFalse(app.menu_item("File", "Open Recent", "No recent files").enabled)


class SearchTests(OpeningCase):
    def test_one_found_is_opened_remembered_and_said(self) -> None:
        app = self.app().start()
        app.host.exports = [self.xml("found")]
        app.do("findLibrary")
        self.assertEqual(app.app.library.path, app.host.exports[0])
        self.assertEqual(load_preferences()["source_xml"], str(app.host.exports[0]))
        self.assertIn("found.xml", app.state["notice"]["text"])

    def test_one_found_that_does_not_load_is_not_called_loaded(self) -> None:
        app = self.app().start()
        bad = self.dir / "rekordbox.xml"
        bad.write_text("<broken", encoding="utf-8")
        app.host.exports = [bad]
        app.do("findLibrary")
        self.assertIsNone(app.state["notice"])

    def test_one_found_that_is_open_is_not_loaded_again(self) -> None:
        """That would lose what is ticked."""
        app = self.opened("a")
        root = app.app.library.root
        app.host.exports = [self.dir / "a.xml"]
        app.do("findLibrary")
        self.assertIs(app.app.library.root, root)
        self.assertIn("a.xml", app.state["notice"]["text"])

    def test_several_are_offered_also_with_a_library_open(self) -> None:
        app = self.opened("a")
        app.host.exports = [self.xml("b"), self.xml("c")]
        app.do("findLibrary")
        self.assertEqual(
            app.dialog["props"]["paths"], [tidy(p) for p in app.host.exports]
        )
        app.answer("open", index=0)
        self.assertEqual(app.app.library.path, self.dir / "b.xml")

    def test_nothing_found_is_said_where_it_can_be_seen(self) -> None:
        app = self.app().start()
        app.do("findLibrary")
        self.assertIn("No Rekordbox XML found", app.app.library.message)
        self.assertFalse(app.app.library.searching)
        self.open(app, self.xml("a"))
        self.assertEqual(app.app.library.message, "")
        app.do("findLibrary")
        self.assertIn("No Rekordbox XML found", app.state["notice"]["text"])

    def test_a_search_that_breaks_can_be_started_again(self) -> None:
        app = self.app().start()
        with patch.object(app.host, "find_xml", side_effect=RuntimeError("no child")):
            app.do("findLibrary")
        self.assertFalse(app.app.library.searching)
        app.host.exports = [self.xml("found")]
        app.do("findLibrary")
        self.assertEqual(app.app.library.path, app.host.exports[0])

    def test_asked_while_the_start_still_looks_gets_an_answer(self) -> None:
        for saved in ({}, {"source_xml": DOCUMENTS / "gone.xml"}):
            with self.subTest(saved=saved):
                app = self.app(**saved)
                answered = self.gate(app)
                app.app.send("ready")
                app.step()
                self.assertTrue(app.app.library.searching)
                app.app.send("findLibrary")
                app.step()
                answered.set()
                app.settle()
                self.assertIn("No Rekordbox XML found", app.app.library.message)

    def slow_search(self, app: App) -> threading.Event:
        go, hits = threading.Event(), [self.xml("found")]
        self.addCleanup(go.set)
        app.host.find_xml = lambda _home: go.wait(20) and hits
        app.app.send("findLibrary")
        app.step()
        self.assertTrue(app.app.library.searching)
        return go

    def test_a_late_result_does_not_replace_another_xml(self) -> None:
        app = self.opened("a")
        go = self.slow_search(app)
        app.host.answers = [self.xml("b")]
        app.app.send("openLibrary")
        b = self.dir / "b.xml"
        self.run_until(app, lambda: app.app.library.path == b and not app.app.library.loading)
        go.set()
        app.settle()
        self.assertEqual(app.app.library.path, b)
        self.assertFalse(app.app.library.searching)

    def test_a_long_search_says_so_until_it_ends(self) -> None:
        app = self.opened("a")
        for moved_on in (False, True):
            go = self.slow_search(app)
            app.now += 30
            app.step()
            app.step()
            self.assertIn("Searching", app.state["notice"]["text"])
            if moved_on:
                app.app.library.load(self.dir / "a.xml")
            go.set()
            app.settle()
            if moved_on:
                self.assertIsNone(app.state["notice"], "it has ended, without a result")
            else:
                self.assertIn("Found and loaded", app.state["notice"]["text"])

    def test_a_late_result_does_not_replace_a_reloaded_xml(self) -> None:
        app = self.opened("a")
        go = self.slow_search(app)
        app.app.library.load(self.dir / "a.xml")  # what Reload does
        self.run_until(app, lambda: not app.app.library.loading)
        go.set()
        app.settle()
        self.assertEqual(app.app.library.path, self.dir / "a.xml")

    def test_a_late_result_is_dropped_during_and_after_a_conversion(self) -> None:
        for ended in (False, True):
            with self.subTest(ended=ended):
                app = self.opened("a")
                go = self.slow_search(app)
                busy = patch.object(type(app.app.conversion), "busy", True)
                busy.start()
                app.app.touch("app")
                app.step()
                if ended:
                    busy.stop()
                go.set()
                app.settle()
                if not ended:
                    busy.stop()
                self.assertEqual(app.app.library.path, self.dir / "a.xml")

    def test_a_late_result_is_dropped_while_managing(self) -> None:
        app = self.opened("a")
        go = self.slow_search(app)
        app.app.manage.active = True
        go.set()
        app.settle()
        app.app.manage.active = False
        app.app.touch("app")
        app.settle()
        self.assertEqual(app.app.library.path, self.dir / "a.xml")

    def test_clicked_twice_it_searches_once(self) -> None:
        app = self.app().start()
        searches = []
        go = threading.Event()
        self.addCleanup(go.set)
        app.host.find_xml = lambda home: searches.append(home) or go.wait(20) and []
        app.app.send("findLibrary")
        app.app.send("findLibrary")
        app.step()
        go.set()
        app.settle()
        self.assertEqual(searches, [Path.home()])


class BlockedTests(OpeningCase):
    def test_nothing_happens_while_converting_loading_managing_or_in_a_dialog(self) -> None:
        app = self.opened("a", "b")
        app.host.exports = [self.xml("c"), self.xml("d")]
        before = app.app.library.path, self.recent(app), len(app.host.asked)

        def try_all(state: str) -> None:
            with self.subTest(state=state):
                dialogs = len(app.app.dialogs.kinds())
                app.do("openLibrary")
                app.do("openRecent", path=str(self.dir / "a.xml"))
                app.do("clearRecent")
                app.do("findLibrary")
                self.assertEqual(
                    (app.app.library.path, self.recent(app), len(app.host.asked)), before
                )
                self.assertEqual(len(app.app.dialogs.kinds()), dialogs)

        with patch.object(type(app.app.conversion), "busy", True):
            try_all("converting")
        app.app.library.loading = True
        try_all("loading")
        app.app.library.loading = False
        app.app.manage.active = True
        try_all("managing")
        app.app.manage.active = False
        app.app.dialogs.message("Hello", "there")
        try_all("dialog")


if __name__ == "__main__":
    unittest.main()
