#!/usr/bin/env python3
"""Files changed outside the app: keep the user's version or overwrite it."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import contextlib
import io
import subprocess
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

_TESTS = Path(__file__).resolve().parent
for _path in (_TESTS.parent, _TESTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from gui_tk import tk_available
from test_batch_resilience import _HAS_FFMPEG, LibraryCase

import convert.encode as convert_encode
import convert.write as convert_write
import converter_manifest
import rb_playlist_to_wav as cli
from convert.models import conversion_exit_code
from convert.prepare import prepare_batch
from convert.preview import (
    conflict_indexes,
    preview_block_message,
    preview_dialog_footer,
    resolve_conflicts,
)
from convert.rerun import recorded_snapshot_matches
from rekordbox_xml import encode_location, load_dj_playlists


def _tone(path: Path, *, rate: int = 44100, freq: int = 440, codec: str = "") -> None:
    subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
         f"sine=f={freq}:d=0.3:r={rate}", "-ac", "2",
         *(["-c:a", codec] if codec else []), str(path)],
        check=True,
    )


def _pcm(path: Path) -> bytes:
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-f", "s16le", "-"],
        check=True, capture_output=True,
    ).stdout


@unittest.skipUnless(_HAS_FFMPEG, "ffmpeg not available")
class ConflictChoiceTests(LibraryCase):
    fmt = "wav"

    def _plan(self, names: list[str], *, force: bool = False, title: str = "P"):
        prepared, errors = prepare_batch(
            self._xml({title: names}), [(None, title)], self.library, self.output,
            output_format=self.fmt, force=force,
        )
        self.assertEqual(errors, [])
        return prepared

    def _convert(self, names: list[str]) -> list[Path]:
        prepared = self._plan(names)
        self.assertEqual(convert_write.execute_prepared(prepared).errors, [])
        return [item.dest_path for item in prepared.items]

    def _actions(self, prepared) -> list[str]:
        return [item.action for item in prepared.preview.items]

    def test_kept_file_is_untouched_described_truthfully_and_protected(self) -> None:
        (dest,) = self._convert(["One"])
        _tone(dest, rate=48000, freq=880)
        mine = dest.read_bytes()

        prepared = self._plan(["One"])
        self.assertIn("1 unresolved conflict", preview_block_message(
            prepared.preview, self.library))
        resolve_conflicts(prepared, "keep")
        self.assertIsNone(preview_block_message(prepared.preview, self.library))
        stats = convert_write.execute_prepared(prepared)
        self.assertEqual((stats.reused, conversion_exit_code(stats)), (1, 0))
        self.assertEqual(dest.read_bytes(), mine)
        (track,) = load_dj_playlists(self.output).findall("COLLECTION/TRACK")
        self.assertEqual(track.get("SampleRate"), "48000")
        self.assertEqual(track.get("Size"), str(len(mine)))

        self.assertIsNone(converter_manifest.open_library(self.library).error)
        self.assertEqual(self._actions(self._plan(["One"])), ["reuse"])
        # Anything that would rebuild the file has to ask again.
        forced = self._plan(["One"], force=True)
        self.assertEqual(self._actions(forced), ["external_modification_conflict"])
        _tone(self.root / "one.flac", freq=300)
        again = self._plan(["One"])
        self.assertEqual(self._actions(again), ["external_modification_conflict"])
        self.assertIn("You kept your own version", again.preview.items[0].reason)
        resolve_conflicts(again, "overwrite")
        convert_write.execute_prepared(again)
        self.assertEqual(_pcm(dest), _pcm(self.root / "one.flac"))
        self.assertEqual(self._actions(self._plan(["One"], force=True)), ["transcode"])

    def test_overwrite_uses_the_source_not_the_edited_audio(self) -> None:
        # A source that needs no encoding is where the edited file could be reused.
        ready = self.root / "ready.wav"
        _tone(ready, codec="pcm_s16le")
        self.locations["Ready"] = encode_location(ready)
        dests = self._convert(["One", "Ready"])
        for dest in dests:
            _tone(dest, freq=880, codec="pcm_s16le")
        prepared = self._plan(["One", "Ready"])
        resolve_conflicts(prepared, "overwrite")
        self.assertTrue(all(i.replaces_bytes for i in prepared.preview.items))
        stats = convert_write.execute_prepared(prepared)
        self.assertEqual(conversion_exit_code(stats), 0)
        self.assertEqual(_pcm(dests[0]), _pcm(self.root / "one.flac"))
        self.assertEqual(_pcm(dests[1]), _pcm(ready))
        self.assertEqual(
            self._actions(self._plan(["One", "Ready"])), ["reuse", "reuse"]
        )

    def test_an_overwrite_that_did_not_happen_asks_again(self) -> None:
        stop = threading.Event()
        stop.set()
        broken_encoder = patch.object(
            convert_encode, "_temp_beside", side_effect=OSError("disk full")
        )
        for kept in (False, True):
            for why in ("cancelled", "failed"):
                with self.subTest(kept=kept, why=why):
                    self.setUp()
                    (dest,) = self._convert(["One"])
                    _tone(dest, freq=880)
                    mine = dest.read_bytes()
                    if kept:
                        prepared = self._plan(["One"])
                        resolve_conflicts(prepared, "keep")
                        convert_write.execute_prepared(prepared)
                    prepared = self._plan(["One"], force=True)
                    resolve_conflicts(prepared, "overwrite")
                    if why == "cancelled":
                        convert_write.execute_prepared(prepared, cancel_event=stop)
                    else:
                        with broken_encoder:
                            stats = convert_write.execute_prepared(prepared)
                        self.assertEqual(len(stats.errors), 1)
                        self.assertIn("disk full", stats.errors[0])

                    again = self._plan(["One"], force=True)
                    self.assertEqual(
                        self._actions(again), ["external_modification_conflict"]
                    )
                    convert_write.execute_prepared(again)
                    self.assertEqual(dest.read_bytes(), mine)

    def test_a_picture_cannot_be_kept_as_audio(self) -> None:
        (dest,) = self._convert(["One"])
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
             "color=s=16x16", "-frames:v", "1", "-f", "image2", "-c:v", "png",
             str(dest)],
            check=True,
        )
        prepared = self._plan(["One"])
        resolve_conflicts(prepared, "keep")
        stats = convert_write.execute_prepared(prepared)
        self.assertEqual(len(stats.errors), 1)
        self.assertIn("not a readable audio file", stats.errors[0])

    def test_a_file_that_is_not_audio_cannot_be_kept(self) -> None:
        dest, _other = self._convert(["One", "Two"])
        dest.write_bytes(b"broken" * 100)
        prepared = self._plan(["One", "Two"])
        resolve_conflicts(prepared, "keep")
        stats = convert_write.execute_prepared(prepared)
        self.assertEqual(len(stats.errors), 1)
        self.assertEqual(dest.read_bytes(), b"broken" * 100)
        self.assertEqual(
            self._actions(self._plan(["One", "Two"])),
            ["external_modification_conflict", "reuse"],
        )

    def test_a_change_after_choosing_is_never_overwritten(self) -> None:
        (dest,) = self._convert(["One"])
        dest.write_bytes(b"first edit")
        prepared = self._plan(["One"])
        resolve_conflicts(prepared, "overwrite")
        dest.write_bytes(b"second, later edit")
        stats = convert_write.execute_prepared(prepared)
        self.assertEqual(len(stats.conflicts), 1)
        self.assertEqual(dest.read_bytes(), b"second, later edit")

    def test_cli_names_the_option_and_applies_it(self) -> None:
        (dest,) = self._convert(["One"])
        _tone(dest, freq=880)
        mine = dest.read_bytes()
        argv = ["--xml", str(self._xml({"P": ["One"]})), "--playlist", "P",
                "--wav-dir", str(self.library)]
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            self.assertEqual(cli.main([*argv, "--dry-run"]), 1)
            self.assertIn("--on-conflict keep", err.getvalue())
            self.assertEqual(cli.main([*argv, "--on-conflict", "keep"]), 0)
            self.assertEqual(dest.read_bytes(), mine)
        self.assertEqual(self._actions(self._plan(["One"])), ["reuse"])

    def test_preview_buttons_apply_to_the_selected_conflicts(self) -> None:
        if not tk_available():
            self.skipTest("_tkinter not available")
        import tkinter as tk
        from tkinter import ttk

        from gui.dialogs import show_conversion_preview_dialog

        for dest in self._convert(["One", "Two"]):
            _tone(dest, freq=880)
        _tone(self.root / "three.flac")
        self.locations["Three"] = encode_location(self.root / "three.flac")
        prepared = self._plan(["Three", "One", "Two"])
        preview = prepared.preview
        info, block = preview_dialog_footer(preview, self.library)
        picked: list[tuple[list[int], str]] = []

        def on_resolve(indexes, choice):
            picked.append((indexes, choice))
            resolve_conflicts(prepared, choice, indexes)
            return preview.items, *preview_dialog_footer(preview, self.library)

        try:
            root = tk.Tk()
        except tk.TclError:
            self.skipTest("display not available")
        self.addCleanup(root.destroy)

        def pump() -> None:
            root.after(60, root.quit)
            root.mainloop()

        dlg = show_conversion_preview_dialog(
            root, summary="", items=preview.items, action_labels={},
            bit_depth_labels={}, sample_rate_labels={}, info_message=info,
            block_message=block, on_back=dlg_noop, on_convert=dlg_noop,
            place_over=lambda _dlg: None,
            conflicts=conflict_indexes(preview), on_resolve=on_resolve,
        )
        pump()
        widgets = [dlg]
        for widget in widgets:
            widgets.extend(widget.winfo_children())
        (table,) = [w for w in widgets if isinstance(w, ttk.Treeview)]
        buttons = {
            str(w.cget("text")): w for w in widgets if isinstance(w, ttk.Button)
        }

        def click(text: str) -> None:
            button = buttons[text]
            at = {"x": button.winfo_width() // 2, "y": button.winfo_height() // 2}
            button.event_generate("<Enter>", **at)
            button.event_generate("<ButtonPress-1>", **at)
            button.event_generate("<ButtonRelease-1>", **at)
            pump()

        def shown() -> list[str]:
            return [table.set(i, "action") for i in table.get_children()]

        self.assertEqual(table.selection(), ("1", "2"))
        self.assertEqual(str(buttons["Convert"].cget("state")), "disabled")
        click("Keep my file")
        self.assertEqual(shown(), ["Convert", "Keep my file", "Keep my file"])
        self.assertEqual(str(buttons["Convert"].cget("state")), "normal")
        table.selection_set("0", "2")
        pump()
        click("Overwrite")  # row 0 is not a conflict and must not be touched
        self.assertEqual(picked[-1], ([2], "overwrite"))
        self.assertEqual(shown(), ["Convert", "Keep my file", "Overwrite"])
        table.selection_set("0")
        pump()
        self.assertEqual(str(buttons["Overwrite"].cget("state")), "disabled")


def dlg_noop() -> None:
    pass


class AiffConflictTests(ConflictChoiceTests):
    """The same promises for AIFF, whose tags are written into the file."""

    fmt = "aiff"
    test_cli_names_the_option_and_applies_it = None
    test_preview_buttons_apply_to_the_selected_conflicts = None
    test_overwrite_uses_the_source_not_the_edited_audio = None

    def test_new_rekordbox_tags_do_not_touch_a_kept_file(self) -> None:
        (dest,) = self._convert(["One"])
        _tone(dest, freq=880)
        mine = dest.read_bytes()
        prepared = self._plan(["One"])
        resolve_conflicts(prepared, "keep")
        convert_write.execute_prepared(prepared)

        xml = self._xml({"P": ["One"]})
        xml.write_text(
            xml.read_text(encoding="utf-8").replace('Name="One"', 'Name="One" BPM="1"'),
            encoding="utf-8",
        )
        prepared, _errors = prepare_batch(
            xml, [(None, "P")], self.library, self.output, output_format="aiff"
        )
        self.assertEqual(self._actions(prepared), ["refresh_xml"])
        convert_write.execute_prepared(prepared)
        self.assertEqual(dest.read_bytes(), mine)
        record = next(iter(
            converter_manifest.open_library(self.library).manifest.tracks.values()
        ))["aiff"]
        self.assertTrue(record["kept"])


class CoarseTimeTests(unittest.TestCase):
    def test_only_times_rounded_by_the_drive_are_tolerated(self) -> None:
        stored = {"size": 5, "mtime_ns": 1_797_694_771_123_456_789}

        def matches(mtime_ns: int, size: int = 5) -> bool:
            return recorded_snapshot_matches(
                stored, {"size": size, "mtime_ns": mtime_ns}
            )

        self.assertTrue(matches(1_797_694_770_000_000_000))  # FAT32, 2 s
        self.assertTrue(matches(1_797_694_771_120_000_000))  # exFAT, 10 ms
        self.assertFalse(matches(1_797_694_771_123_456_790))  # precise drive
        self.assertFalse(matches(1_797_694_774_000_000_000))  # later edit
        self.assertFalse(matches(1_797_694_770_000_000_000, size=6))
        self.assertFalse(recorded_snapshot_matches(stored, None))


if __name__ == "__main__":
    unittest.main()
