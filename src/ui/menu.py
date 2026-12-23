"""The menu bar as plain data; mac.py turns it into a real one.

The usual Mac items (About, Hide, Quit, Copy, Paste, Minimize …) are added there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Item:
    """Runs *action* in Python, or *command* in the page (ui.command there)."""

    title: str
    action: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    command: str = ""
    key: str = ""  # "o" is Command-O, "?" is Command-?
    enabled: bool = True
    checked: bool = False


@dataclass(frozen=True)
class Menu:
    title: str
    items: tuple[Item | Menu | None, ...]  # None is a line between items
