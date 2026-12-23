#!/usr/bin/env python3
"""Managing the converted library, without a page."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import shutil
import threading
import unittest
import unittest.mock
from pathlib import Path

import converter_manifest as cm
import ui.manage
from cli_error import CliError
from gui_prefs import import_xml_path
from ui_lists import LIBRARY
from ui_manage import TREE, Managed, ManageCase


class OpeningTests(ManageCase):
    def test_shows_the_converted_library_with_nothing_selected(self) -> None:
        managed = self.managed()
        self.assertEqual(managed.state["app"]["screen"], "manage")
        self.assertTrue(managed.app.app.manage.active)
        self.assertEqual(
            managed.playlists(),
            [". Tour/", "  . Warm up", "  . Peak", ". Radio", ". Empty", ". Unknown"],
        )
        self.assertEqual(managed.tracks(), [])
        self.assertEqual((managed.bar["changes"], managed.bar["canSave"]), ("", False))
        self.assertEqual(managed.bar["folder"], str(self.library))
        self.assertIn("Managing converted library", managed.app.host.title)

    def test_a_library_that_cannot_be_read_says_why(self) -> None:
        for name, spoil in (
            ("Import XML", lambda: import_xml_path(self.library).unlink()),
            ("manifest", lambda: cm.manifest_path(self.library).write_text("{")),
        ):
            with self.subTest(name):
                managed = self.closed()
                spoil()
                managed.app.do("openManage")
                self.assertEqual(managed.app.dialog["title"], "Cannot open the converted library")
                self.assertIn(name, managed.app.dialog["props"]["text"])
                self.assertFalse(managed.app.app.manage.active)
                self.assertEqual(managed.state["app"]["locked"], "")
                shutil.rmtree(self.library)

    def test_not_while_something_else_is_going_on(self) -> None:
        managed = self.closed()
        app = managed.app
        with unittest.mock.patch.object(type(app.app.conversion), "busy", True):
            app.do("openManage")
        app.app.dialogs.message("Hello", "There")
        app.do("openManage")
        self.assertFalse(app.app.manage.active)
        app.answer("ok")
        app.app.settings.error = "No such folder"
        app.do("openManage")
        self.assertFalse(app.app.manage.active)

    def test_everything_is_locked_until_it_is_open(self) -> None:
        managed = self.closed()
        app = managed.app
        go = self.hold("load_import_edit_draft")
        app.app.send("openManage")
        app.app.send("openLibrary")
        app.app.send("startConvert")
        app.step()
        self.assertEqual(app.state["app"]["locked"], "loading")
        self.assertFalse(app.menu_item("File", "Open…").enabled)
        go.set()
        app.settle()
        self.assertEqual(app.state["app"], {**app.state["app"], "locked": "", "screen": "manage"})
        self.assertEqual(app.host.asked, [])

    def test_a_folder_that_changed_meanwhile_wins(self) -> None:
        managed = self.closed()
        app = managed.app
        go = self.hold("load_import_edit_draft")
        app.app.send("openManage")
        app.step()
        app.app.settings.set_output_dir(self.folder / "other")
        go.set()
        app.settle()
        self.assertFalse(app.app.manage.active)
        self.assertEqual(app.state["app"]["locked"], "")

    def test_the_library_of_the_user_cannot_change_meanwhile(self) -> None:
        managed = self.closed()
        app = managed.app
        managed.load(LIBRARY)
        managed.tick("Radio")
        self.assertTrue(app.state["convert"]["enabled"])
        app.do("openManage")
        for name in ("Open…", "Reload", "Search for Rekordbox XML…"):
            self.assertFalse(app.menu_item("File", name).enabled, name)
        self.assertTrue(app.menu_item("File", "Find").enabled)
        root = app.app.library.root
        app.do("openLibrary")
        app.do("reloadLibrary")
        app.do("startConvert")
        app.do("changeOutput")
        app.do("openManage")
        self.assertIs(app.app.library.root, root)
        self.assertEqual((app.host.asked, app.app.conversion.busy), ([], False))
        self.assertIsNone(app.dialog, "nothing was converted")


class SelectingTests(ManageCase):
    def buttons(self, managed: Managed) -> list[bool]:
        return [managed.bar[k] for k in ("canRemovePlaylist", "canRemoveTracks", "canTrash")]

    def test_an_opened_playlist_has_no_track_selected(self) -> None:
        managed = self.managed()
        self.assertEqual(self.buttons(managed), [False, False, False])
        managed.open("Radio")
        self.assertEqual(managed.tracks(), ["Radio", "  . Cinder", "  . Amber"])
        self.assertEqual(self.buttons(managed), [True, False, False])
        managed.pick("Radio", 1)
        self.assertEqual(self.buttons(managed), [True, True, True])
        self.assertEqual(managed.bar["selected"], "1 track selected")

    def test_unknown_tracks_can_only_go_to_the_trash(self) -> None:
        managed = self.managed()
        managed.open("Unknown")
        managed.pick("Unknown", 1)
        self.assertEqual(self.buttons(managed), [False, False, True])
        managed.app.do("removePlaylists")
        managed.app.do("removeTracks")
        self.assertFalse(managed.app.app.manage.dirty)
        managed.app.do("trashTracks")
        self.assertEqual(managed.tracks(), ["Unknown", "  . Loose [To Trash on save]"])

    def test_the_same_track_twice_is_two_rows(self) -> None:
        managed = self.managed()
        managed.open("Warm up")
        managed.pick("Warm up", 3)
        self.assertEqual(managed.tracks(), ["Warm up", "  . Ember", "  . Drift", "  x Ember"])
        managed.pick("Warm up", 1)
        self.assertEqual(managed.bar["selected"], "1 track selected, in 2 places")
        managed.pick("Warm up", 1)
        managed.app.do("removeTracks")
        self.assertEqual(
            managed.tracks(), ["Warm up", "  . Ember", "  . Drift", "  . Ember [Removed on save]"]
        )

    def test_rows_hidden_by_a_search_are_left_alone(self) -> None:
        managed = self.managed()
        managed.open("Radio")
        managed.pick("Radio", 1, 2)
        managed.app.do("searchTracks", query="amber")
        self.assertEqual(managed.bar["selected"], "1 track selected")
        managed.app.do("trashTracks")
        managed.app.do("searchTracks", query="")
        self.assertEqual(managed.tracks(), ["Radio", "  x Cinder", "  . Amber [To Trash on save]"])
        managed.app.do("searchTracks", query="amber")
        self.assertEqual(self.buttons(managed), [True, False, False])

    def test_playlists_hidden_by_a_search_are_left_alone(self) -> None:
        managed = self.managed()
        managed.open("Radio", "Peak")
        self.assertEqual(managed.bar["removePlaylist"], "Remove 2 playlists…")
        managed.app.do("searchPlaylists", query="radio")
        self.assertEqual(managed.bar["removePlaylist"], "Remove this playlist…")
        managed.app.do("removePlaylists")
        managed.app.do("searchPlaylists", query="zzz")
        self.assertFalse(managed.bar["canRemovePlaylist"])
        managed.app.do("searchPlaylists", query="")
        self.assertIn("  x Peak", managed.playlists())
        self.assertIn("x Radio [Removed on save, 1 file to the Trash]", managed.playlists())

    def test_a_playlist_that_is_closed_forgets_what_was_selected(self) -> None:
        managed = self.managed()
        managed.open("Radio")
        managed.pick("Radio", 1)
        managed.open("Peak")
        self.assertEqual(self.buttons(managed), [True, False, False])
        managed.open("Radio")
        self.assertEqual(managed.tracks(), ["Radio", "  . Cinder", "  . Amber"])

    def test_struck_rows_cannot_be_selected(self) -> None:
        managed = self.managed()
        managed.open("Radio")
        managed.pick("Radio", 1)
        managed.app.do("removeTracks")
        managed.pick("Radio", 1)
        self.assertEqual(managed.state["trackTicks"], {})
        group = managed.group("Radio")
        managed.app.do("tickTrack", id=group)
        self.assertEqual(managed.tracks(), ["Radio", "  . Cinder [Removed on save]", "  x Amber"])
        self.assertEqual(managed.state["groupTicks"], {group: "on"}, "all that can be")
        managed.app.do("tickTrack", id=group)
        managed.app.do("tickAllTracks")
        self.assertEqual(len(managed.state["trackTicks"]), 1)
        managed.app.do("tickTrack", id=managed.row("Radio", 1), through=True)
        self.assertNotIn(managed.row("Radio", 1), managed.state["trackTicks"])

    def test_a_right_click_selects_that_row_alone(self) -> None:
        managed = self.managed()
        managed.open("Radio", "Peak")
        managed.pick("Radio", 1, 2)
        managed.app.do("pickTrack", id=managed.row("Peak", 1))
        self.assertEqual(list(managed.state["trackTicks"]), [managed.row("Peak", 1)])

    def test_show_in_finder(self) -> None:
        managed = self.managed()
        managed.open("Radio")
        managed.app.do("revealTrack", id=managed.row("Radio", 1))
        managed.app.do("revealTrack", id="1.2.3")
        self.assertEqual(managed.app.host.revealed, [self.library / "WAV" / "Cinder.wav"])

    def test_a_missing_file_is_marked(self) -> None:
        converted = self.managed()
        self.assertTrue(converted.app.app.manage.active)
        converted.app.do("leaveManage")
        (self.library / "WAV" / "Cinder.wav").unlink()
        converted.app.do("openManage")
        converted.open("Radio")
        row = converted.state["trackRows"][converted.row("Radio", 1)]
        self.assertEqual((row["missing"], row["note"]), (True, "File not found"))
        other = converted.state["trackRows"][converted.row("Radio", 2)]
        self.assertEqual((other["missing"], other["note"]), (False, ""))


class ChangingTests(ManageCase):
    def test_nothing_is_asked_and_nothing_changes_on_disk(self) -> None:
        managed = self.managed()
        before = managed.disk.everything()
        managed.open("Radio")
        managed.pick("Radio", 1, 2)
        managed.app.do("trashTracks")
        self.assertIsNone(managed.app.dialog)
        self.assertEqual(managed.bar["changes"], "2 changes waiting")
        self.assertEqual(managed.disk.everything(), before)
        self.assertIn("x Radio", managed.playlists(), "it stays open")

    def test_removed_playlists_stay_in_the_list(self) -> None:
        managed = self.managed()
        managed.open("Warm up", "Radio")
        self.assertEqual(managed.bar["removePlaylist"], "Remove 2 playlists…")
        managed.app.do("removePlaylists")
        self.assertIn("  x Warm up [Removed on save, 1 file to the Trash]", managed.playlists())
        self.assertEqual(managed.tracks()[1], "  . Ember [Removed on save, no Undo]")
        self.assertEqual(managed.bar["changes"], "2 changes waiting")
        self.assertFalse(managed.bar["canRemovePlaylist"])
        managed.undo(managed.playlist("Warm up"))
        self.assertIn("  x Warm up", managed.playlists())
        self.assertIn("x Radio [Removed on save, 1 file to the Trash]", managed.playlists())
        managed.app.do("removePlaylists", id=managed.playlist("Peak"))
        self.assertIn("  . Peak [Removed on save, 1 file to the Trash]", managed.playlists())
        self.assertNotIn("Warm up [", " ".join(managed.playlists()))

    def test_undo_until_nothing_is_left(self) -> None:
        managed = self.managed()
        managed.open("Peak")
        managed.pick("Peak", 1)
        managed.app.do("removeTracks")
        managed.app.do("removePlaylists", id=managed.playlist("Radio"))
        managed.undo(managed.row("Peak", 1))
        self.assertTrue(managed.app.app.manage.dirty)
        managed.undo(managed.playlist("Radio"))
        self.assertFalse(managed.app.app.manage.dirty)
        self.assertEqual((managed.bar["changes"], managed.bar["canSave"]), ("", False))
        managed.app.do("saveManage")
        self.assertIsNone(managed.app.dialog)
        managed.app.do("leaveManage")
        self.assertFalse(managed.app.app.manage.active, "without a question")

    def test_a_click_that_is_too_late_changes_nothing(self) -> None:
        managed = self.managed()
        managed.open("Radio")
        managed.pick("Radio", 1)
        managed.app.do("removeTracks")
        undo = managed.state["marks"][managed.row("Radio", 1)]["undo"]
        managed.app.do("saveManage")  # the question is open
        for name, payload in (
            ("undoChange", {"id": undo}), ("removePlaylists", {}), ("trashTracks", {}),
            ("leaveManage", {}), ("saveManage", {}),
        ):
            managed.app.do(name, **payload)
        self.assertEqual(managed.bar["changes"], "1 change waiting")
        self.assertEqual(len(managed.state["dialogs"]), 1)
        managed.app.answer("cancel")
        managed.app.do("removePlaylists", id="nothing")
        managed.app.do("undoChange", id="nothing")
        self.assertEqual(managed.bar["changes"], "1 change waiting")
        managed.app.do("leaveManage")
        managed.app.answer("yes")
        for name in ("removeTracks", "trashTracks", "removePlaylists", "saveManage", "leaveManage"):
            managed.app.do(name)
        self.assertFalse(managed.app.app.manage.dirty)


class LeavingTests(ManageCase):
    def test_back_to_the_window_as_it_was(self) -> None:
        managed = self.closed()
        app = managed.app
        managed.load(LIBRARY)
        managed.tick("Radio")
        managed.tick_track("Radio", "Drift")
        app.do("searchPlaylists", query="ra")
        app.do("sortTracks", column="rating")
        before = {k: app.state[k] for k in ("playlists", "tracks", "playlistTicks", "trackTicks", "groups")}
        before = {k: dict(v) for k, v in before.items()}
        ticked = managed.ticked()
        app.do("openManage")
        self.assertEqual(app.state["playlists"]["query"], "")
        managed.open("Peak")
        app.do("sortTracks", column="track")
        app.do("searchTracks", query="zzz")
        app.do("leaveManage")
        self.assertIsNone(app.dialog)
        self.assertEqual({k: app.state[k] for k in before}, before)
        self.assertEqual(managed.ticked(), ticked)
        self.assertEqual(app.state["app"]["screen"], "main")
        self.assertEqual((app.state["manage"], app.state["marks"]), (None, {}))
        self.assertNotIn("Managing", app.host.title)
        self.assertEqual(app.app.prefs.layout.sort_column, "rating", "sorting here is not stored")
        self.assertTrue(app.menu_item("File", "Open…").enabled)

    def test_changes_are_only_discarded_when_the_user_says_so(self) -> None:
        managed = self.managed()
        before = managed.disk.everything()
        managed.app.do("removePlaylists", id=managed.playlist("Radio"))
        for answer in ("cancel", "no"):
            managed.app.do("leaveManage")
            self.assertEqual(managed.app.dialog["title"], "Discard changes?")
            managed.app.answer(answer)
            self.assertTrue(managed.app.app.manage.dirty)
        managed.app.do("leaveManage")
        managed.app.answer("yes")
        self.assertFalse(managed.app.app.manage.active or managed.app.app.manage.dirty)
        self.assertEqual(managed.disk.everything(), before)
        managed.app.do("openManage")
        self.assertEqual(managed.state["marks"], {}, "it starts afresh")


class SavingTests(ManageCase):
    def test_the_question_says_what_will_happen(self) -> None:
        managed = self.managed()
        managed.open("Peak")
        managed.pick("Peak", 1)
        managed.app.do("trashTracks")
        managed.app.do("removePlaylists", id=managed.playlist("Radio"))
        managed.app.do("saveManage")
        dialog = managed.app.dialog
        self.assertEqual((dialog["kind"], dialog["title"]), ("confirmSave", "Move 2 converted files to the Trash?"))
        self.assertEqual(
            [(r["track"].removeprefix("Ada - "), r["change"], r["playlist"]) for r in dialog["props"]["rows"]],
            [
                ("Whole playlist", "Remove playlist", "Radio"),
                ("Ember", "Move to Trash", "Tour / Warm up"),
                ("Ember", "Move to Trash", "Tour / Warm up"),
                ("Ember", "Move to Trash", "Tour / Peak"),
                ("Cinder", "Remove from playlist", "Radio"),
                ("Amber", "Move to Trash", "Radio"),
            ],
        )
        self.assertEqual((dialog["props"]["yes"], dialog["props"]["danger"]), ("Save and move to Trash", True))
        before = managed.disk.everything()
        managed.app.answer("cancel")
        self.assertEqual(managed.disk.everything(), before)
        self.assertEqual(managed.bar["changes"], "2 changes waiting")

    def test_saving_does_what_was_said(self) -> None:
        managed = self.closed()
        managed.load(LIBRARY)
        managed.app.do("openManage")
        managed.open("Warm up")
        managed.pick("Warm up", 3)
        managed.app.do("removeTracks")
        managed.app.do("removePlaylists", id=managed.playlist("Radio"))
        with unittest.mock.patch.object(managed.app.app.settings, "recheck") as recheck:
            managed.save()
        self.assertEqual(managed.disk.playlists(), {"Warm up": ["1", "2"], "Peak": ["1", "3"], "Empty": []})
        self.assertEqual(managed.disk.files(), ["Cinder", "Drift", "Ember", "Loose"])
        self.assertEqual(managed.disk.owned(), ["Cinder", "Drift", "Ember", "Loose"])
        self.assertEqual(managed.state["app"]["screen"], "main")
        self.assertEqual(managed.state["app"]["locked"], "")
        self.assertEqual(managed.state["notice"]["text"], "Saved")
        self.assertIsNone(managed.app.dialog)
        recheck.assert_called_once()

    def test_without_files_nothing_is_said_about_moving_them(self) -> None:
        managed = self.managed()
        managed.open("Radio")
        managed.pick("Radio", 2)
        managed.app.do("removeTracks")
        managed.app.do("saveManage")
        dialog = managed.app.dialog
        self.assertEqual(dialog["title"], "Save changes to the converted library?")
        self.assertEqual((dialog["props"]["yes"], dialog["props"]["danger"]), ("Save changes", False))
        managed.app.answer("save")
        self.assertIn("Amber", managed.disk.files())
        managed.app.do("openManage")
        managed.open("Unknown")
        self.assertEqual(managed.tracks(), ["Unknown", "  . Amber", "  . Loose"], "in no playlist now")

    def test_an_empty_playlist_is_in_the_question_too(self) -> None:
        managed = self.managed()
        managed.app.do("removePlaylists", id=managed.playlist("Empty"))
        managed.app.do("saveManage")
        self.assertEqual([r["playlist"] for r in managed.app.dialog["props"]["rows"]], ["Empty"])

    def test_a_file_that_is_gone_since_is_not_counted(self) -> None:
        managed = self.managed()
        managed.app.do("removePlaylists", id=managed.playlist("Radio"))
        (self.library / "WAV" / "Amber.wav").unlink()
        managed.app.do("saveManage")
        self.assertEqual(managed.app.dialog["title"], "Save changes to the converted library?")

    def test_lines_without_a_track_have_to_go_first(self) -> None:
        managed = self.managed(tree=[*TREE, ("Old", [1, 99])])
        managed.app.do("removePlaylists", id=managed.playlist("Radio"))
        managed.app.do("saveManage")
        self.assertIn("(missing track)", managed.app.dialog["props"]["text"])
        self.assertIn("Old", managed.app.dialog["props"]["text"])
        managed.app.answer("ok")
        managed.open("Old")
        managed.pick("Old", 2)
        self.assertFalse(managed.bar["canTrash"])
        managed.app.do("removeTracks")
        managed.save()
        self.assertEqual(managed.disk.playlists()["Old"], ["1"])

    def test_everything_is_locked_while_saving(self) -> None:
        managed = self.managed()
        app = managed.app
        go, ready = threading.Event(), threading.Event()

        def slowly(folder: Path) -> None:
            ready.set()
            go.wait(20)
            shutil.rmtree(folder)

        self.trash_with(slowly)
        managed.open("Radio")
        app.do("removePlaylists", id=managed.playlist("Radio"))
        app.do("saveManage")
        app.app.send("dialogAnswer", {"id": app.dialog["id"], "answer": "save"})
        app.step()
        ready.wait(20)
        self.assertEqual((managed.bar["changes"], app.state["app"]["locked"]), ("Saving…", "saving"))
        marks = dict(app.state["marks"])
        for name in ("leaveManage", "saveManage", "openManage", "openLibrary", "trashTracks"):
            app.app.send(name)
        app.app.send("undoChange", {"id": marks[managed.playlist("Radio")]["undo"]})
        app.step()
        self.assertEqual((app.state["marks"], app.state["dialogs"]), (marks, []))
        self.assertFalse(app.app.may_close())
        app.step()
        self.assertEqual(app.state["dialogs"], [], "no question that could cut it short")
        self.assertFalse(app.host.closed)
        self.assertIn("Closing", app.state["notice"]["text"])
        go.set()
        app.settle()
        self.assertTrue(app.host.closed)
        self.assertNotIn("Radio", managed.disk.playlists())


class ClosingTests(ManageCase):
    def test_a_question_that_was_open_before_cannot_cut_a_save_short(self) -> None:
        """Cmd-Q, then Save in the dialog below, then "Discard and close"."""
        managed = self.managed()
        app = managed.app
        seen: list[bool] = []

        def move(folder: Path) -> None:
            app.app.send("dialogAnswer", {"id": close, "answer": "yes"})
            app.step()
            seen.append(app.host.closed)
            shutil.rmtree(folder)

        self.trash_with(move)
        app.do("removePlaylists", id=managed.playlist("Radio"))
        app.do("saveManage")
        save = app.dialog["id"]
        app.app.may_close()
        app.settle()
        close = app.dialog["id"]
        # The page would not let anyone; but even so.
        with unittest.mock.patch.object(app.app, "work", lambda job, done, _failed=None: done(job())):
            app.do("dialogAnswer", id=save, answer="save")
        self.assertEqual((seen, app.host.closed), ([False], True))

    def test_closing_while_the_question_is_prepared_asks(self) -> None:
        managed = self.managed()
        app = managed.app
        app.do("removePlaylists", id=managed.playlist("Radio"))
        go = self.hold("applied")
        app.app.send("saveManage")
        app.step()
        self.assertFalse(app.app.may_close())
        app.step()
        go.set()
        app.settle()
        self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["close"])
        app.answer("no")
        self.assertEqual(managed.bar["changes"], "1 change waiting")
        self.assertFalse(app.host.closed)

    def test_a_failed_save_does_not_close(self) -> None:
        managed = self.managed()
        app = managed.app
        app.do("removePlaylists", id=managed.playlist("Radio"))
        app.do("saveManage")

        def fail(_folder: Path) -> None:
            app.app.may_close()
            app.app.loop.run_pending()
            raise CliError("no Trash here")

        self.trash_with(fail)
        with unittest.mock.patch.object(app.app, "work", lambda job, done, _failed=None: done(job())):
            app.answer("save")
        self.assertEqual(app.dialog["title"], "Save failed")
        self.assertFalse(app.host.closed)
        app.answer("ok")
        self.trash_with(shutil.rmtree)
        managed.save()
        self.assertFalse(app.host.closed, "that wish is over")


class FailedSaveTests(ManageCase):
    def ready(self) -> Managed:
        managed = self.managed()
        managed.open("Radio")
        managed.pick("Radio", 2)
        managed.app.do("trashTracks")
        managed.app.do("removePlaylists", id=managed.playlist("Peak"))
        return managed

    def test_everything_stays_and_a_second_try_works(self) -> None:
        managed = self.ready()
        before, marks = managed.disk.everything(), dict(managed.state["marks"])

        def fail(_folder: Path) -> None:
            raise CliError("Trash failed: it is full")

        self.trash_with(fail)
        managed.save()
        self.assertEqual(managed.app.dialog["title"], "Save failed")
        self.assertIn("Trash failed: it is full", managed.app.dialog["props"]["text"])
        self.assertIn("still here", managed.app.dialog["props"]["text"])
        managed.app.answer("ok")
        self.assertEqual(managed.disk.everything(), before)
        self.assertEqual((managed.state["marks"], managed.state["app"]["locked"]), (marks, ""))
        self.assertTrue(managed.app.app.manage.dirty)

        managed.undo(managed.playlist("Peak"))
        self.trash_with(shutil.rmtree)
        managed.save()
        self.assertIsNone(managed.app.dialog)
        self.assertEqual(managed.disk.playlists()["Radio"], ["3"])
        self.assertEqual(managed.disk.playlists()["Peak"], ["1", "3"])
        self.assertEqual(managed.disk.files(), ["Cinder", "Drift", "Ember", "Loose"])

    def test_an_outside_change_is_noticed_every_time(self) -> None:
        managed = self.ready()
        xml = import_xml_path(self.library)
        xml.write_text(xml.read_text("utf-8") + "\n", "utf-8")
        before = managed.disk.everything()
        managed.undo(managed.playlist("Peak"))  # must not read the file again
        for _try in range(2):
            managed.save()
            self.assertIn("changed on disk", managed.app.dialog["props"]["text"])
            self.assertIn("Choose Cancel", managed.app.dialog["props"]["text"])
            managed.app.answer("ok")
            self.assertEqual(managed.disk.everything(), before)
        managed.app.do("leaveManage")
        managed.app.answer("yes")
        managed.app.do("openManage")
        managed.app.do("removePlaylists", id=managed.playlist("Radio"))
        managed.save()
        self.assertNotIn("Radio", managed.disk.playlists())

    def test_an_outside_change_after_a_failed_save_is_noticed(self) -> None:
        managed = self.ready()

        def fail(_folder: Path) -> None:
            raise CliError("no")

        self.trash_with(fail)
        managed.save()
        managed.app.answer("ok")
        manifest = cm.manifest_path(self.library)
        manifest.write_text(manifest.read_text("utf-8") + " \n", "utf-8")
        self.trash_with(shutil.rmtree)
        managed.save()
        self.assertIn("changed on disk", managed.app.dialog["props"]["text"])

    def test_files_that_are_gone_all_the_same_are_shown_as_missing(self) -> None:
        """The Trash took them but reported an error, so they are not put back."""
        managed = self.ready()

        def took(folder: Path) -> None:
            shutil.rmtree(folder)
            raise CliError("timed out")

        self.trash_with(took)
        managed.save()
        self.assertIn("could not be proven", managed.app.dialog["props"]["text"])
        managed.app.answer("ok")
        row = managed.row("Radio", 2)
        self.assertEqual(managed.state["marks"][row]["text"], "Removed on save")
        self.assertEqual(managed.state["trackRows"][row]["note"], "File not found")
        managed.app.do("saveManage")
        self.assertEqual(managed.app.dialog["title"], "Save changes to the converted library?")
        managed.app.answer("save")
        self.assertIsNone(managed.app.dialog)
        self.assertEqual(managed.disk.owned(), ["Cinder", "Drift", "Ember", "Loose"])

    def test_a_fault_of_the_app_never_leaves_it_locked(self) -> None:
        managed = self.ready()
        with unittest.mock.patch.object(ui.manage, "save_import_edit_draft", side_effect=RuntimeError("bug")):
            managed.save()
        self.assertIn("bug", managed.app.dialog["props"]["text"])
        managed.app.answer("ok")
        self.assertEqual(managed.state["app"]["locked"], "")
        self.assertFalse(managed.app.app.manage.saving)
        with unittest.mock.patch.object(ui.manage, "applied", side_effect=CliError("odd")):
            managed.app.do("saveManage")
        self.assertIn("odd", managed.app.dialog["props"]["text"])
        managed.app.answer("ok")
        managed.save()
        self.assertEqual(managed.state["notice"]["text"], "Saved")

    def test_the_folder_is_looked_at_again_after_giving_up(self) -> None:
        managed = self.ready()
        with unittest.mock.patch.object(ui.manage, "save_import_edit_draft", side_effect=OSError("full")):
            managed.save()
        self.assertIn("Save failed: full", managed.app.dialog["props"]["text"])
        managed.app.answer("ok")
        managed.app.do("leaveManage")
        with unittest.mock.patch.object(managed.app.app.settings, "recheck") as recheck:
            managed.app.answer("yes")
        recheck.assert_called_once()


if __name__ == "__main__":
    unittest.main()
