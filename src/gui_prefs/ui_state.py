"""Window layout and recent files, stored under "ui" in the preferences file.

Older versions do not know that key and keep it.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gui_prefs.storage import (
    NewerPreferencesError,
    default_config_path,
    read_for_update,
    read_stored,
    write_stored,
)

UI_KEY = "ui"
RECENT_XML_MAX = 8
_MAX_PIXELS = 100_000


@dataclass(frozen=True)
class UiState:
    window: tuple[int, int, int, int] | None = None  # width, height, x, y
    sash: int | None = None  # only once the user has dragged the divider
    sort_column: str | None = None
    sort_reverse: bool = False
    recent_xml: tuple[str, ...] = ()  # newest first


def _pixels(value: Any) -> bool:
    return type(value) is int and abs(value) <= _MAX_PIXELS


def load_ui_state(config_path: Path | None = None) -> UiState:
    """Stored state; anything missing or malformed takes its default."""
    raw = read_stored(config_path or default_config_path()).get(UI_KEY)
    if not isinstance(raw, dict):
        return UiState()
    window = raw.get("window")
    if not (
        isinstance(window, list)
        and len(window) == 4
        and all(_pixels(v) for v in window)
        and window[0] > 1
        and window[1] > 1
    ):
        window = None
    stored = raw.get("sash")
    sash = stored if type(stored) is int and 0 <= stored <= _MAX_PIXELS else None
    column, reverse = None, False
    sort = raw.get("sort")
    if isinstance(sort, list) and len(sort) == 2:
        if isinstance(sort[0], str) and isinstance(sort[1], bool):
            column, reverse = sort
    recent = raw.get("recent_xml")
    paths = [p for p in recent if isinstance(p, str) and p] if isinstance(recent, list) else []
    return UiState(
        window=(window[0], window[1], window[2], window[3]) if window else None,
        sash=sash,
        sort_column=column,
        sort_reverse=reverse,
        recent_xml=tuple(paths[:RECENT_XML_MAX]),
    )


def save_ui_state(state: UiState, *, config_path: Path | None = None) -> None:
    """Store *state*; raise OSError when that fails.

    Does nothing while there is no preferences file: its absence is what makes
    the app show Welcome.
    """
    path = config_path or default_config_path()
    if not path.is_file():
        return
    raw = read_for_update(path)
    if raw is None:
        raise NewerPreferencesError
    if not raw:
        return  # was unreadable and is now moved aside
    raw[UI_KEY] = {
        "window": list(state.window) if state.window else None,
        "sash": state.sash,
        "sort": [state.sort_column, state.sort_reverse] if state.sort_column else None,
        "recent_xml": list(state.recent_xml),
    }
    write_stored(path, raw)
