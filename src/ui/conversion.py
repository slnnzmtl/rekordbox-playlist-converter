"""From Convert to the finish report."""

from __future__ import annotations

from collections.abc import Callable

from ui.part import Part


class Conversion(Part):
    @property
    def busy(self) -> bool:
        """From the click on Convert until the report, the preview included.

        Also read on the window's own thread, so it must only read a flag.
        """
        return False

    def cancel(self, then: Callable[[], object] | None = None) -> None:
        """Stop after the files in progress; *then* runs once it has stopped."""
