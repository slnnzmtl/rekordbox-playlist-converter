"""Which Rekordbox XML to open: chosen, recent, the one of last time, or found."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from gui_prefs import RECENT_XML_MAX
from rekordbox_xml import path_is_under_documents
from ui.part import Part, action
from ui.text import tidy

SEARCHING = "Searching for Rekordbox XML…"
NONE_FOUND = (
    "No Rekordbox XML found in Documents or at the top of your home folder. "
    "Open it yourself, or export one first (in Rekordbox: File → Export "
    "Collection in xml format)."
)


class Opening(Part):
    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self.choosing = False  # the file dialog is open
        self._saved: Path | None = None  # the XML of last time
        self._listed: object = None  # the library that is in the recent files
        self._turn = 0  # counts the files opened, so that a late result is dropped
        self._asked = False  # someone clicked "Find it for me" and wants an answer
        self._out_of_date = False  # a conversion ran while it was searching

    @property
    def blocked(self) -> bool:
        """The library must not change now, or something else is in front."""
        app = self.app
        return bool(app.locked or app.manage.active or app.dialogs.any_open or self.choosing)

    def _open(
        self,
        path: Path,
        *,
        remember: bool = True,
        then: Callable[[], object] | None = None,
    ) -> None:
        """*remember*: open it again at the next launch. *then*: once it is loaded."""
        self._turn += 1
        library = self.app.library
        library.message = ""
        self.app.touch("library")
        if remember:
            # With the folder: a default that is in use must stay the same, also
            # when access to Documents changes. But never one that only stands in
            # for the user's, as it may before the probe is back, or later when
            # theirs cannot be used now.
            settings = self.app.settings
            known = self.app.startup.folder_known and settings.instead_of is None
            folder = {"library_dir": settings.output_dir} if known else {}
            self.app.prefs.save(source_xml=path, **folder)

        def shown() -> None:
            if then is not None and library.root is not None:
                then()

        library.load(path, shown)

    def changed(self) -> None:
        """Some part has changed something (see Startup.changed)."""
        if self.app.locked == "converting":
            self._out_of_date = True
        library = self.app.library
        if library.root is not self._listed:
            self._listed = library.root
            if library.root is not None and library.path is not None:
                self._remember_recent(library.path)  # also after a Reload that helped

    # --- chosen by the user -----------------------------------------------------

    @action("openLibrary")
    def open_library(self) -> None:
        """Ask for an XML file, load it and remember it."""
        if self.blocked:
            return
        self.choosing = True
        current = self.app.library.path
        self.app.host.choose_file(
            "Choose your Rekordbox XML export",
            self.app.startup.folder_for_dialog(current.parent if current else None),
            lambda path: self.app.loop.post(lambda: self._chosen(path)),
        )

    def _chosen(self, path: Path | None) -> None:
        self.choosing = False
        self.app.touch("library")  # what waited for the dialog can go on
        if path is not None and not (self.app.conversion.busy or self.app.manage.active):
            self._open(path)

    # --- recent files ------------------------------------------------------------

    def _set_recent(self, paths: tuple[str, ...]) -> None:
        self.app.prefs.change_layout(recent_xml=paths)
        self.app.startup.sync_menu()

    def _remember_recent(self, path: Path) -> None:
        shown = str(path.resolve())  # as source_xml is stored
        others = [p for p in self.app.prefs.layout.recent_xml if p != shown]
        self._set_recent((shown, *others)[:RECENT_XML_MAX])

    @action("clearRecent")
    def clear_recent(self) -> None:
        if not self.blocked:
            self._set_recent(())

    @action("openRecent")
    def open_recent(self, path: str) -> None:
        if self.blocked or path not in self.app.prefs.layout.recent_xml:
            return
        self._turn += 1
        turn, file = self._turn, Path(path)

        def ready(_stat: object) -> None:
            if turn == self._turn and not self.blocked:
                self._open(file)

        def not_ready(error: Exception) -> None:
            if not isinstance(error, OSError):
                raise error
            if isinstance(error, (FileNotFoundError, NotADirectoryError)):
                recent = self.app.prefs.layout.recent_xml
                self._set_recent(tuple(p for p in recent if p != path))
                text = f"This file is no longer there:\n{tidy(path)}"
            else:
                text = f"This file cannot be opened:\n{tidy(path)}\n{error.strerror}"
            if turn == self._turn:
                self.app.dialogs.message("Cannot open XML", text)

        self.app.work(file.stat, ready, not_ready)

    # --- at the start --------------------------------------------------------------

    def restore(self, saved: str) -> None:
        """Open the XML of last time, unless it has to wait for Documents."""
        self._saved = Path(saved).expanduser() if saved else None
        if self._saved is not None and not path_is_under_documents(self._saved):
            self._open_saved(self._saved, lambda: None)

    def look(self) -> None:
        """The app is starting: say so until it knows what there is to open."""
        self._set_searching(True)

    def documents_known(self) -> None:
        """The probe is back."""
        saved = self._saved
        if saved is None and not self.app.library.known:
            self._search()
        elif saved is None:
            self._saved_tried()
        elif self.app.startup.documents_accessible or not path_is_under_documents(saved):
            self._open_saved(saved, self._saved_tried)
        else:
            self._saved_tried()

    def _open_saved(self, path: Path, then: Callable[[], object]) -> None:
        """Quiet when it is gone: the empty window says enough."""

        def looked(there: bool) -> None:
            if there and self._turn == 0 and not self.app.library.known:
                self._open(path, remember=False)
            then()

        self.app.work(path.is_file, looked, lambda _error: looked(False))

    def _saved_tried(self) -> None:
        if self._asked:
            self._search()
        else:
            self._set_searching(False)

    # --- searching --------------------------------------------------------------------

    def _set_searching(self, searching: bool) -> None:
        self.app.library.searching = searching
        self.app.touch("library")

    @action("findLibrary")
    def find_library(self) -> None:
        if self.blocked:
            return
        self._asked = True
        self.app.library.message = ""
        if self.app.library.known:  # the window shows a library, no search
            self.app.say(SEARCHING, seconds=60)  # until it ends, which is sooner
        if not self.app.library.searching:
            self._search()

    def _search(self) -> None:
        library = self.app.library
        before = (self._turn, library.path, library.root)
        self._out_of_date = False
        self._set_searching(True)

        def same() -> bool:
            """Nothing was opened, reloaded or converted since."""
            now = (self._turn, library.path, library.root)
            return now == before and not self._out_of_date

        def found(paths: list[Path]) -> None:
            asked, self._asked = self._asked, False
            self._set_searching(False)
            self.app.unsay(SEARCHING)
            if not same() or self.app.locked or self.app.manage.active:
                return  # the user moved on
            if not paths:
                if asked:
                    self._say_none_found()
            else:
                show = self._open_found if len(paths) == 1 else self._let_choose
                self.app.startup.when_quiet(lambda: same() and show(paths, asked))

        home = Path.home()
        self.app.work(
            lambda: self.app.host.find_xml(home), found, lambda _error: found([])
        )

    def _say_none_found(self) -> None:
        if self.app.library.known:
            self.app.say(NONE_FOUND, seconds=10)
        else:
            self.app.library.message = NONE_FOUND

    def _open_found(self, paths: list[Path], asked: bool) -> None:
        path, library = paths[0], self.app.library

        def tell() -> None:
            self.app.say(f"Found and loaded {tidy(path)}", seconds=5)

        if library.root is not None and library.path == path:
            tell()  # loading it again would lose the ticks
        else:
            self._open(path, remember=asked, then=tell if asked else None)

    def _let_choose(self, paths: list[Path], _asked: bool) -> None:
        def answered(answer: str, data: dict[str, Any]) -> None:
            index = data.get("index")
            if answer == "open" and isinstance(index, int) and 0 <= index < len(paths):
                self._open(paths[index])

        # props: paths; answers: "open" with data index, "cancel"
        self.app.dialogs.open(
            "chooser", "Choose a Rekordbox XML",
            {"paths": [tidy(path) for path in paths]}, answered,
        )
