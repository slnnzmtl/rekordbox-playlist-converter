"""Base of the controller's parts, and the registry of page actions."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, TypeVar

if TYPE_CHECKING:
    from ui.controller import Controller

F = TypeVar("F", bound=Callable[..., object])


def action(name: str) -> Callable[[F], F]:
    """Let the page (and the menu) call this method as *name*.

    The payload's keys become keyword arguments, so give them the page's names.
    """

    def mark(method: F) -> F:
        method.page_action = name  # type: ignore[attr-defined]
        return method

    return mark


class Part:
    """One area of the app. It may use the others through ``self.app``.

    A part keeps plain Python state, changes it only on the loop, and calls
    ``self.app.touch("section")`` after a change. ``sections`` says how to draw
    what it owns; the controller asks once per round and sends what differs.
    """

    def __init__(self, app: Controller) -> None:
        self.app = app

    def sections(self) -> Mapping[str, Callable[[], Any]]:
        """Section or map name -> function that builds its present value."""
        return {}

    def start(self) -> None:
        """Called once, when the page is ready for the first time."""

    def actions(self) -> dict[str, Callable[..., object]]:
        found = {}
        for name in dir(type(self)):
            method = getattr(type(self), name)
            if hasattr(method, "page_action"):
                found[method.page_action] = getattr(self, name)
        return found
