#!/usr/bin/env python3
"""From the click on Convert to the report, with real files."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import contextlib
import io
import json
import shutil
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from ui_convert import DemoCase, Gate, demo_selection, make_tone, tick, until
import analytics
import converter_manifest
import rb_playlist_to_wav as cli
from ui_app import App
from gui_prefs import load_preferences, save_preferences
from library_lock import library_lock
from rekordbox_xml import load_dj_playlists
import ui.conversion

RADIO = ("", "Radio show")  # tracks 1, 5 and 6
EARLY = ("Summer tour / Warm up", "Early doors")  # 1, 2, 3
PEAK = ("Summer tour", "Peak time")  # 2, 6, 7 (missing), 1
MISSING = "Osk - Gone Missing"


class WholeRunTests(DemoCase):
    def test_every_track_is_converted_and_reported(self) -> None:
        self.app.do("startConvert")
        preview = self.app.dialog
        assert preview is not None
        self.assertEqual((preview["kind"], preview["title"]), ("preview", "Check before converting"))
        self.assertEqual(preview["props"]["button"], "Convert 6 tracks")
        self.assertFalse(self.output.exists(), "nothing is written before the yes")
        self.app.answer("convert")
        report = self.app.dialog
        assert report is not None
        self.assertEqual((report["kind"], report["title"]), ("done", "6 of 7 tracks converted"))
        self.assertEqual(len(self.results()), 6)
        self.assertTrue((self.output / "rekordbox-import.xml").is_file())
        self.assertFalse(self.app.app.conversion.busy)
        self.assertIsNone(self.app.state["run"])

    def test_same_files_as_the_command_line(self) -> None:
        self.convert()
        other = self.folder / "cli"
        for folder, name in self.everything:
            label = f"{folder} / {name}" if folder else name
            quiet = io.StringIO()
            with contextlib.redirect_stdout(quiet), contextlib.redirect_stderr(quiet):
                cli.main(["--xml", str(self.xml), "--playlist", label, "--wav-dir", str(other)])
        theirs = sorted((other / "WAV").glob("*.wav"))
        self.assertEqual([p.name for p in self.results()], [p.name for p in theirs])
        for mine, their in zip(self.results(), theirs):
            self.assertEqual(mine.read_bytes(), their.read_bytes(), mine.name)

        def import_xml(folder: Path) -> tuple[list, list]:
            root = load_dj_playlists(folder / "rekordbox-import.xml")
            tracks = {}
            for el in root.iterfind("COLLECTION/TRACK"):
                details = dict(el.attrib)
                details["Location"] = details["Location"].rsplit("/", 1)[1]
                details.pop("DateAdded", None)
                tracks[details.pop("TrackID")] = details
            playlists = [
                (node.get("Name"), [tracks[t.get("Key")] for t in node.iterfind("TRACK")])
                for node in root.iter("NODE") if node.get("Type") == "1"
            ]
            return (
                sorted(tracks.values(), key=lambda d: d["Location"]),
                sorted(playlists, key=lambda p: p[0]),
            )

        self.assertEqual(import_xml(self.output), import_xml(other))
        self.assertEqual(len(import_xml(self.output)[1]), len(self.everything))

    def test_the_chosen_format_and_limits_are_used_and_stored(self) -> None:
        self.app.do("setFormat", value="aiff")
        self.app.do("setBitDepth", value="16")
        self.app.do("setSampleRate", value="44100")
        self.app.do("startConvert")
        rows = {row["track"]: row for row in self.app.dialog["props"]["rows"]}
        second = rows["Demo Artist - Second Wind"]
        self.assertEqual(second["result"], "AIFF · 16-bit · 44.1 kHz")
        self.assertEqual(second["note"], "Reduced from 24-bit · 48 kHz")
        self.assertEqual(rows["Demo Artist - First Light"]["note"], "")
        self.app.answer("convert")
        self.assertEqual(len(self.results("AIFF")), 6)
        saved = load_preferences()
        self.assertEqual(saved["library_dir"], str(self.output))
        self.assertEqual(saved["output_format"], "aiff")
        self.assertIn("[AIFF]", self.app.dialog["props"]["importStep"])

    def test_it_converts_when_the_preferences_cannot_be_saved(self) -> None:
        tick(self.app, {RADIO: ("1",)})
        with patch("ui.prefs.save_preferences", side_effect=OSError("read-only")):
            self.app.do("startConvert")
            self.app.answer("convert")
        self.assertEqual(self.app.state["notice"]["text"], "Couldn’t save preferences")
        self.assertEqual(len(self.results()), 1)

    def test_what_the_preview_showed_is_what_gets_written(self) -> None:
        """The files are looked at once, with the library that is open."""
        with (
            patch.object(ui.conversion, "prepare_batch", wraps=ui.conversion.prepare_batch) as prepare,
            patch.object(ui.conversion, "execute_prepared", wraps=ui.conversion.execute_prepared) as write,
        ):
            self.app.do("startConvert")
            run = self.app.app.conversion._run
            assert run is not None
            shown = run.prepared
            write.assert_not_called()
            self.app.answer("convert")
        prepare.assert_called_once()
        self.assertIs(prepare.call_args.kwargs["source_root"], self.app.app.library.root)
        write.assert_called_once()
        self.assertIs(write.call_args.args[0], shown)

    def test_only_ticked_tracks_are_converted(self) -> None:
        tick(self.app, {RADIO: ("1",)})
        self.convert()
        self.assertEqual(self.app.dialog["title"], "1 track converted")
        self.assertTrue(self.app.dialog["props"]["good"])
        self.assertEqual(len(self.results()), 1)

    def test_a_second_run_writes_no_audio_and_says_so(self) -> None:
        tick(self.app, {RADIO: ("1", "5")})
        self.convert()
        self.app.answer("done")
        before = [(p, p.stat().st_mtime_ns) for p in self.results()]
        self.app.do("startConvert")
        props = self.app.dialog["props"]
        self.assertTrue(props["summary"].startswith("Nothing to convert, 2 already converted"))
        self.assertEqual(props["button"], "Update import file")
        self.assertIn("No audio is written", props["hint"])
        self.app.answer("convert")
        self.assertEqual(self.app.dialog["title"], "Everything was converted already")
        self.assertEqual(self.statuses(RADIO)[:2], ["same", "same"])
        self.assertEqual([(p, p.stat().st_mtime_ns) for p in self.results()], before)

    def test_after_a_run_the_library_can_be_managed(self) -> None:
        self.assertFalse(self.app.state["convert"]["canManage"])
        self.convert()
        self.assertTrue(self.app.state["convert"]["canManage"])
        self.assertTrue(self.app.state["convert"]["canReveal"])

    def test_a_late_click_on_convert_does_nothing(self) -> None:
        tick(self.app, "Tick at least one playlist.")
        self.app.do("startConvert")
        self.assertIsNone(self.app.dialog)
        self.assertFalse(self.app.app.conversion.busy)

    def test_a_second_click_does_not_start_a_second_run(self) -> None:
        self.app.app.send("startConvert")
        self.app.app.send("startConvert")
        self.app.settle()
        self.assertEqual(len(self.app.state["dialogs"]), 1)


class DriveTests(DemoCase):
    """The music is on a drive that was not connected when the library opened."""

    def missing(self) -> int:
        return self.app.state["tracks"]["missing"]

    def setUp(self) -> None:
        super().setUp()
        self.away = self.music.rename(self.folder / "away")
        self.app.do("lookAgain")
        self.assertGreater(self.missing(), 1)

    def test_the_lists_agree_with_the_preview(self) -> None:
        self.away.rename(self.music)
        self.app.do("startConvert")
        self.assertEqual(self.app.dialog["kind"], "preview")
        self.assertEqual(self.missing(), 1)  # the demo has one that is nowhere

    def test_and_with_what_was_converted(self) -> None:
        self.away.rename(self.music)
        self.app.do("startConvert")
        self.music.rename(self.away)
        self.app.do("lookAgain")
        self.away.rename(self.music)
        self.app.answer("convert")
        self.assertEqual(self.app.dialog["kind"], "done")
        self.assertEqual(self.missing(), 1)


class PreviewTests(DemoCase):
    def test_problems_come_first(self) -> None:
        self.app.do("startConvert")
        props = self.app.dialog["props"]
        first = props["rows"][0]
        self.assertEqual(
            (first["track"], first["action"], first["reason"], first["problem"]),
            (MISSING, "Missing", "Source file not found", True),
        )
        self.assertEqual(
            [(f["id"], f["count"]) for f in props["filters"]],
            [("all", 7), ("write", 6), ("attention", 1)],
        )
        self.assertTrue(props["summary"].startswith("6 files to convert, 1 missing. About "))
        self.assertEqual(
            props["hint"],
            "The missing track is left out. Everything else converts, "
            "and your originals are not touched.",
        )

    def test_back_leaves_no_trace(self) -> None:
        for answer in ("back", "cancel"):
            self.app.do("startConvert")
            self.assertEqual(self.app.state["app"]["locked"], "converting")
            self.app.answer(answer)
            self.assertIsNone(self.app.dialog)
            self.assertEqual(self.app.state["app"]["locked"], "")
            self.assertIsNone(self.app.state["run"])
            self.assertTrue(self.app.state["convert"]["enabled"])
        self.assertFalse(self.output.exists())

    def test_back_does_not_store_the_output_folder(self) -> None:
        # It may be there only because the saved one is on a drive that is not connected.
        self.app.app.prefs.save(library_dir=Path("/Volumes/USB/library"))
        self.app.do("startConvert")
        self.app.answer("back")
        self.assertEqual(load_preferences()["library_dir"], "/Volumes/USB/library")
        self.convert()
        self.assertEqual(load_preferences()["library_dir"], str(self.output))

    def test_a_stand_in_folder_becomes_the_users_once_they_convert(self) -> None:
        shown = Path.home() / "Documents" / "rekordbox-converter"
        shown.parent.mkdir(exist_ok=True)
        self.addCleanup(shutil.rmtree, shown, ignore_errors=True)
        save_preferences(library_dir=self.folder / "USB" / "library")
        self.app = App().start()
        self.app.app.library.load(self.xml)
        self.app.settle()
        self.app.do("tickAllPlaylists")
        self.assertEqual(self.app.app.settings.output_dir, shown)
        self.app.do("startConvert")
        self.app.answer("back")
        self.assertEqual(load_preferences()["library_dir"], str(self.folder / "USB" / "library"))
        self.assertIn("USB", self.app.state["convert"].get("outputNote", ""))
        self.convert()
        self.assertEqual(self.app.dialog["kind"], "done")
        self.assertEqual(load_preferences()["library_dir"], str(shown))
        self.assertEqual(self.app.state["convert"]["outputNote"], "")

    def test_convert_waits_behind_a_dialog(self) -> None:
        self.app.app.dialogs.message("A choice", "that would change the library")
        self.app.settle()
        self.app.do("startConvert")
        self.assertFalse(self.app.app.conversion.busy)

    def test_a_full_disk_stops_convert(self) -> None:
        self.app.do("startConvert")
        with patch("convert.preview.shutil.disk_usage") as usage:
            usage.return_value.free = 10
            self.app.answer("convert")
        self.assertEqual(self.app.dialog["kind"], "preview")
        self.assertIn("space", self.app.dialog["props"]["block"])
        self.assertFalse(self.output.exists())
        with patch("convert.preview.shutil.disk_usage") as usage:
            usage.return_value.free = 10
            self.app.answer("back")
            self.app.do("startConvert")
        self.assertIn("space", self.app.dialog["props"]["block"])


class ConflictTests(DemoCase):
    """Two converted files were changed outside the app."""

    def setUp(self) -> None:
        super().setUp()
        tick(self.app, {RADIO: ("1", "5", "6")})
        self.convert()
        self.app.answer("done")
        self.changed = self.results()[:2]
        for path in self.changed:
            make_tone(path, freq=880)
        self.mine = [path.read_bytes() for path in self.changed]
        self.app.do("startConvert")

    @property
    def props(self) -> dict:
        return self.app.dialog["props"]

    @property
    def choices(self) -> list[str]:
        return [row["choice"] for row in self.props["rows"]]

    def test_nothing_goes_on_without_a_choice(self) -> None:
        self.assertEqual(self.choices, ["ask", "ask", ""])
        self.assertTrue(self.props["block"])
        self.app.answer("convert")
        self.assertEqual(self.app.dialog["kind"], "preview")
        self.assertEqual([p.read_bytes() for p in self.changed], self.mine)

    def test_a_choice_for_each(self) -> None:
        first, second, untouched = (row["id"] for row in self.props["rows"])
        self.app.answer("keep", rows=[first, untouched])
        self.assertEqual(self.choices, ["keep", "ask", ""])
        self.assertTrue(self.props["block"])
        self.app.answer("overwrite", rows=[second])
        self.assertEqual(self.choices, ["keep", "overwrite", ""])
        self.assertEqual([row["id"] for row in self.props["rows"]], [first, second, untouched])
        self.assertEqual(self.props["block"], "")
        self.assertIn("1 changed file will be replaced.", self.props["hint"])
        self.assertIn("1 file to convert", self.props["summary"])
        self.app.answer("convert")
        self.assertEqual(self.changed[0].read_bytes(), self.mine[0])
        self.assertNotEqual(self.changed[1].read_bytes(), self.mine[1])

    def test_keep_all_and_changing_the_mind(self) -> None:
        self.app.answer("overwrite")
        self.assertEqual(self.choices, ["overwrite", "overwrite", ""])
        self.app.answer("keep")
        self.assertEqual(self.choices, ["keep", "keep", ""])
        self.app.answer("convert")
        self.assertEqual([p.read_bytes() for p in self.changed], self.mine)

    def test_back_keeps_the_files(self) -> None:
        self.app.answer("overwrite")
        self.app.answer("back")
        self.assertEqual([p.read_bytes() for p in self.changed], self.mine)


class ProgressTests(DemoCase):
    def test_the_bar_and_the_rows_follow_the_files(self) -> None:
        seen: list[float] = []
        with Gate(after=2) as gate:
            self.app.do("startConvert")
            self.assertEqual(self.app.state["statuses"], {}, "nothing before the yes")
            self.app.app.send(
                "dialogAnswer", {"id": self.app.dialog["id"], "answer": "convert", "data": {}}
            )
            until(self.app, lambda: (self.app.state["run"] or {}).get("title") == "Converting 3 of 6")
            run = self.app.state["run"]
            seen.append(run["percent"])
            self.assertGreater(run["percent"], 10)
            self.assertIn(" - ", run["detail"])
            self.assertEqual(run["hint"], "Cancel keeps the files that are already written.")
            shown = [s for pair in self.everything for s in self.statuses(pair)]
            self.assertIn("converting", shown)
            self.assertIn("done", shown)
            self.assertEqual(self.statuses(PEAK)[2], "missing")
            # The same track in two playlists has the same status.
            self.assertEqual(self.statuses(RADIO)[0], self.statuses(EARLY)[0])
            gate.open()
            self.app.settle()
        self.assertEqual(self.statuses(PEAK), ["done", "done", "missing", "done"])
        self.app.answer("done")
        self.assertEqual(self.app.state["statuses"], {})

    def test_news_reaches_the_page_in_bundles(self) -> None:
        """Whatever the workers report, the page hears of it ten times a second."""
        self.app.do("startConvert")
        told = []
        push = self.host.push
        self.host.push = lambda patch: (told.append(self.app.now), push(patch))  # type: ignore[method-assign]
        self.app.answer("convert")  # the clock of the tests stands still
        self.assertLessEqual(len(told), 6)

    def test_everything_is_locked_and_the_menu_is_told(self) -> None:
        def can_open() -> bool:
            return self.app.menu_item("File", "Open…").enabled

        self.assertTrue(can_open())
        with Gate() as gate:
            self.app.do("startConvert")
            self.app.app.send(
                "dialogAnswer", {"id": self.app.dialog["id"], "answer": "convert", "data": {}}
            )
            until(self.app, lambda: "converting" in self.app.state["statuses"].values())
            self.assertEqual(self.app.state["app"]["locked"], "converting")
            self.assertFalse(can_open())
            gate.open()
            self.app.settle()
        self.app.answer("done")
        self.assertEqual(self.app.state["app"]["locked"], "")
        self.assertTrue(can_open())


class CancelTests(DemoCase):
    def notice(self) -> str:
        return (self.app.state["notice"] or {}).get("text", "")

    def write_until_two_are_done(self) -> None:
        self.app.app.send("startConvert")
        until(self.app, lambda: self.app.dialog is not None)
        self.app.app.send(
            "dialogAnswer", {"id": self.app.dialog["id"], "answer": "convert", "data": {}}
        )
        until(self.app, lambda: (self.app.state["run"] or {}).get("title") == "Converting 3 of 6")

    def test_while_preparing(self) -> None:
        entered, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        really = ui.conversion.prepare_batch

        def slowly(*args, **options):
            entered.set()
            go.wait(20)
            return really(*args, **options)

        with patch.object(ui.conversion, "prepare_batch", slowly):
            self.app.app.send("startConvert")
            until(self.app, entered.is_set)
            self.app.app.send("cancelConversion")
            self.app.step()
            self.assertEqual(self.app.state["run"]["title"], "Cancelling…")
            self.assertTrue(self.app.state["run"]["cancelling"])
            go.set()
            self.app.settle()
        self.assertIsNone(self.app.dialog)
        self.assertEqual(self.notice(), "Cancelled. Nothing was converted.")
        self.assertFalse(self.output.exists())
        self.assertTrue(self.app.state["convert"]["enabled"])

    def test_a_preview_that_comes_too_late_is_not_shown(self) -> None:
        really = ui.conversion.prepare_batch

        def cancelled_at_the_end(*args, **options):
            made = really(*args, **options)
            options["cancel_event"].set()
            return made

        with patch.object(ui.conversion, "prepare_batch", cancelled_at_the_end):
            self.app.do("startConvert")
        self.assertIsNone(self.app.dialog)
        self.assertFalse(self.app.app.conversion.busy)

    def test_while_writing_keeps_what_is_done(self) -> None:
        with Gate(after=2) as gate:
            self.write_until_two_are_done()
            self.app.app.send("cancelConversion")
            self.app.step()
            self.assertEqual(self.app.state["run"]["title"], "Cancelling…")
            self.assertEqual(self.app.state["run"]["left"], "")
            gate.open()
            self.app.settle()
        self.assertEqual(self.notice(), "Cancelled. 2 of 7 tracks are converted, the files are kept.")
        self.assertIsNone(self.app.dialog)
        self.assertEqual(self.app.state["statuses"], {})
        self.assertEqual(len(self.results()), 2)
        root = load_dj_playlists(self.output / "rekordbox-import.xml")
        self.assertEqual(len(root.findall("COLLECTION/TRACK")), 2)

        self.app.do("startConvert")  # and the next run only does the rest
        self.assertEqual(self.app.dialog["props"]["button"], "Convert 4 tracks")

    def test_with_a_failure_still_reports_it(self) -> None:
        # The first two files to come may be any, so all of them would fail.
        errors = {p.name: "it broke" for p in self.music.glob("track *")}
        with Gate(after=2, errors=errors) as gate:
            self.app.do("startConvert")
            self.app.app.send(
                "dialogAnswer", {"id": self.app.dialog["id"], "answer": "convert", "data": {}}
            )
            until(self.app, lambda: "failed" in self.app.state["statuses"].values())
            self.app.app.send("cancelConversion")
            self.app.step()
            gate.open()
            self.app.settle()
        self.assertEqual(self.app.dialog["title"], "Cancelled")
        self.assertIn("Failed", [row["problem"] for row in self.app.dialog["props"]["problems"]])
        self.assertFalse(self.app.dialog["props"]["good"])

    def test_while_the_import_file_is_written(self) -> None:
        entered, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)
        really = ui.conversion.execute_prepared

        def slowly(prepared, *, on_progress, **options):
            def progress(done, total, step, name):
                on_progress(done, total, step, name)
                if step == "import_xml":
                    entered.set()
                    go.wait(20)

            return really(prepared, on_progress=progress, **options)

        with patch.object(ui.conversion, "execute_prepared", slowly):
            self.app.do("startConvert")
            self.app.app.send(
                "dialogAnswer", {"id": self.app.dialog["id"], "answer": "convert", "data": {}}
            )
            until(self.app, lambda: entered.is_set()
                  and self.app.state["run"]["title"] == "Updating the import file…")
            self.app.app.send("cancelConversion")
            self.app.step()
            go.set()
            self.app.settle()
        self.assertEqual(self.notice(), "Cancelled. 6 of 7 tracks are converted, the files are kept.")
        root = load_dj_playlists(self.output / "rekordbox-import.xml")
        self.assertEqual(len(root.findall("COLLECTION/TRACK")), 6)

    def test_closing_the_window_waits_for_the_files(self) -> None:
        with Gate(after=2) as gate:
            self.write_until_two_are_done()
            self.assertFalse(self.app.app.may_close())
            self.app.step()
            self.app.app.send(
                "dialogAnswer", {"id": self.app.dialog["id"], "answer": "yes", "data": {}}
            )
            self.app.step()
            self.assertFalse(self.host.closed)
            gate.open()
            self.app.settle()
        self.assertTrue(self.host.closed)
        self.assertIsNone(self.app.dialog, "no report on the way out")
        self.assertTrue((self.output / "rekordbox-import.xml").is_file())

    def test_closing_with_the_preview_open(self) -> None:
        self.app.do("startConvert")
        self.assertFalse(self.app.app.may_close())
        self.app.settle()
        self.app.answer("yes")
        self.assertTrue(self.host.closed)
        self.assertFalse(self.output.exists())

    def test_keep_converting(self) -> None:
        with Gate(after=2) as gate:
            self.write_until_two_are_done()
            self.app.app.may_close()
            self.app.step()
            self.app.app.send(
                "dialogAnswer", {"id": self.app.dialog["id"], "answer": "no", "data": {}}
            )
            gate.open()
            self.app.settle()
        self.assertFalse(self.host.closed)
        self.assertEqual(self.app.dialog["kind"], "done")

    def test_the_question_goes_away_with_the_run_it_is_about(self) -> None:
        with Gate(after=1) as gate:
            self.app.app.send("startConvert")
            until(self.app, lambda: self.app.dialog is not None)
            self.app.app.send("dialogAnswer", {"id": self.app.dialog["id"], "answer": "convert"})
            until(self.app, lambda: bool(self.app.state["run"]) and "Converting" in self.app.state["run"]["title"])
            self.assertFalse(self.app.app.may_close())
            self.app.step()
            self.assertEqual(self.app.dialog["kind"], "close")
            gate.open()
            self.app.settle()
        self.assertEqual([d["kind"] for d in self.app.state["dialogs"]], ["done"])
        self.assertFalse(self.host.closed)

    def test_cancel_without_a_run_goes_on_at_once(self) -> None:
        done = []
        self.app.app.conversion.cancel(then=lambda: done.append(True))
        self.assertEqual(done, [True])


class FailureTests(DemoCase):
    def test_a_track_that_fails(self) -> None:
        name = self.source(5).name
        with Gate(errors={name: "[Errno 28] No space left on device"}) as gate:
            gate.open()
            self.convert()
        report = self.app.dialog
        self.assertEqual(report["title"], "5 of 7 tracks converted")
        self.assertEqual(report["props"]["sub"], "2 tracks need attention")
        rows = report["props"]["problems"]
        self.assertEqual([row["problem"] for row in rows], ["Missing", "Failed"])
        self.assertEqual(rows[1]["track"], "The Lanterns - Harbour")
        self.assertIn("disk is full", rows[1]["what"])
        self.assertEqual(self.statuses(RADIO), ["done", "failed", "done"])

    def test_a_damaged_source_is_known_in_the_preview_and_in_the_report(self) -> None:
        self.source(5).write_bytes(b"this is no audio")
        self.app.do("startConvert")
        row = self.app.dialog["props"]["rows"][1]
        self.assertEqual((row["track"], row["action"]), ("The Lanterns - Harbour", "Left out"))
        self.assertTrue(row["reason"])
        self.app.answer("convert")
        self.assertEqual(
            sorted(row["problem"] for row in self.app.dialog["props"]["problems"]),
            ["Failed", "Missing"],
        )
        self.assertEqual(self.statuses(RADIO)[1], "failed")

    def test_only_missing_tracks(self) -> None:
        tick(self.app, {PEAK: ("7",)})
        self.app.do("startConvert")
        props = self.app.dialog["props"]
        self.assertEqual(props["button"], "Convert")
        self.assertEqual(props["block"], "None of these tracks can be converted.")
        self.app.answer("convert")
        self.assertEqual(self.app.dialog["kind"], "preview")
        self.assertFalse(self.output.exists())

    def test_every_track_fails(self) -> None:
        tick(self.app, {RADIO: ("1", "5")})
        with Gate(errors={self.source(n).name: "no" for n in (1, 5)}) as gate:
            gate.open()
            self.convert()
        report = self.app.dialog
        self.assertEqual(report["title"], "No tracks were converted")
        self.assertFalse(report["props"]["good"])
        self.assertFalse(report["props"]["steps"], "there is nothing to import")
        self.assertIn("Not updated", [row["problem"] for row in report["props"]["problems"]])

    def test_preparing_fails(self) -> None:
        self.xml.unlink()
        self.app.do("startConvert")
        report = self.app.dialog
        self.assertEqual((report["kind"], report["title"]), ("done", "Nothing was converted"))
        self.assertIn("rekordbox.xml", report["props"]["lines"][0])
        self.assertFalse(self.app.app.conversion.busy)

    def test_a_list_of_converted_files_damaged_since_the_last_check(self) -> None:
        tick(self.app, {RADIO: ("1",)})
        self.convert()
        self.app.answer("done")
        path = converter_manifest.manifest_path(self.output)
        path.write_text("{", encoding="utf-8")
        before = [(p, p.stat().st_mtime_ns) for p in self.results()]
        self.app.do("startConvert")
        self.assertEqual((self.app.dialog["kind"], self.app.dialog["title"]), ("done", "Nothing was converted"))
        self.assertEqual([(p, p.stat().st_mtime_ns) for p in self.results()], before)
        self.assertEqual(path.read_text(encoding="utf-8"), "{")

    def test_another_program_uses_the_folder(self) -> None:
        self.app.do("startConvert")
        with library_lock(self.output):
            self.app.answer("convert")
        report = self.app.dialog
        self.assertEqual(report["title"], "Nothing was converted")
        self.assertTrue(report["props"]["lines"])
        self.assertEqual(self.results(), [])

    def test_the_folder_changed_since_the_preview(self) -> None:
        tick(self.app, {RADIO: ("1",)})
        self.convert()
        self.app.answer("done")
        tick(self.app, {RADIO: ("1", "5")})
        self.app.do("startConvert")
        path = converter_manifest.manifest_path(self.output)
        manifest = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(manifest, indent=7), encoding="utf-8")
        self.app.answer("convert")
        self.assertEqual(self.app.dialog["title"], "Nothing was converted")
        self.assertEqual(len(self.results()), 1)

    def test_the_run_breaks_off_after_some_files(self) -> None:
        with patch("xml_output.write_import_xml", side_effect=OSError("disk gone")):
            self.convert()
        report = self.app.dialog
        self.assertEqual(report["title"], "The conversion stopped")
        self.assertEqual(report["props"]["sub"], "6 tracks converted before that")
        self.assertEqual(
            report["props"]["lines"], ["Could not write to the output folder: disk gone"]
        )
        self.assertFalse(report["props"]["steps"])
        self.assertEqual(len(self.results()), 6)

    def test_the_list_of_converted_files_cannot_be_saved(self) -> None:
        with patch("convert.write.ManifestPersister.save_final", side_effect=OSError("disk gone")):
            self.convert()
        self.assertEqual(self.app.dialog["title"], "The conversion stopped")
        self.assertEqual(
            self.app.dialog["props"]["lines"],
            ["Could not save the list of converted files: disk gone"],
        )

    def test_an_unexpected_error_is_shown_and_the_window_stays_usable(self) -> None:
        with (
            patch.object(ui.conversion, "prepare_batch", side_effect=RuntimeError("odd")),
            self.assertLogs("rb.ui", "ERROR"),
        ):
            self.app.do("startConvert")
        self.assertEqual(self.app.dialog["props"]["lines"], ["Odd"])
        self.app.answer("done")
        self.assertTrue(self.app.state["convert"]["enabled"])


    def test_a_fault_in_the_report_does_not_lock_the_window(self) -> None:
        with patch.object(ui.conversion, "finish_report", side_effect=KeyError("boom")), \
                self.assertLogs("rb.ui", "ERROR"):
            self.convert()
        self.assertFalse(self.app.app.conversion.busy)
        self.assertEqual(self.app.dialog["kind"], "done")
        self.assertIn("boom", str(self.app.dialog["props"]["lines"]))

    def test_a_track_that_the_collection_lacks_says_what_to_do(self) -> None:
        text = self.xml.read_text(encoding="utf-8")
        self.xml.write_text(text.replace('<TRACK Key="6"/>', '<TRACK Key="99"/>'), encoding="utf-8")
        self.app.app.library.load(self.xml)
        self.app.settle()
        tick(self.app, {RADIO: ("1", "5", "99")})
        self.app.do("startConvert")
        told = str(self.app.dialog["props"]["lines"])
        self.assertIn("(missing track)", told)
        self.assertIn("Untick", told)
        self.app.answer("done")
        tick(self.app, {RADIO: ("1", "5")})
        self.app.do("startConvert")
        self.assertEqual(self.app.dialog["kind"], "preview")


class ReportAnswerTests(DemoCase):
    def setUp(self) -> None:
        super().setUp()
        tick(self.app, {RADIO: ("1",)})
        self.convert()

    def test_copy_and_show_keep_it_open(self) -> None:
        self.app.answer("copy")
        self.app.answer("reveal")
        self.assertEqual(self.host.copied, [str(self.output / "rekordbox-import.xml")])
        self.assertEqual(self.host.revealed, [self.output / "rekordbox-import.xml"])
        self.assertEqual(self.app.dialog["kind"], "done")

    def test_the_guide_opens_after_closing_it(self) -> None:
        kinds = []
        self.app.app._actions["openGuide"] = lambda: kinds.append(self.app.app.dialogs.kinds())
        self.app.answer("guide")
        self.assertEqual(kinds, [[]])


class StatisticsTests(DemoCase):
    def setUp(self) -> None:
        super().setUp()
        self.sent: list[tuple[str, dict]] = []
        for name in ("report_conversion", "report_failure"):
            started = patch.object(
                analytics, name, lambda name=name, **data: self.sent.append((name, data))
            )
            started.start()
            self.addCleanup(started.stop)

    def test_a_finished_run(self) -> None:
        tick(self.app, {RADIO: ("1", "5")})
        self.app.do("setFormat", value="aiff")
        self.convert()
        ((name, data),) = self.sent
        self.assertEqual((name, data["surface"]), ("report_conversion", "gui"))
        self.assertEqual((data["output_format"], data["bit_depth"]), ("aiff", 24))
        self.assertEqual(len(data["source_paths"]), 2)

    def test_partial_and_cancelled_runs_send_nothing(self) -> None:
        self.convert()  # one is missing
        self.app.answer("done")
        self.app.do("startConvert")
        self.app.app.conversion.cancel()
        self.app.settle()
        self.assertEqual(self.sent, [])

    def test_failures_have_a_reason(self) -> None:
        tick(self.app, {RADIO: ("1",)})
        with Gate(errors={self.source(1).name: "no"}) as gate:
            gate.open()
            self.convert()
        self.app.answer("done")
        with patch.object(ui.conversion, "prepare_batch", return_value=(None, ["bad"])):
            self.app.do("startConvert")
        self.app.answer("done")
        with (
            patch.object(ui.conversion, "prepare_batch", side_effect=RuntimeError("odd")),
            self.assertLogs("rb.ui", "ERROR"),
        ):
            self.app.do("startConvert")
        self.assertEqual([data["reason"] for _name, data in self.sent], ["encode", "config", "unknown"])

    def test_nothing_is_sent_on_the_way_out(self) -> None:
        tick(self.app, {RADIO: ("1", "5", "6")})
        with Gate(errors={self.source(n).name: "no" for n in (1, 5, 6)}) as gate:
            self.app.do("startConvert")
            self.app.app.send(
                "dialogAnswer", {"id": self.app.dialog["id"], "answer": "convert", "data": {}}
            )
            self.app.step()
            self.app.app.conversion.cancel(then=self.app.app.close)
            gate.open()
            self.app.settle()
        self.assertEqual(self.sent, [])


class HelperTests(DemoCase):
    def test_the_demo_selection_is_what_ticking_everything_gives(self) -> None:
        chosen = self.app.app.library.selection()
        assert not isinstance(chosen, str)
        self.assertEqual(dict(chosen.keys), demo_selection(self.xml))


if __name__ == "__main__":
    unittest.main()
