#!/usr/bin/env python3
"""One progress figure across prepare, preview and write that never goes back."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import sys
import unittest
from pathlib import Path

_SRC = Path(__file__).resolve().parents[1]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from convert.progress import OverallProgress, format_time_left


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now


class OverallProgressTests(unittest.TestCase):
    def test_never_goes_back_across_phases(self) -> None:
        bar = OverallProgress(playlists=2, clock=_Clock())
        seen: list[float] = []
        bar.start_playlist(0, "A")
        for i in range(1, 4):
            seen.append(bar.update("prepare", i, 3, "a.flac").percent)
        bar.start_playlist(1, "B")
        for i in range(1, 3):
            seen.append(bar.update("prepare", i, 2, "b.flac").percent)
        for i in range(1, 5):
            seen.append(bar.update("preview", i, 4, "x.flac").percent)
        bar.start_write(80)
        for i in range(1, 5):
            seen.append(bar.update("convert", i, 4, "x.wav").percent)
        seen.append(bar.update("import_xml", 4, 4, "").percent)
        self.assertEqual(seen, sorted(seen))
        self.assertEqual(seen[-1], 100.0)
        self.assertLessEqual(bar.update("prepare", 1, 3, "late").percent, 100.0)

    def test_preview_waits_at_the_end_of_preparing(self) -> None:
        bar = OverallProgress(playlists=1, clock=_Clock())
        bar.start_playlist(0, "A")
        bar.update("prepare", 2, 2, "a")
        done = bar.update("preview", 3, 3, "a").percent
        self.assertEqual(done, bar.percent)
        self.assertLess(done, 15.0)
        self.assertGreater(done, 0.0)

    def test_status_lines(self) -> None:
        clock = _Clock()
        bar = OverallProgress(playlists=1, clock=clock)
        bar.start_playlist(0, "Dark forest")
        self.assertEqual(
            bar.update("prepare", 3, 10, "Bestial.flac").status,
            "Preparing Dark forest: 3 of 10 — Bestial.flac",
        )
        self.assertEqual(
            bar.update("preview", 1, 4, "Bestial.flac").status,
            "Checking 1 of 4 — Bestial.flac",
        )
        bar.start_write(80)
        clock.now += 1
        self.assertEqual(
            bar.update("convert", 1, 80, "Bestial.wav").status,
            "Converting 1 of 80 — Bestial.wav",
        )
        self.assertEqual(
            bar.update("import_xml", 80, 80, "").status, "Updating import XML…"
        )

    def test_time_left_after_a_few_files(self) -> None:
        clock = _Clock()
        bar = OverallProgress(playlists=1, clock=clock)
        bar.start_write(80)
        clock.now += 4
        bar.update("convert", 1, 80, "a.wav")
        self.assertNotIn("left", bar.update("copy", 2, 80, "b.wav").status)
        clock.now += 26  # 30 s for 3 files: 10 s each, 77 to go
        self.assertEqual(
            bar.update("convert", 3, 80, "c.wav").status,
            "Converting 3 of 80 — c.wav — about 13 min left",
        )

    def test_format_time_left(self) -> None:
        self.assertEqual(format_time_left(20), "less than a minute left")
        self.assertEqual(format_time_left(89), "about 1 min left")
        self.assertEqual(format_time_left(3 * 60 + 10), "about 3 min left")
        self.assertEqual(format_time_left(60 * 60), "about 1 h left")
        self.assertEqual(format_time_left(65 * 60), "about 1 h 5 min left")


if __name__ == "__main__":
    unittest.main()
