"""Format, quality and output folder: the choices under "Convert to"."""

from __future__ import annotations

from pathlib import Path

from converter_manifest import OpenLibraryResult
from gui_prefs import import_xml_path
from ui.part import Part


class Settings(Part):
    output_dir: Path = Path()
    checking = False  # the folder is being looked at, on a worker
    error = ""  # why the folder cannot be used
    opened: OpenLibraryResult | None = None  # result of the last good check

    @property
    def import_file(self) -> Path:
        return import_xml_path(self.output_dir)

    def set_output_dir(self, folder: Path) -> None:
        """Use *folder* and check it. Does not store it."""
        self.output_dir = folder
        self.recheck()

    def recheck(self) -> None:
        """Look at the folder again, after a conversion or an edit of it."""
