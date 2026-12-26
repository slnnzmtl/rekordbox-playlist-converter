"""Puts the parts together: actions in, patches out, and the way to close."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from typing import Any, TypeVar

from ui.dialogs import Dialogs
from ui.help import Help
from ui.host import Host
from ui.library import Library
from ui.conversion import Conversion
from ui.loop import Loop, Timer
from ui.manage import Manage
from ui.messages import MAPS, SECTIONS, App, Notice, Patch, Tone, map_changes
from ui.opening import Opening
from ui.part import Part, action
from ui.prefs import Prefs
from ui.settings import Settings
from ui.startup import Startup
from version import __version__

T = TypeVar("T")
NOTICE_SECONDS = 3.0
NEW_PAGE_SECONDS = 0.5  # a page that ends again and again must not keep the Mac busy


class Controller(Part):
    """Everything here runs on ``loop``, except send(), page_ended() and
    may_close()."""

    def __init__(self, host: Host, loop: Loop) -> None:
        super().__init__(self)
        self.host = host
        self.loop = loop
        self._dirty: set[str] = set()
        self._sent_maps: dict[str, dict[str, Any]] = {name: {} for name in MAPS}
        self._sent: dict[str, Any] = {}
        self._page_ready = False
        self._started = False
        self._closing = False
        self.jobs = 0  # running on threads of their own
        self._notice: Notice | None = None
        self._notice_timer: Timer | None = None

        self.dialogs = Dialogs(self)
        self.prefs = Prefs(self)
        self.settings = Settings(self)
        self.library = Library(self)
        self.conversion = Conversion(self)
        self.manage = Manage(self)
        self.opening = Opening(self)
        self.help = Help(self)
        self.startup = Startup(self)
        self.parts: tuple[Part, ...] = (
            self, self.dialogs, self.prefs, self.settings, self.library,
            self.conversion, self.manage, self.opening, self.help, self.startup,
        )
        self._actions: dict[str, Callable[..., object]] = {}
        self._builders: dict[str, Callable[[], Any]] = {}
        for part in self.parts:
            for name, method in part.actions().items():
                assert name not in self._actions, f"two handlers for {name}"
                self._actions[name] = method
            for name, build in part.sections().items():
                assert name in SECTIONS or name in MAPS, f"unknown section {name}"
                assert name not in self._builders, f"two owners of {name}"
                self._builders[name] = build
        loop.idle = self.flush

    # --- actions in ---------------------------------------------------------

    def send(self, name: str, payload: dict[str, Any] | None = None) -> None:
        """An action of the page or the menu. Callable from any thread."""
        self.loop.post(lambda: self.act(name, payload or {}))

    def act(self, name: str, payload: dict[str, Any]) -> None:
        self._actions[name](**payload)

    def work(
        self,
        job: Callable[[], T],
        done: Callable[[T], object],
        failed: Callable[[Exception], object] | None = None,
    ) -> None:
        """Run a slow *job* on its own thread, then *done* or *failed* here.

        *job* must not touch the parts' state. Without *failed*, an exception
        counts as a fault of the app.
        """

        def finish(then: Callable[[Any], object], value: Any) -> None:
            self.jobs -= 1
            then(value)

        def run() -> None:
            try:
                then, value = done, job()
            except Exception as exc:  # noqa: BLE001 - always report back
                then, value = failed or _raise, exc  # type: ignore[assignment]
            self.loop.post(lambda: finish(then, value))

        self.jobs += 1
        threading.Thread(target=run, daemon=True).start()

    # --- patches out --------------------------------------------------------

    def touch(self, *names: str) -> None:
        """These sections may have changed; send them after this round."""
        self._dirty.update(names)

    def flush(self) -> None:
        if not self._page_ready or not self._dirty:
            return
        self.startup.changed()
        dirty, self._dirty = self._dirty, set()
        patch: Patch = {}
        for name in (n for n in self._builders if n in dirty):
            value = self._builders[name]()
            if name in MAPS:
                changes = map_changes(self._sent_maps[name], value)
                if changes:
                    patch.setdefault("merge", {})[name] = changes
                    self._sent_maps[name] = dict(value)
            elif name not in self._sent or self._sent[name] != value:
                patch.setdefault("set", {})[name] = value
                self._sent[name] = value
        if patch:
            self.host.push(patch)

    @action("ready")
    def page_ready(self) -> None:
        """The page (re)loaded and knows nothing yet."""
        self._page_ready = True
        self._sent = {}
        self._sent_maps = {name: {} for name in MAPS}
        self.touch(*self._builders)
        if not self._started:
            self._started = True
            for part in self.parts:
                part.start()

    def page_ended(self) -> None:
        """The page is gone, the app goes on. Callable from any thread."""
        self.loop.post(self._replace_page)

    def _replace_page(self) -> None:
        self._page_ready = False  # what changes now waits for the next page
        self.loop.later(NEW_PAGE_SECONDS, self.host.new_page)

    @action("titleBar")
    def title_bar(self, double: bool) -> None:
        self.host.title_bar(double)

    # --- what belongs to the app as a whole ------------------------------------

    def sections(self) -> dict[str, Callable[[], Any]]:
        return {"app": self._app_section, "notice": lambda: self._notice}

    @property
    def locked(self) -> str:
        """Why nothing may change now: "converting", "loading", "saving" or ""."""
        if self.conversion.busy:
            return "converting"
        return "loading" if self.library.loading else self.manage.locked

    def _app_section(self) -> App:
        screen = "main" if self.library.known else "empty"
        return {
            "version": __version__,
            "screen": "manage" if self.manage.active else screen,  # type: ignore[typeddict-item]
            "locked": self.locked,  # type: ignore[typeddict-item]
            "mac": sys.platform == "darwin",
        }

    def say(self, text: str, tone: Tone = "plain", seconds: float = NOTICE_SECONDS) -> None:
        """Show a short message that goes away by itself."""
        if self._notice_timer is not None:
            self._notice_timer.cancel()
        self._notice = {"text": text, "tone": tone}
        self._notice_timer = self.loop.later(seconds, self._forget_notice)
        self.touch("notice")

    def unsay(self, text: str) -> None:
        """Take the message away, if it is still this one."""
        if self._notice is not None and self._notice["text"] == text:
            self._forget_notice()

    def _forget_notice(self) -> None:
        self._notice = None
        self.touch("notice")

    # --- closing ------------------------------------------------------------

    def may_close(self) -> bool:
        """Asked by the window, on its own thread, which must not wait for us.

        Reads flags only. When it says no, the question is on its way.
        """
        busy = self.conversion.busy or self.manage.dirty or self.manage.saving
        if self._closing or not busy:
            return True
        self.loop.post(self._ask_to_close)
        return False

    def _ask_to_close(self) -> None:
        if "close" in self.dialogs.kinds():
            return  # Cmd-Q again while the question is open
        if self.conversion.busy:
            title, text = "Conversion in progress", "Cancel the conversion and close?"
            yes, no = "Cancel and close", "Keep converting"
        elif self.manage.saving:
            self.manage.when_saved(self.close)  # half a save would lose files
            return
        elif self.manage.dirty:
            title, text = "Discard changes?", "Your changes to the converted library are not saved."
            yes, no = "Discard and close", "Keep managing"
        else:
            self.close()  # it finished in the meantime
            return
        self.dialogs.open(
            "close", title, {"text": text, "yes": yes, "no": no},
            lambda answer, _data: self._close_answered(answer),
        )

    def _close_answered(self, answer: str) -> None:
        if answer != "yes":
            return
        if self.conversion.busy:
            self.conversion.cancel(then=self.close)
        elif self.manage.saving:
            self.manage.when_saved(self.close)
        else:
            self.close()

    def close(self) -> None:
        self._closing = True
        self.host.close()


def _raise(error: Exception) -> None:
    raise error
