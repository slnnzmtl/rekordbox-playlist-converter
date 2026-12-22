#!/usr/bin/env python3
"""execute_prepared() tells when each file starts and how it ended."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import threading
import unittest

import test_batch_resilience as library
from convert.write import execute_prepared


@unittest.skipUnless(library._HAS_FFMPEG, "ffmpeg not available")
class ItemEventTests(library.LibraryCase):
    def setUp(self) -> None:
        super().setUp()
        self.events: list[tuple[str, str]] = []
        self.lock = threading.Lock()

    def tell(self, item, result) -> None:
        with self.lock:
            self.events.append((item.source_path.name, result.outcome if result else "started"))

    def test_each_file_starts_and_ends_once(self) -> None:
        # Two playlists share a file; the unreadable one is never started.
        prepared = self._prepare({"P": ["One", "Junk", "Two"], "Q": ["Two"]})
        execute_prepared(prepared, on_item=self.tell)
        for name in ("one.flac", "two.flac"):
            self.assertEqual(
                [what for who, what in self.events if who == name], ["started", "succeeded"]
            )
        self.assertEqual(len(self.events), 4)

    def test_after_cancel_no_file_starts(self) -> None:
        prepared = self._prepare({"P": ["One", "Two"]})
        stop = threading.Event()

        def cancel_at_once(item, result) -> None:
            self.tell(item, result)
            stop.set()

        execute_prepared(prepared, on_item=cancel_at_once, cancel_event=stop, workers=1)
        self.assertEqual(self.events[0], ("one.flac", "started"))
        self.assertNotIn(("two.flac", "started"), self.events)
        self.assertIn(("two.flac", "cancelled"), self.events)


if __name__ == "__main__":
    unittest.main()
