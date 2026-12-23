#!/usr/bin/env python3
"""The menu bar: what is in it, and when its items can be used."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import unittest
from unittest.mock import patch

from test_ui_startup import StartCase
from ui_app import App

from gui_prefs import load_preferences
from ui.desktop import DesktopHost
from ui.guides import USAGE
from ui.menu import Item, Menu

STATISTICS = ("Help", "Send Anonymous Usage Statistics")
FILE = ("Open…", "Reload", "Find", "Search for Rekordbox XML…")


class MenuTests(StartCase):
    def enabled(self, app: App) -> dict[str, bool]:
        return {title: app.menu_item("File", title).enabled for title in FILE}

    def test_items_and_shortcuts(self) -> None:
        app = self.app().start()
        shown = {
            menu.title: [i and (i.title, getattr(i, "key", "")) for i in menu.items]
            for menu in app.host.menus
        }
        self.assertEqual(shown, {
            "File": [
                ("Open…", "o"), ("Open Recent", ""), ("Reload", "r"), None, ("Find", "f"),
                None, ("Search for Rekordbox XML…", ""),
            ],
            "Help": [
                ("How to Use…", "?"), ("Check for Updates…", ""), None,
                ("Send Anonymous Usage Statistics", ""),
            ],
        })

    def test_every_item_does_something(self) -> None:
        app = self.app(source_xml=self.xml("a")).start()

        def walk(menu: Menu) -> None:
            for item in menu.items:
                if isinstance(item, Menu):
                    walk(item)
                elif item is not None:
                    self.assertTrue(item.action in app.app._actions or item.command, item)

        for menu in app.host.menus:
            walk(menu)

    def test_file_items_work_without_a_library(self) -> None:
        self.assertEqual(self.enabled(self.app().start()), dict.fromkeys(FILE, True))

    def test_file_items_are_grey_while_they_cannot_act(self) -> None:
        app = self.app(source_xml=self.xml("a")).start()
        recent = ("File", "Open Recent", "Clear Menu")
        off = dict.fromkeys(FILE, False)
        number = app.app.dialogs.message("Hello", "there")
        app.settle()
        self.assertEqual(self.enabled(app), off)
        self.assertFalse(app.menu_item(*recent).enabled)
        app.app.dialogs.close(number)
        app.settle()
        self.assertEqual(self.enabled(app), dict.fromkeys(FILE, True))
        with patch.object(type(app.app.conversion), "busy", True):
            app.app.touch("app")
            app.settle()
            self.assertEqual(self.enabled(app), off)
        app.app.manage.active = True
        app.app.touch("app")
        app.settle()
        self.assertEqual(self.enabled(app), {**off, "Find": True})

    def test_it_is_handed_over_only_when_it_changed(self) -> None:
        app = self.app().start()
        with patch.object(app.host, "set_menu") as set_menu:
            app.app.touch("app", "library")
            app.settle()
            set_menu.assert_not_called()
            app.do("openGuide")
            set_menu.assert_called_once()

    def test_statistics_are_turned_on_and_off(self) -> None:
        app = self.app(analytics="off").start()
        self.assertFalse(app.menu_item(*STATISTICS).checked)
        app.choose_menu(*STATISTICS)
        self.assertTrue(app.menu_item(*STATISTICS).checked)
        self.assertEqual(load_preferences()["analytics"], "on")
        app.choose_menu(*STATISTICS)
        self.assertFalse(app.menu_item(*STATISTICS).checked)
        self.assertEqual(load_preferences()["analytics"], "off")

    def test_statistics_that_cannot_be_stored_stay_as_they_were(self) -> None:
        app = self.app(analytics="on").start()
        with patch("ui.prefs.disable_analytics", side_effect=OSError("read-only")):
            app.choose_menu(*STATISTICS)
        self.assertIn("read-only", app.dialog["props"]["text"])
        self.assertTrue(app.menu_item(*STATISTICS).checked)

    def test_statistics_are_asked_in_one_place_at_a_time(self) -> None:
        app = self.app(first=True).start()
        self.assertFalse(app.menu_item(*STATISTICS).enabled)
        app.do("toggleStatistics")
        self.assertFalse(self.config.exists())

    def test_menu_names_in_the_guide_are_in_the_menu(self) -> None:
        guide = " ".join(
            text for section in USAGE.sections for step in section.steps
            for text in (step.title, step.body)
        )
        for title in ("Open…", "Reload", "Search for Rekordbox XML…"):
            self.assertIn(f"File → {title}", guide)
        for title in ("Check for Updates…", "Send Anonymous Usage Statistics"):
            self.assertIn(title, guide)
        app = self.app().start()
        for title in ("Check for Updates…", "Send Anonymous Usage Statistics"):
            self.assertIsInstance(app.menu_item("Help", title), Item)


class FileDialogTests(unittest.TestCase):
    """The menu bar works while a file dialog of macOS is open."""

    def test_a_second_file_dialog_counts_as_cancelled(self) -> None:
        import sys
        import types

        host, answers = DesktopHost(lambda _item: None, lambda: None), []

        def choose(title, _folder, *, directory):
            if title == "first":
                host.choose_folder("second", "", lambda path: answers.append(("second", path)))
            return title

        mac = types.SimpleNamespace(on_main=lambda task: task(), choose=choose)
        with patch.dict(sys.modules, {"ui.mac": mac}), patch("ui.mac", mac, create=True):
            host.choose_file("first", "", lambda path: answers.append(("first", path)))
            host.choose_file("third", "", lambda path: answers.append(("third", path)))
        self.assertEqual(answers, [("second", None), ("first", "first"), ("third", "third")])


if __name__ == "__main__":
    unittest.main()
