#!/usr/bin/env python3
"""Selection must survive filtering, reloads and duplicate playlist names."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

_SRC = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _p in (_SRC, _TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from gui_tk import app_patches, select_playlists_now, startup_patches, tk_available
from gui_xml_fixtures import TRACKLIST_XML, write_xml

DARK = ("", "Dark forest")
MORNING = ("", "Morning")


def _tk_root(test: unittest.TestCase):
    import tkinter as tk

    try:
        root = tk.Tk()
    except tk.TclError:
        test.skipTest("display not available")
    test.addCleanup(root.destroy)
    root.withdraw()
    return root


@unittest.skipUnless(tk_available(), "_tkinter not available")
class GuiSelectionTests(unittest.TestCase):
    def _app(self, xml: str = TRACKLIST_XML):
        from rb_converter_gui import ConverterApp

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        source = write_xml(self.dir, xml)
        patches = app_patches(
            **startup_patches(preferences={"source_xml": str(source)}),
            save_preferences=None,
        )
        patches.__enter__()
        self.addCleanup(patches.__exit__, None, None, None)
        return ConverterApp(_tk_root(self), documents_accessible=False)

    def _pick_playlists(self, app, *pairs) -> None:
        app.playlist_tree.selection_set(
            [i for i, m in app._playlist_iids.items() if (m[1], m[2]) in pairs]
        )
        select_playlists_now(app)

    def _pick_tracks(self, app, pair, keys) -> None:
        app.tracklist_tree.selection_set(
            [
                i
                for i, r in app._tracklist_iids.items()
                if (r.folder, r.name) == pair and r.key in keys
            ]
        )
        app._on_tracklist_select()

    def _picked(self, app) -> set[tuple[str, str]]:
        refs = (app._tracklist_iids.get(i) for i in app.tracklist_tree.selection())
        return {(r.name, r.key) for r in refs if r is not None}

    def _search_tracks(self, app, text: str) -> None:
        app.track_search_var.set(text)
        app._refresh_tracklist_preview()

    def _search_playlists(self, app, text: str) -> None:
        app.search_var.set(text)
        app._apply_playlist_filter()

    def test_hand_picked_tracks_survive_search(self) -> None:
        app = self._app()
        self._pick_playlists(app, DARK)
        self._pick_tracks(app, DARK, {"1"})
        self._search_tracks(app, "revelation")
        self.assertEqual(self._picked(app), set())
        self._search_tracks(app, "no such track")
        self._search_tracks(app, "")
        self.assertEqual(self._picked(app), {("Dark forest", "1")})

    def test_plain_click_while_filtered_replaces_hidden_tracks(self) -> None:
        app = self._app()
        self._pick_playlists(app, DARK)
        self._search_tracks(app, "revelation")
        row = next(iter(app._tracklist_iids))
        with patch.object(app.tracklist_tree, "identify_row", return_value=row):
            app._on_tracklist_button1(SimpleNamespace(x=1, y=1, state=0))
        self._search_tracks(app, "")
        self.assertEqual(self._picked(app), {("Dark forest", "2")})

    def test_adding_a_playlist_keeps_picked_tracks(self) -> None:
        app = self._app()
        self._pick_playlists(app, DARK)
        self._pick_tracks(app, DARK, {"2"})
        self._pick_playlists(app, DARK, MORNING)
        self.assertEqual(
            self._picked(app),
            {("Dark forest", "2"), ("Morning", "1"), ("Morning", "3")},
        )

    def test_playlist_selection_spans_searches(self) -> None:
        app = self._app()
        self._pick_playlists(app, DARK)
        self._search_playlists(app, "morning")
        self.assertEqual(app._selected_playlists(), [DARK])
        self._pick_playlists(app, MORNING)
        self.assertEqual(app._selected_playlists(), [DARK, MORNING])
        self._search_playlists(app, "")
        self.assertEqual(app._selected_playlists(), [DARK, MORNING])
        self.assertEqual(len(app.playlist_tree.selection()), 2)

    def test_plain_playlist_click_drops_hidden_playlists(self) -> None:
        app = self._app()
        self._pick_playlists(app, DARK)
        self._search_playlists(app, "morning")
        row = next(iter(app._playlist_iids))
        with patch.object(app.playlist_tree, "identify_row", return_value=row):
            app._on_playlist_button1(SimpleNamespace(x=1, y=1, state=0))
        self._pick_playlists(app, MORNING)
        self.assertEqual(app._selected_playlists(), [MORNING])

    def test_duplicate_playlist_names_list_their_own_tracks(self) -> None:
        """Each copy shows its own tracks, and Convert says why it is disabled."""
        app = self._app(TRACKLIST_XML.replace('Name="Morning"', 'Name="Dark forest"'))
        app._wav_dir_valid, app._wav_dir_checking = True, False
        copies = [DARK, ("", "Dark forest #2")]
        for pair, keys in zip(copies, (["1", "2", "999"], ["1", "3"])):
            self._pick_playlists(app, pair)
            self.assertEqual([r.key for r in app._tracklist_iids.values()], keys)
            with patch("gui.runtime.show_centered_message") as message:
                app._start_convert()
            message.assert_not_called()
            self.assertIn("named “Dark forest”", app.convert_reason_var.get())
            self.assertEqual(str(app.convert_btn.cget("state")), "disabled")
            self.assertFalse(app._busy)

    def test_convert_after_editing_xml_path_loads_instead(self) -> None:
        app = self._app()
        self._pick_playlists(app, DARK)
        other = self.dir / "other.xml"
        other.write_text(
            TRACKLIST_XML.replace("Dark forest", "Night drive"), encoding="utf-8"
        )
        app._wav_dir_valid, app._wav_dir_checking = True, False
        app.xml_var.set(str(other))
        app._start_convert()
        self.assertFalse(app._busy)
        self.assertIn("Night drive", {m[2] for m in app._playlist_iids.values()})

    def test_return_in_xml_field_loads_path(self) -> None:
        app = self._app()
        app.xml_var.set(str(self.dir / "gone.xml"))
        with patch("gui.runtime.show_centered_message"):
            self.assertEqual(app._on_xml_entry_return(), "break")
        self.assertIn("XML not found", app.status_var.get())


@unittest.skipUnless(tk_available(), "_tkinter not available")
class GuiRealEventTests(unittest.TestCase):
    """Drive Tk's own bindings: handlers called directly miss event ordering."""

    _app = GuiSelectionTests._app
    _picked = GuiSelectionTests._picked
    _pick_playlists = GuiSelectionTests._pick_playlists

    def _mapped_app(self):
        app = self._app()
        self.clock = 0
        app.root.attributes("-alpha", 0.0)
        app.root.geometry("1000x700+6000+6000")
        app.root.deiconify()
        first = app.playlist_tree.get_children("")[0]
        if not self._wait(app, lambda: app.playlist_tree.bbox(first)):
            self.skipTest("window was not mapped")
        return app

    def _wait(self, app, ready) -> bool:
        for _ in range(200):
            if ready():
                return True
            self._pump(app)
        return False

    def _pump(self, app) -> None:
        # Not root.update(): on macOS it can spin forever once a process has
        # shown and destroyed an earlier window.
        app.root.after(50, app.root.quit)
        app.root.mainloop()

    def _click(self, app, tree, find, *, button: int = 1, state: int = 0) -> None:
        """Click the row *find* returns, looked up after pending refreshes ran."""
        self._pump(app)
        iid = find()
        tree.see(iid)
        tree.update_idletasks()
        x, y, width, height = tree.bbox(iid)
        self.clock += 5000  # far apart, so Tk never sees a double-click
        at = {"x": x + width * 2 // 3, "y": y + height // 2, "time": self.clock}
        tree.event_generate(f"<ButtonPress-{button}>", state=state, **at)
        tree.event_generate(f"<ButtonRelease-{button}>", state=state, **at)
        self._pump(app)

    def test_hovering_a_track_shows_its_file_path(self) -> None:
        import tkinter as tk

        app = self._mapped_app()
        self._pick_playlists(app, DARK)
        self._pump(app)
        tree = app.tracklist_tree
        leaf = tree.get_children(tree.get_children("")[0])[0]
        tree.see(leaf)
        tree.update_idletasks()
        x, y, _width, height = tree.bbox(leaf)
        tree.event_generate("<Motion>", x=x + 10, y=y + height // 2)
        texts = [
            str(label.cget("text"))
            for tip in tree.winfo_children()
            if isinstance(tip, tk.Toplevel)
            for label in tip.winfo_children()
        ]
        self.assertEqual(texts, ["/Users/me/music/Bestial.flac"])

    def _click_playlist(self, app, name: str, **click: int) -> None:
        self._click(
            app, app.playlist_tree, lambda: self._playlist(app, name), **click
        )

    def _playlist(self, app, name: str) -> str:
        return next(i for i, m in app._playlist_iids.items() if m[2] == name)

    def _track(self, app, name: str, key: str) -> str:
        return next(
            i for i, r in app._tracklist_iids.items() if (r.name, r.key) == (name, key)
        )

    def _search_playlists(self, app, text: str) -> None:
        self._type(app, app.search_var, "_apply_playlist_filter", text)

    def _search_tracks(self, app, text: str) -> None:
        self._type(app, app.track_search_var, "_refresh_tracklist_preview", text)

    def _type(self, app, var, refresh: str, text: str) -> None:
        """Set a search box and wait for its delayed refresh to have run."""
        with patch.object(app, refresh, wraps=getattr(app, refresh)) as refreshed:
            var.set(text)
            self.assertTrue(self._wait(app, lambda: refreshed.called))
        self._pump(app)

    def _assert_click_drops_hidden_playlists(self, **click: int) -> None:
        app = self._mapped_app()
        self._click_playlist(app, "Dark forest")
        self._search_playlists(app, "morning")
        self._click_playlist(app, "Morning", **click)
        self.assertEqual(self._picked(app), {("Morning", "1"), ("Morning", "3")})

    def test_plain_click_drops_hidden_playlists(self) -> None:
        self._assert_click_drops_hidden_playlists()

    @unittest.skipUnless(sys.platform == "darwin", "Control-click adds elsewhere")
    def test_control_click_drops_hidden_playlists(self) -> None:
        self._assert_click_drops_hidden_playlists(state=0x4)

    def test_edit_mode_never_highlights_filtered_out_playlists(self) -> None:
        """Move to Trash acts on highlighted rows, so hidden ones must be gone."""
        app = self._mapped_app()
        self._click_playlist(app, "Dark forest")
        app._import_edit_draft = SimpleNamespace(dirty=False)
        self._search_playlists(app, "morning")
        self.assertEqual(self._picked(app), set())
        for button in (2, 3):
            with patch("gui.import_edit.tk.Menu") as menu:
                self._click_playlist(app, "Morning", button=button)
            menu.assert_called_once()
            self.assertEqual(self._picked(app), {("Morning", "1"), ("Morning", "3")})

    def test_plain_track_click_replaces_playlists_without_a_match(self) -> None:
        app = self._mapped_app()
        app.playlist_tree.selection_set(app.playlist_tree.get_children(""))
        self._pump(app)
        app.playlist_tree.selection_set(self._playlist(app, "Dark forest"))
        self._pump(app)
        self._search_tracks(app, "revelation")
        app.playlist_tree.selection_add(self._playlist(app, "Morning"))
        self._pump(app)
        self._click(
            app, app.tracklist_tree, lambda: self._track(app, "Dark forest", "2")
        )
        self._search_tracks(app, "")
        self.assertEqual(self._picked(app), {("Dark forest", "2")})

    def test_load_error_stays_visible_and_corrected_path_loads(self) -> None:
        app = self._mapped_app()
        good = app.xml_var.get()
        # Convert is disabled until the output folder check has finished.
        self.assertTrue(
            self._wait(
                app, lambda: app._wav_dir_valid and not app._wav_dir_checking
            )
        )
        self._click_playlist(app, "Dark forest")
        app.xml_var.set(str(self.dir / "gone.xml"))
        with patch("gui.runtime.show_centered_message") as message:
            app._on_xml_entry_return()
            self._pump(app)
            self.assertIn("XML not found", message.call_args.args[2])
            self.assertIn("XML not found", app.status_var.get())
            message.reset_mock()
            app.xml_var.set(good)
            app._start_convert()
            self._pump(app)
            message.assert_not_called()
        self.assertEqual(len(app._playlist_iids), 2)
        self.assertIn("Loaded 2 playlist(s)", app.status_var.get())


@unittest.skipUnless(tk_available(), "_tkinter not available")
class WelcomeConsentTests(unittest.TestCase):
    def _answer(self, *, toggle: bool, close: bool) -> bool:
        import tkinter as tk
        from gui.dialogs import show_welcome_dialog

        def walk(widget):
            yield widget
            for child in widget.winfo_children():
                yield from walk(child)

        def act(dialog) -> None:
            widgets = list(walk(dialog))
            if toggle:
                next(w for w in widgets if w.winfo_class() == "TCheckbutton").invoke()
            if close:
                dialog.tk.call(dialog.protocol("WM_DELETE_WINDOW"))
                return
            next(
                w
                for w in widgets
                if w.winfo_class() == "TButton" and w.cget("text") == "Continue"
            ).invoke()

        results: list[bool] = []
        root = _tk_root(self)
        with patch.object(tk.Toplevel, "wait_window", act), patch(
            "gui.dialogs.place_dialog_over_parent"
        ):
            show_welcome_dialog(
                root, "guide", on_result=lambda _action, on: results.append(on)
            )
        return results[0]

    def test_analytics_box_is_ticked_by_default_and_can_be_unticked(self) -> None:
        self.assertTrue(self._answer(toggle=False, close=False))
        self.assertFalse(self._answer(toggle=True, close=False))

    def test_closing_welcome_leaves_analytics_off(self) -> None:
        self.assertFalse(self._answer(toggle=False, close=True))


if __name__ == "__main__":
    unittest.main()
