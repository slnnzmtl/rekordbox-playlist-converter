#!/usr/bin/env python3
from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import sys
import unittest
from pathlib import Path
_SRC = Path(__file__).resolve().parents[1]
_REPO = Path(__file__).resolve().parents[2]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from update_check import UpdateCheckResult
from version import __version__

from gui_tk import app_patches


class VersionDisplayTests(unittest.TestCase):
    def test_version_matches_current_release(self) -> None:
        self.assertEqual(__version__, "2.1.0")

    def test_spec_bundle_version_matches_app_version(self) -> None:
        spec = (_REPO / "rb_converter.spec").read_text()
        ns: dict = {"SPECPATH": str(_REPO)}
        exec(spec.split("binaries = []", 1)[0], ns)
        self.assertEqual(ns["app_version"], __version__)
        self.assertIn('"CFBundleShortVersionString": app_version', spec)
        self.assertIn('"CFBundleVersion": app_version', spec)

    def test_gui_shows_version_in_window_title(self) -> None:
        try:
            import _tkinter  # noqa: F401
        except ImportError:
            self.skipTest("_tkinter not available")

        import tkinter as tk
        from rb_converter_gui import ConverterApp

        root = None
        try:
            with app_patches(
                check_for_update=UpdateCheckResult(kind="up_to_date"),
                            ):
                root = tk.Tk()
                root.withdraw()
                ConverterApp(root, documents_accessible=False)
            self.assertEqual(
                root.title(),
                f"Simple Rekordbox Converter {__version__}",
            )
        except tk.TclError:
            self.skipTest("tk.TclError: display not available")
        finally:
            if root is not None:
                root.destroy()


if __name__ == "__main__":
    unittest.main()
