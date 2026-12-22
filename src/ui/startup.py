"""First launch, saved preferences, finding the XML, updates, menu, guide."""

from __future__ import annotations

from ui.geometry import Frame
from ui.menu import Item, Menu
from ui.part import Part, action


class Startup(Part):
    @property
    def saved_frame(self) -> Frame | None:
        return None

    def remember_frame(self, frame: Frame | None) -> None:
        """The app is about to end; called on the main thread."""

    def start(self) -> None:
        self.sync_menu()

    def sync_menu(self) -> None:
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
    def open_library(self) -> None: ...

    @action("reloadLibrary")
    def reload_library(self) -> None: ...

    @action("openGuide")
    def open_guide(self) -> None: ...
