"""``--self-check FILE``: prove on a real Mac that the window works, then close.

Tests drive the page in a browser and the logic without one. This covers what is
left: the packaged page, the bridge, menus with shortcuts, and the close guard.
It brings its window to the front, as clicks and keys get lost behind another app.
Writes ``{"problems": [...], "facts": {...}}`` to FILE.
"""

from __future__ import annotations

import json
import logging
import os
import signal
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

from ui.controller import Controller
from ui.desktop import DesktopHost

TIMEOUT_S = 60.0


class SelfCheck:
    def __init__(self, report: Path) -> None:
        self.report = report
        self.problems: list[str] = []
        self.facts: dict[str, Any] = {}
        self.stuck_behind = False  # another app; reported once

    def __call__(self, app: Controller, host: DesktopHost) -> None:
        self.app, self.host = app, host
        errors = logging.Handler(logging.WARNING)
        errors.emit = lambda record: self.problems.append(  # type: ignore[method-assign]
            logging.Formatter().format(record)
        )
        logging.getLogger().addHandler(errors)
        try:
            self._run()
        except Exception as exc:  # noqa: BLE001 - it belongs in the report
            self.problems.append(f"{type(exc).__name__}: {exc}")
        self.report.write_text(
            json.dumps({"problems": self.problems, "facts": self.facts}, indent=1)
        )
        self._leave()

    def _drives(self) -> None:
        """macOS says when a drive comes and goes, and when the app is in front
        again, and that reaches the lists."""
        from ui import mac

        seen: list[str] = []
        look_again = self.app._actions["lookAgain"]
        self.app._actions["lookAgain"] = lambda: seen.append("looked")
        try:
            mac.on_main(mac.say_active)
            self._wait("coming back to the app went unnoticed", lambda: seen, 15)
            with tempfile.TemporaryDirectory() as folder:
                image, place = f"{folder}/drive.dmg", f"{folder}/drive"
                for step, command in (
                    ("", ["create", "-size", "2m", "-fs", "HFS+", "-volname", "Self check", image]),
                    ("connected", ["attach", image, "-nobrowse", "-mountpoint", place]),
                    ("removed", ["detach", place, "-force"]),
                ):
                    seen.clear()
                    done = subprocess.run(
                        ["/usr/bin/hdiutil", *command],
                        check=False, capture_output=True, text=True, timeout=TIMEOUT_S,
                    )
                    if done.returncode:
                        self.problems.append(f"hdiutil {command[0]}: {done.stderr.strip()}")
                        return
                    if step:
                        self._wait(f"a drive that was {step} went unnoticed", lambda: seen, 15)
        finally:
            self.app._actions["lookAgain"] = look_again

    def _page_ends(self, native: Any, heading: str) -> None:
        """macOS may end the process that draws the page. Another one follows;
        what is checked after this is checked on the new page."""
        self._js("window.$old = true")
        pid = self._on_main(lambda: native.contentView()._webProcessIdentifier())
        os.kill(pid, signal.SIGKILL)
        drawn = f"String(!window.$old && !!({heading}))"
        self._wait("the page did not come back", lambda: self._js(drawn) == "true", 20)

    def _leave(self) -> None:
        """Through the page, as a user does; the process must end after that."""
        self._pretend_busy(True)
        self.app.may_close()  # opens the question
        asked = "document.querySelectorAll('[role=dialog]').length === 1"
        self._wait("closing did not ask", lambda: self._js(asked), 10)
        self._pretend_busy(False)
        self._js(
            "[...document.querySelectorAll('[role=dialog] button')]"
            ".find((b) => b.textContent === 'Cancel and close').click()"
        )

    def _pretend_busy(self, busy: bool) -> None:
        kind: Any = type(self.app.conversion)
        if busy:
            self._real_busy = kind.__dict__["busy"]
            kind.busy = True
        else:
            kind.busy = self._real_busy

    def _js(self, script: str) -> Any:
        return self.host.window.run_js(script)

    def _on_main(self, task: Callable[[], Any]) -> Any:
        from ui import mac

        done = threading.Event()
        result: list[Any] = []

        def run() -> None:
            result.append(task())
            done.set()

        mac.on_main(run)
        assert done.wait(TIMEOUT_S), "the main thread is stuck"
        return result[0]

    def _wait(self, what: str, test: Callable[[], Any], seconds: float = TIMEOUT_S) -> bool:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if test():
                return True
            time.sleep(0.05)
        self.problems.append(what)
        return False

    def _in_front(self, native: Any) -> bool:
        """Before every click and key: the user or another app can take the front
        at any time. Without it, what gets lost says nothing about the app."""
        from ui import mac

        if not self.stuck_behind:
            self.stuck_behind = not self._wait(
                "the window could not be brought to the front",
                lambda: self._on_main(lambda: mac.bring_to_front(native)), 10,
            )
        return not self.stuck_behind

    def _started(self) -> bool:
        """Close what a start can open: Welcome, a new version, several XMLs."""
        app = self.app
        if app.dialogs.any_open:
            # "cancel" also leaves the statistics off.
            self._js(
                "ui.state.dialogs.forEach((d) => ui.send('dialogAnswer', {id: d.id, answer: 'cancel'}))"
            )
            return False
        return app.startup.begun and not app.jobs

    def _top_edge(self, native: Any) -> None:
        """The page reaches the top of the window, and clicks there arrive."""
        from ui import mac

        frame = self.facts["frame"]
        inside = json.loads(self._js("JSON.stringify([innerWidth, innerHeight])"))
        self.facts["page"] = inside
        if frame and inside != [frame[0], frame[1]]:
            self.problems.append(f"the page has {inside} in a window of {frame[:2]}")
        self._js(
            "window.$hits = []; for (const y of [3, 14, 34]) { const b = document.createElement('button');"
            "b.className = '$probe'; b.style.cssText = `position:fixed;z-index:9;left:300px;top:${y - 3}px;width:60px;height:6px`;"
            "b.addEventListener('click', () => $hits.push(y)); document.body.append(b); }"
        )
        for y in (3, 14, 34):
            if self._in_front(native):
                self._on_main(partial(mac.click, native, 330, y))
                time.sleep(0.3)
        hits = json.loads(self._js("JSON.stringify($hits)"))
        self._js("document.querySelectorAll('[class=\"$probe\"]').forEach((b) => b.remove())")
        self.facts["clicked"] = hits
        if hits[-2:] != [14, 34] and not self.stuck_behind:  # the first pixels may belong to resizing
            self.problems.append(f"of clicks near the top edge only {hits} arrived")
        picture = self.report.with_suffix(".png")
        number = self._on_main(native.windowNumber)
        subprocess.run(["/usr/sbin/screencapture", "-x", "-o", f"-l{number}", str(picture)], check=False)

    def _run(self) -> None:
        from ui import mac

        if not self._wait("the page never said it is ready", lambda: self.app._page_ready):
            return
        if not self._wait("the app never finished starting", self._started):
            return
        time.sleep(0.5)  # the menu bar is enabled again a moment later
        heading = "(document.querySelector('#top h2') || {}).textContent || ''"
        if not self._wait("the page drew nothing", lambda: self._js(heading)):
            return
        self.facts["heading"] = self._js(heading)
        self.facts["agent"] = self._js("navigator.userAgent")
        self.facts["dark"] = self._js("String(matchMedia('(prefers-color-scheme: dark)').matches)")
        native = self.host.window.native
        self.facts["frame"] = self._on_main(lambda: mac.get_frame(native))

        self._top_edge(native)

        # Menu shortcuts: count what each press starts instead of doing it.
        self._wait("no menu", lambda: "Open…" in self._on_main(mac.shortcuts))
        self.facts["shortcuts"] = self._on_main(mac.shortcuts)
        seen: list[str] = []
        actions = dict(self.app._actions)
        for name in ("openLibrary", "reloadLibrary", "openGuide"):
            self.app._actions[name] = lambda name=name: seen.append(name)
        self._js("window.$seen = []; for (const n of ['find', 'selectAll']) ui.command(n, () => $seen.push(n));")
        for key, code, shift in (("o", 31, False), ("r", 15, False), ("f", 3, False), ("a", 0, False), ("?", 44, True)):
            if self._in_front(native):
                self._on_main(partial(mac.press, native, key, code, shift=shift))
                time.sleep(0.5)
        seen += str(self._js("$seen.join(' ')")).split()
        self.app._actions.update(actions)
        self.facts["pressed"] = seen
        want = ["find", "openGuide", "openLibrary", "reloadLibrary", "selectAll"]
        if sorted(seen) != want and not self.stuck_behind:
            self.problems.append(f"shortcuts did {sorted(seen)}, not {want}")

        self._drives()
        self._page_ends(native, heading)

        # Quitting and closing while it is busy must ask first, every way.
        question = "document.querySelectorAll('[role=dialog]').length"
        for name, leave in (
            ("Quit", mac.quit_app),
            ("the close button", lambda: native.performClose_(None)),
            ("Command-Q", lambda: mac.press(native, "q", 12)),
            ("Command-W", lambda: mac.press(native, "w", 13)),
        ):
            if name == "Command-W" and not self._in_front(native):
                continue  # the others work from behind too
            self._pretend_busy(True)
            mac.on_main(leave)  # not waited for: it could open its own dialog
            self._wait(f"{name} did not ask", lambda: self._js(question) == 1, 10)
            self._js("document.querySelector('[data-default]').click()")
            self._wait(f"the question of {name} stayed", lambda: self._js(question) == 0, 10)
            self._pretend_busy(False)
