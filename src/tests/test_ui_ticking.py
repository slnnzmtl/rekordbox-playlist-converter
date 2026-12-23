#!/usr/bin/env python3
"""What a click, a Shift-click and a search do to the ticks."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import tempfile
import unittest
import unittest.mock
from pathlib import Path

from gui_prefs import default_config_path
from ui_app import App
from ui_lists import LIBRARY, TRACKS, Lists, library_xml, track


class TickingCase(unittest.TestCase):
    """Without preferences: a sort or a divider of another test must not be here."""

    def setUp(self) -> None:
        default_config_path().unlink(missing_ok=True)

    def lists(self, xml: str = LIBRARY, app: App | None = None) -> Lists:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        lists = Lists(app or App().start(), Path(folder.name) / "rekordbox.xml")
        lists.load(xml)
        return lists


class PlaylistTicks(TickingCase):
    def test_nothing_is_ticked_and_every_folder_open_at_first(self) -> None:
        lists = self.lists()
        self.assertEqual(
            lists.playlists(),
            [". Tour/", "  . Warm up", "  . Late/", "    . Peak", "    . After", ". Radio"],
        )
        self.assertEqual(lists.tracks(), [])

    def test_a_click_ticks_and_a_second_unticks(self) -> None:
        lists = self.lists()
        lists.tick("Radio")
        self.assertIn("x Radio", lists.playlists())
        self.assertEqual(lists.tracks(), ["x Radio, 2 tracks", "  x 1 Bo - Drift", "  x 2 Cy - Cinder"])
        lists.tick("Radio")
        self.assertIn(". Radio", lists.playlists())
        self.assertEqual(lists.tracks(), [])

    def test_a_folder_ticks_all_inside_and_unticks_when_all_are(self) -> None:
        lists = self.lists()
        lists.tick("Peak")
        self.assertEqual(
            lists.playlists(),
            ["~ Tour/", "  . Warm up", "  ~ Late/", "    x Peak", "    . After", ". Radio"],
        )
        lists.tick("Tour")
        self.assertEqual(
            lists.playlists(),
            ["x Tour/", "  x Warm up", "  x Late/", "    x Peak", "    x After", ". Radio"],
        )
        lists.tick("Tour")
        self.assertEqual(lists.ticked(), {})

    def test_picked_tracks_come_back_with_their_playlist(self) -> None:
        lists = self.lists()
        lists.tick("Peak")
        lists.tick_track("Peak", "Amber")
        self.assertIn("    ~ Peak", lists.playlists())
        self.assertIn("~ Tour/", lists.playlists())
        lists.tick("Peak")
        self.assertIn("    . Peak", lists.playlists())
        lists.tick("Peak")
        self.assertEqual(lists.ticked(), {"Peak": ("3",)})
        lists.tick("After")  # the others keep theirs
        self.assertEqual(lists.ticked(), {"Peak": ("3",), "After": ("1", "4")})

    def test_a_folder_with_a_partly_ticked_playlist_never_refills_it(self) -> None:
        lists = self.lists()
        lists.tick("Late")
        lists.tick_track("Peak", "Amber")
        lists.tick("Late")
        self.assertEqual(lists.ticked(), {})
        lists.tick("Late")
        self.assertEqual(lists.ticked(), {"Peak": ("3",), "After": ("1", "4")})

    def test_a_playlist_without_ticked_tracks_looks_unticked_and_ticks_in_one_click(self) -> None:
        lists = self.lists()
        lists.tick("Peak")
        lists.tick_group("Peak")
        self.assertIn("    . Peak", lists.playlists())
        self.assertEqual(lists.tracks()[0], ". Peak, 2 tracks")
        lists.tick("Peak")
        self.assertEqual(lists.ticked(), {"Peak": ("3", "4")})

    def test_menu_asks_for_all_or_nothing_of_a_partly_ticked_playlist(self) -> None:
        lists = self.lists()
        lists.tick("Peak")
        lists.tick_track("Peak", "Amber")
        lists.tick("Peak", on=True)
        self.assertEqual(lists.ticked(), {"Peak": ("3", "4")})
        lists.tick("Peak", on=False)
        lists.tick("Peak", on=False)
        self.assertEqual(lists.ticked(), {})

    def test_only_this_one_drops_the_others_hidden_ones_too(self) -> None:
        lists = self.lists()
        lists.tick("Warm up", "Peak")
        lists.app.do("searchPlaylists", query="radio")
        lists.app.do("tickOnly", id=lists.playlist("Radio"))
        self.assertEqual(lists.ticked(), {"Radio": ("2", "3")})
        lists.app.do("searchPlaylists", query="")
        lists.app.do("tickOnly", id=lists.playlist("Late"))
        self.assertEqual(list(lists.ticked()), ["Peak", "After"])

    def test_shift_click_gives_the_rows_between_the_new_state(self) -> None:
        lists = self.lists()
        lists.tick("Peak")
        lists.tick("Radio", through=True)
        self.assertEqual(
            lists.playlists(),
            ["~ Tour/", "  . Warm up", "  x Late/", "    x Peak", "    x After", "x Radio"],
        )
        lists.tick("Peak", through=True)  # upwards, and unticking
        self.assertEqual(lists.ticked(), {})

    def test_shift_click_over_an_open_folder_ticks_only_the_rows_reached(self) -> None:
        lists = self.lists()
        lists.tick("Warm up")
        lists.tick("Peak", through=True)
        self.assertEqual(list(lists.ticked()), ["Warm up", "Peak"])

    def test_shift_click_over_a_closed_folder_ticks_what_is_inside(self) -> None:
        lists = self.lists()
        lists.app.do("foldPlaylist", id=lists.playlist("Late"), open=False)
        lists.tick("Warm up")
        lists.tick("Radio", through=True)
        self.assertEqual(list(lists.ticked()), ["Warm up", "Peak", "After", "Radio"])

    def test_shift_click_without_a_row_to_start_from_is_a_click(self) -> None:
        lists = self.lists()
        lists.tick("Radio", through=True)
        self.assertEqual(list(lists.ticked()), ["Radio"])
        lists.tick("Warm up")
        lists.app.do("searchPlaylists", query="radio")  # hides that row
        lists.tick("Radio", through=True)
        self.assertEqual(list(lists.ticked()), ["Warm up"])

    def test_select_all_ticks_what_is_found_and_keeps_the_rest(self) -> None:
        lists = self.lists()
        lists.tick("Warm up")
        lists.app.do("searchPlaylists", query="radio")
        lists.app.do("tickAllPlaylists")
        self.assertEqual(list(lists.ticked()), ["Warm up", "Radio"])
        self.assertEqual(lists.state["playlists"]["summary"], "2 of 4")

    def test_clear_selection_also_clears_what_the_search_hides(self) -> None:
        lists = self.lists()
        lists.tick("Warm up", "Peak")
        lists.tick_track("Peak", "Amber")
        lists.app.do("searchPlaylists", query="radio")
        lists.app.do("clearPlaylists")
        self.assertEqual(lists.ticked(), {})
        lists.app.do("searchPlaylists", query="")
        lists.tick("Peak")
        self.assertEqual(lists.ticked(), {"Peak": ("3", "4")}, "a new start")

    def test_a_click_while_searching_keeps_hidden_ticks(self) -> None:
        lists = self.lists()
        lists.tick("Warm up")
        lists.app.do("searchPlaylists", query="peak")
        self.assertEqual(lists.playlists(), [". Tour/", "  . Late/", "    . Peak"])
        lists.tick("Late")  # only what is found in the folder
        self.assertEqual(lists.playlists(), ["x Tour/", "  x Late/", "    x Peak"])
        lists.app.do("searchPlaylists", query="")
        self.assertEqual(
            lists.playlists(),
            ["~ Tour/", "  x Warm up", "  ~ Late/", "    x Peak", "    . After", ". Radio"],
        )


class TrackTicks(TickingCase):
    def test_a_click_leaves_one_track_out_and_puts_it_back(self) -> None:
        lists = self.lists()
        lists.tick("Warm up")
        self.assertEqual(
            lists.tracks(),
            ["x Warm up, 3 tracks", "  x 1 Ada - Ember", "  x 2 Bo - Drift", "  x 3 (missing track)"],
        )
        lists.tick_track("Warm up", "Drift")
        self.assertEqual(lists.tracks()[0], "~ Warm up, 3 tracks")
        self.assertEqual(lists.ticked(), {"Warm up": ("1", "99")})
        lists.tick_track("Warm up", "Drift")
        self.assertEqual(lists.tracks()[0], "x Warm up, 3 tracks")

    def test_the_same_track_is_ticked_for_each_playlist_by_itself(self) -> None:
        lists = self.lists()
        lists.tick("Warm up", "After")
        lists.tick_track("After", "Ember")
        self.assertEqual(lists.ticked(), {"Warm up": ("1", "2", "99"), "After": ("4",)})

    def test_shift_click_goes_across_playlists(self) -> None:
        lists = self.lists()
        lists.tick("Warm up", "Peak", "Radio")
        lists.tick_track("Warm up", "Drift")
        lists.tick_track("Peak", "Cinder", through=True)
        self.assertEqual(lists.ticked(), {"Warm up": ("1",), "Peak": ("4",), "Radio": ("2", "3")})
        lists.app.do("foldGroup", id=lists.group("Peak"), open=False)
        lists.tick_track("Radio", "Drift")
        lists.tick_track("Warm up", "Ember", through=True)
        self.assertEqual(lists.ticked(), {"Radio": ("3",)}, "a closed playlist counts whole")

    def test_ticks_survive_a_search(self) -> None:
        lists = self.lists()
        lists.tick("Warm up", "Radio")
        lists.tick_track("Warm up", "Ember")
        lists.app.do("searchTracks", query="drift")
        self.assertEqual(
            lists.tracks(),
            ["x Warm up, 1 of 3 tracks", "  x 2 Bo - Drift", "x Radio, 1 of 2 tracks", "  x 1 Bo - Drift"],
        )
        lists.tick_group("Warm up")  # only the shown track
        lists.app.do("searchTracks", query="no such track")
        lists.app.do("searchTracks", query="")
        self.assertEqual(lists.ticked(), {"Warm up": ("99",), "Radio": ("2", "3")})

    def test_a_playlist_ticked_during_a_search_starts_with_all_its_tracks(self) -> None:
        lists = self.lists()
        lists.app.do("searchTracks", query="ember")
        lists.tick("Warm up")
        self.assertEqual(lists.ticked(), {"Warm up": ("1", "2", "99")})

    def test_select_all_and_none_for_tracks(self) -> None:
        lists = self.lists()
        lists.tick("Warm up", "Radio")
        lists.app.do("searchTracks", query="cinder")
        lists.app.do("clearTracks")
        self.assertEqual(lists.ticked(), {}, "hidden ones too")
        lists.app.do("tickAllTracks")
        self.assertEqual(lists.ticked(), {"Radio": ("3",)}, "only the shown ones")

    def test_counter_counts_a_track_once_and_not_the_unknown_playlist(self) -> None:
        lists = self.lists(library_xml([*TRACKS, track(5, "Stray")], [("A", [1, 2]), ("B", [2])]))
        self.assertEqual(lists.state["library"]["playlists"], 2)
        lists.tick("A", "B", "Unknown")
        summary = lambda: lists.state["tracks"]["summary"]  # noqa: E731
        self.assertEqual(summary(), "2 different tracks selected")
        self.assertEqual(lists.state["playlists"]["summary"], "2 of 2")
        lists.app.do("searchTracks", query="ember")
        self.assertEqual(summary(), "2 different tracks selected")
        self.assertEqual(lists.state["tracks"]["hidden"], "1 hidden by the search")
        lists.app.do("clearTracks")
        self.assertEqual(summary(), "No tracks selected")
        self.assertEqual(lists.state["tracks"]["hidden"], "")

    def test_a_track_twice_in_a_playlist_is_two_rows_with_one_tick(self) -> None:
        lists = self.lists(library_xml(TRACKS, [("A", [1, 2, 1])]))
        lists.tick("A")
        rows = lists.state["trackRows"]
        first, _other, again = lists.state["groups"][lists.group("A")]["rows"]
        self.assertEqual((rows[first]["twin"], rows[again]["twin"]), ("", first))
        self.assertEqual(lists.app.app.library.row_id(("", "A"), "1"), first)
        lists.app.do("tickTrack", id=again)
        self.assertEqual(lists.tracks(), ["~ A, 3 tracks", "  . 1 Ada - Ember", "  x 2 Bo - Drift", "  . 3 Ada - Ember"])


class Guards(TickingCase):
    def test_nothing_changes_while_converting_but_looking_around_works(self) -> None:
        lists = self.lists()
        lists.tick("Warm up")
        before = lists.playlists(), lists.tracks()
        with unittest.mock.patch.object(type(lists.app.app.conversion), "busy", True):
            lists.tick("Radio")
            lists.tick_track("Warm up", "Drift")
            for action in ("tickAllPlaylists", "clearPlaylists", "tickAllTracks", "clearTracks", "reloadLibrary"):
                lists.app.do(action)
            lists.app.do("tickOnly", id=lists.playlist("Radio"))
            lists.app.do("sortTracks", column="track")
            self.assertEqual((lists.playlists(), lists.tracks()), before)
            lists.app.do("foldGroup", id=lists.group("Warm up"), open=False)
            self.assertEqual(lists.tracks(), ["x Warm up, 3 tracks…"])

    def test_clicks_on_rows_that_are_gone_do_nothing(self) -> None:
        lists = self.lists()
        lists.tick("Radio")
        playlist, group, row = lists.playlist("Peak"), lists.group("Radio"), lists.track("Radio", "Drift")
        lists.load(LIBRARY)  # the same names, but another library
        for action, id in (
            ("tickPlaylist", playlist), ("tickOnly", playlist), ("tickTrack", group), ("tickTrack", row),
        ):
            lists.app.do(action, id=id)
        lists.app.do("foldPlaylist", id=playlist, open=False)
        lists.app.do("foldGroup", id=group, open=False)
        self.assertEqual(lists.ticked(), {})

    def test_a_click_on_a_row_the_search_has_hidden_does_nothing(self) -> None:
        lists = self.lists()
        lists.tick("Radio")
        row = lists.track("Radio", "Drift")
        lists.app.do("searchTracks", query="cinder")
        lists.app.do("tickTrack", id=row)
        self.assertEqual(lists.ticked(), {"Radio": ("2", "3")})

    def test_one_tick_sends_only_that_tick(self) -> None:
        many = [track(n, f"Song {n}") for n in range(1, 301)]
        lists = self.lists(library_xml(many, [("Big", range(1, 301))]))
        lists.tick("Big")
        sent: list = []
        push = lists.app.host.push
        with unittest.mock.patch.object(lists.app.host, "push", lambda p: (sent.append(p), push(p))):
            lists.tick_track("Big", "Song 7")
        self.assertEqual(len(sent), 1)
        self.assertEqual(set(sent[0].get("set", {})), {"tracks", "convert"})
        self.assertEqual(set(sent[0]["merge"]), {"playlistTicks", "groupTicks", "trackTicks"})
        self.assertEqual(sent[0]["merge"]["trackTicks"], {lists.track("Big", "Song 7"): None})


if __name__ == "__main__":
    unittest.main()
