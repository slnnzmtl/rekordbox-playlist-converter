"""The real window. The only file that knows pywebview."""

from __future__ import annotations

import json
import logging
import subprocess
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path
from typing import Any

from gui_prefs import find_rekordbox_xml_via_child, probe_path_via_child
from ui.controller import Controller
from ui.geometry import MIN_SIZE, Frame, restored
from ui.loop import Loop
from ui.menu import Item, Menu
from ui.messages import Patch
from ui.page import build_page
from ui.text import TITLE
from update_check import UpdateCheckResult, check_for_update
from version import __version__

log = logging.getLogger("rb.ui")


def combined(first: Patch, second: Patch) -> Patch:
    """One patch that does what the two do one after the other."""
    merge = {name: dict(changes) for name, changes in first.get("merge", {}).items()}
    for name, changes in second.get("merge", {}).items():
        merge.setdefault(name, {}).update(changes)
    return {"set": {**first.get("set", {}), **second.get("set", {})}, "merge": merge}


class DesktopHost:
    """Does what the window logic asks for (see host.py)."""

    def __init__(
        self, on_item: Callable[[Item], object], on_files: Callable[[], object]
    ) -> None:
        self.window: Any = None  # pywebview's
        self._on_item = on_item
        self._on_files = on_files  # files may have come or gone
        self._menu_bar: Any = None
        self._menus: tuple[Menu, ...] = ()
        self._choosing = False  # a file dialog of macOS is open
        self._remember: Callable[[Frame | None], object] = lambda _frame: None
        # Handing the page something waits for the main thread, which can be
        # busy with an open file dialog. So a thread of its own does it, and
        # patches that pile up meanwhile go out as one.
        self._news = threading.Condition()
        self._patch: Patch | None = None
        self._commands: list[str] = []
        threading.Thread(target=self._deliver, daemon=True).start()

    def push(self, patch: Patch) -> None:
        with self._news:
            self._patch = combined(self._patch, patch) if self._patch else patch
            self._news.notify()

    def command(self, name: str) -> None:
        with self._news:
            self._commands.append(name)
            self._news.notify()

    def _deliver(self) -> None:
        while True:
            with self._news:
                while self._patch is None and not self._commands:
                    self._news.wait()
                patch, self._patch = self._patch, None
                commands, self._commands = self._commands, []
            # json.dumps escapes everything outside ASCII, so it is valid script.
            script = f"ui.receive({json.dumps(patch)});" if patch else ""
            script += "".join(f"ui.runCommand({json.dumps(name)});" for name in commands)
            try:
                self.window.run_js(script)
            except Exception:  # noqa: BLE001 - the window is closing
                log.exception("the page could not be reached")

    def new_page(self) -> None:
        with self._news:  # meant for the page that is gone
            self._patch, self._commands = None, []
        self.window.load_html(build_page(), "")

    # --- the system ----------------------------------------------------------

    def _main(self, task: Callable[[], object]) -> None:
        from ui import mac

        mac.on_main(task)

    def choose_file(self, title: str, folder: str, done: Callable[[Path | None], None]) -> None:
        self._main(lambda: self._choose(title, folder, done, directory=False))

    def choose_folder(self, title: str, folder: str, done: Callable[[Path | None], None]) -> None:
        self._main(lambda: self._choose(title, folder, done, directory=True))

    def _choose(
        self, title: str, folder: str, done: Callable[[Path | None], None], *, directory: bool
    ) -> None:
        """Always calls *done*. The menu bar still works while a file dialog is
        open; asking for a second one then counts as cancelled."""
        if self._choosing:
            done(None)
            return
        from ui import mac

        chosen = None
        self._choosing = True
        try:
            chosen = mac.choose(title, folder, directory=directory)
        finally:
            self._choosing = False
            done(chosen)

    def copy_text(self, text: str) -> None:
        from ui import mac

        self._main(lambda: mac.copy_text(text))

    def open_url(self, url: str) -> None:
        webbrowser.open(url)

    def reveal(self, path: Path) -> None:
        """Select a file, or open a folder; without the file, its folder."""
        if path.is_dir():
            subprocess.run(["open", str(path)], check=False)
        elif path.exists():
            subprocess.run(["open", "-R", str(path)], check=False)
        elif path.parent.exists():
            subprocess.run(["open", str(path.parent)], check=False)

    def set_title(self, title: str) -> None:
        self.window.set_title(title)

    def title_bar(self, double: bool) -> None:
        from ui import mac

        act = mac.double_click_title if double else mac.drag
        self._main(lambda: act(self.window.native))

    def set_menu(self, menus: tuple[Menu, ...]) -> None:
        def show() -> None:
            from ui import mac

            if menus == self._menus:
                return
            self._menus = menus
            if self._menu_bar is None:
                self._menu_bar = mac.MenuBar(self._on_item)
            self._menu_bar.show(menus)

        self._main(show)

    def probe_documents(self, folder: Path) -> bool:
        return probe_path_via_child(folder)

    def find_xml(self, home: Path) -> list[Path]:
        return find_rekordbox_xml_via_child(home)

    def check_for_update(self) -> UpdateCheckResult:
        return check_for_update(__version__)

    def close(self) -> None:
        def close() -> None:
            self.remember_frame()
            self.window.native.close()

        self._main(close)

    # --- on the main thread ---------------------------------------------------

    def place(self, saved: Frame | None, remember: Callable[[Frame | None], object]) -> None:
        """Before the window shows: put it where it was."""
        from ui import mac

        self._remember = remember
        mac.join_title_bar(self.window.native)
        mac.set_frame(self.window.native, restored(saved, mac.screens()))
        mac.match_ground(self.window.native)
        mac.watch_files(self._on_files)

    def remember_frame(self) -> None:
        from ui import mac

        self._remember(mac.get_frame(self.window.native))


class Bridge:
    """All the page can call: one method.

    pywebview calls it on a new thread each time, so two quick clicks can arrive
    swapped. The page numbers them, and one that is early waits here. Each page
    has an id of its own and counts from 1.
    """

    def __init__(self, send: Callable[[str, dict[str, Any]], object]) -> None:
        self._send = send
        self._lock = threading.Lock()
        self._page = ""
        self._gone: set[str] = set()  # pages before this one
        self._next = 1
        self._early: dict[int, tuple[str, dict[str, Any]]] = {}

    def send(self, page: str, number: int, action: str, payload: dict[str, Any]) -> None:
        with self._lock:
            if page in self._gone:
                return
            if page != self._page:
                self._gone.add(self._page)
                self._page, self._next, self._early = page, 1, {}
            self._early[number] = (action, payload)
            while self._next in self._early:
                self._send(*self._early.pop(self._next))
                self._next += 1


def _watch_page(ended: Callable[[], object]) -> None:
    """Call *ended* when the process that draws the page has ended, as macOS may
    do when memory is short. Without this the window stays empty: pywebview does
    not listen for it, and the most WebKit does by itself is load "about:blank".

    Before the window is made, as WebKit asks its delegate only once what it
    listens for.
    """
    from webview.platforms.cocoa import BrowserView

    class PageDelegate(BrowserView.BrowserDelegate):
        def webViewWebContentProcessDidTerminate_(self, _webview):
            ended()

    BrowserView.BrowserDelegate = PageDelegate  # type: ignore[misc]


def run(check: Callable[[Controller, DesktopHost], object] | None = None) -> None:
    """Open the window and stay until it closes. *check* runs beside it."""
    import webview

    def on_item(item: Item) -> None:
        if item.command:
            host.command(item.command)
        else:
            controller.send(item.action, item.payload)

    def on_error(exc: BaseException) -> None:
        controller.dialogs.message(
            "Something went wrong", f"{type(exc).__name__}: {exc}"
        )

    host = DesktopHost(on_item, lambda: controller.send("lookAgain"))
    loop = Loop(on_error=on_error)
    controller = Controller(host, loop)
    window: Any = webview.create_window(
        TITLE, html=build_page(), js_api=Bridge(controller.send), min_size=MIN_SIZE,
        text_select=True,  # app.css decides which text can be selected
    )

    host.window = window
    _watch_page(controller.page_ended)

    def closing() -> bool:
        # On the main thread; it must not wait for the page or the loop.
        if not controller.may_close():
            return False
        host.remember_frame()
        return True

    window.events.closing += closing
    window.events.before_show += lambda: host.place(
        controller.startup.saved_frame, controller.startup.remember_frame
    )

    def beside() -> None:
        if check is not None:
            threading.Thread(target=check, args=(controller, host), daemon=True).start()
        loop.run()

    # Without a folder or address there is no web server, only the text above.
    webview.start(lambda: threading.Thread(target=beside, daemon=True).start())
