"""What the window logic needs from the computer it runs on.

desktop.py does it with a real window, the tests with a pretend one.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from ui.menu import Menu
from ui.messages import Patch
from update_check import UpdateCheckResult


class Host(Protocol):
    def push(self, patch: Patch) -> None:
        """Hand the page a change. Must return at once."""

    def command(self, name: str) -> None:
        """Tell the page to do something that is no state ("find", "selectAll").

        A page with an open dialog ignores it.
        """

    def new_page(self) -> None:
        """Load the page again, as the one before is gone. It says "ready"."""

    def choose_file(self, title: str, folder: str, done: Callable[[Path | None], None]) -> None:
        """Show an open dialog for an XML file; *done* may come on any thread."""

    def choose_folder(self, title: str, folder: str, done: Callable[[Path | None], None]) -> None: ...

    def copy_text(self, text: str) -> None: ...

    def open_url(self, url: str) -> None: ...

    def reveal(self, path: Path) -> None:
        """Show a file, or its folder, in the Finder."""

    def set_title(self, title: str) -> None: ...

    def title_bar(self, double: bool) -> None:
        """The mouse went down on an empty place at the top of the window: move
        the window along, or do what a double click on a title bar does."""

    def set_menu(self, menus: tuple[Menu, ...]) -> None: ...

    # These three wait for an answer, so call them in Controller.work().

    def probe_documents(self, folder: Path) -> bool:
        """May the app read Documents? The first time, macOS asks the user."""

    def find_xml(self, home: Path) -> list[Path]:
        """Rekordbox exports in the home folder and in its Documents."""

    def check_for_update(self) -> UpdateCheckResult: ...

    def close(self) -> None:
        """Close the window for good, without asking again."""
