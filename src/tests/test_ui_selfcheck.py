#!/usr/bin/env python3
"""The app's --self-check: clicks and keys need its window in front.

The Mac is played here: like the real one, it drops a click, and every shortcut
but Command-Q, while another app is in front.
"""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import ui
from ui.selfcheck import SelfCheck

FRAME = (900, 600, 0, 0)
BEHIND = "the window could not be brought to the front"


class Mac:
    """Stands in for ui.mac, the page and the controller."""

    def __init__(self) -> None:
        self.front = False
        self.asked_for_front = 0
        self.can_come = True  # to the front
        self.leaves_after_each = False  # another app comes back every time
        self.dead: set[object] = set()  # clicks and keys that do nothing
        self.hits: list[int] = []
        self.seen: list[str] = []
        self.dialogs = 0
        self._busy = False
        self.window = SimpleNamespace(
            run_js=self.js,
            native=SimpleNamespace(windowNumber=lambda: 1, performClose_=lambda _s: self.leave("close")),
        )
        self.app = SimpleNamespace(
            _page_ready=True, jobs=[], startup=SimpleNamespace(begun=True),
            dialogs=SimpleNamespace(any_open=False), conversion=type("C", (), {"busy": False})(),
            _actions={"openLibrary": None, "reloadLibrary": None, "openGuide": None},
        )

    # --- ui.mac
    def on_main(self, task) -> None:
        task()

    def bring_to_front(self, _window) -> bool:
        if not self.front:
            self.asked_for_front += 1
            self.front = self.can_come and self.asked_for_front % 3 == 0  # it takes a moment
            return False
        return True

    def get_frame(self, _window):
        return FRAME

    def shortcuts(self) -> dict[str, str]:
        return {"Open…": "o"}

    def _arrives(self, what: object, needs_front: bool = True) -> bool:
        arrives = what not in self.dead and (self.front or not needs_front)
        if self.leaves_after_each:
            self.front = False
        return arrives

    def click(self, _window, _x, y) -> None:
        if self._arrives(y):
            self.hits.append(y)

    def press(self, _window, key, _code, *, shift=False) -> None:
        if not self._arrives(key, needs_front=key != "q"):
            return
        action = {"o": "openLibrary", "r": "reloadLibrary", "?": "openGuide"}.get(key)
        if action:
            self.app._actions[action]()
        elif key in "fa":
            self.seen.append({"f": "find", "a": "selectAll"}[key])
        else:
            self.leave(key)

    def quit_app(self) -> None:
        self.leave("quit")

    def leave(self, _how) -> None:
        self.dialogs += self.app.conversion.busy

    # --- the page
    def js(self, script: str):
        if "innerWidth" in script:
            return json.dumps(FRAME[:2])
        if script == "JSON.stringify($hits)":
            return json.dumps(self.hits)
        if script.startswith("$seen.join"):
            return " ".join(self.seen)
        if "[data-default]" in script:
            self.dialogs = 0
        if script.endswith("[role=dialog]').length"):
            return self.dialogs
        return "drawn"


class FrontTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.report = Path(folder.name) / "report.json"
        self.mac = Mac()
        clock = SimpleNamespace(now=0.0)
        self.clock = clock

        def sleep(seconds: float) -> None:
            clock.now += seconds

        for patcher in (
            patch.dict("sys.modules", {"ui.mac": self.mac}),
            patch.object(ui, "mac", self.mac, create=True),
            patch("ui.selfcheck.time", SimpleNamespace(sleep=sleep, monotonic=lambda: clock.now)),
            patch("ui.selfcheck.subprocess"),  # the picture of the window
            patch.object(SelfCheck, "_drives"),
            patch.object(SelfCheck, "_page_ends"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def problems(self) -> list[str]:
        check = SelfCheck(self.report)
        check.app, check.host = self.mac.app, SimpleNamespace(window=self.mac.window)
        check._run()
        return check.problems

    def test_it_passes_when_it_starts_behind_another_app(self) -> None:
        self.assertEqual(self.problems(), [])

    def test_it_passes_when_another_app_keeps_coming_to_the_front(self) -> None:
        self.mac.leaves_after_each = True
        self.assertEqual(self.problems(), [])

    def test_a_window_that_stays_behind_is_what_it_reports(self) -> None:
        self.mac.can_come = False
        self.assertEqual(self.problems(), [BEHIND])
        self.assertLess(self.clock.now, 60)  # the smoke test stops it after 180 s

    def test_clicks_that_do_not_arrive_are_still_reported(self) -> None:
        self.mac.dead = {14}
        self.assertEqual(
            self.problems(), ["of clicks near the top edge only [3, 34] arrived"]
        )

    def test_a_dead_shortcut_is_still_reported(self) -> None:
        self.mac.dead = {"r"}
        (problem,) = self.problems()
        self.assertTrue(problem.startswith("shortcuts did ['find', 'openGuide', 'openLibrary',"), problem)

    def test_a_dead_command_w_is_still_reported(self) -> None:
        self.mac.dead = {"w"}
        self.assertEqual(self.problems(), ["Command-W did not ask"])


if __name__ == "__main__":
    unittest.main()
