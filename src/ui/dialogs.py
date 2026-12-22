"""Open dialogs: a stack, of which the page shows the last one."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from ui.messages import Dialog
from ui.part import Part, action

# answer: the button ("ok", "cancel", …); data: what else the page sends along.
OnAnswer = Callable[[str, dict[str, Any]], object]


@dataclass
class _Open:
    dialog: Dialog
    on_answer: OnAnswer | None
    # Answers that do something without closing the dialog.
    stays_for: frozenset[str] = field(default_factory=frozenset)


class Dialogs(Part):
    """Escape and a click on the close button answer "cancel"."""

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self._open: list[_Open] = []
        self._last_id = 0

    def sections(self) -> dict[str, Callable[[], Any]]:
        return {"dialogs": lambda: [entry.dialog for entry in self._open]}

    @property
    def any_open(self) -> bool:
        return bool(self._open)

    def kinds(self) -> list[str]:
        return [entry.dialog["kind"] for entry in self._open]

    def open(
        self,
        kind: str,
        title: str,
        props: dict[str, Any] | None = None,
        on_answer: OnAnswer | None = None,
        *,
        stays_for: tuple[str, ...] = (),
    ) -> int:
        self._last_id += 1
        dialog: Dialog = {
            "id": self._last_id, "kind": kind, "title": title, "props": props or {}
        }
        self._open.append(_Open(dialog, on_answer, frozenset(stays_for)))
        self.app.touch("dialogs")
        return self._last_id

    def update(self, dialog_id: int, props: dict[str, Any]) -> None:
        """Replace some of an open dialog's props."""
        for entry in self._open:
            if entry.dialog["id"] == dialog_id:
                old = entry.dialog
                entry.dialog = {**old, "props": {**old["props"], **props}}  # type: ignore[typeddict-item]
                self.app.touch("dialogs")

    def close(self, dialog_id: int) -> None:
        """Close it without an answer; fine when it is gone already."""
        self._open = [e for e in self._open if e.dialog["id"] != dialog_id]
        self.app.touch("dialogs")

    def close_kind(self, kind: str) -> None:
        for entry in [e for e in self._open if e.dialog["kind"] == kind]:
            self.close(entry.dialog["id"])

    @action("dialogAnswer")
    def answer(self, id: int, answer: str, data: dict[str, Any] | None = None) -> None:
        for entry in self._open:
            if entry.dialog["id"] == id:
                if answer not in entry.stays_for:
                    self.close(id)
                if entry.on_answer is not None:
                    entry.on_answer(answer, data or {})
                return  # an answer to a dialog that is gone falls through

    # --- the two everyday ones ---------------------------------------------

    def message(
        self, title: str, text: str, on_closed: Callable[[], object] | None = None
    ) -> int:
        """props: text"""
        return self.open(
            "message", title, {"text": text},
            (lambda _a, _d: on_closed()) if on_closed else None,
        )

    def question(
        self,
        title: str,
        text: str,
        *,
        yes: str,
        no: str,
        on_yes: Callable[[], object],
        on_no: Callable[[], object] | None = None,
    ) -> int:
        """Asked before something is lost, so *no* is the default button.

        props: text, yes, no (the button labels)
        """

        def answered(answer: str, _data: dict[str, Any]) -> None:
            if answer == "yes":
                on_yes()
            elif on_no is not None:
                on_no()

        return self.open("question", title, {"text": text, "yes": yes, "no": no}, answered)
