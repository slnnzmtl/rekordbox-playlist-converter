#!/usr/bin/env python3
"""The bar at the bottom, the preview and the report, in a real browser."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import unittest
from typing import Any
from unittest.mock import patch

from ui_convert import DemoCase, Gate, make_tone, tick, until
from ui_app import PageApp, PageTestCase
from gui_prefs import save_preferences

RADIO = ("", "Radio show")

# Texts that are cut without an ellipsis, and things that lie on each other.
CUT = """(root) => {
  const bad = [];
  const box = document.querySelector(root);
  for (const el of box.querySelectorAll('*')) {
    if (!el.offsetParent || !el.childNodes.length) continue;
    const style = getComputedStyle(el);
    const ownText = [...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim());
    if (ownText && el.scrollWidth > el.clientWidth + 1 && style.display !== 'inline' && style.textOverflow !== 'ellipsis')
      bad.push('cut: ' + el.textContent.slice(0, 60));
    const r = el.getBoundingClientRect();
    if (ownText && (r.left < 0 || r.right > innerWidth + 1)) bad.push('outside: ' + el.textContent.slice(0, 60));
  }
  const buttons = [...box.querySelectorAll('button, select')].filter((el) => el.offsetParent && !el.closest('.list'));
  buttons.forEach((a, i) => buttons.slice(i + 1).forEach((b) => {
    const p = a.getBoundingClientRect(), q = b.getBoundingClientRect();
    if (p.left < q.right - 1 && q.left < p.right - 1 && p.top < q.bottom - 1 && q.top < p.bottom - 1)
      bad.push('overlap: ' + a.textContent + ' / ' + b.textContent);
  }));
  return bad;
}"""

# Points inside the dialog on top where something else is in front of it.
ON_TOP = """() => {
  const box = document.querySelector('#dialogs .dialog'), r = box.getBoundingClientRect(), bad = [];
  for (let x = r.left + 15; x < r.right - 15; x += 20)
    for (let y = r.top + 15; y < r.bottom - 15; y += 10) {
      const el = document.elementFromPoint(x, y);
      if (!box.contains(el) && !document.getElementById('notice').contains(el)) bad.push(el.textContent.slice(0, 40));
    }
  return bad;
}"""

# Reasons and results in the preview that are cut, that reach out of their row, or
# whose row has a line too many.
CUT_REASONS = """() => [...document.querySelectorAll('#preview-list .reason, #preview-list .result > span')].filter((el) => {
  const r = el.getBoundingClientRect(), row = el.closest('[role=row]').getBoundingClientRect();
  return el.scrollWidth > el.clientWidth || el.scrollHeight > el.clientHeight || r.top < row.top || r.bottom > row.bottom
    || (el.matches('.reason') && row.height > Math.max(52, r.height + 36) + 1);
}).map((el) => el.textContent)"""

# The tracks whose row is in view from top to bottom.
IN_VIEW = """() => {
  const list = document.getElementById('preview-list').getBoundingClientRect();
  return [...document.querySelectorAll('#preview-list [role=row]')].filter((el) => {
    const r = el.getBoundingClientRect();
    return r.top >= list.top - 1 && r.bottom <= list.bottom + 1;
  }).map((el) => el.querySelector('.track').textContent);
}"""

# The rows are drawn, one below the other.
ROWS_FIT = """() => {
  const rows = [...document.querySelectorAll('#preview-list [role=row]')].map((el) => el.getBoundingClientRect());
  return rows.length > 0 && rows.every((r, i) => !i || Math.abs(r.top - rows[i - 1].bottom) < 1);
}"""


class ConvertPageCase(DemoCase, PageTestCase):
    app: PageApp

    def new_app(self) -> PageApp:
        return self.open()

    def button(self, name: str) -> Any:
        return self.app.page.get_by_role("button", name=name, exact=True)

    def press_button(self, name: str) -> None:
        self.button(name).click()
        self.app.settle()

    def focused(self) -> str:
        return self.app.page.evaluate("() => document.activeElement.textContent")

    def assert_fits(self, root: str) -> None:
        self.assertEqual(self.app.page.evaluate(CUT, root), [])


class BarTests(ConvertPageCase):
    def test_the_choices_reach_the_app(self) -> None:
        page, settings = self.app.page, self.app.app.settings
        self.press_button("AIFF")
        page.get_by_label("Maximum bit depth").select_option("16")
        page.get_by_label("Maximum sample rate").select_option("44100")
        self.app.settle()
        self.assertEqual(
            (settings.output_format, settings.max_bit_depth, settings.max_sample_rate),
            ("aiff", 16, 44100),
        )
        self.assertEqual(self.button("AIFF").get_attribute("aria-pressed"), "true")
        self.assertEqual(self.button("WAV").get_attribute("aria-pressed"), "false")
        for name in ("Maximum bit depth", "Maximum sample rate"):
            self.assertIn("Files above this limit are reduced.", page.get_by_label(name).get_attribute("title"))

    def test_a_reason_comes_with_its_way_out(self) -> None:
        asked = []
        self.app.app._actions["reloadLibrary"] = lambda: asked.append("reload")
        self.app.app.library.error = "bad"
        tick(self.app, "x")
        self.assertTrue(self.button("Convert").is_disabled())
        self.app.click("#bottom button:text-is('Reload')")
        self.assertEqual(asked, ["reload"])

    def test_the_quality_can_be_read_at_any_width(self) -> None:
        page = self.app.page
        wide = page.get_by_label("Maximum bit depth").bounding_box()["width"]
        page.evaluate("ui.receive({merge: {convert: {button: 'Convert 12,345 tracks'}}})")
        for window, divider in ((720, 200), (720, 900), (1000, 450), (1000, 900), (1120, 900)):
            page.set_viewport_size({"width": window, "height": 560})
            self.app.do("movePlaylistDivider", width=divider)
            page.evaluate("ui.receive({merge: {convert: {button: 'Convert 12,345 tracks'}}})")
            with self.subTest(window=window, divider=divider):
                self.assertEqual(page.get_by_label("Maximum bit depth").bounding_box()["width"], wide)
                self.assert_fits("#bottom")

    def test_a_bad_folder_is_told_whatever_else_is_wrong(self) -> None:
        asked = []
        self.app.app._actions["changeOutput"] = lambda: asked.append("change")
        bad = self.folder / "afile"
        bad.write_text("x")
        self.app.app.settings.set_output_dir(bad)
        self.app.settle()
        for what in ("nothing ticked", "library failed"):
            if what == "library failed":
                self.app.app.library.error = "bad"
            tick(self.app, {})
            self.app.settle()
            with self.subTest(what):
                self.assertIn("is not a directory", self.app.text("#bottom"))
                self.press_button("Change…")
        self.assertEqual(asked, ["change", "change"])
        self.app.page.set_viewport_size({"width": 720, "height": 560})
        self.assert_fits("#bottom")

    def test_it_says_why_another_folder_is_shown_also_when_convert_is_ready(self) -> None:
        asked = []
        self.app = self.open()
        self.app.app._actions["changeOutput"] = lambda: asked.append("change")
        away = self.folder / "USB" / ("A folder with a long name " * 4).strip()
        save_preferences(library_dir=away)
        self.app.start()
        self.app.app.library.load(self.xml)
        self.app.settle()
        for size in ((1120, 760), (720, 560)):
            self.app.page.set_viewport_size(dict(zip(("width", "height"), size)))
            for ticked in (True, False):
                self.app.do("tickAllPlaylists" if ticked else "clearPlaylists")
                with self.subTest(size=size, ticked=ticked):
                    self.assertEqual(self.app.state["convert"]["enabled"], ticked)
                    self.assertIn(str(away), self.app.text("#bottom"))
                    self.assert_fits("#bottom")
        self.press_button("Change…")
        self.assertEqual(asked, ["change"])

    def test_the_converted_library_can_be_managed_without_the_other(self) -> None:
        self.convert()
        self.app.answer("done")
        self.xml.write_text("<broken")
        self.app.do("reloadLibrary")
        self.assertIn("This library did not load", self.app.text("#middle"))
        self.press_button("Manage converted library…")
        self.assertTrue(self.app.app.manage.active)

    def test_loading_locks_the_choices(self) -> None:
        self.app.app.library.loading = True
        tick(self.app, "x")
        self.assertIn("Loading XML…", self.app.text("#bottom"))
        self.assertTrue(self.app.page.get_by_label("Maximum bit depth").is_disabled())
        self.assertTrue(self.button("Convert").is_disabled())

    def test_the_empty_window_names_the_steps(self) -> None:
        self.app.app.library.path = None
        tick(self.app, "x")
        text = self.app.text("#bottom").lower()
        for part in ("choose playlists", "convert to", "choose a rekordbox xml export first."):
            self.assertIn(part, text)

    def test_links(self) -> None:
        self.app.app.settings.set_output_dir(self.music)
        self.app.settle()
        for item in ("Copy path of the import file", "Show in Finder"):
            self.app.click("#folder")
            self.app.click(f"[role=menuitem]:has-text('{item}')")
        self.assertEqual(self.host.copied, [str(self.music / "rekordbox-import.xml")])
        self.assertEqual(len(self.host.revealed), 1)

    def test_everything_fits_in_a_small_window(self) -> None:
        self.app.page.set_viewport_size({"width": 720, "height": 560})
        long = self.folder / ("A folder with a long name " * 6).strip()
        long.mkdir()
        self.app.app.settings.set_output_dir(long)
        self.app.settle()
        self.assert_fits("#bottom")
        self.convert()
        self.app.answer("done")
        self.assertTrue(self.button("Manage converted library…").is_visible())
        self.assert_fits("#bottom")
        self.assert_fits("#left-pane")


class RunTests(ConvertPageCase):
    def test_the_whole_way_with_the_keyboard(self) -> None:
        self.button("Convert 7 tracks").focus()
        self.app.press("Enter")
        self.assertEqual(self.focused(), "Convert 6 tracks")
        self.app.press("Enter")
        self.assertEqual(self.focused(), "Done")
        self.app.press("Enter")
        self.assertIsNone(self.app.dialog)
        # The focus is at the bar again, not lost: Tab goes on from there.
        self.assertTrue(self.app.page.evaluate(
            "() => document.getElementById('bottom').contains(document.activeElement)"
        ))
        self.app.press("Tab")
        self.assertEqual(self.focused(), "WAV")

    def test_the_bar_while_converting(self) -> None:
        with Gate(after=2) as gate:
            self.press_button("Convert 7 tracks")
            self.button("Convert 6 tracks").click()
            # The click arrives with the next round trip.
            self.app.page.evaluate("() => 0")
            until(self.app, lambda: (self.app.state["run"] or {}).get("title") == "Converting 3 of 6")
            bar = self.app.page.get_by_role("progressbar", name="Conversion progress")
            self.assertGreater(int(bar.get_attribute("aria-valuenow")), 10)
            self.assertIn("Converting 3 of 6", self.app.text("#bottom"))
            self.app.page.set_viewport_size({"width": 720, "height": 560})
            self.assert_fits("#bottom")
            self.button("Cancel").click()
            self.app.page.evaluate("() => 0")
            until(self.app, lambda: (self.app.state["run"] or {}).get("cancelling", False))
            self.assertTrue(self.button("Cancel").is_disabled())
            self.assertIn("Cancelling…", self.app.text("#bottom"))
            gate.open()
            self.app.settle()
        self.assertIn("Cancelled. 2 of 7 tracks", self.app.text("#notice"))

    def test_a_new_page_takes_over_while_converting(self) -> None:
        """macOS can end the process that draws the page; another one follows."""
        page = self.app.page
        with Gate(after=2) as gate:
            self.press_button("Convert 7 tracks")
            self.button("Convert 6 tracks").click()
            page.evaluate("() => 0")
            until(self.app, lambda: (self.app.state["run"] or {}).get("title") == "Converting 3 of 6")

            self.app.new_page()
            page = self.app.page
            for _ in range(5):
                page.evaluate("() => 0")
                self.app.step()
            self.assertIn("Converting 3 of 6", self.app.text("#bottom"), "the new page is not heard")
            self.assertIn("Radio show", self.app.text())

            self.assertFalse(self.app.app.may_close())
            self.app.step()
            self.button("Keep converting").click()
            page.evaluate("() => 0")
            self.app.step()
            self.assertIsNone(self.app.dialog)

            self.assertFalse(self.app.app.may_close())
            self.app.step()
            self.button("Cancel and close").click()
            page.evaluate("() => 0")
            gate.open()
            self.app.settle()
        self.assertTrue(self.host.closed)


class PreviewTests(ConvertPageCase):
    def rows(self) -> list[str]:
        return self.app.page.locator("#preview-list [role=row] .track").all_inner_texts()

    def test_filters(self) -> None:
        self.press_button("Convert 7 tracks")
        self.assertEqual(self.rows()[0], "Osk - Gone Missing")
        self.assertEqual(len(self.rows()), 7)
        self.press_button("Needs attention 1")
        self.assertEqual(self.rows(), ["Osk - Gone Missing"])
        self.assertIn("Showing 1 of 7.", self.app.text("#dialogs"))
        self.press_button("All 7")
        self.assertEqual(len(self.rows()), 7)

    def test_the_next_preview_starts_with_all(self) -> None:
        self.press_button("Convert 7 tracks")
        self.press_button("Needs attention 1")
        self.press_button("Back")
        self.press_button("Convert 7 tracks")
        self.assertEqual(len(self.rows()), 7)

    def test_escape_goes_back(self) -> None:
        self.press_button("Convert 7 tracks")
        self.app.press("Escape")
        self.assertIsNone(self.app.dialog)
        self.assertFalse(self.output.exists())

    def test_going_back_leaves_the_keyboard_on_convert(self) -> None:
        for way in ("Escape", "Back"):
            self.button(self.app.state["convert"]["button"]).focus()
            self.app.press("Enter")
            self.assertEqual(self.app.dialog["kind"], "preview")
            self.app.press("Escape") if way == "Escape" else self.press_button("Back")
            self.assertIsNone(self.app.dialog)
            self.assertEqual(self.focused(), self.app.state["convert"]["button"], way)

    def test_choosing_with_the_keyboard(self) -> None:
        tick(self.app, {RADIO: ("1", "5")})
        self.convert()
        self.app.answer("done")
        for path in self.results():
            make_tone(path, freq=880)
        self.press_button("Convert 2 tracks")
        self.assertTrue(self.app.page.evaluate("() => document.activeElement.id === 'preview-list'"))
        self.app.press("Enter")
        self.assertEqual(self.app.dialog["kind"], "preview", "nothing goes on without a choice")
        self.app.press("ArrowLeft")
        self.app.press("ArrowDown")
        self.app.press("ArrowRight")
        self.assertEqual(
            [row["choice"] for row in self.app.dialog["props"]["rows"]], ["keep", "overwrite"]
        )
        self.app.press("Enter")
        self.assertEqual(self.app.dialog["kind"], "done")

    def test_choosing_with_the_mouse(self) -> None:
        tick(self.app, {RADIO: ("1", "5")})
        self.convert()
        self.app.answer("done")
        for path in self.results():
            make_tone(path, freq=880)
        self.press_button("Convert 2 tracks")
        self.app.page.set_viewport_size({"width": 720, "height": 560})
        self.app.settle()
        self.assert_fits("#dialogs")
        self.app.page.locator("#preview-list").get_by_text("Overwrite", exact=True).last.click()
        self.app.settle()
        self.assertEqual(
            [row["choice"] for row in self.app.dialog["props"]["rows"]], ["ask", "overwrite"]
        )
        self.press_button("Keep all my files")
        self.assertEqual(
            [row["choice"] for row in self.app.dialog["props"]["rows"]], ["keep", "keep"]
        )

    def test_a_long_list_only_draws_what_is_in_view(self) -> None:
        self.press_button("Convert 7 tracks")
        props = self.app.dialog["props"]
        template = props["rows"][1]
        many = [{**template, "id": i, "track": f"Track {i}"} for i in range(5000)]
        self.app.app.dialogs.update(self.app.dialog["id"], {
            "rows": many, "filters": [{"id": "all", "text": "All", "count": 5000}],
        })
        self.app.settle()
        self.assertLess(len(self.rows()), 60)
        self.assertIn("All 5,000", self.app.text("#dialogs"))
        self.app.page.locator("#preview-list").focus()
        self.app.press("End")
        self.assertEqual(self.rows()[-1], "Track 4999")

    def test_reasons_can_be_read_in_full(self) -> None:
        self.press_button("Convert 7 tracks")
        (first, *others) = self.app.dialog["props"]["rows"]
        reasons = [
            "Converted with another quality",
            "You kept your version, but the source or the settings changed",
            "Could not be read: " + "a longer explanation of what is wrong with this file, " * 4,
            "invalid Rekordbox file URL: file://localhost/" + "a-folder-without-any-space" * 6,
        ]
        rows = [first, *({**row, "reason": reason} for row, reason in zip(others, reasons))]
        rows[1]["note"] = "Reduced from 24-bit · 176.4 kHz"
        rows += [{**row, "id": 100 + row["id"]} for row in rows]
        self.app.app.dialogs.update(self.app.dialog["id"], {"rows": rows})
        for size in ((1120, 760), (720, 560), (1120, 760)):  # also after the window has changed
            self.app.page.set_viewport_size({"width": size[0], "height": size[1]})
            self.app.settle()
            self.app.page.wait_for_function(ROWS_FIT)
            self.assertEqual(self.app.page.evaluate(CUT_REASONS), [], size)

    def test_a_page_down_or_up_skips_no_file(self) -> None:
        self.press_button("Convert 7 tracks")
        template = self.app.dialog["props"]["rows"][1]
        long = "You kept your version, but the source or the settings changed. " * 3
        rows = [{**template, "id": i, "track": f"Track {i}", "reason": long if i % 7 == 3 else "Not converted yet"}
                for i in range(60)]
        self.app.app.dialogs.update(self.app.dialog["id"], {"rows": rows})
        for size in ((1120, 760), (720, 560)):
            self.app.page.set_viewport_size({"width": size[0], "height": size[1]})
            self.app.settle()
            self.app.page.wait_for_function(ROWS_FIT)
            self.app.page.locator("#preview-list").focus()
            for start, key in (("Home", "PageDown"), ("End", "PageUp")):
                self.app.press(start)
                seen, at = set(self.app.page.evaluate(IN_VIEW)), None
                # To the end; how many pages that takes depends on the system's font.
                while at != (at := self.app.page.locator("#preview-list").get_attribute("aria-activedescendant")):
                    self.app.press(key)
                    seen.update(self.app.page.evaluate(IN_VIEW))
                self.assertEqual({row["track"] for row in rows} - seen, set(), (size, key))

    def test_a_long_track_name_has_two_lines(self) -> None:
        self.press_button("Convert 7 tracks")
        rows = [dict(row) for row in self.app.dialog["props"]["rows"]]
        rows[0]["track"] = "Some Records - An Artist & Another One - A Title That Goes On (Extended Mix)"
        self.app.app.dialogs.update(self.app.dialog["id"], {"rows": rows})
        self.app.settle()
        cut = self.app.page.locator("#preview-list .track").first.evaluate(
            "(el) => el.scrollWidth > el.clientWidth || el.scrollHeight > el.clientHeight"
        )
        self.assertFalse(cut)


class ReportTests(ConvertPageCase):
    def test_problems_and_the_way_to_rekordbox(self) -> None:
        with Gate(errors={self.source(5).name: "<b>it broke</b>"}) as gate:
            gate.open()
            self.convert()
        text = self.app.text("#dialogs")
        for part in ("5 of 7 tracks converted", "2 tracks need attention", "Osk - Gone Missing",
                     "Failed", "<b>it broke</b>", "Next: import into Rekordbox",
                     "Do not use File → Import."):
            self.assertIn(part, text)
        self.app.page.set_viewport_size({"width": 720, "height": 560})
        self.app.settle()
        self.assert_fits("#dialogs")
        done = self.button("Done").bounding_box()
        self.assertLess(done["y"] + done["height"], 560)
        self.app.page.locator("#dialogs").get_by_text("Copy path").click()
        self.app.settle()
        self.assertEqual(len(self.host.copied), 1)
        self.assertEqual(self.app.text("#notice"), "Path copied")
        self.assertEqual(self.app.page.evaluate(ON_TOP), [], "nothing shines through")
        self.press_button("Done")
        self.assertIsNone(self.app.dialog)

    def test_many_playlists_in_the_last_step_leave_title_and_buttons_in_view(self) -> None:
        self.app.page.set_viewport_size({"width": 720, "height": 560})
        names = ", ".join(f"“A playlist with a longer name {n} [WAV]”" for n in range(60))
        with patch("ui.report._import_step", return_value=f"Drag only {names} into Playlists."):
            self.convert()
        title = self.app.page.locator(".dialog h1").bounding_box()
        done = self.button("Done").bounding_box()
        self.assertGreaterEqual(title["y"], 0)
        self.assertLess(done["y"] + done["height"], 560)
        self.assert_fits("#dialogs")

    def test_a_long_list_of_problems_scrolls_by_itself(self) -> None:
        self.app.page.set_viewport_size({"width": 720, "height": 560})
        self.convert()
        (problem,) = self.app.dialog["props"]["problems"]
        self.app.app.dialogs.update(self.app.dialog["id"], {
            "problems": [{**problem, "track": f"Track {n}"} for n in range(300)],
        })
        self.app.settle()
        done = self.button("Done").bounding_box()
        self.assertLess(done["y"] + done["height"], 560)
        last = self.app.page.locator(".problems").get_by_text("Track 299")
        last.scroll_into_view_if_needed()
        row, dialog = last.bounding_box(), self.app.page.locator(".dialog").bounding_box()
        self.assertGreater(row["y"], dialog["y"])
        self.assertLess(row["y"] + row["height"], done["y"])
        title = self.app.page.locator(".dialog h1").bounding_box()
        self.assertGreater(title["y"], dialog["y"], "only the table has moved")

    def test_a_run_that_could_not_start(self) -> None:
        self.xml.unlink()
        self.press_button("Convert 7 tracks")
        text = self.app.text("#dialogs")
        self.assertIn("Nothing was converted", text)
        self.assertIn("Source XML not found", text)
        self.assertNotIn("Show in Finder", text)
        self.assertNotIn("Next: import", text)


if __name__ == "__main__":
    unittest.main()
