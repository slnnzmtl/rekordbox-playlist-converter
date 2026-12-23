#!/usr/bin/env python3
"""The page's shared parts, in a real browser."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import re
import unittest
from unittest.mock import patch

from ui_app import PageTestCase

from ui.page import build_page, web_folder

# Opens a list of 10,000 rows in the middle of the window.
LONG_LIST = """() => {
  const el = document.createElement("div");
  el.id = "long"; el.className = "list"; el.style.height = "300px";
  document.getElementById("middle").append(el);
  window.long = new ui.List({el, height: () => 30,
    render: (r) => h("div", {key: r.id}, r.text)});
  long.set(Array.from({length: 10000}, (_, i) => ({id: "r" + i, text: "Row " + i})));
}"""


class PageTests(PageTestCase):
    def test_page_tells_python_it_is_ready_and_draws(self) -> None:
        app = self.open().start()
        self.assertIn("REKORDBOX LIBRARY", app.text("#top").upper())

    def test_names_are_shown_as_text_and_never_run(self) -> None:
        app = self.open().start()
        name = "<img src=x onerror=\"window.hacked=1\"></script><script>window.hacked=1</script>\u2028'\\"
        app.app.dialogs.message(name, name)
        app.settle()
        self.assertEqual(app.page.locator(".dialog h1").text_content(), name)
        self.assertIsNone(app.page.evaluate("window.hacked || null"))
        self.assertEqual(app.page.locator(".dialog img").count(), 0)

    def test_page_cannot_load_anything(self) -> None:
        app = self.open().start()
        blocked = app.page.evaluate(
            """async () => {
              const out = [];
              document.addEventListener("securitypolicyviolation", (e) => out.push(e.violatedDirective));
              await fetch("https://example.invalid/").catch(() => 0);
              const img = new Image(); img.src = "https://example.invalid/a.png";
              const s = document.createElement("script"); s.textContent = "window.hacked = 1";
              document.body.append(img, s);
              await new Promise((r) => setTimeout(r, 200));
              return [out.length, window.hacked || null];
            }"""
        )
        self.assertEqual(blocked, [3, None])
        # The browser logs each refusal, and Playwright counts the refused image.
        app.errors.clear()
        app.requests.clear()

    def test_no_script_uses_html_from_text(self) -> None:
        for path in sorted(web_folder().glob("*.js")):
            self.assertNotRegex(
                path.read_text("utf-8"),
                r"innerHTML|outerHTML|insertAdjacentHTML|document\.write|\beval\(",
                path.name,
            )
        self.assertNotRegex(build_page(), r"(src|href)=[\"']?(https?:)?//")

    def test_dialog_holds_the_focus_and_gives_it_back(self) -> None:
        app = self.open().start()
        app.page.evaluate(LONG_LIST)
        app.page.locator("#long").focus()
        answers: list[str] = []
        app.app.dialogs.question(
            "Remove?", "It goes.", yes="Remove", no="Keep",
            on_yes=lambda: answers.append("yes"), on_no=lambda: answers.append("no"),
        )
        app.settle()
        focused = "document.activeElement.textContent"
        self.assertEqual(app.page.evaluate(focused), "Keep")
        for want in ("Remove", "Keep"):
            app.press("Tab")
            self.assertEqual(app.page.evaluate(focused), want)
        app.press("Escape")
        self.assertEqual(answers, ["no"])
        self.assertEqual(app.page.evaluate("document.activeElement.id"), "long")

    def test_tab_goes_through_the_window_and_around(self) -> None:
        app = self.open().start()
        app.page.evaluate(
            """() => ui.draw(document.getElementById("middle"), [
              h("button", {}, "one"), h("button", {disabled: true}, "off"),
              h("input", {class: "field", "aria-label": "two"}), h("button", {tabindex: -1}, "skip"),
              h("button", {}, "three")])"""
        )
        seen = []
        name = "document.activeElement.ariaLabel || document.activeElement.textContent"
        for key in ("Tab", "Tab", "Tab", "Tab", "Shift+Tab", "Shift+Tab"):
            app.press(key)
            seen.append(app.page.evaluate(name))
        self.assertEqual(seen, ["one", "two", "three", "one", "three", "two"])

    def test_return_presses_the_default_button(self) -> None:
        app = self.open().start()
        app.app.dialogs.message("Done", "All fine.")
        app.settle()
        app.press("Enter")
        self.assertIsNone(app.dialog)

    def test_return_on_a_question_is_no_unless_yes_has_the_focus(self) -> None:
        app = self.open().start()
        answers: list[str] = []
        for keys in (["Enter"], ["Tab", "Enter"]):
            app.app.dialogs.question(
                "Remove?", "It goes.", yes="Remove", no="Keep",
                on_yes=lambda: answers.append("yes"), on_no=lambda: answers.append("no"),
            )
            app.settle()
            for key in keys:
                app.press(key)
        self.assertEqual(answers, ["no", "yes"])

    def test_a_very_long_message_leaves_title_and_button_in_view(self) -> None:
        app = self.open(size=(720, 560)).start()
        app.app.dialogs.message("Failed", "/" + "a" * 900 + "\n" + "A line of it.\n" * 80)
        app.settle()
        self.assertGreaterEqual(app.page.locator(".dialog h1").bounding_box()["y"], 0)
        button = app.page.get_by_role("button", name="OK").bounding_box()
        self.assertLess(button["y"] + button["height"], 560)
        self.assertLessEqual(*app.page.evaluate(
            "() => { const d = document.querySelector('.dialog'); return [d.scrollWidth, d.clientWidth]; }"
        ))
        app.press("ArrowDown")
        self.assertGreater(app.page.evaluate("document.querySelector('.dialog').scrollTop"), 0)
        app.press("Enter")
        self.assertIsNone(app.dialog)

    def test_buttons_look_the_same_in_a_dialog(self) -> None:
        app = self.open().start()
        look = "(el) => { const s = getComputedStyle(el); return [s.backgroundColor, s.borderTopWidth, s.color]; }"
        app.page.evaluate("ui.draw(document.getElementById('middle'), ui.parts.button('Outside'))")
        outside = app.page.locator("#middle .button").evaluate(look)
        app.app.dialogs.question("Remove?", "It goes.", yes="Remove", no="Keep", on_yes=lambda: None)
        app.settle()
        self.assertEqual(app.page.get_by_role("button", name="Keep").evaluate(look), outside)

    def test_a_held_key_presses_a_button_once(self) -> None:
        app = self.open().start()
        app.page.evaluate(
            """() => { window.clicks = 0;
              ui.draw(document.getElementById("middle"), [ui.parts.button("Go", () => { window.clicks++; }),
                h("input", {class: "field", "aria-label": "words"})]); }"""
        )
        app.page.locator("#middle .button").focus()
        for _ in range(3):  # held down: the keyboard repeats it
            app.page.keyboard.down("Enter")
        app.page.keyboard.up("Enter")
        self.assertEqual(app.page.evaluate("clicks"), 1)
        app.app.dialogs.message("Done", "All fine.")
        app.settle()
        app.page.keyboard.down("Enter")
        app.app.dialogs.message("Next", "Nobody has read this.")
        app.settle()
        app.page.keyboard.down("Enter")
        app.settle()
        self.assertEqual(app.dialog["title"], "Next")
        app.page.keyboard.up("Enter")
        app.press("Enter")
        app.page.get_by_label("words").focus()
        for _ in range(3):
            app.page.keyboard.down("Space")
        app.page.keyboard.up("Space")
        self.assertEqual(app.page.get_by_label("words").input_value(), "   ")

    def test_a_file_dropped_on_the_window_does_not_replace_it(self) -> None:
        app = self.open().start()
        refused = app.page.evaluate(
            """() => ["dragover", "drop"].map((type) => {
              const data = new DataTransfer();
              data.items.add(new File(["x"], "library.xml"));
              const e = new DragEvent(type, {bubbles: true, cancelable: true, dataTransfer: data});
              document.getElementById("middle").dispatchEvent(e);
              return e.defaultPrevented;
            })"""
        )
        self.assertEqual(refused, [True, True])

    def test_engines_without_focus_visible_show_the_focus_too(self) -> None:
        # macOS 12.0 to 12.2. There, a rule with an unknown selector counts for nothing.
        old = build_page().replace(":focus-visible)", ":nope)").replace(":focus-visible", ":nope")
        with patch("ui_app.build_page", lambda: old):
            app = self.open().start()
        app.page.evaluate(LONG_LIST)
        app.page.locator("#long").focus()
        cursor = app.page.locator("#long .cursor").evaluate("(el) => getComputedStyle(el).boxShadow")
        self.assertIn("inset", cursor)
        app.app.dialogs.message("Done", "All fine.")
        app.settle()
        ring = app.page.get_by_role("button", name="OK").evaluate("(el) => getComputedStyle(el).outlineStyle")
        self.assertEqual(ring, "solid")

    def test_styles_only_use_what_the_oldest_engine_has(self) -> None:
        for path in sorted(web_folder().glob("*.css")):  # both came with Safari 15.4
            text = path.read_text("utf-8")
            self.assertNotIn("overflow-wrap: anywhere", text, path.name)
            if path.name != "older.css":
                for selector in re.findall(r"[^{}]*:focus-visible[^{}]*(?=\{)", text):
                    self.assertNotIn(":hover", selector, "that part would be lost too")

    def test_long_list_has_only_the_rows_in_view(self) -> None:
        app = self.open().start()
        app.page.evaluate(LONG_LIST)
        app.settle()
        rows = app.page.locator("#long .rows > *")
        self.assertLess(rows.count(), 40)
        app.page.evaluate("long.spec.el.scrollTop = 150000")
        app.settle()
        self.assertIn("Row 5000", rows.all_inner_texts())
        app.page.locator("#long").focus()
        app.press("End")
        self.assertIn("Row 9999", rows.all_inner_texts())
        self.assertIn("9999", app.page.locator("#long").get_attribute("aria-activedescendant"))

    def test_an_edited_text_box_is_not_overwritten(self) -> None:
        app = self.open().start()
        value = app.page.evaluate(
            """() => {
              const box = document.createElement("div"); document.body.append(box);
              const show = (value) => ui.draw(box, h("input", {class: "field", value}));
              show("a"); const input = box.firstChild;
              input.focus(); input.value = "abc"; show("ab");
              const typing = input.value;
              input.blur(); show("ab");
              return [typing, input.value];
            }"""
        )
        self.assertEqual(value, ["abc", "ab"])

    def test_colours_follow_the_mac_while_open(self) -> None:
        app = self.open(scheme="light").start()
        ground = "getComputedStyle(document.body).backgroundColor"
        light = app.page.evaluate(ground)
        app.page.emulate_media(color_scheme="dark")
        self.assertNotEqual(app.page.evaluate(ground), light)


def _luminance(colour: str) -> float:
    parts = [int(colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (p / 12.92 if p <= 0.03928 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


class ColourTests(unittest.TestCase):
    PAIRS = [
        *((text, ground) for text in ("text", "soft", "muted", "link", "warn", "error", "star")
          for ground in ("ground", "side", "panel", "card", "hover")),
        *((text, ground) for text in ("text", "soft", "error") for ground in ("field", "field-hover")),
        ("muted", "field"),
        ("text", "segment"), ("error", "error-ground"), ("error", "error-hover"), ("text", "error-ground"),
        ("ground", "text"), ("warn", "picked"), ("error", "picked"), ("star", "picked"), ("link", "picked"),
        ("on-primary", "primary"), ("on-primary", "primary-hover"), ("on-picked", "picked"),
        ("on-mode", "mode"), ("on-mode-soft", "mode"),
        ("good", "good-ground"), ("warn", "warn-ground"),
    ]

    def test_every_text_colour_can_be_read(self) -> None:
        css = (web_folder() / "app.css").read_text("utf-8")
        light, dark = re.findall(r":root \{(.*?)\}", css, re.S)
        for name, block in (("light", light), ("dark", dark)):
            colours = dict(re.findall(r"--([\w-]+): (#[0-9a-f]{6});", block))
            for text, ground in self.PAIRS:
                a, b = sorted((_luminance(colours[text]), _luminance(colours[ground])))
                with self.subTest(theme=name, text=text, ground=ground):
                    self.assertGreaterEqual((b + 0.05) / (a + 0.05), 4.5)


if __name__ == "__main__":
    unittest.main()
