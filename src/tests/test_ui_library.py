#!/usr/bin/env python3
"""Loading a library, and what the two lists say about it."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import json
import os
import tempfile
import threading
import unittest
import unittest.mock
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from test_preview_bit_depth import _flac_with_bit_depth
from test_ui_ticking import TickingCase
from ui_app import App
from ui_convert import until
from ui_lists import LIBRARY, MUSIC, TRACKS, Lists, library_xml, track

from gui_prefs import UiState, default_config_path, load_ui_state, save_preferences, save_ui_state
from ui.catalog import FileFacts, Song, catalog_of, look_at, note_text, read_catalog
from ui.listing import Listing


@contextmanager
def slow_reading() -> Iterator[None]:
    """The library is read, but not finished while this lasts."""
    go_on = threading.Event()

    def read(path: Path) -> object:
        go_on.wait(20)
        return read_catalog(path)

    with unittest.mock.patch("ui.library.read_catalog", read):
        try:
            yield
        finally:
            go_on.set()


class LoadingTests(TickingCase):
    def test_without_a_library_the_empty_window_shows(self) -> None:
        app = App().start()
        self.assertEqual(app.state["app"]["screen"], "empty")
        self.assertEqual(app.app.library.selection(), "Choose a Rekordbox XML export first.")

    def test_library_names_its_file_folder_and_playlists(self) -> None:
        lists = self.lists()
        self.assertEqual(lists.state["app"]["screen"], "main")
        library = lists.state["library"]
        self.assertEqual((library["name"], library["playlists"], library["error"]), ("rekordbox.xml", 4, ""))
        self.assertEqual(library["folder"], str(lists.path.parent))
        self.assertIsNotNone(lists.app.app.library.root)

    def test_lists_are_locked_and_say_so_while_loading(self) -> None:
        lists = self.lists()
        lists.tick("Radio")
        done: list[str] = []
        with slow_reading():
            lists.app.app.library.load(lists.path, lambda: done.append("shown"))
            lists.app.step()
            self.assertEqual(lists.state["app"]["locked"], "loading")
            self.assertTrue(lists.state["library"]["loading"])
            self.assertEqual(lists.playlists(), [])
            self.assertEqual(lists.state["tracks"]["hint"], "Loading XML…")
            self.assertIsInstance(lists.app.app.library.selection(), str)
            self.assertEqual(done, [])
        lists.app.settle()
        self.assertEqual(lists.state["app"]["locked"], "")
        self.assertEqual(done, ["shown"])
        self.assertEqual(lists.ticked(), {}, "a library that is opened starts anew")

    def test_only_the_newest_load_counts(self) -> None:
        lists = self.lists()
        other = lists.path.with_name("other.xml")
        other.write_text(library_xml(TRACKS, [("Night", [1])]), encoding="utf-8")
        done: list[str] = []
        library = lists.app.app.library
        with unittest.mock.patch.object(lists.app.app, "work") as work:
            library.load(lists.path, lambda: done.append("first"))
            library.load(other, lambda: done.append("second"))
        for job, loaded, _failed in reversed([call.args for call in work.call_args_list]):
            loaded(job())
        lists.app.settle()
        self.assertEqual(lists.playlists(), [". Night", ". Unknown"])
        self.assertEqual(done, ["second"])
        self.assertEqual(lists.state["library"]["name"], "other.xml")

    def test_a_file_that_does_not_load_says_why_and_can_be_tried_again(self) -> None:
        lists = self.lists()
        lists.tick("Radio")
        good = lists.path.read_text(encoding="utf-8")
        done: list[str] = []
        for text, reason in ((None, "The file is not there"), ("<not xml", "Invalid XML"), ("<A/>", "not a Rekordbox")):
            with self.subTest(reason):
                lists.path.unlink(missing_ok=True)
                if text:
                    lists.write(text)
                lists.app.do("reloadLibrary")
                self.assertIn(reason, lists.state["library"]["error"])
                self.assertEqual(lists.state["app"], {**lists.state["app"], "screen": "main", "locked": ""})
                self.assertEqual((lists.playlists(), lists.tracks()), ([], []))
                self.assertIn("did not load", str(lists.app.app.library.selection()))
        lists.app.app.library.load(lists.path, lambda: done.append("failed"))
        lists.app.settle()
        self.assertEqual(done, ["failed"])
        lists.write(good)
        lists.app.do("reloadLibrary")
        self.assertEqual(lists.state["library"]["error"], "")
        self.assertEqual(len(lists.playlists()), 6)

    def test_a_reload_that_failed_does_not_cost_the_ticks(self) -> None:
        lists = self.lists()
        lists.tick("Radio")
        lists.write("<broken")
        lists.app.do("reloadLibrary")
        lists.write(LIBRARY)
        lists.app.do("reloadLibrary")
        self.assertEqual(lists.ticked(), {"Radio": ("2", "3")})

    def test_no_reload_without_a_library_or_in_manage(self) -> None:
        app = App().start()
        app.do("reloadLibrary")
        self.assertEqual(app.state["app"]["screen"], "empty")
        lists = self.lists()
        lists.write(library_xml(TRACKS, [("Night", [1])]))
        with unittest.mock.patch.object(type(lists.app.app.manage), "active", True):
            lists.app.do("reloadLibrary")
        self.assertEqual(len(lists.playlists()), 6)


class ReloadTests(TickingCase):
    def test_searches_ticks_and_folds_stay(self) -> None:
        lists = self.lists()
        lists.tick("Warm up", "Radio")
        lists.tick_track("Warm up", "Ember")
        lists.app.do("foldPlaylist", id=lists.playlist("Late"), open=False)
        lists.app.do("foldGroup", id=lists.group("Radio"), open=False)
        lists.app.do("searchPlaylists", query="w")
        lists.app.do("searchTracks", query="i")
        before = lists.playlists(), lists.tracks()
        lists.app.do("reloadLibrary")
        self.assertEqual((lists.playlists(), lists.tracks()), before)
        lists.app.do("searchPlaylists", query="")
        self.assertIn("  . Late/…", lists.playlists())
        self.assertEqual(lists.ticked(), {"Warm up": ("2", "99"), "Radio": ("2", "3")})

    def test_the_lists_stay_in_view_until_the_new_ones_are_there(self) -> None:
        lists = self.lists()
        lists.tick("Radio")
        shown = lists.playlists(), lists.tracks()
        with slow_reading():
            lists.app.app.send("reloadLibrary")
            lists.app.step()
            self.assertEqual(lists.state["app"]["locked"], "loading")
            self.assertEqual((lists.playlists(), lists.tracks()), shown)
        lists.app.settle()

    def test_a_track_ticked_again_makes_the_playlist_whole_again(self) -> None:
        lists = self.lists(library_xml(TRACKS, [("A", [1, 2])]))
        lists.tick("A")
        lists.tick_track("A", "Ember")
        lists.tick_track("A", "Ember")
        lists.write(library_xml(TRACKS, [("A", [1, 2, 3])]))
        lists.app.do("reloadLibrary")
        self.assertEqual(lists.ticked(), {"A": ("1", "2", "3")})

    def test_new_tracks_of_a_whole_playlist_are_ticked_too(self) -> None:
        mp3 = track(5, "Lossy", path=MUSIC / "lossy.mp3")  # never listed, so it does not count
        lists = self.lists(library_xml([*TRACKS, mp3], [("A", [1, 5]), ("B", [1, 2])]))
        lists.tick("A", "B")
        lists.tick_track("B", "Ember")
        lists.app.do("searchTracks", query="drift")
        lists.write(library_xml([*TRACKS, mp3], [("A", [1, 5, 3]), ("B", [1, 2, 3])]))
        lists.app.do("reloadLibrary")
        self.assertEqual(lists.ticked(), {"A": ("1", "3"), "B": ("2",)})

    def test_what_is_gone_is_forgotten(self) -> None:
        lists = self.lists()
        lists.tick("Radio", "Peak")
        lists.tick_track("Peak", "Amber")
        lists.write(library_xml(TRACKS, [("Radio 2", [1]), ("Tour/", [("Late/", [("Peak", [3, 1])])])]))
        lists.app.do("reloadLibrary")
        self.assertEqual(lists.ticked(), {"Peak": ("3",)})
        lists.write(LIBRARY)
        lists.app.do("reloadLibrary")
        self.assertEqual(list(lists.ticked()), ["Peak"])

    def test_another_library_starts_without_search_but_keeps_what_is_typed_meanwhile(self) -> None:
        lists = self.lists()
        lists.app.do("searchPlaylists", query="radio")
        lists.app.do("searchTracks", query="drift")
        lists.app.app.library.load(lists.path)
        lists.app.app.library.search_playlists("peak")  # typed while it loads
        lists.app.settle()
        self.assertEqual(lists.state["playlists"]["query"], "peak")
        self.assertEqual(lists.state["tracks"]["query"], "")
        lists.app.app.library.load(lists.path)
        lists.app.app.library.search_tracks("ember")
        lists.app.settle()
        self.assertEqual(lists.state["playlists"]["query"], "")
        self.assertEqual(lists.state["tracks"]["query"], "ember")


class PlaylistListTests(TickingCase):
    def test_folders_fold_and_stay_folded(self) -> None:
        lists = self.lists()
        lists.app.do("foldPlaylist", id=lists.playlist("Tour"), open=False)
        self.assertEqual(lists.playlists(), [". Tour/…", ". Radio"])
        lists.tick("Tour")
        self.assertEqual(lists.playlists(), ["x Tour/…", ". Radio"])
        lists.app.do("foldPlaylist", id=lists.playlist("Tour"), open=True)
        self.assertEqual(len(lists.playlists()), 6)

    def test_search_finds_names_paths_and_counts_and_opens_folders(self) -> None:
        lists = self.lists()
        lists.app.do("foldPlaylist", id=lists.playlist("Tour"), open=False)
        search = lambda text: lists.app.do("searchPlaylists", query=text)  # noqa: E731
        search("PEAK")
        self.assertEqual(lists.playlists(), [". Tour/", "  . Late/", "    . Peak"])
        search("late / a")
        self.assertEqual(lists.playlists(), [". Tour/", "  . Late/", "    . After"])
        search("3 tracks")
        self.assertEqual(lists.playlists(), [". Tour/", "  . Warm up"])
        lists.app.do("foldPlaylist", id=lists.playlist("Tour"), open=False)
        self.assertEqual(lists.playlists(), [". Tour/…"])
        search("peak")
        self.assertEqual(len(lists.playlists()), 3, "a new search opens them again")
        search("zzz")
        self.assertEqual(lists.state["playlists"]["hint"], "No playlists match “zzz”.")
        search("")
        self.assertEqual(lists.playlists(), [". Tour/…", ". Radio"])

    def test_counts_leave_out_what_cannot_be_converted(self) -> None:
        lossy = [track(5, "Lossy", path=MUSIC / "l.mp3"), track(6, "No file", path=None)]
        lists = self.lists(library_xml([*TRACKS, *lossy], [("Mixed", [1, 5, 6, 99])]))
        self.assertEqual(lists.state["playlists"]["rows"][0]["count"], 3)
        lists.tick("Mixed")
        self.assertEqual(
            lists.tracks()[1:], ["  x 1 Ada - Ember", "  x 3 No file", "  x 4 (missing track)"]
        )
        self.assertEqual(lists.ticked(), {"Mixed": ("1", "6", "99")})

    def test_tracks_in_no_playlist_are_listed_as_unknown_but_not_converted(self) -> None:
        lists = self.lists(library_xml(TRACKS, [("A", [1, 2])]))
        self.assertEqual(lists.playlists(), [". A", ". Unknown"])
        lists.tick("Unknown")
        self.assertEqual(lists.tracks(), ["x Unknown, 2 tracks", "  x 1 Cy - Cinder", "  x 2 Di - Amber"])
        self.assertIn("in no playlist", lists.app.app.library.selection())
        lists.tick("A")
        self.assertEqual(lists.ticked(), {"A": ("1", "2")})

    def test_folders_of_the_same_name_keep_their_own_playlists(self) -> None:
        lists = self.lists(library_xml(TRACKS, [("X/", [("A", [1])]), ("X/", [("B", [2])]), ("X / Y/", [("C", [1])])]))
        first, second = [r["id"] for r in lists.state["playlists"]["rows"] if r["name"] == "X"]
        lists.app.do("tickPlaylist", id=second)
        self.assertEqual(list(lists.ticked()), ["B"])
        lists.app.do("foldPlaylist", id=first, open=False)
        self.assertEqual(lists.playlists(), [". X/…", "x X/", "  x B", ". X / Y/", "  . C", ". Unknown"])

    def test_an_xml_without_playlists_says_so(self) -> None:
        lists = self.lists(library_xml([], []))
        self.assertEqual(lists.state["playlists"]["hint"], "There are no playlists in this file.")


class SelectionTests(TickingCase):
    def reason(self, lists: Lists) -> str:
        chosen = lists.app.app.library.selection()
        assert isinstance(chosen, str), chosen
        return chosen

    def test_each_reason_in_turn(self) -> None:
        lists = self.lists()
        self.assertEqual(self.reason(lists), "Tick a playlist to convert.")
        lists.tick("Radio")
        lists.app.do("clearTracks")
        self.assertEqual(self.reason(lists), "Tick at least one track.")

    def test_same_name_in_two_folders(self) -> None:
        lists = self.lists(library_xml(TRACKS, [("One/", [("Same", [1])]), ("Two/", [("Same", [2])])]))
        lists.app.do("tickAllPlaylists")
        self.assertEqual(lists.tracks()[2], "x Same, 1 track")
        self.assertEqual(self.reason(lists), "Ticked playlists share a name: “Same”. Tick only one of each.")
        lists.app.do("tickTrack", id=lists.group("Same"))  # one of them without tracks is fine
        self.assertEqual(lists.app.app.library.selection().playlists, (("Two", "Same"),))

    def test_same_name_in_one_folder(self) -> None:
        lists = self.lists(library_xml(TRACKS, [("Dark", [1, 2]), ("Dark", [3]), ("Dark #2", [4])]))
        self.assertEqual(lists.playlists(), [". Dark", ". Dark #3", ". Dark #2"])
        for name, title in (("Dark", "Drift"), ("Dark #3", "Cinder")):
            lists.app.do("tickOnly", id=lists.playlist(name))
            self.assertTrue(lists.tracks()[-1].endswith(title))
            self.assertIn("in one folder are named “Dark”", self.reason(lists))
        lists.app.do("tickOnly", id=lists.playlist("Dark #2"))
        self.assertEqual(lists.ticked(), {"Dark #2": ("4",)})

    def test_order_is_the_library_s_whatever_is_clicked_or_sorted(self) -> None:
        lists = self.lists()
        lists.tick("Radio", "Warm up")
        lists.app.do("sortTracks", column="track")
        lists.app.do("searchTracks", query="cinder")
        chosen = lists.app.app.library.selection()
        self.assertEqual(chosen.playlists, (("Tour", "Warm up"), ("", "Radio")))
        self.assertEqual(chosen.keys[("Tour", "Warm up")], ("1", "2", "99"))

    def test_playlists_that_name_tracks_by_their_file(self) -> None:
        xml = library_xml(TRACKS, [("A", [1])]).replace('KeyType="0"', 'KeyType="1"')
        key = f"file://localhost{MUSIC}/Ember.flac"
        lists = self.lists(xml.replace('Key="1"', f'Key="{key}"'))
        lists.tick("A")
        self.assertEqual(lists.ticked(), {"A": (key,)})
        self.assertTrue(lists.tracks()[1].endswith("Ada - Ember"))


class TrackListTests(TickingCase):
    def test_hints(self) -> None:
        lists = self.lists(library_xml([*TRACKS, track(5, "L", path="/m/l.mp3")], [("A", [1]), ("Lossy", [5])]))
        hint = lambda: lists.state["tracks"]["hint"]  # noqa: E731
        self.assertEqual(hint(), "Tick a playlist to see its tracks.")
        lists.tick("Lossy")
        self.assertEqual(hint(), "The ticked playlists have no tracks to convert.")
        lists.tick("A")
        self.assertEqual(hint(), "")
        lists.app.do("searchTracks", query="zzz")
        self.assertEqual(hint(), "No tracks match “zzz”.")

    def test_a_closed_playlist_stays_closed_until_it_is_unticked(self) -> None:
        lists = self.lists()
        lists.tick("Warm up")
        lists.app.do("foldGroup", id=lists.group("Warm up"), open=False)
        lists.tick("Radio")
        self.assertEqual([line[-1] == "…" for line in lists.tracks()], [True, False, False, False])
        self.assertEqual(len(lists.ticked()["Warm up"]), 3, "folding ticks nothing")
        lists.tick("Warm up")
        lists.tick("Warm up")
        self.assertNotIn("…", "".join(lists.tracks()))

    def test_search_looks_at_title_format_and_file_name(self) -> None:
        lists = self.lists()
        lists.tick("Warm up")
        for query in ("bo - DRIFT", "aiff", "b side"):
            lists.app.do("searchTracks", query=query)
            self.assertEqual(lists.tracks()[1:], ["  x 2 Bo - Drift"], query)

    def test_rows_say_what_the_xml_knows(self) -> None:
        lists = self.lists()
        lists.tick("Warm up")
        rows = [lists.state["trackRows"][id] for id in lists.state["groups"][lists.group("Warm up")]["rows"]]
        self.assertEqual([(r["format"], r["source"]) for r in rows], [("FLAC", "44.1 kHz"), ("AIFF", "48 kHz"), ("", "")])
        self.assertEqual([r["rating"] for r in rows], [5, 2, 0])
        self.assertEqual(rows[1]["path"], str(MUSIC / "b side.aiff"))

    def test_a_rating_that_is_no_number_is_none(self) -> None:
        for rating, stars in (("lots", 0), ("", 0), ("-51", 0), ("999", 5)):
            lists = self.lists(library_xml([track(1, "Ember", Rating=rating)], [("Radio", [1])]))
            lists.tick("Radio")
            self.assertEqual([r["rating"] for r in lists.state["trackRows"].values()], [stars])

    def test_missing_files_are_marked_and_say_so(self) -> None:
        with tempfile.NamedTemporaryFile(suffix=".flac", delete=False) as here:
            self.addCleanup(os.unlink, here.name)
        lists = self.lists(library_xml([track(1, "Here", path=here.name), track(2, "Gone"), track(3, "Nowhere", path=None)], [("A", [1, 2, 3, 9])]))
        lists.tick("A")
        rows = [lists.state["trackRows"][id] for id in lists.state["groups"][lists.group("A")]["rows"]]
        self.assertEqual(
            [(r["missing"], r["note"]) for r in rows],
            [(False, ""), (True, "File not found"), (True, "No file is known"), (True, "Not in the collection")],
        )
        self.assertEqual(lists.state["tracks"]["missing"], 1, "only files that were looked for")
        lists.tick_track("A", "Gone")
        self.assertEqual(lists.state["tracks"]["missing"], 0, "what is not ticked is no trouble")

    def test_a_missing_file_of_two_tracks_counts_once(self) -> None:
        gone = MUSIC / "Gone.flac"
        tracks = [track(1, "One", path=gone), track(2, "Two", path=gone), track(3, "Other")]
        lists = self.lists(library_xml(tracks, [("A", [1, 2, 3])]))
        lists.tick("A")
        self.assertEqual(lists.state["tracks"]["missing"], 2)

    def test_a_missing_file_in_two_playlists_counts_once(self) -> None:
        lists = self.lists(library_xml([track(1, "Gone")], [("A", [1]), ("B", [1, 1])]))
        lists.tick("A", "B")
        self.assertEqual(lists.state["tracks"]["missing"], 1)

    def test_a_gap_in_the_numbers_is_explained(self) -> None:
        mp3 = track(2, "Loud", Kind="MP3 File", path=MUSIC / "loud.mp3")
        lists = self.lists(library_xml([track(1, "Ember"), mp3, track(3, "Drift")], [("A", [1, 2, 3])]))
        lists.tick("A")
        self.assertEqual(lists.tracks(), ["x A, 2 tracks, 1 not convertible", "  x 1 Ember", "  x 3 Drift"])
        lists.app.do("searchTracks", query="ember")
        self.assertEqual(lists.tracks()[0], "x A, 1 of 2 tracks")


class SortTests(TickingCase):
    # title, format, rate, rating
    SONGS = [("Zebra", "FLAC", 48000, 51), ("alpha", "AIFF", 44100, 204), ("Mid", "FLAC", 44100, 0)]

    def setUp(self) -> None:
        super().setUp()
        self.addCleanup(default_config_path().unlink, missing_ok=True)
        save_preferences(output_format="wav")

    def sorted(self) -> Lists:
        tracks = [
            track(n, name, Kind=f"{kind} File", SampleRate=rate, Rating=rating)
            for n, (name, kind, rate, rating) in enumerate(self.SONGS, 1)
        ]
        lists = self.lists(library_xml(tracks, [("Crate", [1, 99, 2, 3]), ("Solo", [1])]))
        lists.tick("Crate", "Solo")
        return lists

    def titles(self, lists: Lists) -> list[str]:
        return [line.split(" ", 4)[-1] for line in lists.tracks()[1:5]]

    def click(self, lists: Lists, column: str) -> list[str]:
        lists.app.do("sortTracks", column=column)
        return self.titles(lists)

    def test_three_clicks_sort_up_down_and_back(self) -> None:
        lists = self.sorted()
        start = ["Zebra", "(missing track)", "alpha", "Mid"]
        self.assertEqual(self.titles(lists), start)
        self.assertEqual(self.click(lists, "track"), ["(missing track)", "alpha", "Mid", "Zebra"])
        self.assertEqual(self.click(lists, "track"), ["Zebra", "Mid", "alpha", "(missing track)"])
        self.assertEqual(self.click(lists, "track"), start)
        self.assertEqual(lists.tracks()[5:], ["x Solo, 1 track", "  x 1 Zebra"])

    def test_lines_without_a_track_stay_last(self) -> None:
        lists = self.sorted()
        self.assertEqual(self.click(lists, "rating"), ["Mid", "Zebra", "alpha", "(missing track)"])
        self.assertEqual(self.click(lists, "rating"), ["alpha", "Zebra", "Mid", "(missing track)"])
        self.assertEqual(self.click(lists, "source"), ["alpha", "Mid", "Zebra", "(missing track)"])
        lists.app.do("searchTracks", query="a")
        self.assertEqual(lists.tracks()[1:3], ["  x 3 alpha", "  x 4 Mid"], "a search keeps the sort")

    def test_the_sort_is_there_after_a_restart(self) -> None:
        lists = self.sorted()
        self.click(lists, "rating")
        self.click(lists, "rating")
        again = App().start()
        self.assertEqual((again.state["tracks"]["sort"], again.state["tracks"]["reverse"]), ("rating", True))
        self.click(lists, "rating")
        self.assertIsNone(load_ui_state().sort_column)

    def test_names_stored_by_older_versions(self) -> None:
        for stored, now in (
            ("track", ("track", True)), ("rating", ("rating", True)), ("format", ("source", True)),
            ("bit_depth", ("source", True)), ("sample_rate", ("source", True)),
            ("index", ("", False)), ("missing", ("", False)), ("nope", ("", False)),
        ):
            with self.subTest(stored):
                save_ui_state(UiState(sort_column=stored, sort_reverse=True))
                tracks = App().start().state["tracks"]
                self.assertEqual((tracks["sort"], tracks["reverse"]), now)

    def test_the_divider_is_there_after_a_restart(self) -> None:
        app = App().start()
        self.assertIsNone(app.state["playlists"]["width"])
        for width in (333, 0):
            app.do("movePlaylistDivider", width=width)
            self.assertEqual(App().start().state["playlists"]["width"], width)
        app.do("movePlaylistDivider", width=None)
        self.assertIsNone(json.loads(default_config_path().read_text())["ui"]["sash"])


class FileTests(TickingCase):
    """What is read from the files, in the background."""

    def two_files(self, deep: int = 96000, shallow: int = 44100) -> Lists:
        lists = self.lists()
        folder = lists.path.parent
        for name, bits in (("Deep", 24), ("Shallow", 16)):
            (folder / f"{name}.flac").write_bytes(_flac_with_bit_depth(bits))
        lists.load(library_xml(
            [
                track(1, "Deep", path=folder / "Deep.flac", SampleRate=deep),
                track(2, "Shallow", path=folder / "Shallow.flac", SampleRate=shallow),
            ],
            [("Crate", [1, 2]), ("Again", [1])],
        ))
        return lists

    def sources(self, lists: Lists) -> list[str]:
        rows = lists.state["trackRows"]
        return [rows[id]["source"] for g in lists.state["tracks"]["order"] for id in lists.state["groups"][g]["rows"]]

    def test_bit_depths_come_later_and_sort_again(self) -> None:
        lists = self.two_files(deep=44100, shallow=96000)
        lists.app.do("sortTracks", column="source")
        lists.app.app.send("tickPlaylist", {"id": lists.playlist("Crate")})
        with unittest.mock.patch.object(lists.app.app, "work") as work:
            lists.app.step()
        self.assertEqual(self.sources(lists), ["44.1 kHz", "96 kHz"])
        self.assertTrue(lists.state["tracks"]["scanning"])
        job, done = work.call_args.args
        lists.app.app.work(job, done)
        lists.app.settle()
        self.assertEqual(self.sources(lists), ["16-bit · 96 kHz", "24-bit · 44.1 kHz"])
        self.assertFalse(lists.state["tracks"]["scanning"])

    def test_a_file_is_read_once_for_all_playlists_until_a_reload(self) -> None:
        lists = self.two_files()
        lists.tick("Crate")
        (lists.path.parent / "Deep.flac").write_bytes(_flac_with_bit_depth(16))
        with unittest.mock.patch.object(lists.app.app, "work") as work:
            lists.tick("Again")
        work.assert_not_called()
        self.assertEqual(self.sources(lists)[2], "24-bit · 96 kHz")
        lists.app.do("reloadLibrary")
        self.assertEqual(self.sources(lists)[2], "16-bit · 96 kHz")

    def test_reading_stops_when_the_library_is_left(self) -> None:
        lists = self.two_files()
        with unittest.mock.patch.object(lists.app.app, "work") as work:
            lists.tick("Crate")
        job, done = work.call_args.args
        lists.load(LIBRARY)
        done(job())  # late
        lists.app.settle()
        self.assertEqual(lists.state["trackRows"], {})
        lists.tick("Radio")
        self.assertFalse(lists.state["tracks"]["scanning"])

    def test_notes_follow_the_format_limits(self) -> None:
        lists = self.two_files()
        lists.tick("Crate")

        def note() -> tuple[str, str]:
            row = lists.state["trackRows"][lists.track("Crate", "Deep")]
            return row["note"], row["short"]

        self.assertEqual(note(), ("48 kHz", "96 → 48 kHz"))
        settings, library = lists.app.app.settings, lists.app.app.library
        for bits, rate, want in (
            (16, 48000, ("16-bit · 48 kHz", "→ 16-bit · 48 kHz")), (16, 44100, ("16-bit · 44.1 kHz", "→ 16-bit · 44.1 kHz")),
        ):
            settings.max_bit_depth, settings.max_sample_rate = bits, rate
            library.limits_changed()
            lists.app.settle()
            self.assertEqual(note(), want)
            self.assertEqual(lists.state["trackRows"][lists.track("Crate", "Shallow")]["note"], "")

    def test_a_note_says_only_what_changes(self) -> None:
        song = Song("Deep", "FLAC", 44100, 0, Path("/m/a.flac"), True)
        self.assertEqual(note_text(song, FileFacts(24, False), (16, 48000)), ("16-bit", "24 → 16-bit"))
        self.assertEqual(note_text(song, None, (16, 48000)), ("", ""), "the bit depth is not known yet")

    def test_a_file_we_may_not_look_at_is_not_called_missing(self) -> None:
        with unittest.mock.patch.object(Path, "is_file", side_effect=PermissionError):
            self.assertEqual(look_at(Path("/private/a.flac")), (None, False))


class LookAgainTests(TickingCase):
    """A drive is connected or removed while the window is open."""

    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.drive = Path(folder.name)

    def file(self, n: int) -> Path:
        return self.drive / f"{n}.flac"

    def crate(self, count: int = 3) -> Lists:
        tracks = [track(n, f"Song {n}", path=self.file(n)) for n in range(1, count + 1)]
        lists = self.lists(library_xml(tracks, [("A", range(1, count + 1)), ("B", [1])]))
        lists.tick("A")
        return lists

    def missing(self, lists: Lists) -> list[str]:
        rows = lists.state["trackRows"].values()
        self.assertEqual(lists.state["tracks"]["missing"], sum(r["note"] == "File not found" for r in rows))
        return [r["title"] for r in rows if r["missing"]]

    def test_files_that_come_and_go_are_noticed(self) -> None:
        lists = self.crate()
        self.assertEqual(len(self.missing(lists)), 3)
        for n in (1, 2, 3):
            self.file(n).touch()
        lists.app.do("lookAgain")
        self.assertEqual(self.missing(lists), [])
        self.file(2).unlink()
        lists.app.do("lookAgain")
        self.assertEqual(self.missing(lists), ["Song 2"])

    def test_only_what_changed_is_read_and_sent(self) -> None:
        self.file(1).write_bytes(_flac_with_bit_depth(24))
        lists = self.crate()
        self.file(2).touch()
        app = lists.app
        with unittest.mock.patch("ui.listing.look_at", wraps=look_at) as look:
            app.app.send("lookAgain")
            patches = []
            with unittest.mock.patch("ui.listing.PORTION_SECONDS", 0):  # a round for each file
                while app.loop.run_pending() or app.app.jobs:
                    patches += app.host.patches
                    app.host.patches.clear()
        self.assertEqual([c.args[0] for c in look.call_args_list], [self.file(2), self.file(3)])
        rows = [row for patch in patches for row in patch.get("merge", {}).get("trackRows", {})]
        self.assertEqual(rows, [lists.track("A", "Song 2")])
        self.assertFalse(any(patch.get("set", {}).get("tracks", {}).get("scanning") for patch in patches))

    def test_a_playlist_ticked_later_is_looked_at_again_too(self) -> None:
        lists = self.crate()
        lists.app.do("clearPlaylists")
        self.file(1).touch()
        lists.app.do("lookAgain")
        lists.tick("A")
        self.assertEqual(self.missing(lists), ["Song 2", "Song 3"])

    def test_a_drive_that_comes_while_looking_is_not_missed(self) -> None:
        self.while_looking("lookAgain")

    def test_nor_while_looking_for_the_first_time(self) -> None:
        self.while_looking("reloadLibrary")

    def while_looking(self, action: str) -> None:
        """The drive comes when *action* has found all files missing."""
        lists = self.crate()
        app, looked = lists.app, threading.Event()

        def slowly(path: Path) -> FileFacts:
            facts = look_at(path)
            if path == self.file(3):
                looked.set()
                go.wait(20)
            return facts

        go = threading.Event()
        self.addCleanup(go.set)
        with unittest.mock.patch("ui.listing.look_at", slowly):
            app.app.send(action)
            until(app, looked.is_set)
            for n in (1, 2, 3):
                self.file(n).touch()
            app.app.send("lookAgain")
            app.step()
            self.assertEqual(app.app.jobs, 1, "one round at a time")
            go.set()
            app.settle()
        self.assertEqual(self.missing(lists), [])

    def test_a_late_answer_from_before_the_library_was_shown_anew_is_dropped(self) -> None:
        """As after a save that failed: the same library, but files are back."""
        lists = self.crate()
        app, listing = lists.app, lists.app.app.library.listing
        looked, go = threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def slowly(path: Path) -> FileFacts:
            facts = look_at(path)
            if path == self.file(3) and facts.missing:
                looked.set()
                go.wait(20)
            return facts

        with unittest.mock.patch("ui.listing.look_at", slowly):
            app.app.send("lookAgain")
            until(app, looked.is_set)
            for n in (1, 2, 3):
                self.file(n).touch()
            listing.set_catalog(listing.catalog)
            until(app, lambda: app.app.jobs == 1)  # the new round is over
            go.set()
            app.settle()
        self.assertEqual(self.missing(lists), [])

    def test_ticks_and_the_search_stay(self) -> None:
        lists = self.crate()
        lists.tick_track("A", "Song 2")
        lists.app.do("searchTracks", query="song 1")
        before = lists.ticked(), lists.tracks()
        self.file(1).touch()
        lists.app.do("lookAgain")
        self.assertEqual((lists.ticked(), lists.tracks()), before)
        self.assertEqual(lists.state["tracks"]["missing"], 1)

    def test_without_a_library_nothing_happens(self) -> None:
        app = self.crate().app
        app.app.library.listing.reset()
        app.do("lookAgain")
        self.assertEqual(app.state["trackRows"], {})


class SharedListsTests(TickingCase):
    def test_the_listing_on_screen_is_looked_at_again_and_so_is_the_other(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            mine, other_file = Path(folder, "1.flac"), Path(folder, "2.flac")
            lists = self.lists(library_xml([track(1, "Mine", path=mine)], [("A", [1])]))
            lists.tick("A")
            library = lists.app.app.library
            other = Listing(lists.app.app)
            other.set_catalog(catalog_of(ET.fromstring(library_xml([track(2, "Other", path=other_file)], [("B", [2])]))))
            library.show(other)
            lists.app.settle()
            lists.tick("B")
            self.assertEqual(lists.state["tracks"]["missing"], 1)
            mine.touch()
            other_file.touch()
            lists.app.do("lookAgain")
            self.assertEqual(lists.state["tracks"]["missing"], 0)
            library.show(None)
            lists.app.settle()
            self.assertEqual(lists.state["tracks"]["missing"], 0)

    def test_another_listing_can_take_the_screen_and_give_it_back(self) -> None:
        lists = self.lists()
        lists.tick("Radio")
        library = lists.app.app.library
        other = Listing(lists.app.app)
        other.set_catalog(catalog_of(ET.fromstring(library_xml(TRACKS, [("Converted", [1, 3])]))))
        library.show(other)
        lists.app.settle()
        self.assertEqual(lists.playlists(), [". Converted", ". Unknown"])
        lists.tick("Converted")
        lists.tick_track("Converted", "Ember")
        self.assertEqual([(n.name, [t.key for t in ts]) for n, ts in other.ticked()], [("Converted", ["3"])])
        self.assertEqual(lists.ticked(), {"Radio": ("2", "3")}, "Convert keeps its own")
        library.show(None)
        lists.app.settle()
        self.assertEqual(lists.tracks()[0], "x Radio, 2 tracks")


if __name__ == "__main__":
    unittest.main()
