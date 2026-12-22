"""The Rekordbox XML and what is ticked in it."""

from __future__ import annotations

from ui.part import Part


class Library(Part):
    loading = False

    @property
    def known(self) -> bool:
        """There is a library to show, or one that is loading or did not load."""
        return False
