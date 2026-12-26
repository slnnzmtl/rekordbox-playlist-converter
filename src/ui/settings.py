"""Format, quality and output folder: the choices under "Convert to"."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import converter_manifest
from convert.quality import (
    coerce_bit_depth,
    coerce_output_format,
    coerce_sample_rate,
)
from converter_manifest import OpenLibraryResult
from gui_prefs import default_output_paths, import_xml_path
from rekordbox_xml import path_is_under_documents
from ui.library import Selection
from ui.loop import Timer
from ui.messages import Convert, Reason
from ui.part import Part, action
from ui.text import count, tidy

READY = "You see a preview first. Nothing is written until you confirm."
NO_LIBRARY = "Choose a Rekordbox XML export first."
LOADING = "Loading XML…"
NOT_LOADED = "That XML did not load: choose another, or reload to retry."
BAD_FOLDER = "Choose a usable output folder."
UNREADABLE = "Converter manifest is invalid: "  # as open_library() says it
LIST_UNREADABLE = "This app’s list of the files in this folder can’t be read. Choose another folder."
CHECKING = "Checking the output folder…"
WAITING = "Waiting until macOS lets the app use your Documents folder…"
NOT_FOUND = (
    "Your output folder {saved} was not found. Connect its drive and open the app "
    "again, or go on with {shown}."
)
NOT_ALLOWED = (
    "macOS does not let the app use your output folder {saved}. Allow it under "
    "Privacy & Security in System Settings and open the app again, or go on with {shown}."
)
# A check is nearly always over before anyone could read that it runs.
SAY_CHECKING_AFTER_S = 0.7


@dataclass(frozen=True)
class _Checked:
    """What a worker found in the output folder."""

    opened: OpenLibraryResult
    exists: bool
    can_manage: bool  # import file and manifest are there


def _check(folder: Path) -> _Checked:
    opened = converter_manifest.open_library(folder)
    usable = opened.error is None
    return _Checked(
        opened=opened,
        exists=folder.is_dir(),
        can_manage=usable
        and import_xml_path(folder).is_file()
        and converter_manifest.manifest_path(folder).is_file(),
    )


def _reason(text: str, tone: str = "plain", action: str = "") -> Reason:
    return {"text": text, "tone": tone, "action": action}  # type: ignore[typeddict-item]


class Settings(Part):
    checking = False  # the folder is being looked at, on a worker
    error = ""  # why the folder cannot be used
    opened: OpenLibraryResult | None = None  # result of the last good check

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        saved = app.prefs.saved
        self.output_format: str = coerce_output_format(saved.get("output_format"))
        self.max_bit_depth: int = coerce_bit_depth(saved.get("bit_depth"))
        self.max_sample_rate: int = coerce_sample_rate(saved.get("sample_rate"))
        # A stand-in until startup.py sets the real one.
        self.output_dir: Path = default_output_paths(documents_accessible=False)[0]
        # The user's saved folder, while output_dir only stands in for it because
        # theirs cannot be used now. It must not be stored over theirs.
        self.instead_of: Path | None = None
        self._check_number = 0  # only the newest check counts
        self._slow: Timer | None = None  # until the check is worth a word
        self._say_checking = False
        self._folder_exists = False
        self._can_manage = False
        self._choosing = False  # the folder dialog is open

    def sections(self) -> dict[str, Callable[[], Any]]:
        return {"convert": self._section}

    @property
    def import_file(self) -> Path:
        return import_xml_path(self.output_dir)

    # --- the output folder ----------------------------------------------------

    def set_output_dir(self, folder: Path, *, instead_of: Path | None = None) -> None:
        """Use *folder* and check it. Does not store it.

        *instead_of*: the user's own folder, when this one only stands in for it.
        """
        self.instead_of = instead_of
        folder = folder.expanduser()
        self.output_dir = folder if folder.is_absolute() else Path.home() / folder
        self.error = ""
        self._folder_exists = self._can_manage = False
        self.recheck()

    def recheck(self) -> None:
        """Look at the folder again, after a conversion or an edit of it."""
        self._check_number += 1
        number, folder = self._check_number, self.output_dir
        self.checking = True
        self.opened = None
        self._quiet()
        self._slow = self.app.loop.later(SAY_CHECKING_AFTER_S, self._still_checking)
        self.app.touch("convert")

        def done(found: _Checked) -> None:
            if number != self._check_number:
                return  # another folder was chosen meanwhile
            error = found.opened.error or ""
            if error.startswith(UNREADABLE):
                error = f"{LIST_UNREADABLE}\n{error.removeprefix(UNREADABLE)}"
            self.opened = None if error else found.opened
            self._folder_exists = found.exists
            self._can_manage = found.can_manage
            self._checked(error)

        def failed(exc: Exception) -> None:
            if number == self._check_number:
                self._folder_exists = self._can_manage = False
                self._checked(f"The output folder cannot be read: {exc}")

        self.app.work(lambda: _check(folder), done, failed)

    def _checked(self, error: str) -> None:
        self._quiet()
        self.checking = False
        self.error = error
        self.app.touch("convert")

    def _still_checking(self) -> None:
        self._say_checking = True
        self.app.touch("convert")

    def _quiet(self) -> None:
        self._say_checking = False
        if self._slow is not None:
            self._slow.cancel()

    def _note(self) -> str:
        """Why another folder is shown than the user has saved."""
        startup = self.app.startup
        if self.instead_of is None or not startup.folder_known:
            return ""  # before macOS has answered, theirs may still be used
        forbidden = (
            not startup.documents_accessible and path_is_under_documents(self.instead_of)
        )
        text = NOT_ALLOWED if forbidden else NOT_FOUND
        return text.format(saved=tidy(self.instead_of), shown=tidy(self.output_dir))

    # --- actions ----------------------------------------------------------------

    @property
    def _fixed(self) -> bool:
        return bool(self.app.locked or self.app.manage.active)

    @action("setFormat")
    def set_format(self, value: str) -> None:
        if not self._fixed:
            self.output_format = coerce_output_format(value)
            self._store(output_format=self.output_format)

    @action("setBitDepth")
    def set_bit_depth(self, value: str) -> None:
        if not self._fixed:
            self.max_bit_depth = coerce_bit_depth(value)
            self._store(bit_depth=self.max_bit_depth)
            self.app.library.limits_changed()

    @action("setSampleRate")
    def set_sample_rate(self, value: str) -> None:
        if not self._fixed:
            self.max_sample_rate = coerce_sample_rate(value)
            self._store(sample_rate=self.max_sample_rate)
            self.app.library.limits_changed()

    def _store(self, **changes: Any) -> None:
        self.app.prefs.save(**changes)
        self.app.touch("convert")

    @action("changeOutput")
    def choose_output(self) -> None:
        if self._fixed or self._choosing:
            return
        self._choosing = True
        self.app.host.choose_folder(
            "Choose the output folder",
            self.app.startup.folder_for_dialog(self.output_dir),
            lambda folder: self.app.loop.post(lambda: self._chosen(folder)),
        )

    def _chosen(self, folder: Path | None) -> None:
        self._choosing = False
        if folder is None or self.app.conversion.busy or self.app.manage.active:
            return
        self.set_output_dir(folder)
        self.app.prefs.save(library_dir=self.output_dir)

    @action("copyImportPath")
    def copy_import_path(self) -> None:
        self.app.host.copy_text(str(self.import_file))
        self.app.say("Path copied")

    @action("revealImport")
    def reveal_import(self) -> None:
        """Before the first conversion there is only the folder to show."""
        self.app.host.reveal(self.import_file)

    # --- can Convert run? ---------------------------------------------------------

    def chosen(self) -> Selection | Reason:
        """What Convert would convert now, or why it cannot run."""
        library = self.app.library
        if library.loading:
            return _reason(LOADING)
        if not library.known:
            return _reason(NO_LIBRARY)
        if library.error:
            return _reason(NOT_LOADED, "error", "reload")
        selection = library.selection()
        if isinstance(selection, str):
            return _reason(selection, "warn")
        if self.error:
            return _reason(BAD_FOLDER, "error", "changeOutput")
        if self.checking:
            return _reason(CHECKING if self._say_checking else "")
        if self.app.startup.waits_for_folder:
            return _reason(WAITING if self.app.startup.slow else "")
        return selection

    def _section(self) -> Convert:
        chosen = self.chosen()
        ready = isinstance(chosen, Selection)
        # While the folder is looked at, the button keeps its words.
        looking = self.checking or self.app.startup.waits_for_folder
        selection = chosen if ready else looking and self.app.library.selection()
        button = "Convert"
        if isinstance(selection, Selection) and not self.error:
            tracks = {key for keys in selection.keys.values() for key in keys}
            button = "Convert " + count(len(tracks), "track")
        return {
            "format": self.output_format,  # type: ignore[typeddict-item]
            "bitDepth": str(self.max_bit_depth),  # type: ignore[typeddict-item]
            "sampleRate": str(self.max_sample_rate),  # type: ignore[typeddict-item]
            "output": tidy(self.output_dir),
            "outputError": self.error,
            "outputNote": self._note(),
            "importFile": tidy(self.import_file),
            "canReveal": self._folder_exists,
            "hasConverted": self._can_manage,
            "canManage": self._can_manage
            and not (self.checking or self._fixed or self.app.startup.waits_for_folder),
            "button": button,
            "enabled": ready and not self._fixed,
            "reason": _reason(READY) if isinstance(chosen, Selection) else chosen,
        }
