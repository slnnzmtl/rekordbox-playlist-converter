#!/usr/bin/env python3
"""Managing the converted library in a browser."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import threading
import unittest
from pathlib import Path
from typing import Any

from cli_error import CliError
from ui_app import PageApp, PageTestCase
from ui_lists import LIBRARY, library_xml, track
from ui_manage import TREE, Managed, ManageCase, to_trash

PLAYLISTS, TRACKS = "#playlist-list", "#track-list"
TRASH = "button:has-text('Move to Trash…')"
SMALL = {"width": 720, "height": 560}

# Texts cut without an ellipsis, buttons outside the window or over each other.
FAULTS = """() => {
    const bad = [];
    const seen = [...document.querySelectorAll('button, input, h1, h2, p, .clip, .cell')]
        .filter((e) => e.getClientRects().length && !e.closest('#menu'));
    for (const e of seen) {
        const b = e.getBoundingClientRect();
        if (b.width && (b.left < 0 || b.right > innerWidth + 0.5)) bad.push('outside: ' + e.textContent);
        if (e.closest('.list')) continue;
        if (b.top < 0 || b.bottom > innerHeight + 0.5) bad.push('outside: ' + e.textContent);
        if (e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).textOverflow !== 'ellipsis' && e.tagName !== 'INPUT')
            bad.push('cut: ' + e.textContent);
    }
    const tools = [...document.querySelectorAll('#top button, #middle button, input, h1, h2')]
        .filter((e) => !e.closest('.list') && !e.closest('.dialog') && e.getClientRects().length);
    tools.forEach((a, i) => tools.slice(i + 1).forEach((b) => {
        const x = a.getBoundingClientRect(), y = b.getBoundingClientRect();
        if (x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom - 1 && y.top < x.bottom - 1)
            bad.push(`over each other: ${a.textContent} / ${b.textContent}`);
    }));
    for (const row of document.querySelectorAll('.list .rows > *')) {
        const cells = [...row.querySelectorAll('.cell, .clip, .link')].filter((e) => !e.querySelector('.cell, .clip, .link'));
        cells.forEach((a, i) => cells.slice(i + 1).forEach((b) => {
            const x = a.getBoundingClientRect(), y = b.getBoundingClientRect();
            if (x.left < y.right - 1 && y.left < x.right - 1 && x.top < y.bottom - 1 && y.top < x.bottom - 1)
                bad.push(`over each other: ${a.textContent} / ${b.textContent}`);
        }));
    }
    return bad;
}"""


class ManagePageCase(PageTestCase, ManageCase):
    def show(self, **options: Any) -> tuple[Managed, PageApp]:
        app = self.open().start()
        return self.managed(app, **options), app

    def row(self, app: PageApp, where: str, text: str) -> Any:
        return app.page.locator(f"{where} .rows > *", has_text=text).first

    def click(self, app: PageApp, where: str, text: str, **options: Any) -> None:
        self.row(app, where, text).click(**options)
        app.settle()

    def focus(self, app: PageApp) -> str:
        return app.page.evaluate("document.activeElement.id || document.activeElement.innerText")

    def menu(self, app: PageApp, where: str, text: str) -> list[str]:
        self.click(app, where, text, button="right")
        return app.page.locator("[role=menuitem]").all_inner_texts()

    def choose(self, app: PageApp, item: str) -> None:
        app.page.get_by_role("menuitem", name=item, exact=True).click()
        app.settle()


class WindowTests(ManagePageCase):
    def test_the_bar(self) -> None:
        managed, app = self.show()
        top = app.text("#top")
        for text in ("Managing the converted library", "Nothing changes on disk until you save.", "Cancel"):
            self.assertIn(text, top)
        save = app.page.get_by_role("button", name="Save changes")
        self.assertTrue(save.is_disabled())
        self.assertEqual(app.page.locator("#bottom").inner_text().strip(), "")
        self.click(app, PLAYLISTS, "Radio")
        app.click("text=Remove this playlist…")
        self.assertIn("1 change waiting", app.text("#top"))
        self.assertTrue(save.is_enabled())

    def test_a_click_opens_one_playlist_and_command_more(self) -> None:
        managed, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        self.click(app, PLAYLISTS, "Peak")
        self.assertIn("  x Peak", managed.playlists())
        self.assertIn(". Radio", managed.playlists())
        self.click(app, PLAYLISTS, "Radio", modifiers=["Meta"])
        self.assertEqual(app.page.locator(f"{PLAYLISTS} .picked").count(), 2)
        self.click(app, PLAYLISTS, "Peak", modifiers=["Meta"])
        self.assertEqual(app.page.locator(f"{PLAYLISTS} .picked").all_inner_texts()[0].split(), ["Radio", "2"])
        self.click(app, PLAYLISTS, "Warm up")
        self.click(app, PLAYLISTS, "Radio", modifiers=["Shift"])
        self.assertEqual(app.page.locator(f"{PLAYLISTS} .picked:not(.folder)").count(), 3)
        self.assertEqual(app.page.locator(f"{PLAYLISTS} [role=checkbox]").count(), 0)

    def test_struck_through_with_undo(self) -> None:
        managed, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        self.click(app, TRACKS, "Cinder")
        self.assertIn("1 track selected", app.text("#middle"))
        app.click(TRASH)
        row = self.row(app, TRACKS, "Cinder")
        self.assertIn("To Trash on save", row.inner_text())
        self.assertIn("To Trash on save", row.get_attribute("title"))
        line = "e => getComputedStyle(e.querySelector('.cell-track > *')).textDecorationLine"
        self.assertEqual(row.evaluate(line), "line-through")
        self.assertEqual(self.row(app, TRACKS, "Amber").evaluate(line), "none")
        row.click()
        app.settle()
        self.assertEqual(managed.state["trackTicks"], {})
        row.get_by_role("button", name="Undo").click()
        app.settle()
        self.assertFalse(app.app.manage.dirty)
        self.assertEqual(row.evaluate(line), "none")

    def test_undo_of_a_playlist_does_not_open_it(self) -> None:
        managed, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        app.click("text=Remove this playlist…")
        self.click(app, PLAYLISTS, "Peak")
        self.row(app, PLAYLISTS, "Radio").get_by_role("button", name="Undo").click()
        app.settle()
        self.assertFalse(app.app.manage.dirty)
        self.assertIn("  x Peak", managed.playlists())
        self.assertIn(". Radio", managed.playlists())

    def test_the_focus_is_never_lost(self) -> None:
        managed, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        self.click(app, TRACKS, "Cinder")
        app.click(".actions button:has-text('Remove from playlist')")
        self.assertEqual(self.focus(app), "track-list")
        self.row(app, TRACKS, "Cinder").get_by_role("button", name="Undo").click()
        app.settle()
        self.assertEqual(self.focus(app), "track-list")
        app.click("text=Remove this playlist…")
        self.assertEqual(self.focus(app), "track-list")

    def test_keys_alone_are_enough(self) -> None:
        managed, app = self.show()
        app.page.locator(PLAYLISTS).focus()
        for key in ("Home", "ArrowDown", "ArrowDown", "Space"):
            app.press(key)
        self.assertIn("  x Peak", managed.playlists())
        app.page.locator(TRACKS).focus()
        for key in ("Home", "ArrowDown", "Space"):
            app.press(key)
        self.assertEqual(managed.tracks()[1], "  x Ember")
        app.page.locator(".actions button").first.focus()
        app.press("Enter")
        self.assertEqual(managed.tracks()[1], "  . Ember [Removed on save]")

    def test_back_where_the_lists_were(self) -> None:
        tree = [(f"List {n:02}", [n]) for n in range(1, 60)]
        app = self.open().start()
        managed = self.closed(app)
        managed.load(library_xml([track(n, f"Song {n}") for n in range(1, 60)], tree))
        app.click("text=Select all")
        for where, down in ((PLAYLISTS, 700), (TRACKS, 900)):
            app.page.evaluate("([w, y]) => { document.querySelector(w).scrollTop = y; }", [where, down])
        app.settle()
        app.do("openManage")
        self.click(app, PLAYLISTS, "Radio")
        self.assertEqual(app.page.evaluate("document.querySelector('#playlist-list').scrollTop"), 0)
        app.press("Escape")
        self.assertFalse(app.app.manage.active)
        for where, down in ((PLAYLISTS, 700), (TRACKS, 900)):
            self.assertEqual(app.page.evaluate("(w) => document.querySelector(w).scrollTop", where), down)


class MenuTests(ManagePageCase):
    def test_menu_of_a_track(self) -> None:
        managed, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        self.click(app, TRACKS, "Amber")
        self.assertEqual(
            self.menu(app, TRACKS, "Cinder"), ["Show in Finder", "Remove from playlist", "Move to Trash"]
        )
        self.assertEqual(managed.tracks(), ["Radio", "  x Cinder", "  . Amber"], "that row alone")
        self.choose(app, "Show in Finder")
        self.assertEqual(app.host.revealed, [self.library / "WAV" / "Cinder.wav"])
        self.menu(app, TRACKS, "Cinder")
        self.choose(app, "Remove from playlist")
        self.assertEqual(managed.tracks()[1], "  . Cinder [Removed on save]")
        self.assertEqual(self.menu(app, TRACKS, "Cinder"), ["Show in Finder", "Undo"])
        self.choose(app, "Undo")
        self.click(app, TRACKS, "Cinder")
        self.click(app, TRACKS, "Amber")
        self.menu(app, TRACKS, "Cinder")
        self.choose(app, "Move to Trash")
        self.assertEqual(managed.bar["changes"], "2 changes waiting", "all that is ticked")

    def test_unknown_tracks_are_in_no_playlist_to_remove_them_from(self) -> None:
        _managed, app = self.show()
        self.click(app, PLAYLISTS, "Unknown")
        self.assertEqual(self.menu(app, TRACKS, "Loose"), ["Show in Finder", "Move to Trash"])
        app.press("Escape")
        self.assertTrue(app.app.manage.active, "Escape only closed the menu")
        self.assertEqual(self.menu(app, PLAYLISTS, "Unknown"), [])

    def test_menu_of_a_playlist(self) -> None:
        managed, app = self.show()
        self.assertEqual(self.menu(app, PLAYLISTS, "Radio"), ["Remove playlist"])
        self.choose(app, "Remove playlist")
        self.assertIn(". Radio [Removed on save, 1 file to the Trash]", managed.playlists())
        self.assertEqual(self.menu(app, PLAYLISTS, "Radio"), ["Undo"])
        self.choose(app, "Undo")
        self.assertEqual(managed.state["marks"], {})
        self.assertEqual(self.menu(app, PLAYLISTS, "Tour"), [])


class EscapeTests(ManagePageCase):
    def test_it_empties_the_search_first(self) -> None:
        _managed, app = self.show()
        app.click("[placeholder='Search playlists']")
        app.page.keyboard.type("ra")
        app.press("Escape")
        self.assertTrue(app.app.manage.active)
        self.assertEqual(app.page.locator("[placeholder='Search playlists']").input_value(), "")
        app.press("Escape")
        self.assertFalse(app.app.manage.active)
        self.assertIn("Convert", app.text("#bottom"))

    def test_it_asks_when_there_are_changes(self) -> None:
        managed, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        app.click("text=Remove this playlist…")
        app.press("Escape")
        self.assertEqual(app.dialog["title"], "Discard changes?")
        app.press("Escape")
        self.assertIsNone(app.dialog)
        self.assertTrue(app.app.manage.dirty)

    def test_leaving_gives_the_keyboard_to_the_lists(self) -> None:
        managed, app = self.show()
        self.click(app, PLAYLISTS, "Radio")
        app.click("text=Remove this playlist…")
        app.press("Escape")
        app.page.get_by_role("button", name="Discard changes").click()
        app.settle()
        self.assertFalse(app.app.manage.active)
        self.assertEqual(self.focus(app), "Open XML…")  # no library is open here


class ConfirmTests(ManagePageCase):
    def confirming(self, **options: Any) -> tuple[Managed, PageApp]:
        managed, app = self.show(**options)
        self.click(app, PLAYLISTS, "Radio")
        app.click("text=Remove this playlist…")
        app.click("text=Save changes")
        return managed, app

    def test_return_goes_back(self) -> None:
        managed, app = self.confirming()
        before = managed.disk.everything()
        self.assertIn("Move 1 converted file to the Trash?", app.text("[role=dialog]"))
        self.assertEqual(self.focus(app), "Back")
        app.press("Enter")
        self.assertIsNone(app.dialog)
        self.assertEqual(managed.disk.everything(), before)
        self.assertEqual(managed.bar["changes"], "1 change waiting")

    def test_return_goes_back_also_when_no_file_goes_to_the_trash(self) -> None:
        managed, app = self.show()
        managed.open("Radio")
        managed.pick("Radio", 1)
        app.do("removeTracks")
        before = managed.disk.everything()
        app.click("text=Save changes")
        self.assertIn("No file goes to the Trash.", app.text("[role=dialog]"))
        self.assertIn("Pressing Return goes back.", app.text("[role=dialog]"))
        app.press("Enter")
        self.assertIsNone(app.dialog)
        self.assertEqual(managed.disk.everything(), before)

    def test_save(self) -> None:
        managed, app = self.confirming()
        app.click("text=Save and move to Trash")
        self.assertNotIn("Radio", managed.disk.playlists())
        self.assertFalse(app.app.manage.active)
        self.assertIn("Saved", app.text())
        self.assertNotEqual(self.focus(app), "")

    def test_a_failed_save_and_a_second_try(self) -> None:
        managed, app = self.confirming()

        def fail(_folder: Path) -> None:
            raise CliError("Trash failed: it is full")

        self.trash_with(fail)
        app.click("text=Save and move to Trash")
        self.assertIn("Trash failed: it is full", app.text("[role=dialog]"))
        app.press("Enter")
        self.assertIn("1 change waiting", app.text("#top"))
        self.trash_with(to_trash)
        app.click("text=Save changes")
        app.click("text=Save and move to Trash")
        self.assertNotIn("Radio", managed.disk.playlists())

    def test_nothing_can_be_clicked_while_saving(self) -> None:
        managed, app = self.confirming()
        go, ready = threading.Event(), threading.Event()
        self.addCleanup(go.set)

        def slowly(folder: Path) -> None:
            ready.set()
            go.wait(20)
            to_trash(folder)

        self.trash_with(slowly)
        app.page.locator("text=Save and move to Trash").click()
        app.page.evaluate("1")
        app.step()
        self.assertTrue(ready.wait(20))
        app.page.evaluate("1")
        self.assertIn("Saving…", app.text("#top"))
        on = "#top button:enabled, .actions button:enabled, .remove button:enabled, .list .link:enabled"
        self.assertEqual(app.page.locator(on).count(), 0)
        app.page.keyboard.press("Escape")
        app.step()
        self.assertTrue(app.app.manage.active)
        go.set()
        app.settle()
        self.assertFalse(app.app.manage.active)

    def test_a_long_list_scrolls_and_draws_only_what_shows(self) -> None:
        names = {n: f"Song {n}" for n in range(1, 401)}
        managed, app = self.show(names=names, tree=[("Radio", list(names))])
        app.page.set_viewport_size(SMALL)
        self.click(app, PLAYLISTS, "Radio")
        app.click("text=Remove this playlist…")
        app.click("text=Save changes")
        self.assertIn("Move 400 converted files", app.text("[role=dialog]"))
        self.assertLess(app.page.locator("#confirm-list .rows > *").count(), 60)
        app.page.evaluate("document.querySelector('#confirm-list').scrollTop = 1e6")
        app.settle()
        self.assertIn("Song 400", app.text("#confirm-list"))
        self.assertEqual(app.page.evaluate(FAULTS), [])
        for name in ("Back", "Save and move to Trash"):
            self.assertTrue(app.page.get_by_role("button", name=name).is_visible())


class LayoutTests(ManagePageCase):
    def test_nothing_overlaps_with_long_names(self) -> None:
        long = "A Name That Goes On And On " * 5 + "And On"
        names = {1: long, 2: "Short", 3: "Ünïcode 長い名前" * 6}
        tree = [("The " + long + "/", [(long, [1, 2, 3])]), ("Radio", [1, 2, 3]), *TREE[2:]]
        app = self.open().start()
        managed = self.managed(app, names=names, tree=tree)
        for width, height in ((1280, 860), (1000, 700), (901, 600), (900, 600), (720, 560)):
            with self.subTest(width):
                app.page.set_viewport_size({"width": width, "height": height})
                managed.open(long, "Radio")
                self.assertEqual(app.page.evaluate(FAULTS), [])
                managed.pick("Radio", 1)
                app.do("removeTracks")
                app.do("removePlaylists", id=managed.playlist(long))
                app.settle()
                self.assertEqual(app.page.evaluate(FAULTS), [])
                app.do("saveManage")
                self.assertEqual(app.page.evaluate(FAULTS), [])
                app.answer("cancel")
                managed.undo(managed.row("Radio", 1))
                managed.undo(managed.playlist(long))

    def test_a_wide_sidebar_leaves_names_and_undo_in_view(self) -> None:
        managed, app = self.show()
        app.do("movePlaylistDivider", width=2000)
        managed.open("Radio")
        managed.pick("Radio", 1)
        app.do("trashTracks")
        for width in (901, 1000, 1120, 1600):
            app.page.set_viewport_size({"width": width, "height": 700})
            app.settle()
            with self.subTest(width):
                self.assertEqual(app.page.evaluate(FAULTS), [])
                name = app.page.locator(f"{TRACKS} .track .cell-track").first.bounding_box()
                self.assertGreater(name["width"], 130)

    def test_one_click_from_the_main_window(self) -> None:
        app = self.open().start()
        managed = self.closed(app)
        managed.load(LIBRARY)
        app.click("text=Manage converted library")
        self.assertTrue(app.app.manage.active)
        self.assertIn("Choose a playlist to see its converted tracks.", app.text("#middle"))
        self.assertNotEqual(self.focus(app), "")


if __name__ == "__main__":
    unittest.main()
