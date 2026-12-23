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

from version import __version__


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


if __name__ == "__main__":
    unittest.main()
