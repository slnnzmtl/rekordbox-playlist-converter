"""Run the window's logic, with or without its page, in one thread.

``App`` has the real controller and a pretend computer. ``app.do(...)`` acts like
the page, ``app.state`` is what the page would show. ``PageApp`` adds the real
page in a real browser. Both only move on in ``settle()``, so tests never wait
for a fixed time.
"""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import os
import time
import unittest
from pathlib import Path
from typing import Any

import rb_playlist_to_wav  # noqa: F401  (first, because of an import cycle)
from ui.controller import Controller
from ui.desktop import Bridge
from ui.loop import Loop
from ui.menu import Item, Menu
from ui.messages import MAPS, Patch, apply_patch
from ui.page import build_page
from update_check import UpdateCheckResult

SETTLE_S = 20.0
BROWSER = os.environ.get("RB_BROWSER", "chromium")  # or "webkit"


class FakeHost:
    """Remembers what was asked of the computer; answers dialogs at once."""

    def __init__(self) -> None:
        self.patches: list[Patch] = []
        self.commands: list[str] = []
        self.copied: list[str] = []
        self.opened: list[str] = []
        self.revealed: list[Path] = []
        self.asked: list[tuple[str, str]] = []  # title and folder of file dialogs
        self.answers: list[Path | None] = []  # what those return, in order
        self.documents = True  # may the app read Documents?
        self.exports: list[Path] = []  # what a search for XML files finds
        self.update = UpdateCheckResult.up_to_date()
        self.title = ""
        self.title_bar_uses: list[bool] = []  # True: a double click
        self.menus: tuple[Menu, ...] = ()
        self.closed = False
        self.new_pages = 0

    def push(self, patch: Patch) -> None:
        self.patches.append(patch)

    def command(self, name: str) -> None:
        self.commands.append(name)

    def new_page(self) -> None:
        self.new_pages += 1

    def choose_file(self, title, folder, done) -> None:
        self.asked.append((title, folder))
        done(self.answers.pop(0))

    choose_folder = choose_file

    def copy_text(self, text: str) -> None:
        self.copied.append(text)

    def open_url(self, url: str) -> None:
        self.opened.append(url)

    def reveal(self, path: Path) -> None:
        self.revealed.append(path)

    def set_title(self, title: str) -> None:
        self.title = title

    def title_bar(self, double: bool) -> None:
        self.title_bar_uses.append(double)

    def set_menu(self, menus: tuple[Menu, ...]) -> None:
        self.menus = menus

    def probe_documents(self, folder: Path) -> bool:
        return self.documents

    def find_xml(self, home: Path) -> list[Path]:
        return self.exports

    def check_for_update(self) -> UpdateCheckResult:
        return self.update

    def close(self) -> None:
        self.closed = True


class App:
    def __init__(self) -> None:
        self.now = 0.0  # move it with wait(), for timers
        self.host = FakeHost()
        self.loop = Loop(clock=lambda: self.now)
        self.app = Controller(self.host, self.loop)
        self.app.prefs.first_launch = False  # no Welcome in front of other tests
        self.state: dict[str, Any] = {name: {} for name in MAPS}

    def start(self) -> App:
        self.app.send("ready")
        self.settle()
        return self

    def do(self, action: str, **payload: Any) -> None:
        """What the page does on a click."""
        self.app.send(action, payload)
        self.settle()

    def wait(self, seconds: float) -> None:
        """Let time pass for timers."""
        self.now += seconds
        self.settle()

    def settle(self) -> None:
        """Run until nothing is left to do, slow jobs included."""
        end = time.monotonic() + SETTLE_S
        while True:
            ran = self.loop.run_pending()
            if self._deliver() or ran:
                continue
            if not self.app.jobs:
                return
            assert time.monotonic() < end, "a job never ended"
            time.sleep(0.002)

    def step(self) -> None:
        """One round, without waiting for slow jobs."""
        self.loop.run_pending()
        self._deliver()

    def _deliver(self) -> bool:
        patches, self.host.patches = self.host.patches, []
        for patch in patches:
            apply_patch(self.state, patch)
        return bool(patches)

    # --- shortcuts for tests --------------------------------------------------

    @property
    def dialog(self) -> dict[str, Any] | None:
        """The dialog on top."""
        return self.state["dialogs"][-1] if self.state["dialogs"] else None

    def answer(self, answer: str, **data: Any) -> None:
        dialog = self.dialog
        assert dialog is not None, "no dialog is open"
        self.do("dialogAnswer", id=dialog["id"], answer=answer, data=data)

    def menu_item(self, *path: str) -> Item:
        """An item by its titles: menu_item("File", "Reload")."""
        entries: Any = self.host.menus
        for title in path:
            entry = next(e for e in entries if e is not None and e.title == title)
            entries = getattr(entry, "items", ())
        return entry

    def choose_menu(self, *path: str) -> None:
        item = self.menu_item(*path)
        assert item.enabled, f"{path} is greyed out"
        if item.command:
            self.host.command(item.command)
            self.settle()
        else:
            self.do(item.action, **item.payload)


class PageApp(App):
    """The same with the page in a browser: ``app.page`` is Playwright's."""

    def __init__(self, page: Any) -> None:
        super().__init__()
        self.errors: list[str] = []
        self.requests: list[str] = []
        self._bridge = Bridge(lambda action, data: self.app.send(action, data))
        self._use(page)

    def _use(self, page: Any) -> None:
        self.page = page
        page.set_default_timeout(5000)
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and self.errors.append(m.text))
        page.on("request", lambda r: self.requests.append(r.url))
        page.expose_function("rbSend", lambda *call: self._bridge.send(*call))

    def start(self) -> PageApp:
        self._load()
        self.settle()
        return self

    def new_page(self) -> None:
        """The page is gone, with all it knew, and loads again. Does not wait for jobs."""
        old = self.page
        self._use(old.context.browser.new_page(viewport=old.viewport_size))
        old.close()
        self._load()

    def _load(self) -> None:
        self.page.set_content(build_page())
        # Added after loading, as pywebview does.
        self.page.evaluate(
            "() => { window.pywebview = {api: {send: window.rbSend}};"
            " window.dispatchEvent(new Event('pywebviewready')); }"
        )

    def settle(self) -> None:
        while True:
            super().settle()
            # A round trip, so that what the page sent has arrived. Two frames,
            # as scrolling and size changes are noticed on the next one.
            self.page.evaluate(
                "() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
            )
            if not self.loop.has_pending():
                return

    def _deliver(self) -> bool:
        patches = list(self.host.patches)
        found = super()._deliver()
        for patch in patches:
            self.page.evaluate("(p) => ui.receive(p)", patch)
        commands, self.host.commands = self.host.commands, []
        for name in commands:
            self.page.evaluate("(n) => ui.runCommand(n)", name)
        return found

    # Clicks and keys that then let the app answer.

    def click(self, selector: str, **options: Any) -> None:
        self.page.locator(selector).click(**options)
        self.settle()

    def press(self, key: str) -> None:
        self.page.keyboard.press(key)
        self.settle()

    def type(self, selector: str, text: str) -> None:
        self.page.locator(selector).fill(text)
        self.settle()

    def text(self, selector: str = "body") -> str:
        return self.page.locator(selector).inner_text()


class PageTestCase(unittest.TestCase):
    """One browser for the class, a new page and app for each test.

    A test fails when the page logs an error or asks the network for anything.
    """

    SIZE = (1120, 760)
    SCHEME = "dark"

    @classmethod
    def setUpClass(cls) -> None:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise unittest.SkipTest("playwright is not installed") from None
        cls._playwright = sync_playwright().start()
        cls.addClassCleanup(cls._playwright.stop)
        cls.browser = getattr(cls._playwright, BROWSER).launch()
        cls.addClassCleanup(cls.browser.close)

    def open(self, *, size=None, scheme=None) -> PageApp:
        """Browser, page and controller, not started yet."""
        width, height = size or self.SIZE
        page = self.browser.new_page(
            viewport={"width": width, "height": height}, color_scheme=scheme or self.SCHEME
        )
        app = PageApp(page)
        self.addCleanup(lambda: app.page.close())
        self.addCleanup(self._check_quiet, app)
        return app

    def _check_quiet(self, app: PageApp) -> None:
        self.assertEqual(app.errors, [], "the page logged errors")
        self.assertEqual(app.requests, [], "the page asked the network")
