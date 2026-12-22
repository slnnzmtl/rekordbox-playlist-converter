"""What the window logic needs from the computer it runs on.

desktop.py does it with a real window, the tests with a pretend one.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from ui.menu import Menu
from ui.messages import Patch


class Host(Protocol):
    def push(self, patch: Patch) -> None:
        """Hand the page a change. Must return at once."""

    def command(self, name: str) -> None:
        """Tell the page to do something that is no state ("find", "selectAll").

        A page with an open dialog ignores it.
        """

    def choose_file(self, title: str, folder: str, done: Callable[[Path | None], None]) -> None:
        """Show an open dialog for an XML file; *done* may come on any thread."""

    def choose_folder(self, title: str, folder: str, done: Callable[[Path | None], None]) -> None: ...

    def copy_text(self, text: str) -> None: ...

    def open_url(self, url: str) -> None: ...

    def reveal(self, path: Path) -> None:
        """Show a file, or its folder, in the Finder."""

    def set_title(self, title: str) -> None: ...

    def set_menu(self, menus: tuple[Menu, ...]) -> None: ...

    def close(self) -> None:
        """Close the window for good, without asking again."""
