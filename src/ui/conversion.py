"""From Convert to the finish report."""

from __future__ import annotations

from collections.abc import Callable

from ui.part import Part


class Conversion(Part):
    busy = False

    def cancel(self, then: Callable[[], object] | None = None) -> None:
        """Stop after the files in progress; *then* runs once it has stopped."""
