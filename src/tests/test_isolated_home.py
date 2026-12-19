#!/usr/bin/env python3
"""The suite must never touch the settings of the person running it."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import re
import sys
import unittest
from pathlib import Path

_TESTS = Path(__file__).resolve().parent
if str(_TESTS.parent) not in sys.path:
    sys.path.insert(0, str(_TESTS.parent))

from gui_prefs import default_config_path


class IsolatedHomeTests(unittest.TestCase):
    def test_preferences_live_in_the_scratch_home(self) -> None:
        self.assertTrue(default_config_path().is_relative_to(isolated_home.HOME))

    def test_every_test_module_is_isolated_before_its_other_imports(self) -> None:
        for path in sorted(_TESTS.glob("test_*.py")):
            with self.subTest(path=path.name):
                imports = re.findall(
                    r"^(?:import|from) (\w+)", path.read_text("utf-8"), re.MULTILINE
                )
                self.assertEqual(imports[:2], ["__future__", "isolated_home"])


if __name__ == "__main__":
    unittest.main()
