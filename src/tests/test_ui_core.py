#!/usr/bin/env python3
"""The parts of the new window that every screen stands on, without a page."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import queue
import threading
import unittest
import unittest.mock

from ui_app import App

from ui.desktop import Bridge, DesktopHost, combined
from ui.geometry import centered, restored
from ui.loop import Loop
from ui.messages import MAPS, SECTIONS, apply_patch, map_changes
from ui.text import TITLE
from version import __version__


class LoopTests(unittest.TestCase):
    def test_tasks_run_in_the_order_they_were_posted(self) -> None:
        loop, seen = Loop(), []
        for n in range(5):
            loop.post(lambda n=n: seen.append(n))
        loop.run_pending()
        self.assertEqual(seen, [0, 1, 2, 3, 4])

    def test_tasks_from_many_threads_never_overlap(self) -> None:
        loop, inside, worst = Loop(), [], []

        def task() -> None:
            inside.append(1)
            worst.append(len(inside))
            inside.pop()

        runner = threading.Thread(target=loop.run)
        runner.start()
        posters = [
            threading.Thread(target=lambda: [loop.post(task) for _ in range(200)])
            for _ in range(8)
        ]
        for t in posters:
            t.start()
        for t in posters:
            t.join()
        loop.post(loop.stop)
        runner.join(10)
        self.assertFalse(runner.is_alive())
        self.assertEqual((len(worst), max(worst)), (1600, 1))

    def test_timer_runs_when_due_unless_cancelled(self) -> None:
        now = [0.0]
        loop, seen = Loop(clock=lambda: now[0]), []
        loop.later(5, lambda: seen.append("kept"))
        loop.later(5, lambda: seen.append("cancelled")).cancel()
        loop.run_pending()
        self.assertEqual(seen, [])
        now[0] = 5.0
        loop.run_pending()
        self.assertEqual(seen, ["kept"])

    def test_a_failing_task_is_reported_and_the_rest_still_runs(self) -> None:
        errors, seen = [], []
        loop = Loop(on_error=errors.append)
        with self.assertLogs("rb.ui", "ERROR"):
            loop.post(lambda: 1 / 0)
            loop.post(lambda: seen.append("next"))
            loop.run_pending()
        self.assertEqual(seen, ["next"])
        self.assertIsInstance(errors[0], ZeroDivisionError)


class PatchTests(unittest.TestCase):
    def test_only_changed_keys_travel(self) -> None:
        old, new = {"a": "on", "b": "on", "c": "some"}, {"a": "on", "c": "on", "d": "on"}
        changes = map_changes(old, new)
        self.assertEqual(changes, {"b": None, "c": "on", "d": "on"})
        state = {"playlistTicks": dict(old)}
        apply_patch(state, {"merge": {"playlistTicks": changes}})
        self.assertEqual(state["playlistTicks"], new)

    def test_two_patches_in_one_do_the_same(self) -> None:
        first = {"set": {"run": None, "notice": 1}, "merge": {"marks": {"a": 1, "b": 2}}}
        second = {"set": {"notice": 2}, "merge": {"marks": {"a": None}, "groups": {"g": 1}}}
        one: dict = {"marks": {"a": 0}}
        both: dict = {"marks": {"a": 0}}
        apply_patch(one, combined(first, second))
        apply_patch(both, first)
        apply_patch(both, second)
        self.assertEqual(one, both)


class BridgeTests(unittest.TestCase):
    def test_actions_that_arrive_swapped_run_in_order(self) -> None:
        seen: list[str] = []
        bridge = Bridge(lambda action, _payload: seen.append(action))
        bridge.send("a", 2, "second", {})
        bridge.send("a", 3, "third", {})
        self.assertEqual(seen, [])
        bridge.send("a", 1, "first", {})
        self.assertEqual(seen, ["first", "second", "third"])

    def test_a_new_page_starts_over_and_late_calls_of_the_old_one_are_dropped(self) -> None:
        seen: list[str] = []
        bridge = Bridge(lambda action, _payload: seen.append(action))
        for number, action in ((1, "ready"), (2, "click"), (4, "waits for the third")):
            bridge.send("old", number, action, {})
        seen.clear()
        bridge.send("new", 2, "new click", {})
        bridge.send("old", 3, "late", {})
        bridge.send("old", 1, "late", {})
        bridge.send("new", 1, "new ready", {})
        self.assertEqual(seen, ["new ready", "new click"])


class NewPageTests(unittest.TestCase):
    def test_what_waits_for_the_old_page_does_not_reach_the_new_one(self) -> None:
        scripts: queue.Queue[str] = queue.Queue()
        busy = threading.Event()

        class Window:
            def run_js(self, script: str) -> None:
                scripts.put(script)
                busy.wait(10)

            def load_html(self, html: str, _base: str) -> None:
                scripts.put("new page")

        host = DesktopHost(lambda _item: None, lambda: None)
        host.window = Window()
        host.push({"set": {"notice": "first"}})
        self.assertIn("first", scripts.get(timeout=10))
        host.push({"set": {"notice": "too late"}})
        host.command("find")
        host.new_page()
        busy.set()
        host.push({"set": {"notice": "for the new page"}})
        self.assertEqual(scripts.get(timeout=10), "new page")
        script = scripts.get(timeout=10)
        self.assertIn("for the new page", script)
        self.assertNotIn("find", script)


class GeometryTests(unittest.TestCase):
    MAIN, SIDE = (0, 25, 1440, 875), (1440, 0, 3360, 1080)

    def test_window_returns_to_the_screen_it_was_on(self) -> None:
        self.assertEqual(restored((900, 700, 1600, 100), [self.MAIN, self.SIDE]), (900, 700, 1600, 100))

    def test_window_of_a_missing_screen_is_centred_on_the_first(self) -> None:
        self.assertEqual(restored((900, 700, 1600, 100), [self.MAIN]), centered(900, 700, self.MAIN))

    def test_a_window_partly_outside_is_moved_in(self) -> None:
        self.assertEqual(restored((900, 700, -200, 400), [self.MAIN]), (900, 700, 0, 175))
        self.assertEqual(restored((900, 700, 900, 25), [self.MAIN]), (900, 700, 540, 25))

    def test_window_never_exceeds_the_screen(self) -> None:
        w, h, x, y = restored((3000, 3000, 0, 0), [(0, 25, 1440, 3000)])
        self.assertEqual((w, h, x, y), (1440, 2975, 0, 25))
        self.assertEqual(restored((1500, 900, -50, 25), [self.MAIN]), (1440, 850, 0, 25))


class ControllerTests(unittest.TestCase):
    def test_a_loading_page_gets_every_section_once(self) -> None:
        app = App()
        app.app.send("ready")
        app.loop.run_pending()
        first = app.host.patches[0]
        self.assertLessEqual(set(first["set"]), set(SECTIONS))
        self.assertLessEqual(set(first.get("merge", {})), set(MAPS))
        app.host.patches.clear()
        app.app.touch(*first["set"])
        app.loop.run_pending()
        self.assertEqual(app.host.patches, [], "nothing had changed")

    def test_a_page_that_ended_is_loaded_again_and_gets_everything(self) -> None:
        app = App().start()
        app.app.say("Path copied", seconds=60)
        app.settle()
        app.app.page_ended()
        app.settle()
        app.app.touch("app")
        app.app.unsay("Path copied")
        app.app.say("Reloaded", seconds=60)
        app.settle()
        self.assertEqual(app.state["notice"]["text"], "Path copied", "nothing goes to a page that is gone")
        app.wait(1)
        self.assertEqual(app.host.new_pages, 1)
        app.state = {name: {} for name in MAPS}
        app.do("ready")
        self.assertEqual(app.state["notice"]["text"], "Reloaded")
        self.assertLessEqual(set(SECTIONS), set(app.state))

    def test_the_title_of_the_window_has_the_version(self) -> None:
        self.assertEqual(TITLE, f"Simple Rekordbox Converter {__version__}")

    def test_notice_goes_away_by_itself(self) -> None:
        app = App().start()
        app.app.say("Path copied")
        app.settle()
        self.assertEqual(app.state["notice"]["text"], "Path copied")
        app.wait(10)
        self.assertIsNone(app.state["notice"])

    def test_a_late_answer_to_a_closed_dialog_does_nothing(self) -> None:
        app, seen = App().start(), []
        number = app.app.dialogs.question(
            "Sure?", "Really?", yes="Yes", no="No", on_yes=lambda: seen.append("yes")
        )
        app.settle()
        app.answer("yes")
        app.do("dialogAnswer", id=number, answer="yes", data={})
        self.assertEqual(seen, ["yes"])
        self.assertIsNone(app.dialog)

    def test_closing_while_idle_needs_no_question(self) -> None:
        app = App().start()
        self.assertTrue(app.app.may_close())

    def test_closing_while_converting_asks_once_and_keeps_on_no(self) -> None:
        app = App().start()
        cls = type(app.app.conversion)
        with unittest.mock.patch.object(cls, "busy", True):
            self.assertFalse(app.app.may_close())
            self.assertFalse(app.app.may_close())
            app.settle()
            self.assertEqual([d["kind"] for d in app.state["dialogs"]], ["close"])
            app.answer("no")
        self.assertFalse(app.host.closed)

    def test_closing_with_unsaved_changes_asks_and_closes_on_yes(self) -> None:
        app = App().start()
        with unittest.mock.patch.object(type(app.app.manage), "dirty", True):
            self.assertFalse(app.app.may_close())
            app.settle()
            app.answer("yes")
        self.assertTrue(app.host.closed)


if __name__ == "__main__":
    unittest.main()
