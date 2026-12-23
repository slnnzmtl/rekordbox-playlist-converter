#!/usr/bin/env python3
"""Welcome, guide, update notice and XML chooser, as drawn in a browser."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import unittest
from pathlib import Path

from test_ui_startup import StartCase
from ui_app import PageApp, PageTestCase

from gui_prefs import load_preferences
from ui.guides import STATISTICS_PRIVACY, USAGE, WELCOME
from ui.selfcheck import SelfCheck
from update_check import ReleaseInfo, UpdateCheckResult

SMALL = (720, 560)
FOCUSED = "document.activeElement.textContent"


class StartupPageTests(PageTestCase, StartCase):
    def welcome(self, **options) -> PageApp:
        app = self.open(**options)
        app.app.prefs.first_launch = True
        return app.start()

    def found(self, app: PageApp, paths: list[Path]) -> None:
        app.host.exports = paths
        app.do("findLibrary")

    def update(self, app: PageApp, notes: str) -> None:
        url = "https://github.com/x/releases/tag/v9"
        app.host.update = UpdateCheckResult.update_available(ReleaseInfo("9", "v9", url, notes))
        app.do("checkForUpdates")

    def test_welcome_says_everything_and_starts_on_return(self) -> None:
        app = self.welcome()
        text = app.text(".dialog")
        for step in WELCOME.sections[0].steps:
            self.assertIn(step.title, text)
            self.assertIn(step.body, text)
        for words in (WELCOME.title, WELCOME.intro, STATISTICS_PRIVACY, WELCOME.footer):
            self.assertIn(words, text)
        self.assertEqual(app.page.evaluate(FOCUSED), "Get started")
        app.press("Enter")
        self.assertIsNone(app.dialog)
        self.assertEqual(load_preferences()["analytics"], "on")

    def test_the_guide_gives_the_focus_back_to_welcome(self) -> None:
        app = self.welcome()
        app.page.get_by_role("button", name="Open full guide…").focus()
        app.do("openGuide")  # from the Help menu, over Welcome
        self.assertEqual(app.dialog["kind"], "guide")
        app.press("Escape")
        self.assertEqual(app.page.evaluate(FOCUSED), "Open full guide…")

    def test_the_box_is_ticked_by_mouse_text_and_keyboard(self) -> None:
        app = self.welcome()
        box = app.page.get_by_role("checkbox")
        seen = [box.get_attribute("aria-checked")]
        app.click(".welcome-offer .box")
        seen.append(box.get_attribute("aria-checked"))
        app.click("text=Help improve the app")
        seen.append(box.get_attribute("aria-checked"))
        box.focus()
        app.press("Space")
        seen.append(box.get_attribute("aria-checked"))
        self.assertEqual(seen, ["true", "false", "true", "false"])
        app.click("text=Get started")
        self.assertEqual(load_preferences()["analytics"], "off")

    def test_dialogs_fit_the_smallest_window(self) -> None:
        app = self.welcome(size=SMALL)
        self.check_fits(app)
        app.answer("start")
        app.do("openGuide")
        self.check_fits(app)
        app.press("Escape")
        self.update(app, "A long line of notes. " * 200)
        self.check_fits(app)
        app.press("Escape")
        path = Path("/" + "a-folder-with-a-very-long-name/" * 9 + "rekordbox.xml")
        self.found(app, [path] * 40)
        self.check_fits(app)

    def check_fits(self, app: PageApp) -> None:
        """Buttons in view, nothing wider than the dialog."""
        dialog = app.page.locator(".dialog")
        inside = dialog.bounding_box()
        self.assertGreaterEqual(inside["y"], 0)
        self.assertLessEqual(inside["y"] + inside["height"], SMALL[1])
        self.assertTrue(dialog.evaluate("(d) => d.scrollWidth <= d.clientWidth"))
        button = app.page.locator("[data-default]").bounding_box()
        self.assertLessEqual(button["y"] + button["height"], inside["y"] + inside["height"])

    def test_guide_has_every_step_and_jumps_to_a_section(self) -> None:
        app = self.open(size=SMALL).start()
        app.do("openGuide")
        text = app.text(".guide-text")
        for section in USAGE.sections:
            for step in section.steps:
                self.assertIn(step.title, text)
                self.assertIn(step.body, text)
        app.click(f"nav >> text={USAGE.sections[2].heading}")
        top = app.page.evaluate(
            """() => document.querySelectorAll(".guide section")[2].getBoundingClientRect().top
                     - document.querySelector(".guide-text").getBoundingClientRect().top"""
        )
        self.assertLess(abs(top), 5)

    def test_guide_scrolls_by_keyboard_at_once(self) -> None:
        app = self.open(size=SMALL).start()
        app.do("openGuide")
        where = "document.querySelector('.guide-text').scrollTop"
        seen = [app.page.evaluate(where)]
        for key in ("ArrowDown", "PageDown", "End"):
            app.press(key)
            seen.append(app.page.evaluate(where))
        self.assertEqual(seen, sorted(set(seen)))
        app.press("Home")
        self.assertEqual(app.page.evaluate(where), 0)
        self.assertEqual(app.page.evaluate(FOCUSED), "Close")

    def test_guide_link_opens_outside_and_the_guide_stays(self) -> None:
        app = self.open().start()
        app.do("openGuide")
        app.click(f"text={USAGE.links[0][0]}")
        self.assertEqual(app.host.opened, [USAGE.links[0][1]])
        app.page.locator(".guide .link").focus()
        app.press("Enter")
        self.assertEqual(len(app.host.opened), 2)
        self.assertEqual(app.dialog["kind"], "guide")

    def test_update_notes_are_text(self) -> None:
        app = self.open().start()
        notes = "<b>Bold</b>\nsecond line"
        self.update(app, notes)
        self.assertEqual(app.page.locator(".update-notes").inner_text(), notes)
        app.click("text=View release")
        self.assertEqual(app.host.opened, [app.host.update.release.html_url])

    def test_chooser_by_keyboard_and_by_double_click(self) -> None:
        app = self.open()
        app.start()
        paths = [self.xml(name) for name in "abc"]
        row = "label:has-text('{}.xml')".format
        for act, want in (
            (lambda: app.press("Enter"), "a"),
            (lambda: [app.press(k) for k in ("ArrowDown", "ArrowDown", "Enter")], "c"),
            (lambda: [app.press(k) for k in ("ArrowDown", "ArrowDown", "ArrowUp", "Enter")], "b"),
            (lambda: [app.click(row("c")), app.click(".found .button.primary")], "c"),
            (lambda: app.page.locator(row("b")).dblclick(), "b"),
        ):
            self.found(app, paths)
            act()
            app.settle()
            self.assertIsNone(app.dialog)
            self.assertEqual(app.app.library.path.stem, want)
        self.found(app, paths)
        app.click(row("b"))
        app.press("ArrowDown")
        self.assertTrue(app.page.locator(row("c") + " input").is_checked())
        app.press("Escape")
        self.assertEqual(app.app.library.path.stem, "b")

    def test_the_self_check_gets_past_everything_a_start_can_open(self) -> None:
        """Welcome, several XMLs and a new version, as on a build machine."""
        app = self.open()
        app.app.prefs.first_launch = True
        app.host.exports = [self.xml("a"), self.xml("b")]
        app.host.update = UpdateCheckResult.update_available(ReleaseInfo("9", "v9", "x"))
        app.start()
        check = SelfCheck(self.dir / "report.json")
        check.app = app.app
        check._js = lambda script: (app.page.evaluate(script), app.settle())
        rounds = 0
        while not check._started():
            rounds += 1
            self.assertLess(rounds, 10)
        self.assertIsNone(app.dialog)
        self.assertEqual(app.host.opened, [])
        self.assertEqual(app.app.library.path, None)
        for title in ("Open…", "Reload", "Find"):
            self.assertTrue(app.menu_item("File", title).enabled)


if __name__ == "__main__":
    unittest.main()
