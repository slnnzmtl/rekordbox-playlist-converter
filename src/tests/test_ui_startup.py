#!/usr/bin/env python3
"""The start: Welcome, access to Documents, last time's folder and XML, updates."""

from __future__ import annotations

from isolated_home import HOME  # must come first

import builtins
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from ui_app import App, FakeHost

import analytics
from gui_prefs import (
    default_config_path,
    documents_probe_command,
    find_rekordbox_xml_via_child,
    load_preferences,
    load_ui_state,
    probe_path_via_child,
    save_preferences,
)
from ui.controller import Controller
from ui.guides import USAGE
from ui.library import Selection
from ui.loop import Loop
from update_check import ReleaseInfo, UpdateCheckResult

DOCUMENTS = HOME / "Documents"
FALLBACK = HOME / "rekordbox-converter"
XML = '<DJ_PLAYLISTS Version="1.0.0"><COLLECTION Entries="0"/><PLAYLISTS><NODE Type="0" Name="ROOT" Count="0"/></PLAYLISTS></DJ_PLAYLISTS>'
NEW = UpdateCheckResult.update_available(
    ReleaseInfo("99.0", "v99.0", "https://github.com/x/releases/tag/v99.0", "Faster lists")
)


class StartCase(unittest.TestCase):
    """Preferences of its own, an empty Documents and a folder for XML files."""

    def setUp(self) -> None:
        config = default_config_path()
        shutil.rmtree(config.parent, ignore_errors=True)
        self.addCleanup(shutil.rmtree, config.parent, ignore_errors=True)
        self.config = config
        shutil.rmtree(DOCUMENTS, ignore_errors=True)
        DOCUMENTS.mkdir()
        self.dir = Path(tempfile.mkdtemp(dir=HOME)).resolve()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        post = patch.object(analytics, "post_event", return_value=analytics.POST_OK)
        self.posted = post.start()
        self.addCleanup(post.stop)

    def xml(self, name: str, folder: Path | None = None) -> Path:
        path = (folder or self.dir) / f"{name}.xml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(XML, encoding="utf-8")
        return path

    def app(self, *, first: bool = False, **saved) -> App:
        """Not started. *saved* are stored preferences."""
        if not first:
            save_preferences(**{"output_format": "wav", **saved})
        app = App()
        app.app.prefs.first_launch = first
        return app

    def gate(self, app: App) -> threading.Event:
        """Hold the question about Documents open until set() is called."""
        answered = threading.Event()
        self.addCleanup(answered.set)
        allowed = app.host.documents

        def probe(_folder):
            answered.wait(20)
            return allowed

        app.host.probe_documents = probe
        return answered

    def run_until(self, app: App, test) -> None:
        for _ in range(4000):
            app.step()
            if test():
                return
            threading.Event().wait(0.002)
        self.fail("it did not happen")


class DocumentsTests(StartCase):
    def test_nothing_looks_into_documents_before_the_answer(self) -> None:
        """macOS would ask at the wrong moment, or hang the window."""
        xml = self.xml("rekordbox", DOCUMENTS / "music")
        folder = DOCUMENTS / "converted"
        folder.mkdir()
        app = self.app(source_xml=xml, library_dir=folder)
        answered, touched = self.gate(app), []

        def spy(real):
            def call(path, *args, **kwargs):
                if isinstance(path, (str, os.PathLike)) and not answered.is_set():
                    if os.fspath(path).startswith(str(DOCUMENTS)):
                        touched.append(os.fspath(path))
                return real(path, *args, **kwargs)
            return call

        with (
            patch("os.stat", spy(os.stat)), patch("os.lstat", spy(os.lstat)),
            patch("os.listdir", spy(os.listdir)), patch("os.scandir", spy(os.scandir)),
            patch("os.open", spy(os.open)), patch("builtins.open", spy(builtins.open)),
        ):
            app.app.send("ready")
            self.run_until(app, lambda: app.app.jobs == 1)  # only the question is left
            self.assertEqual(app.app.settings.output_dir, FALLBACK)
            self.assertFalse(app.app.library.known)
            self.assertFalse(app.app.startup.documents_accessible)
            self.assertEqual(app.app.startup.folder_for_dialog(xml.parent), str(HOME))
            answered.set()
            app.settle()
        self.assertEqual(touched, [])
        self.assertEqual(app.app.settings.output_dir, folder)
        self.assertEqual(app.app.library.path, xml)
        self.assertIsNotNone(app.app.library.root)

    def test_access_makes_documents_the_default_folder(self) -> None:
        app = self.app().start()
        self.assertTrue(app.app.startup.documents_accessible)
        self.assertEqual(app.app.settings.output_dir, DOCUMENTS / "rekordbox-converter")

    def test_without_access_the_home_folder_is_used(self) -> None:
        app = self.app(library_dir=DOCUMENTS / "x", source_xml=self.xml("a", DOCUMENTS))
        app.host.documents = False
        app.start()
        self.assertFalse(app.app.startup.documents_accessible)
        self.assertEqual(app.app.settings.output_dir, FALLBACK)
        self.assertFalse(app.app.library.known)
        self.assertFalse(app.app.library.searching)

    def test_a_probe_that_breaks_counts_as_no_access(self) -> None:
        app = self.app()
        app.host.probe_documents = unittest.mock.Mock(side_effect=OSError("no child"))
        app.start()
        self.assertEqual(app.app.settings.output_dir, FALLBACK)
        self.assertFalse(app.app.library.searching)

    def test_a_folder_chosen_before_the_answer_is_kept(self) -> None:
        app = self.app(library_dir=DOCUMENTS)
        answered = self.gate(app)
        app.app.send("ready")
        app.step()
        app.app.settings.set_output_dir(self.dir)
        answered.set()
        app.settle()
        self.assertEqual(app.app.settings.output_dir, self.dir)

    def test_the_stand_in_folder_can_be_chosen_as_well(self) -> None:
        app = self.app(library_dir=DOCUMENTS)
        answered = self.gate(app)
        app.app.send("ready")
        app.step()
        app.app.prefs.save(library_dir=FALLBACK)  # what choosing it does
        answered.set()
        app.settle()
        self.assertEqual(app.app.settings.output_dir, FALLBACK)

    def test_a_stand_in_folder_is_no_target_and_is_never_stored(self) -> None:
        library = DOCUMENTS / "My library"
        library.mkdir()
        app = self.app(library_dir=library)
        answered = self.gate(app)
        app.app.send("ready")
        app.step()
        chosen = Selection((("", "P"),), {("", "P"): ("1",)})
        with patch.object(type(app.app.library), "known", True), \
                patch.object(type(app.app.library), "loading", False), \
                patch.object(type(app.app.library), "selection", lambda _self: chosen):
            self.run_until(app, lambda: not app.app.settings.checking)
            app.now += 5  # long enough to say why
            app.step()
            app.app.touch("convert")
            app.step()
            self.assertFalse(app.state["convert"]["enabled"])
            self.assertFalse(app.state["convert"]["canManage"])
            self.assertIn("Documents", app.state["convert"]["reason"]["text"])
            app.app.send("startConvert")
            app.step()
            self.assertFalse(app.app.conversion.busy)
            answered.set()
            app.settle()
            app.app.touch("convert")
            app.settle()
            self.assertTrue(app.state["convert"]["enabled"])
        self.assertEqual(app.app.settings.output_dir, library)
        self.assertEqual(load_preferences()["library_dir"], str(library))

    def test_the_folder_never_changes_under_a_running_conversion(self) -> None:
        app = self.app()
        answered = self.gate(app)
        app.app.send("ready")
        app.step()
        with patch.object(type(app.app.conversion), "busy", True):
            answered.set()
            app.settle()
        self.assertEqual(app.app.settings.output_dir, FALLBACK)

    def test_dialogs_start_in_the_preferred_folder_if_that_is_allowed(self) -> None:
        startup = self.app().start().app.startup
        self.assertEqual(startup.folder_for_dialog(None), str(DOCUMENTS))
        self.assertEqual(startup.folder_for_dialog(Path()), str(DOCUMENTS))
        self.assertEqual(startup.folder_for_dialog(self.dir), str(self.dir))
        startup.documents_accessible = False
        self.assertEqual(startup.folder_for_dialog(None), str(HOME))
        self.assertEqual(startup.folder_for_dialog(DOCUMENTS / "a"), str(HOME))
        self.assertEqual(startup.folder_for_dialog(self.dir), str(self.dir))


class LastTimeTests(StartCase):
    def test_folder_and_xml_outside_documents_do_not_wait(self) -> None:
        xml = self.xml("collection")
        app = self.app(library_dir=self.dir, source_xml=xml)
        app.host.exports = [self.xml("other")]
        self.gate(app)
        app.app.send("ready")
        self.run_until(app, lambda: app.app.library.root is not None)
        self.assertEqual(app.app.settings.output_dir, self.dir)
        self.assertEqual(app.app.library.path, xml)

    def test_a_folder_that_is_gone_gives_way_to_the_default(self) -> None:
        app = self.app(library_dir=self.dir / "gone" / "deeper").start()
        self.assertEqual(app.app.settings.output_dir, DOCUMENTS / "rekordbox-converter")

    def test_an_xml_opened_while_macos_asks_is_kept(self) -> None:
        app = self.app(source_xml=self.xml("saved", DOCUMENTS))
        mine = self.xml("mine")
        app.host.answers = [mine]
        answered = self.gate(app)
        app.app.send("ready")
        app.step()
        app.app.send("openLibrary")
        self.run_until(app, lambda: app.app.library.root is not None)
        answered.set()
        app.settle()
        self.assertEqual(app.app.library.path, mine)

    def test_an_xml_that_is_gone_is_no_reason_to_search_or_complain(self) -> None:
        for folder in (self.dir, DOCUMENTS):
            with self.subTest(folder=folder):
                app = self.app(source_xml=folder / "gone.xml")
                app.host.exports = [self.xml("other")]
                app.start()
                self.assertEqual(app.state["app"]["screen"], "empty")
                self.assertIsNone(app.dialog)
                self.assertFalse(app.app.library.searching)

    def test_the_window_place_is_stored_when_the_app_ends(self) -> None:
        app = self.app().start()
        app.app.startup.remember_frame((900, 700, 10, 20))
        self.assertEqual(load_ui_state().window, (900, 700, 10, 20))
        app.app.startup.remember_frame(None)  # full screen
        self.assertEqual(load_ui_state().window, (900, 700, 10, 20))
        self.assertEqual(self.app().app.startup.saved_frame, (900, 700, 10, 20))

    def test_a_failed_save_does_not_stop_the_app_from_ending(self) -> None:
        app = self.app().start()
        with patch("ui.prefs.save_ui_state", side_effect=OSError("read-only")):
            app.app.startup.remember_frame((900, 700, 10, 20))

    def test_waiting_statistics_are_sent(self) -> None:
        app = self.app(analytics="on")
        with patch("ui.startup.flush_pending") as flush:
            app.start()
        flush.assert_called_once_with()
        with patch("ui.startup.flush_pending") as flush:
            self.app(analytics="off").start()
        flush.assert_not_called()


class FirstSearchTests(StartCase):
    def test_a_single_xml_opens_but_is_searched_again_next_time(self) -> None:
        app = self.app()
        app.host.exports = [self.xml("rekordbox")]
        app.host.documents = False  # one in the home folder is found all the same
        app.start()
        self.assertEqual(app.app.library.path, app.host.exports[0])
        self.assertNotIn("source_xml", load_preferences())

    def test_nothing_found_is_quiet(self) -> None:
        app = self.app().start()
        self.assertEqual(app.state["app"]["screen"], "empty")
        self.assertEqual(app.app.library.message, "")
        self.assertIsNone(app.dialog)

    def test_several_are_offered_and_the_chosen_one_is_remembered(self) -> None:
        app = self.app()
        app.host.exports = [self.xml("a"), self.xml("b")]
        app.start()
        self.assertEqual(app.dialog["kind"], "chooser")
        self.assertEqual(len(app.dialog["props"]["paths"]), 2)
        app.answer("open", index=1)
        self.assertEqual(app.app.library.path, app.host.exports[1])
        self.assertEqual(load_preferences()["source_xml"], str(app.host.exports[1]))

    def test_cancelling_the_choice_leaves_the_window_empty(self) -> None:
        app = self.app()
        app.host.exports = [self.xml("a"), self.xml("b")]
        app.start()
        app.answer("cancel")
        self.assertEqual(app.state["app"]["screen"], "empty")

    def test_a_choice_that_does_not_exist_is_ignored(self) -> None:
        app = self.app()
        app.host.exports = [self.xml("a"), self.xml("b")]
        app.start()
        app.answer("open", index=7)
        self.assertFalse(app.app.library.known)

    def test_an_xml_opened_meanwhile_wins(self) -> None:
        app = self.app()
        mine = self.xml("mine")
        app.host.exports, app.host.answers = [self.xml("found")], [mine]
        answered = self.gate(app)
        app.app.send("ready")
        app.step()
        app.app.send("openLibrary")
        self.run_until(app, lambda: app.app.library.root is not None)
        answered.set()
        app.settle()
        self.assertEqual(app.app.library.path, mine)

    def test_the_choice_waits_until_the_guide_is_closed(self) -> None:
        app = self.app()
        app.host.exports = [self.xml("a"), self.xml("b")]
        answered = self.gate(app)
        app.app.send("ready")
        app.step()
        app.app.send("openGuide")
        app.step()
        answered.set()
        app.settle()
        self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["guide"])
        app.answer("ok")
        self.assertEqual(app.dialog["kind"], "chooser")


class WelcomeTests(StartCase):
    def setUp(self) -> None:
        super().setUp()
        self.asked: list[str] = []

    def first(self) -> App:
        app = self.app(first=True)
        app.host.exports = [self.xml("a"), self.xml("b")]
        for name in ("probe_documents", "find_xml", "check_for_update"):
            real = getattr(app.host, name)
            setattr(app.host, name, lambda *a, n=name, r=real: self.asked.append(n) or r(*a))
        return app.start()

    def test_only_without_a_preferences_file(self) -> None:
        self.assertTrue(Controller(FakeHost(), Loop()).prefs.first_launch)
        save_preferences(analytics="off")
        self.assertFalse(Controller(FakeHost(), Loop()).prefs.first_launch)
        self.assertIsNone(self.app().start().dialog)

    def test_everything_else_waits_until_it_is_closed(self) -> None:
        app = self.first()
        self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["welcome"])
        self.assertEqual(self.asked, [])
        self.assertFalse(self.config.exists())
        app.answer("start")
        self.assertCountEqual(self.asked, ["probe_documents", "find_xml", "check_for_update"])
        self.assertLess(self.asked.index("probe_documents"), self.asked.index("find_xml"))
        self.assertEqual(app.dialog["kind"], "chooser")

    def test_statistics_stay_off_without_the_tick(self) -> None:
        for answer in ("start", "cancel", "guide"):
            with self.subTest(answer=answer):
                app = self.first()
                app.answer("statistics", on=False)
                self.assertFalse(app.dialog["props"]["statistics"])
                app.answer(answer)
                self.assertEqual(load_preferences(), {"analytics": "off"})
                self.config.unlink()
        self.posted.assert_not_called()

    def test_closing_without_a_button_never_turns_them_on(self) -> None:
        app = self.first()
        self.assertTrue(app.dialog["props"]["statistics"])
        app.answer("cancel")
        self.assertEqual(load_preferences(), {"analytics": "off"})
        self.posted.assert_not_called()

    def test_the_tick_turns_them_on_with_either_button(self) -> None:
        for answer in ("start", "guide"):
            with self.subTest(answer=answer):
                app = self.first()
                self.assertTrue(app.dialog["props"]["statistics"])
                self.assertFalse(self.config.exists(), "stored before it was closed")
                app.answer(answer)
                self.assertEqual(load_preferences()["analytics"], "on")
                self.assertTrue(app.menu_item("Help", "Send Anonymous Usage Statistics").checked)
                self.config.unlink()

    def test_ticking_the_box_again_counts(self) -> None:
        app = self.first()
        app.answer("statistics", on=False)
        app.answer("statistics", on=True)
        app.answer("start")
        self.assertEqual(load_preferences()["analytics"], "on")

    def test_the_start_goes_on_after_the_full_guide(self) -> None:
        app = self.first()
        app.answer("guide")
        self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["guide"])
        app.answer("link", index=0)
        self.assertEqual(self.asked, [])
        app.answer("cancel")
        self.assertIn("probe_documents", self.asked)

    def test_a_choice_that_cannot_be_stored_is_said_and_the_app_starts(self) -> None:
        app = self.first()
        with patch("ui.prefs.enable_analytics", side_effect=OSError("disk full")):
            app.answer("start")
        self.assertEqual(app.dialog["title"], "Couldn’t save preferences")
        self.assertIn("disk full", app.dialog["props"]["text"])
        self.assertFalse(app.app.prefs.statistics)
        self.assertIn("probe_documents", self.asked)

    def test_closing_the_app_instead_stores_nothing(self) -> None:
        app = self.first()
        app.app.startup.remember_frame((900, 700, 10, 20))
        self.assertFalse(self.config.exists())


class GuideTests(StartCase):
    def test_opens_once_and_over_other_dialogs(self) -> None:
        app = self.app().start()
        app.app.dialogs.message("Done", "All fine.")
        app.do("openGuide")
        app.do("openGuide")
        self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["message", "guide"])

    def test_opens_only_its_own_links(self) -> None:
        app = self.app().start()
        app.do("openGuide")
        app.answer("link", index=0)
        for bad in (5, -1, "https://example.com", None):
            app.answer("link", index=bad)
        self.assertEqual(app.host.opened, [USAGE.links[0][1]])
        self.assertEqual(app.dialog["kind"], "guide")


class UpdateTests(StartCase):
    def test_at_the_start_it_speaks_only_about_a_new_version(self) -> None:
        for update in (UpdateCheckResult.up_to_date(), UpdateCheckResult.error("offline")):
            app = self.app()
            app.host.update = update
            self.assertIsNone(app.start().dialog)
        app = self.app()
        app.host.update = NEW
        app.start()
        self.assertEqual(app.dialog["kind"], "update")
        self.assertIn("99.0", app.dialog["props"]["text"])
        self.assertEqual(app.dialog["props"]["notes"], "Faster lists")

    def test_view_release_opens_the_page_and_later_does_not(self) -> None:
        app = self.app()
        app.host.update = NEW
        app.start()
        app.answer("later")
        self.assertEqual(app.host.opened, [])
        app.do("checkForUpdates")
        app.answer("view")
        self.assertEqual(app.host.opened, [NEW.release.html_url])
        self.assertIsNone(app.dialog)

    def test_asked_by_hand_it_always_answers(self) -> None:
        app = self.app().start()
        app.do("checkForUpdates")
        self.assertEqual(app.dialog["title"], "You have the newest version")
        app.answer("ok")
        app.host.update = UpdateCheckResult.error("no route")
        app.do("checkForUpdates")
        self.assertEqual(app.dialog["title"], "Could not check for updates")
        self.assertIn("no route", app.dialog["props"]["text"])

    def test_asked_while_the_first_check_runs_there_is_one_check_and_one_answer(self) -> None:
        app = self.app()
        go, checks = threading.Event(), []
        self.addCleanup(go.set)

        def check():
            checks.append(1)
            go.wait(20)
            return NEW

        app.host.check_for_update = check
        app.app.send("ready")
        app.step()
        app.app.send("checkForUpdates")
        app.app.send("checkForUpdates")
        app.step()
        go.set()
        app.settle()
        self.assertEqual(len(checks), 1)
        self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["update"])
        app.do("checkForUpdates")
        self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["update"])

    def test_a_new_version_never_covers_another_dialog(self) -> None:
        app = self.app()
        app.host.update = NEW
        app.app.dialogs.message("Cannot open XML", "It is gone.")
        app.start()
        self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["message"])
        app.answer("ok")
        self.assertEqual(app.dialog["kind"], "update")

    def test_a_new_version_is_offered_once_by_itself(self) -> None:
        app = self.app()
        app.host.update = NEW
        app.app.dialogs.message("Cannot open XML", "It is gone.")
        app.start()
        app.do("checkForUpdates")
        app.answer("later")
        app.answer("ok")
        self.assertIsNone(app.dialog)

    def test_a_new_version_waits_for_the_end_of_a_conversion(self) -> None:
        app = self.app()
        app.host.update = NEW
        with patch.object(type(app.app.conversion), "busy", True):
            app.start()
            self.assertIsNone(app.dialog)
        app.app.touch("app")
        app.settle()
        self.assertEqual(app.dialog["kind"], "update")


class ChildProcessTests(StartCase):
    """The app starts itself to look into Documents; here that really happens."""

    def test_the_app_answers_without_loading_its_window(self) -> None:
        command = documents_probe_command(self.dir)
        self.assertTrue(command[1].endswith("rb_converter_app.py"))
        done = subprocess.run(
            [command[0], "-X", "importtime", *command[1:]], capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        self.assertNotRegex(done.stderr, r"\| +(ui|tkinter|webview)\b")
        self.assertFalse(probe_path_via_child(self.dir / "gone"))

    def test_the_search_finds_what_is_there(self) -> None:
        found = self.xml("rekordbox", DOCUMENTS / "music")
        self.xml("notes", DOCUMENTS)
        self.assertEqual(find_rekordbox_xml_via_child(HOME), [found])


if __name__ == "__main__":
    unittest.main()
