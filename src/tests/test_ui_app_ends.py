#!/usr/bin/env python3
"""The process ends when its window has closed."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import subprocess
import sys
import unittest
from pathlib import Path

# pywebview answers each click on a thread of its own. When that click closed
# the window, the answer never arrives, and Python would wait for the thread.
STUCK = """
import sys, threading
import rb_converter_app
from ui import desktop
def run(check=None):
    threading.Thread(target=threading.Event().wait).start()
    print("closed")
desktop.run = run
sys.argv = ["app"]
sys.exit(rb_converter_app.main())
"""


class EndTests(unittest.TestCase):
    def test_a_click_that_is_never_answered_does_not_keep_the_app_running(self) -> None:
        done = subprocess.run(
            [sys.executable, "-c", STUCK], cwd=Path(__file__).parents[1],
            capture_output=True, text=True, timeout=20,
        )
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "closed"), done.stderr)


if __name__ == "__main__":
    unittest.main()
