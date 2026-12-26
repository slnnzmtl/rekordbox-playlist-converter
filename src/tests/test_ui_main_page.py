#!/usr/bin/env python3
"""The main window in a browser: clicks, keys, scrolling, speed."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import json
import time
import unittest
import unittest.mock
from typing import Any

from test_ui_ticking import TickingCase
from ui_app import PageApp, PageTestCase
from ui_lists import LIBRARY, TRACKS, Lists, library_xml, track

PLAYLISTS, TRACK_LIST = "#playlist-list", "#track-list"


def many(tracks: int, playlists: int) -> str:
    """A large library, twenty playlists to a folder."""
    each = tracks // playlists
    names = [
        (f"Playlist {p}", range(p * each, (p + 1) * each)) for p in range(playlists)
    ]
    return library_xml(
        [track(n, f"Song number {n} (Extended Mix)", Artist=f"Artist {n % 700}") for n in range(tracks)],
        [(f"Folder {at // 20}/", names[at : at + 20]) for at in range(0, playlists, 20)],
    )


class PageCase(PageTestCase, TickingCase):
    def show(self, xml: str = LIBRARY, **options: Any) -> tuple[Lists, PageApp]:
        app = self.open(**options).start()
        return self.lists(xml, app), app

    def row(self, app: PageApp, where: str, text: str) -> Any:
        return app.page.locator(f"{where} .rows > *", has_text=text).first

    def click(self, app: PageApp, where: str, text: str, **options: Any) -> None:
        self.row(app, where, text).click(**options)
        app.settle()

    def shown(self, app: PageApp, where: str) -> list[str]:
        """The rows in view, as texts."""
        return app.page.evaluate(
            """(where) => {
                const box = document.querySelector(where).getBoundingClientRect();
                return [...document.querySelectorAll(where + " .rows > *")]
                    .filter((r) => { const b = r.getBoundingClientRect(); return b.bottom > box.top + 31 && b.top < box.bottom; })
                    .map((r) => r.innerText.replace(/\\s+/g, " ").trim());
            }""",
            where,
        )

    def cursor(self, app: PageApp, where: str) -> str:
        return app.page.locator(f"{where} .cursor").inner_text().split("\n")[0]

    def pause(self, app: PageApp) -> None:
        """Long enough after the last key for a search to be sent."""
        app.page.wait_for_timeout(200)
        app.settle()

    def focus(self, app: PageApp) -> str:
        return app.page.evaluate("document.activeElement.id || document.activeElement.innerText")

    def start_converting(self, lists: Lists) -> dict[str, str]:
        """What a conversion shows here; the answer is its statuses, to be changed."""
        app = lists.app
        statuses = {
            row: "waiting" for group in lists.state["tracks"]["order"]
            for row in lists.state["groups"][group]["rows"] if row in lists.state["trackTicks"]
        }
        for patch in (
            unittest.mock.patch.object(type(app.app.conversion), "busy", True),
            unittest.mock.patch.dict(app.app._builders, {"statuses": lambda: statuses}),
        ):
            patch.start()
            self.addCleanup(patch.stop)
        app.app.touch("app", "statuses")
        app.settle()
        return statuses


class ClickTests(PageCase):
    def test_a_click_anywhere_on_a_row_ticks_it(self) -> None:
        lists, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        self.click(app, PLAYLISTS, "After", position={"x": 90, "y": 10})
        self.assertEqual(list(lists.ticked()), ["After", "Radio"])
        app.click(f"{PLAYLISTS} [aria-label='Include Radio']")
        self.assertEqual(list(lists.ticked()), ["After"])
        self.click(app, TRACK_LIST, "Ember")
        self.assertEqual(lists.ticked(), {"After": ("4",)})
        app.click(f"{TRACK_LIST} [aria-label='Include all of After']")
        self.assertEqual(lists.ticked(), {"After": ("1", "4")})

    def test_shift_click_ticks_what_is_between(self) -> None:
        lists, app = self.show()
        self.click(app, PLAYLISTS, "Peak")
        self.click(app, PLAYLISTS, "Radio", modifiers=["Shift"])
        self.assertEqual(list(lists.ticked()), ["Peak", "After", "Radio"])
        app.click("[aria-label='Clear selection']")
        self.click(app, PLAYLISTS, "Warm up")
        self.click(app, TRACK_LIST, "Ember")
        self.click(app, TRACK_LIST, "missing track", modifiers=["Shift"])
        self.assertEqual({line[2] for line in lists.tracks()[1:]}, {"."})

    def test_arrows_fold_without_ticking(self) -> None:
        lists, app = self.show()
        self.row(app, PLAYLISTS, "Tour").locator(".fold").click()
        app.settle()
        self.assertEqual(lists.playlists(), [". Tour/…", ". Radio"])
        self.click(app, PLAYLISTS, "Radio")
        self.row(app, TRACK_LIST, "Radio").locator(".fold").click()
        app.settle()
        self.assertEqual(lists.tracks(), ["x Radio, 2 tracks…"])
        self.assertEqual(self.shown(app, TRACK_LIST), ["Radio 2 tracks"])

    def test_menu_of_a_playlist(self) -> None:
        lists, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        self.click(app, PLAYLISTS, "Warm up", button="right")
        self.assertEqual(app.text("[role=menu]").split("\n"), ["Only this playlist", "Tick"])
        app.page.get_by_role("menuitem", name="Only this playlist").click()
        app.settle()
        self.assertEqual(list(lists.ticked()), ["Warm up"])
        self.click(app, TRACK_LIST, "Ember")
        self.click(app, PLAYLISTS, "Warm up", button="right")
        self.assertEqual(app.text("[role=menu]").split("\n"), ["Only this playlist", "Tick all", "Untick"])
        app.page.get_by_role("menuitem", name="Tick all").click()
        app.settle()
        self.assertEqual(len(lists.ticked()["Warm up"]), 3)

    def test_control_click_on_a_mac_only_opens_the_menu(self) -> None:
        with unittest.mock.patch("sys.platform", "darwin"):
            lists, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        before = lists.ticked()
        for where, name in ((PLAYLISTS, "Radio"), (TRACK_LIST, "Drift")):
            # A Mac sends both: first the right-click, then a click with Control.
            self.row(app, where, name).dispatch_event("contextmenu")
            self.row(app, where, name).dispatch_event("click", {"ctrlKey": True})
            app.settle()
            self.assertEqual(lists.ticked(), before)
            self.assertEqual(app.page.locator("[role=menu]").count(), 1)
            app.press("Escape")

    def test_folding_gives_the_list_the_keyboard(self) -> None:
        _lists, app = self.show()
        self.row(app, PLAYLISTS, "Tour").locator(".fold").click()
        app.settle()
        self.assertEqual(self.focus(app), "playlist-list")
        app.press("ArrowRight")
        app.press("ArrowDown")
        self.assertEqual(self.cursor(app, PLAYLISTS), "Warm up")

    def test_the_whole_path_shows_on_hover(self) -> None:
        lists, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        row = next(r for r in lists.state["trackRows"].values() if r["title"].endswith("Drift"))
        self.assertTrue(row["path"].startswith("/"), row)
        self.assertIn(row["path"], self.row(app, TRACK_LIST, "Drift").get_attribute("title"))

    def test_menu_of_the_tracks_ticks_all_or_none(self) -> None:
        lists, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        self.assertEqual(self.focus(app), "playlist-list")
        for item, count in (("Untick all tracks", 0), ("Tick all tracks", 2), ("Untick", 1)):
            self.click(app, TRACK_LIST, "Drift", button="right")
            app.page.get_by_role("menuitem", name=item, exact=True).click()
            app.settle()
            self.assertEqual(len(lists.state["trackTicks"]), count, item)

    def test_links_and_heads(self) -> None:
        lists, app = self.show()
        app.click("text=Select all")
        self.assertEqual(len(lists.ticked()), 4)
        self.assertEqual(app.text("#left-pane .titles .figures"), "4 of 4")
        app.click("[aria-label='Clear selection']")
        self.assertEqual(lists.ticked(), {})
        self.click(app, PLAYLISTS, "Warm up")
        for direction in ("ascending", "descending", "none"):
            app.click(".head button:has-text('Track')")
            head = app.page.locator("[role=columnheader]", has_text="Track")
            self.assertEqual(head.get_attribute("aria-sort"), direction)

    def test_a_narrow_list_shows_the_rating_while_it_sorts(self) -> None:
        _lists, app = self.show(size=(720, 560))
        app.click("text=Select all")
        head = app.page.locator("[role=columnheader]", has_text="Rating")
        self.assertEqual(head.count(), 0)
        app.do("sortTracks", column="rating")
        self.assertEqual(head.get_attribute("aria-sort"), "ascending")
        for _ in range(2):
            app.click(".head button:has-text('Rating')")
        self.assertEqual(app.state["tracks"]["sort"], "")
        self.assertEqual(head.count(), 0)

    def test_only_text_is_drawn(self) -> None:
        nasty = "<img src=x onerror=alert(1)>"
        _lists, app = self.show(library_xml([track(1, nasty)], [(nasty, [1])]))
        self.click(app, PLAYLISTS, nasty)
        self.assertEqual(app.page.locator("img").count(), 0)
        self.assertIn(nasty, app.text(TRACK_LIST))


class KeyTests(PageCase):
    def test_playlists_by_keyboard(self) -> None:
        lists, app = self.show()
        app.page.locator(PLAYLISTS).focus()
        app.press("End")
        app.press("Space")
        self.assertEqual(list(lists.ticked()), ["Radio"])
        app.press("Home")
        app.press("ArrowRight")  # into the open folder
        self.assertEqual(self.cursor(app, PLAYLISTS), "Warm up")
        app.press("ArrowLeft")  # out again
        app.press("ArrowLeft")  # closes it
        self.assertEqual(lists.playlists(), [". Tour/…", "x Radio"])
        app.press("Space")
        self.assertEqual(len(lists.ticked()), 4)
        app.press("ArrowRight")
        self.assertEqual(len(lists.playlists()), 6)
        app.press("ArrowDown")
        app.press("ArrowDown")
        self.assertEqual(self.cursor(app, PLAYLISTS), "Late")
        self.assertEqual(self.focus(app), "playlist-list")

    def test_tracks_by_keyboard(self) -> None:
        lists, app = self.show()
        self.click(app, PLAYLISTS, "Warm up")
        app.page.locator(TRACK_LIST).focus()
        app.press("ArrowDown")
        app.press("Space")
        app.press("End")
        app.press("Shift+Space")
        self.assertEqual(lists.state["trackTicks"], {})
        app.press("ArrowLeft")
        app.press("ArrowLeft")
        self.assertEqual(lists.tracks(), [". Warm up, 3 tracks…"])
        self.assertEqual(self.cursor(app, TRACK_LIST), "Warm up")

    def test_menu_commands(self) -> None:
        lists, app = self.show()
        app.page.locator(PLAYLISTS).focus()
        app.host.command("selectAll")
        app.settle()
        self.assertEqual(len(lists.ticked()), 4)
        self.click(app, TRACK_LIST, "Ember")
        app.host.command("selectAll")
        app.settle()
        self.assertEqual(lists.state["trackTicks"].keys(), lists.state["trackRows"].keys())
        app.type("#tracks-search", "drift")
        app.host.command("find")
        app.settle()
        self.assertEqual(self.focus(app), "playlists-search")
        app.page.keyboard.type("radio")
        self.pause(app)
        app.host.command("selectAll")
        app.settle()
        app.page.keyboard.type("x")
        self.assertEqual(app.page.input_value("#playlists-search"), "x", "the text was selected")

    def test_find_again_goes_on_to_the_tracks(self) -> None:
        _lists, app = self.show()
        seen = []
        for _ in range(3):
            app.host.command("find")
            app.settle()
            seen.append(self.focus(app))
        self.assertEqual(seen, ["playlists-search", "tracks-search", "playlists-search"])

    def test_menu_commands_do_nothing_behind_a_dialog(self) -> None:
        lists, app = self.show()
        app.page.locator(PLAYLISTS).focus()
        app.app.dialogs.message("Look here", "First.")
        app.settle()
        for name in ("find", "selectAll"):
            app.host.command(name)
            app.settle()
            self.assertEqual(self.focus(app), "OK")
        self.assertEqual(lists.ticked(), {})

    def test_while_converting_keys_only_look_around(self) -> None:
        lists, app = self.show()
        self.click(app, PLAYLISTS, "Warm up")
        self.start_converting(lists)
        before = lists.ticked()
        app.page.locator(PLAYLISTS).focus()
        for key in ("End", "Space", "Shift+Space"):
            app.press(key)
        self.assertEqual(self.cursor(app, PLAYLISTS), "Radio")
        app.press("Tab")
        self.assertNotEqual(self.focus(app), "playlist-list")
        app.page.locator(TRACK_LIST).focus()
        for key in ("ArrowDown", "Space"):
            app.press(key)
        app.host.command("selectAll")
        app.settle()
        self.assertEqual(lists.ticked(), before)

    def test_menu_key_opens_the_menu_of_the_cursor(self) -> None:
        lists, app = self.show()
        app.page.locator(PLAYLISTS).focus()
        app.press("End")
        app.page.locator(PLAYLISTS).dispatch_event("contextmenu")
        app.settle()
        app.press("Enter")
        self.assertEqual(list(lists.ticked()), ["Radio"])


class SearchTests(PageCase):
    def test_search_waits_for_a_pause_and_escape_clears(self) -> None:
        lists, app = self.show()
        app.page.locator("#playlists-search").focus()
        with unittest.mock.patch.object(app.app, "send", wraps=app.app.send) as send:
            # All in one go: a slow machine would make pauses of its own.
            early = app.page.evaluate(
                """async () => {
                  const box = document.activeElement, api = window.pywebview.api, send = api.send;
                  let sent = 0;
                  api.send = (...what) => { sent++; return send(...what); };
                  for (const letter of "radio") {
                    box.value += letter;
                    box.dispatchEvent(new Event("input", {bubbles: true}));
                  }
                  await new Promise((r) => setTimeout(r, 40));
                  const early = sent;
                  api.send = send;
                  return early;
                }"""
            )
            self.assertEqual(early, 0, "it waits for a pause")
            self.pause(app)
        self.assertEqual([c.args for c in send.call_args_list], [("searchPlaylists", {"query": "radio"})])
        self.assertEqual(self.shown(app, PLAYLISTS), ["Radio 2"])
        app.press("ArrowDown")
        app.press("Space")
        self.assertEqual(list(lists.ticked()), ["Radio"])
        app.page.locator("#playlists-search").focus()
        app.press("Escape")
        self.assertEqual(len(self.shown(app, PLAYLISTS)), 6)
        self.assertEqual(self.focus(app), "playlists-search")

    def test_ticks_that_the_search_hides_are_told_in_a_small_window_too(self) -> None:
        lists, app = self.show(many(4000, 4), size=(720, 560))
        app.do("tickAllPlaylists")
        app.type("[placeholder='Search tracks']", "Song number 7 ")
        self.pause(app)
        summary = app.page.locator(".heading .about .tone-warn")
        self.assertIn("hidden by the search", summary.inner_text())
        self.assertLessEqual(*summary.evaluate("(el) => [el.scrollWidth, el.clientWidth]"))

    def test_nothing_found_says_so(self) -> None:
        _lists, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        for name in ("playlists", "tracks"):
            app.type(f"#{name}-search", "zzz")
            self.pause(app)
            self.assertIn(f"No {name} match “zzz”.", app.text("#middle"))

    def test_an_old_answer_does_not_undo_what_is_typed(self) -> None:
        lists, app = self.show()
        app.type("#playlists-search", "ra")
        self.pause(app)
        app.app.library.search_playlists("late")  # not from the page: shown at once
        app.settle()
        self.assertEqual(app.page.input_value("#playlists-search"), "late")
        app.page.locator("#playlists-search").fill("pea")
        app.app.library.search_playlists("ra")
        app.settle()
        self.assertEqual(app.page.input_value("#playlists-search"), "pea")

    def test_another_library_empties_the_boxes(self) -> None:
        lists, app = self.show()
        app.type("#playlists-search", "radio")
        self.pause(app)
        lists.load(LIBRARY)
        self.assertEqual(app.page.input_value("#playlists-search"), "")
        self.assertEqual(len(self.shown(app, PLAYLISTS)), 6)


class ScreenTests(PageCase):
    def reload(self, app: PageApp) -> None:
        app.click("#library")
        app.click("[role=menuitem]:has-text('Reload')")

    def test_empty_window(self) -> None:
        app = self.open(size=(720, 560)).start()
        sent: list[str] = []
        with unittest.mock.patch.object(app.app, "send", lambda name, data=None: sent.append(name)):
            for text in ("Open XML…", "Find it for me", "How to export from Rekordbox"):
                app.page.get_by_role("button", name=text).click()
        self.assertEqual(sent, ["openLibrary", "findLibrary", "openGuide"])
        self.assertIn("No library open yet", app.text("#top"))

    def test_a_library_that_did_not_load(self) -> None:
        lists, app = self.show()
        lists.write("<broken")
        self.reload(app)
        self.assertIn("This library did not load", app.text("#middle"))
        self.assertIn("Invalid XML", app.text("[role=alert]"))
        self.assertIn("Did not load", app.text("#top"))
        lists.write(LIBRARY)
        app.click("#middle button:has-text('Reload')")
        self.assertEqual(len(self.shown(app, PLAYLISTS)), 6)
        self.assertEqual(self.focus(app), "playlist-list", "the button that had it is gone")

    def test_reload_keeps_the_focus_on_its_button(self) -> None:
        _lists, app = self.show()
        self.reload(app)
        self.assertEqual(self.focus(app), "library")

    def test_long_names_and_a_small_window_do_not_overlap(self) -> None:
        long = "A very long name that goes on and on " * 5
        lists, app = self.show(
            library_xml([track(1, long)], [(long + "/", [(long, [1])])]), size=(720, 560)
        )
        app.click("text=Select all")
        self.start_converting(lists)
        for selector in ("#library > *", ".panes > *", "#left-pane .titles > *", ".heading > *",
                         ".head > *", ".track > *", ".playlist:last-child > *"):
            boxes = [b.bounding_box() for b in app.page.locator(selector).all()]
            for left, right in zip(boxes, boxes[1:]):
                if right["y"] >= left["y"] + left["height"]:
                    continue  # on a line of its own
                self.assertLessEqual(left["x"] + left["width"], right["x"] + 9, selector)  # an arrow may touch
            self.assertLessEqual(boxes[-1]["x"] + boxes[-1]["width"], 721, selector)
        self.assertIn(long.strip(), app.page.locator(".track").get_attribute("title"))


class ConvertingTests(PageCase):
    def test_status_takes_the_place_of_the_rating(self) -> None:
        lists, app = self.show()
        app.click("text=Select all")
        self.click(app, TRACK_LIST, "Ember")
        statuses = self.start_converting(lists)
        group = lists.group("Warm up")
        ids = [i for i in lists.state["groups"][group]["rows"] if i in statuses]
        statuses[ids[0]], statuses[ids[1]] = "done", "missing"
        app.app.touch("statuses")
        app.settle()
        text = app.text(TRACK_LIST)
        self.assertNotIn("RATING", text.upper())
        self.assertIn("1 of 2 done, 1 not converted", text)
        self.assertIn("left-out", self.row(app, TRACK_LIST, "Ember").get_attribute("class"))
        self.assertIn("Locked while converting", app.text("#left-pane"))
        app.click("#library")
        self.assertEqual(app.page.locator("[role=menuitem]:enabled").count(), 0)
        app.press("Escape")
        before = lists.ticked()
        self.click(app, PLAYLISTS, "Radio", force=True)
        self.click(app, TRACK_LIST, "Drift", force=True)
        app.host.command("selectAll")
        app.settle()
        self.assertEqual(lists.ticked(), before)
        self.click(app, TRACK_LIST, "Drift", button="right", force=True)
        self.assertEqual(app.page.locator("[role=menu]").count(), 0)

    def test_the_list_follows_until_it_is_scrolled(self) -> None:
        lists, app = self.show(many(400, 20))
        app.click("text=Select all")
        statuses = self.start_converting(lists)
        ids = list(statuses)

        def convert(at: int) -> bool:
            """Whether track *at* is in view while it is converted."""
            for row in ids[:at]:
                statuses[row] = "done"
            statuses[ids[at]] = "converting"
            app.app.touch("statuses")
            app.settle()
            return any("Converting…" in line for line in self.shown(app, TRACK_LIST))

        self.assertIn("The list follows the conversion.", app.text("#middle"))
        self.assertTrue(convert(150))
        self.assertTrue(convert(300))
        app.page.locator(TRACK_LIST).hover()
        app.page.mouse.wheel(0, -4000)
        app.settle()
        self.assertFalse(convert(305))
        app.click("text=Follow the conversion")
        self.assertTrue(any("Converting…" in line for line in self.shown(app, TRACK_LIST)))
        self.assertTrue(convert(390))

    def test_a_page_loaded_during_a_conversion_follows_it(self) -> None:
        lists, app = self.show(many(400, 20))
        app.click("text=Select all")
        statuses = self.start_converting(lists)
        ids = list(statuses)
        for row in ids[:300]:
            statuses[row] = "done"
        statuses[ids[300]] = "converting"
        app.app.touch("statuses")
        app.settle()
        app.new_page()
        app.settle()
        self.assertIn("The list follows the conversion.", app.text("#middle"))
        self.assertTrue(any("Converting…" in line for line in self.shown(app, TRACK_LIST)))

    def test_a_track_twice_in_a_playlist_has_one_status(self) -> None:
        lists, app = self.show(library_xml(TRACKS, [("A", [1, 2, 1])]))
        app.click("text=Select all")
        statuses = self.start_converting(lists)
        statuses.clear()
        statuses[app.app.library.row_id(("", "A"), "1")] = "done"
        app.app.touch("statuses")
        app.settle()
        self.assertEqual(app.page.locator(".track", has_text="Done").count(), 2)
        self.assertIn("2 of 2 done", app.text(TRACK_LIST))


class DividerTests(PageCase):
    def width(self, app: PageApp) -> int:
        return round(app.page.locator("#left-pane").bounding_box()["width"])

    def test_default_is_a_quarter_within_limits(self) -> None:
        for size, want in (((720, 560), 220), ((1000, 600), 250), ((1600, 900), 320)):
            _lists, app = self.show(size=size)
            self.assertAlmostEqual(self.width(app), want, delta=1)

    def test_a_dragged_divider_stays_when_the_window_is_resized(self) -> None:
        _lists, app = self.show(size=(1000, 700))
        app.do("movePlaylistDivider", width=500)
        for window, want in ((1400, 500), (720, 250), (1000, 500)):
            app.page.set_viewport_size({"width": window, "height": 700})
            self.assertEqual(self.width(app), want)

    def test_drag_keys_and_double_click(self) -> None:
        _lists, app = self.show(size=(1000, 700))
        divider = app.page.locator(".divider")
        box = divider.bounding_box()
        app.page.mouse.move(box["x"], 400)
        app.page.mouse.down()
        app.page.mouse.move(box["x"] + 100, 420, steps=3)
        self.assertAlmostEqual(self.width(app), 350, delta=2)
        app.page.mouse.up()
        app.settle()
        self.assertAlmostEqual(app.state["playlists"]["width"], 350, delta=2)
        divider.focus()
        app.press("ArrowLeft")
        self.assertAlmostEqual(self.width(app), 334, delta=2)
        self.assertEqual(divider.get_attribute("aria-valuenow"), str(self.width(app)))
        app.page.mouse.move(box["x"] + 84, 400)
        app.page.mouse.down()
        app.page.mouse.move(2000, 400)
        app.page.mouse.up()
        app.settle()
        self.assertEqual(self.width(app), 530, "the tracks keep their room")
        app.page.mouse.dblclick(530, 400)
        app.settle()
        self.assertIsNone(app.state["playlists"]["width"])
        self.assertAlmostEqual(self.width(app), 250, delta=1)


class LookTests(PageCase):
    XML = library_xml(
        [track(1, "One", Kind="FLAC File"), track(2, "Two", Rating=255), track(3, "Three")],
        [("Tour/", [("Warm up", [1, 2, 3])]), ("Radio", [2])],
    )

    def test_no_control_is_drawn_by_the_system(self) -> None:
        """WebKit gives buttons, choices and search boxes an old look of its own."""
        _lists, app = self.show(self.XML)
        app.click("text=Select all")
        self.assert_own_look(app)
        app.app.dialogs.open("chooser", "Which?", {"paths": ["/a.xml", "/b.xml"]})
        app.settle()
        self.assertEqual(app.page.locator("[type=radio]").count(), 2)
        self.assert_own_look(app)

    def assert_own_look(self, app: PageApp) -> None:
        own = app.page.evaluate(
            """() => [...document.querySelectorAll("button, select, input")].filter((el) => {
                const s = getComputedStyle(el);
                return s.borderTopStyle === "outset" || s.borderTopStyle === "inset"
                    || (el.localName !== "button" && s.appearance !== "none");
            }).map((el) => el.outerHTML.slice(0, 80))"""
        )
        self.assertEqual(own, [])

    def test_boxes_are_in_one_line_and_tracks_equally_high(self) -> None:
        for size in ((720, 560), (1120, 760), (1600, 1000)):
            _lists, app = self.show(self.XML, size=size)
            app.click("text=Select all")
            boxes = app.page.locator(f"{TRACK_LIST} .box")
            self.assertEqual(boxes.count(), 6)
            self.assertEqual(len({b.bounding_box()["x"] for b in boxes.all()}), 1, size)
            heights = {r.bounding_box()["height"] for r in app.page.locator(f"{TRACK_LIST} .track").all()}
            self.assertEqual(heights, {36}, size)

    def test_the_tracks_have_the_most_room(self) -> None:
        _lists, app = self.show(self.XML, size=(1120, 760))
        app.click("text=Select all")
        self.assertGreaterEqual(app.page.locator(TRACK_LIST).bounding_box()["height"], 550)

    def test_the_library_menu_by_keyboard(self) -> None:
        _lists, app = self.show()
        app.page.locator("#library").focus()
        app.press("Enter")
        self.assertEqual(self.focus(app).split("\n")[0], "Open another…")
        for key, want in (("ArrowUp", "Reload"), ("ArrowDown", "Open another…"), ("End", "Reload"), ("Home", "Open another…")):
            app.press(key)
            self.assertEqual(self.focus(app).split("\n")[0], want, key)
        app.press("Escape")
        self.assertEqual(self.focus(app), "library")
        app.press("Enter")
        app.page.mouse.click(700, 400)
        app.settle()
        self.assertEqual(self.focus(app), "library", "closed by the mouse")
        with unittest.mock.patch.object(app.app, "send") as send:
            for key in ("Enter", "ArrowDown", "Enter"):
                app.press(key)
        send.assert_called_once_with("reloadLibrary", {})
        self.assertEqual(self.focus(app), "library")

    def test_the_hint_of_a_search_box_is_not_cut(self) -> None:
        _lists, app = self.show(self.XML, size=(720, 560))
        app.click("text=Select all")
        for divider in (200, 900):
            app.do("movePlaylistDivider", width=divider)
            room, needed = app.page.locator("#tracks-search").evaluate(
                """(box) => {
                  const s = getComputedStyle(box), c = document.createElement("canvas").getContext("2d");
                  c.font = `${s.fontSize} ${s.fontFamily}`;
                  return [box.getBoundingClientRect().width - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight),
                          c.measureText(box.placeholder).width];
                }"""
            )
            self.assertGreaterEqual(room, needed + 12, "an engine may keep room for the cross")

    def test_a_menu_stays_in_a_small_window(self) -> None:
        _lists, app = self.show(size=(720, 560))
        for name in ("library", "folder"):
            app.click(f"#{name}")
            menu, button = (app.page.locator(s).bounding_box() for s in ("[role=menu]", f"#{name}"))
            self.assertGreaterEqual(menu["y"], 0)
            self.assertLessEqual(menu["y"] + menu["height"], 560)
            self.assertTrue(
                menu["y"] >= button["y"] + button["height"] or menu["y"] + menu["height"] <= button["y"],
                "beside its button, not over it",
            )
            app.press("Escape")

    def test_what_happens_to_a_file_is_told_in_one_line(self) -> None:
        lists, app = self.show(self.XML, size=(1120, 760))
        self.click(app, PLAYLISTS, "Warm up")
        row = lists.track("Warm up", "One")
        for size, want in (((1120, 760), "FLAC 24-bit · 96 kHz → 48 kHz"), ((720, 560), "FLAC 96 → 48 kHz")):
            app.page.set_viewport_size({"width": size[0], "height": size[1]})
            data = {**app.state["trackRows"][row], "format": "FLAC", "source": "24-bit · 96 kHz",
                    "note": "48 kHz", "short": "96 → 48 kHz", "missing": False}
            app.page.evaluate("([id, row]) => ui.receive({merge: {trackRows: {[id]: row}}})", [row, data])
            app.settle()
            cell = self.row(app, TRACK_LIST, "One").locator(".cell-source")
            self.assertEqual(" ".join(cell.inner_text().split()), want)
            self.assertLessEqual(*cell.locator(".clip").evaluate("(e) => [e.scrollWidth, e.clientWidth]"))


class TitleBarTests(PageCase):
    def test_empty_places_at_the_top_move_the_window(self) -> None:
        with unittest.mock.patch("sys.platform", "darwin"):
            _lists, app = self.show()
        app.page.mouse.click(120, 10)
        app.page.mouse.dblclick(120, 10)
        app.settle()
        self.assertEqual(app.host.title_bar_uses[:2], [False, False])
        self.assertTrue(app.host.title_bar_uses[-1])
        app.host.title_bar_uses.clear()
        app.click("#tracks-search")
        app.page.mouse.click(120, 300)
        app.settle()
        self.assertEqual(app.host.title_bar_uses, [])

    def test_other_systems_have_a_title_bar_of_their_own(self) -> None:
        with unittest.mock.patch("sys.platform", "linux"):
            _lists, app = self.show()
        app.page.mouse.click(120, 10)
        app.settle()
        self.assertEqual(app.host.title_bar_uses, [])


class LargeLibraryTests(PageCase):
    def test_10000_tracks_in_200_playlists(self) -> None:
        lists, app = self.show(many(10_000, 200), size=(1280, 860))
        app.click("text=Select all")
        self.assertIn("10,000 selected", app.text("#middle"))
        self.assertLess(app.page.locator(f"{TRACK_LIST} .rows > *").count(), 60)
        row = lists.track("Playlist 0", "Artist 3 - Song number 3 (Extended Mix)")
        for name, payload in (
            ("tickTrack", {"id": row}), ("tickAllPlaylists", {}), ("clearTracks", {}), ("tickAllTracks", {}),
        ):
            with self.subTest(name):
                best = min(self.time(app, name, payload) for _ in range(5))
                self.assertLess(best, 100)

    def time(self, app: PageApp, name: str, payload: dict[str, Any]) -> float:
        """Milliseconds from the click to the page laid out anew.

        Playwright's way of handing over the change is not the app's, so it
        does not count; reading the JSON does.
        """
        before = {"tickAllPlaylists": "clearPlaylists", "tickAllTracks": "clearTracks", "clearTracks": "tickAllTracks"}
        if name in before:
            app.do(before[name])
        app.app.send(name, payload)
        start = time.perf_counter()
        app.loop.run_pending()
        changes = json.dumps(app.host.patches)
        python = (time.perf_counter() - start) * 1000
        app.host.patches.clear()
        page = app.page.evaluate(
            """(text) => {
                const start = performance.now();
                for (const patch of JSON.parse(text)) ui.receive(patch);
                document.body.getBoundingClientRect();
                return performance.now() - start;
            }""",
            changes,
        )
        app.settle()
        return python + page


if __name__ == "__main__":
    unittest.main()
