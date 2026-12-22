"""Welcome, the usage guide, updates and anonymous statistics."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ui.guides import STATISTICS_OFFER, STATISTICS_PRIVACY, USAGE, WELCOME
from ui.part import Part, action
from update_check import ReleaseInfo, UpdateCheckResult
from usage_guide import Guide
from version import __version__


class Help(Part):
    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self._checking = False
        self._asked = False  # someone clicked "Check for Updates…"
        self._offered = False  # the update dialog was shown

    # --- welcome ---------------------------------------------------------------

    def welcome(self, then: Callable[[], object]) -> None:
        """Shown once. However it is closed, the choice is stored and *then* runs,
        after the full guide when that was wanted. Closing it without a button
        never turns the statistics on."""
        wanted = True

        def answered(answer: str, data: dict[str, Any]) -> None:
            nonlocal wanted
            if answer == "statistics":
                wanted = data.get("on") is True
                self.app.dialogs.update(dialog, {"statistics": wanted})
                return
            self._store_statistics(wanted and answer != "cancel")
            if answer == "guide":
                self._show_guide(then)
            else:
                then()

        # props: a guide, offer, privacy, statistics (is the box ticked)
        # answers: "statistics" with data on, "guide", "start", "cancel"
        dialog = self.app.dialogs.open(
            "welcome", WELCOME.title,
            {
                **_guide_props(WELCOME),
                "offer": STATISTICS_OFFER, "privacy": STATISTICS_PRIVACY,
                "statistics": wanted,
            },
            answered, stays_for=("statistics",),
        )

    # --- statistics --------------------------------------------------------------

    def _store_statistics(self, on: bool) -> None:
        try:
            self.app.prefs.set_statistics(on)
        except OSError as error:
            self.app.dialogs.message("Couldn’t save preferences", str(error))
        self.app.startup.sync_menu()

    @action("toggleStatistics")
    def toggle_statistics(self) -> None:
        if "welcome" not in self.app.dialogs.kinds():  # it asks the same
            self._store_statistics(not self.app.prefs.statistics)

    # --- guide ---------------------------------------------------------------------

    @action("openGuide")
    def open_guide(self) -> None:
        """Also from other dialogs, on top of them."""
        if not self.app.opening.choosing:
            self._show_guide(lambda: None)

    def _show_guide(self, then: Callable[[], object]) -> None:
        if "guide" in self.app.dialogs.kinds():
            return

        def answered(answer: str, data: dict[str, Any]) -> None:
            if answer != "link":
                then()
                return
            index = data.get("index")
            if isinstance(index, int) and 0 <= index < len(USAGE.links):
                self.app.host.open_url(USAGE.links[index][1])

        # props: a guide; answers: "link" with data index, "ok", "cancel"
        self.app.dialogs.open(
            "guide", USAGE.title, _guide_props(USAGE), answered, stays_for=("link",)
        )

    # --- updates ----------------------------------------------------------------------

    def check_at_start(self) -> None:
        """Speaks up only when there is a new version."""
        self._check()

    @action("checkForUpdates")
    def check_now(self) -> None:
        """Always answers."""
        if "update" in self.app.dialogs.kinds():
            return
        self._asked = True
        self.app.loop.later(1.0, self._say_checking)
        self._check()

    def _say_checking(self) -> None:
        if self._checking and self._asked:
            self.app.say("Checking for updates…")

    def _check(self) -> None:
        if not self._checking:
            self._checking = True
            self.app.work(
                self.app.host.check_for_update, self._checked,
                lambda error: self._checked(UpdateCheckResult.error(str(error))),
            )

    def _checked(self, result: UpdateCheckResult) -> None:
        self._checking = False
        asked, self._asked = self._asked, False
        release = result.release if result.is_update_available else None
        if release is not None and asked:
            self._offer(release)
        elif release is not None:
            self.app.startup.when_quiet(lambda: self._offer_once(release))
        elif asked and result.is_error:
            self.app.dialogs.message(
                "Could not check for updates",
                f"Check your internet connection, then try again.\n\n{result.message}".strip(),
            )
        elif asked:
            self.app.dialogs.message(
                "You have the newest version", f"Simple Rekordbox Converter {__version__} is up to date."
            )

    def _offer_once(self, release: ReleaseInfo) -> None:
        if not self._offered:  # it was asked for by hand in the meantime
            self._offer(release)

    def _offer(self, release: ReleaseInfo) -> None:
        self._offered = True

        def answered(answer: str, _data: dict[str, Any]) -> None:
            if answer == "view":
                self.app.host.open_url(release.html_url)

        # props: text, notes; answers: "view", "later", "cancel"
        self.app.dialogs.open(
            "update", "Update available",
            {
                "text": f"Version {release.version} is available. You have {__version__}.",
                "notes": release.release_notes,
            },
            answered,
        )


def _guide_props(guide: Guide) -> dict[str, Any]:
    """intro, footer, links (their texts), sections: heading, numbered, steps;
    a step has title and body, of which one can be empty."""
    return {
        "intro": guide.intro,
        "footer": guide.footer,
        "links": [text for text, _address in guide.links],
        "sections": [
            {
                "heading": section.heading,
                "numbered": section.numbered,
                "steps": [{"title": s.title, "body": s.body} for s in section.steps],
            }
            for section in guide.sections
        ],
    }
