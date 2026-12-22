"""What the app remembers between launches. The file is the one of the Tk versions."""

from __future__ import annotations

import dataclasses
import threading
from typing import Any

from analytics import disable_analytics, enable_analytics
from gui_prefs import (
    UiState,
    default_config_path,
    load_preferences,
    load_ui_state,
    save_preferences,
    save_ui_state,
)
from ui.part import Part


class Prefs(Part):
    def __init__(self, app: Any) -> None:
        super().__init__(app)
        # No file yet: this is what makes the app show Welcome.
        self.first_launch = not default_config_path().is_file()
        self.saved: dict[str, str] = load_preferences()  # as it was at launch
        self.layout: UiState = load_ui_state()
        self.statistics = self.saved.get("analytics") == "on"
        # Every save reads the file and writes it back, and the last one, when
        # the app ends, comes from the main thread.
        self._writing = threading.Lock()

    def save(self, **changes: Any) -> bool:
        """Store settings (see save_preferences). Says so when that fails."""
        try:
            with self._writing:
                save_preferences(**changes)
        except OSError:
            self.app.say("Couldn’t save preferences", "error")
            return False
        return True

    def set_statistics(self, on: bool) -> None:
        """Turn anonymous statistics on or off; raise OSError when that fails."""
        with self._writing:
            if on:
                enable_analytics(surface="gui")
            else:
                disable_analytics()
        self.statistics = on

    def change_layout(self, **changes: Any) -> None:
        """Change fields of ``layout`` (UiState) and store it at once."""
        with self._writing:
            layout = dataclasses.replace(self.layout, **changes)
            if layout == self.layout:
                return
            self.layout = layout
            try:
                save_ui_state(layout)
            except OSError:
                pass  # still right in this window
