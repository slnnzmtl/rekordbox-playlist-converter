"""The order in which the app starts, and the menu bar.

macOS asks the user before an app may read Documents, and until the answer any
look into that folder can hang. So a child process looks first (probe_documents),
only after Welcome, and nothing here touches Documents before it is back.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from analytics import flush_pending
from gui_prefs import default_output_paths, load_preferences, resolve_startup_paths
from rekordbox_xml import path_is_under_documents
from ui.geometry import Frame
from ui.menu import Item, Menu
from ui.part import Part
from ui.text import tidy

# The answer is nearly always there before anyone could read that we wait.
SAY_WAITING_AFTER_S = 1.0


class Startup(Part):
    documents_accessible = False  # known only after the probe

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self.begun = False  # Welcome is answered, or was not needed
        self.folder_known = False  # until then a stand-in may be shown
        self._first_folder = Path()
        self._stands_in = False  # _first_folder is not what the user has saved
        self.slow = False  # macOS has not answered at once
        self._waiting: list[Callable[[], object]] = []
        self._menus: tuple[Menu, ...] = ()

    # --- the window's place --------------------------------------------------

    @property
    def saved_frame(self) -> Frame | None:
        return self.app.prefs.layout.window

    def remember_frame(self, frame: Frame | None) -> None:
        """The app is about to end; called on the main thread."""
        if frame is not None:
            self.app.prefs.change_layout(window=frame)

    # --- starting --------------------------------------------------------------

    def start(self) -> None:
        prefs = self.app.prefs
        self.sync_menu()
        self._first_folder, self._stands_in = _folder_before_probe(prefs.saved)
        saved = prefs.saved.get("library_dir")
        self.app.settings.set_output_dir(
            self._first_folder,
            instead_of=Path(saved).expanduser() if saved and self._stands_in else None,
        )
        self.app.opening.restore(prefs.saved.get("source_xml", ""))
        if prefs.statistics:
            flush_pending()
        if prefs.first_launch:
            self.app.help.welcome(self._begin)
        else:
            self._begin()

    def _begin(self) -> None:
        self.begun = True
        self.app.opening.look()
        self.app.help.check_at_start()
        self.app.loop.later(SAY_WAITING_AFTER_S, self._still_waiting)
        self.app.work(
            self._probe,
            lambda found: self._probed(*found),
            lambda _error: self._probed(
                False, self._first_folder, self.app.settings.instead_of
            ),
        )

    @property
    def waits_for_folder(self) -> bool:
        """The output folder shown is not the user's: that one is in Documents,
        and macOS has not said yet whether the app may look there."""
        shown = self.app.settings.output_dir
        return self._stands_in and not self.folder_known and shown == self._first_folder

    def _still_waiting(self) -> None:
        self.slow = True
        self.app.touch("convert")

    def _probe(self) -> tuple[bool, Path, Path | None]:
        """On a worker, as it lasts until the user has answered macOS.

        Returns also the saved folder when the other one only stands in for it.
        """
        accessible = self.app.host.probe_documents(Path.home() / "Documents")
        default, xml = default_output_paths(documents_accessible=accessible)
        prefs = load_preferences()  # read now: it may have changed meanwhile
        folder, _xml = resolve_startup_paths(
            prefs,
            default_wav_dir=default,
            default_import_xml=xml,
            documents_accessible=accessible,
        )
        saved = prefs.get("library_dir")
        # Not ==, as the saved folder may be the default, or a link to it.
        if saved and folder is default:
            return accessible, folder, Path(saved).expanduser()
        return accessible, folder, None

    def _probed(self, accessible: bool, folder: Path, instead_of: Path | None) -> None:
        self.documents_accessible = accessible
        self.folder_known = True
        settings = self.app.settings
        chosen_meanwhile = settings.output_dir != self._first_folder
        in_use = self.app.conversion.busy or self.app.manage.active
        shown = settings.output_dir, settings.instead_of
        if (folder, instead_of) != shown and not (chosen_meanwhile or in_use):
            settings.set_output_dir(folder, instead_of=instead_of)
        self.app.touch("convert")
        self.app.opening.documents_known()

    def folder_for_dialog(self, preferred: Path | None) -> str:
        """Where a file dialog starts, without touching a forbidden Documents."""
        if preferred is not None and preferred != Path():
            if self.documents_accessible or not path_is_under_documents(preferred):
                return str(preferred.expanduser())
        return str(Path.home() / "Documents" if self.documents_accessible else Path.home())

    # --- what follows from changes elsewhere --------------------------------------

    def changed(self) -> None:
        """The controller calls this whenever a part has changed something."""
        self.app.opening.changed()
        while self._waiting and not self.app.opening.blocked:
            self._waiting.pop(0)()
        self.sync_menu()

    def when_quiet(self, show: Callable[[], object]) -> None:
        """Run *show* now, or once no dialog is open and nothing is running.

        For what the user did not ask for right now, so that it never covers
        what they are doing.
        """
        self._waiting.append(show)
        self.app.touch("dialogs")

    def sync_menu(self) -> None:
        """Hand the menu bar over again; cheap when nothing changed."""
        menus = self._menu_bar()
        if menus != self._menus:
            self._menus = menus
            self.app.host.set_menu(menus)

    def _menu_bar(self) -> tuple[Menu, ...]:
        dialogs = self.app.dialogs
        free = not (self.app.locked or self.app.manage.active or dialogs.any_open)
        recent: list[Item | Menu | None] = [
            Item(tidy(path), "openRecent", {"path": path}, enabled=free)
            for path in self.app.prefs.layout.recent_xml
        ]
        if recent:
            recent += [None, Item("Clear Menu", "clearRecent", enabled=free)]
        else:
            recent = [Item("No recent files", enabled=False)]
        return (
            Menu(
                "File",
                (
                    Item("Open…", "openLibrary", key="o", enabled=free),
                    Menu("Open Recent", tuple(recent)),
                    Item("Reload", "reloadLibrary", key="r", enabled=free),
                    None,
                    Item(
                        "Find", command="find", key="f",
                        enabled=not (self.app.locked or dialogs.any_open),
                    ),
                    None,
                    Item("Search for Rekordbox XML…", "findLibrary", enabled=free),
                ),
            ),
            Menu(
                "Help",
                (
                    Item("How to Use…", "openGuide", key="?"),
                    Item("Check for Updates…", "checkForUpdates"),
                    None,
                    Item(
                        "Send Anonymous Usage Statistics", "toggleStatistics",
                        checked=self.app.prefs.statistics,
                        enabled="welcome" not in dialogs.kinds(),  # it asks the same
                    ),
                ),
            ),
        )


def _folder_before_probe(saved: dict[str, str]) -> tuple[Path, bool]:
    """The saved output folder, not looked at yet. One in Documents has to wait:
    then it is another folder, and True."""
    folder = Path(saved.get("library_dir", "")).expanduser()
    if folder == Path() or path_is_under_documents(folder):
        return default_output_paths(documents_accessible=False)[0], True
    return folder, False
