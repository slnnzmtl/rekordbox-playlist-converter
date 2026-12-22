"""First launch, saved preferences, finding the XML, updates, menu, guide."""

from __future__ import annotations

from pathlib import Path

from ui.geometry import Frame
from ui.menu import Item, Menu
from ui.part import Part, action


class Startup(Part):
    documents_accessible = False  # known only after the probe

    @property
    def saved_frame(self) -> Frame | None:
        return self.app.prefs.layout.window

    def remember_frame(self, frame: Frame | None) -> None:
        """The app is about to end; called on the main thread."""
        if frame is not None:
            self.app.prefs.change_layout(window=frame)

    def folder_for_dialog(self, preferred: Path | None) -> str:
        """Where a file dialog starts, without touching a forbidden Documents."""
        return str(preferred or Path.home())

    def start(self) -> None:
        self.sync_menu()

    def sync_menu(self) -> None:
        """Hand the menu bar over again; cheap when nothing changed."""
        self.app.host.set_menu(
            (
                Menu(
                    "File",
                    (
                        Item("Open…", "openLibrary", key="o"),
                        Item("Reload", "reloadLibrary", key="r"),
                        None,
                        Item("Find", command="find", key="f"),
                    ),
                ),
                Menu("Help", (Item("How to Use…", "openGuide", key="?"),)),
            )
        )

    @action("openLibrary")
    def open_library(self) -> None:
        """Ask for an XML file, load it and remember it."""

    @action("reloadLibrary")
    def reload_library(self) -> None: ...

    @action("openGuide")
    def open_guide(self) -> None: ...
