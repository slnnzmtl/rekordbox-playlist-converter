"""Removing playlists and tracks from the converted library.

Nothing on disk changes before Save. Opening, preparing the confirmation and
saving run on a worker, and meanwhile nothing in the window can change.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from cli_error import CliError
from import_edit import ImportEditDraft, load_import_edit_draft, save_import_edit_draft
from ui.catalog import Catalog, catalog_of
from ui.edits import Edits, PreviewRow, applied, files_on_disk, preview
from ui.loop import Timer
from ui.messages import Manage as Section
from ui.part import Part, action
from ui.picking import Picking, by_line
from ui.text import TITLE, count, tidy

MANAGING = " — Managing converted library"
SAY_OPENING_AFTER_S = 0.7

CHANGED_OUTSIDE = (
    "Another program has changed the converted library since you opened it here. "
    "Choose Cancel, then manage it again to start from how it is now."
)
KEPT = "Your changes are still here, and you can try to save them again."
LOST = (
    "Some playlists have a line “(missing track)”, which Rekordbox could not import. "
    "Remove those lines from the playlist first:\n\n"
)


@dataclass
class _Session:
    """The converted library that is open."""

    folder: Path
    untouched: ImportEditDraft  # as it was loaded; every save starts from a copy
    edits: Edits
    listing: Picking
    lines: Catalog  # what the lists show
    tried: bool = False  # a save has failed, so the files may differ


@dataclass(frozen=True)
class _Failure:
    message: str
    outside: bool  # something else has changed the files
    on_disk: frozenset[str]


class Manage(Part):
    # Also read on the window's own thread, so these three are plain flags.
    active = False
    dirty = False  # there are changes that Save would write
    saving = False  # files are being moved: the app must not close now

    # Why nothing may be clicked, for Controller.locked.
    locked: Literal["", "loading", "saving"] = ""

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self._session: _Session | None = None
        self._then: Callable[[], object] | None = None  # once it is saved
        self._slow: Timer | None = None

    def sections(self) -> dict[str, Callable[[], Any]]:
        return {
            "manage": self._section,
            "marks": lambda: self._session.edits.marks if self._session else {},
        }

    def _section(self) -> Section | None:
        session = self._session
        if session is None:
            return None
        edits, listing = session.edits, session.listing
        rows, nodes = listing.picked(), listing.open_playlists()
        removable = len(edits.playlists(nodes))
        unknown = next((n.id for n in session.lines.nodes if n.virtual), "")
        waiting = f"{count(edits.waiting, 'change')} waiting" if self.dirty else ""
        return {
            "folder": tidy(session.folder),
            "changes": "Saving…" if self.saving else waiting,
            "canSave": self.dirty,
            "selected": _selected(len(rows), len(edits.keys(rows))),
            "removePlaylist": (
                f"Remove {removable:,} playlists…" if removable > 1 else "Remove this playlist…"
            ),
            "canRemovePlaylist": removable > 0,
            "canRemoveTracks": bool(edits.lines(rows)),
            "canTrash": bool(edits.tracks(rows)),
            "unknown": unknown,
        }

    def _changed(self) -> None:
        self.app.touch("app", "convert", "manage", "marks")

    def _lock(self, why: Literal["", "loading", "saving"]) -> None:
        self.locked = why
        self._changed()

    # --- opening ------------------------------------------------------------------

    @action("openManage")
    def open_manage(self) -> None:
        settings = self.app.settings
        # The link is not there then; this is for a late click.
        if self.app.opening.blocked or settings.checking or settings.error:
            return
        if self.app.startup.waits_for_folder:
            return
        folder = settings.output_dir
        self._lock("loading")
        self._slow = self.app.loop.later(
            SAY_OPENING_AFTER_S, lambda: self.app.say("Reading the converted library…")
        )

        def load() -> tuple[ImportEditDraft, Catalog, frozenset[str]]:
            draft = load_import_edit_draft(folder)
            return draft, catalog_of(draft.root), files_on_disk(draft.root)

        def loaded(draft: ImportEditDraft, catalog: Catalog, on_disk: frozenset[str]) -> None:
            self._opened()
            if folder == settings.output_dir:  # else the start of the app has moved on
                self._show(folder, draft, catalog, on_disk)

        def failed(exc: Exception) -> None:
            self._opened()
            text = str(exc).replace(str(folder), tidy(folder))
            self.app.dialogs.message("Cannot open the converted library", text)

        self.app.work(load, lambda found: loaded(*found), failed)

    def _opened(self) -> None:
        if self._slow is not None:
            self._slow.cancel()
        self._lock("")

    def _show(
        self, folder: Path, draft: ImportEditDraft, catalog: Catalog, on_disk: frozenset[str]
    ) -> None:
        edits, lines = Edits(catalog, on_disk), by_line(catalog)
        listing = Picking(self.app, lambda: edits.marks)
        listing.set_catalog(lines)
        self._session = _Session(folder, draft, edits, listing, lines)
        self.active = True
        self.app.library.show(listing)
        self.app.host.set_title(TITLE + MANAGING)
        self._changed()

    # --- changing -------------------------------------------------------------------

    @property
    def _open(self) -> _Session | None:
        """The library, unless a click came too late to change it."""
        if self.app.locked or self.app.dialogs.any_open:
            return None
        return self._session

    def _edited(self, session: _Session) -> None:
        self.dirty = bool(session.edits.changes)
        session.listing.unpick(session.edits.marks)
        self._changed()

    @action("removeTracks")
    def remove_tracks(self) -> None:
        """Take the ticked rows out of their playlists; the files stay."""
        if session := self._open:
            session.edits.remove_lines(session.listing.picked())
            self._edited(session)

    @action("trashTracks")
    def trash_tracks(self) -> None:
        """Remove the ticked tracks everywhere, and their files."""
        if session := self._open:
            session.edits.trash(session.listing.picked())
            self._edited(session)

    @action("removePlaylists")
    def remove_playlists(self, id: str | None = None) -> None:
        """Those that are open, or only the one with this id."""
        if session := self._open:
            node = session.lines.by_id.get(id) if id else None
            nodes = session.listing.open_playlists() if id is None else [node] if node else []
            session.edits.remove_playlists(nodes)
            self._edited(session)

    @action("undoChange")
    def undo_change(self, id: str) -> None:
        if session := self._open:
            session.edits.undo(id)
            self._edited(session)

    @action("pickTrack")
    def pick_track(self, id: str) -> None:
        """A right-click on a row that is not ticked: act on that one alone."""
        if session := self._open:
            session.listing.pick_only(id)

    @action("revealTrack")
    def reveal_track(self, id: str) -> None:
        found = self._session.lines.track(id) if self._session else None
        if found and found[1].song and found[1].song.path:
            self.app.host.reveal(found[1].song.path)

    # --- leaving ----------------------------------------------------------------------

    @action("leaveManage")
    def leave_manage(self) -> None:
        """Cancel, or Escape."""
        if self._open is None:
            return
        if not self.dirty:
            self._leave()
            return
        self.app.dialogs.question(
            "Discard changes?", "Your changes to the converted library are not saved.",
            yes="Discard changes", no="Keep managing", on_yes=self._leave,
        )

    def _leave(self) -> None:
        session, self._session = self._session, None
        self.active = self.dirty = False
        self.app.library.show(None)
        self.app.host.set_title(TITLE)
        self._changed()
        if session is not None:
            session.listing.set_catalog(None)  # stop looking at its files
            if session.tried:
                self.app.settings.recheck()

    # --- saving ------------------------------------------------------------------------

    @action("saveManage")
    def save_manage(self) -> None:
        """Work out what will happen, then ask."""
        session = self._open
        if session is None or not self.dirty:
            return
        if lost := session.edits.lost():
            self.app.dialogs.message("These changes cannot be saved yet", LOST + "\n".join(lost))
            return
        untouched, steps = session.untouched, session.edits.steps()

        def prepare() -> tuple[ImportEditDraft, list[PreviewRow]]:
            draft = applied(untouched, steps)
            return draft, preview(draft, steps)

        def failed(exc: Exception) -> None:
            self._lock("")
            self.app.dialogs.message("These changes cannot be saved", f"{exc}\n\n{KEPT}")

        self._lock("saving")
        self.app.work(prepare, lambda made: self._confirm(session, *made), failed)

    def _confirm(self, session: _Session, draft: ImportEditDraft, rows: list[PreviewRow]) -> None:
        self._lock("")
        if self.app.dialogs.any_open:
            return  # above all the question whether to close
        files = len(draft.trash_relative_dests)  # one can be in several rows
        if files:
            title = f"Move {count(files, 'converted file')} to the Trash?"
            text = "Saving also updates the import file for Rekordbox."
        else:
            title = "Save changes to the converted library?"
            text = "Saving updates the import file for Rekordbox. No file goes to the Trash."

        def answered(answer: str, _data: dict[str, Any]) -> None:
            if answer == "save":
                self._save(session, draft)

        # props: text, rows, yes (the button), danger; answers: "save", "cancel"
        self.app.dialogs.open(
            "confirmSave", title,
            {
                "text": f"{text} Your original files are not touched.",
                "rows": [row._asdict() for row in rows],
                "yes": "Save and move to Trash" if files else "Save changes",
                "danger": files > 0,
            },
            answered,
        )

    def _save(self, session: _Session, draft: ImportEditDraft) -> None:
        if session is not self._session or self.app.locked:
            return

        def save() -> _Failure | None:
            try:
                save_import_edit_draft(draft)
                return None
            except (CliError, OSError) as exc:
                files = (draft.xml_fingerprint, draft.manifest_fingerprint)
                outside = not all(file.matches_disk() for file in files)
                return _Failure(_told(exc), outside, files_on_disk(draft.original_root))

        self.saving = True
        self._lock("saving")
        self.app.work(
            save,
            lambda failure: self._saved(session, draft, failure),
            # Whatever happens, the window must not stay locked.
            lambda exc: self._saved(
                session, draft, _Failure(_told(exc), False, session.edits.on_disk)
            ),
        )

    def _saved(self, session: _Session, draft: ImportEditDraft, failure: _Failure | None) -> None:
        then, self._then = self._then, None
        self.saving = False
        self._lock("")
        if failure is None:
            self._leave()
            self.app.settings.recheck()
            self.app.say("Saved")
            if then is not None:
                then()
            return
        # A failed save puts the files back, which makes them look changed. The
        # draft knows them as they are now; a change by others it does not take.
        session.tried = True
        session.untouched = dataclasses.replace(
            session.untouched,
            xml_fingerprint=draft.xml_fingerprint,
            manifest_fingerprint=draft.manifest_fingerprint,
        )
        session.edits.set_on_disk(failure.on_disk)
        session.listing.set_catalog(session.lines)  # look at the files again
        self._changed()
        advice = CHANGED_OUTSIDE if failure.outside else KEPT
        self.app.dialogs.message("Save failed", f"{failure.message}\n\n{advice}")

    def when_saved(self, then: Callable[[], object]) -> None:
        """Run *then* once the save that runs now has worked. If it fails, the
        window says so and *then* is dropped."""
        self._then = then
        self.app.say("Closing once your changes are saved…", seconds=60)


def _told(error: Exception) -> str:
    return str(error) if isinstance(error, CliError) else f"Save failed: {error}"


def _selected(rows: int, tracks: int) -> str:
    if not rows:
        return ""
    text = f"{count(tracks, 'track')} selected"
    return text if rows == tracks else f"{text}, in {rows:,} places"
