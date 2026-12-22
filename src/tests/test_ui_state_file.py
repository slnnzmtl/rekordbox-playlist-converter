#!/usr/bin/env python3
"""Window place, divider, track sort and recent XML files in the preferences file."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import json
import tempfile
import unittest
from pathlib import Path

from gui_prefs import UiState, load_preferences, load_ui_state, save_preferences, save_ui_state


class UiStateFileTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "preferences.json"

    def test_round_trip_beside_the_settings(self) -> None:
        save_preferences(output_format="aiff", config_path=self.path)
        state = UiState(
            window=(900, 600, -40, 30), sash=320, sort_column="track",
            sort_reverse=True, recent_xml=("/a.xml", "/b.xml"),
        )
        save_ui_state(state, config_path=self.path)
        self.assertEqual(load_ui_state(self.path), state)
        self.assertEqual(load_preferences(self.path)["output_format"], "aiff")
        # Settings saved later, also by 2.1.0, keep it.
        save_preferences(output_format="wav", config_path=self.path)
        self.assertEqual(load_ui_state(self.path), state)
        self.assertEqual(json.loads(self.path.read_text())["version"], 1)

    def test_nothing_is_saved_before_the_settings_file_exists(self) -> None:
        save_ui_state(UiState(sash=300), config_path=self.path)
        self.assertFalse(self.path.exists())

    def test_bad_values_are_ignored(self) -> None:
        for bad in (
            {"window": [900, "x", 0, 0], "sash": -5, "sort": [7, True],
             "recent_xml": "text"},
            {"window": [0, 0, 0, 0], "sash": True, "sort": "track",
             "recent_xml": [1, "", None]},
            {"window": [10**9, 600, 0, 0], "sash": 1.5, "sort": [["track"], 1]},
            ["not an object"],
        ):
            with self.subTest(bad=bad):
                self.path.write_text(json.dumps({"version": 1, "ui": bad}))
                self.assertEqual(load_ui_state(self.path), UiState())

    def test_a_newer_file_is_left_alone(self) -> None:
        text = json.dumps({"version": 2, "ui": {"sash": 1}})
        self.path.write_text(text)
        with self.assertRaises(OSError):
            save_ui_state(UiState(sash=300), config_path=self.path)
        self.assertEqual(self.path.read_text(), text)


if __name__ == "__main__":
    unittest.main()
