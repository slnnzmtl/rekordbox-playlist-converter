"""From Convert to the finish report."""

from __future__ import annotations

import logging
import threading
import xml.etree.ElementTree as ET
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import analytics
import converter_manifest
from cli_error import CancelledError, CliError
from convert.models import ConvertStats, ItemResult, PlannedTrack, PreparedConversion
from convert.preview import files_to_write, resolve_conflicts
from convert.prepare import prepare_batch
from convert.write import ManifestPersistError, execute_prepared
from converter_manifest import OpenLibraryResult
from ui.library import Selection
from ui.messages import Run as RunSection
from ui.messages import RowStatus
from ui.part import Part, action
from ui.preview import Place, Tracks, block_reason, match_tracks, preview_props
from ui.progress import Feed, Progress
from ui.report import Report, broken_report, finish_report
from ui.text import count

log = logging.getLogger("rb.ui")
CANCELLED_S = 6.0  # how long the notice after Cancel stays

NOTHING_YET = "Nothing is written yet."
KEEPS_FILES = "Cancel keeps the files that are already written."
CANCELLING = "The files that are already written are kept."


@dataclass(frozen=True)
class _Order:
    """What was chosen when Convert was clicked."""

    xml: Path
    root: ET.Element
    selection: Selection
    folder: Path
    import_file: Path
    output_format: str
    bit_depth: int
    sample_rate: int
    opened: OpenLibraryResult | None


@dataclass
class _Run:
    """One conversion. Only the stop signal is used outside the loop."""

    order: _Order
    progress: Progress
    feed: Feed
    stop: threading.Event = field(default_factory=threading.Event)
    stage: str = "preparing"  # then "preview", "writing"
    then: Callable[[], object] | None = None  # instead of any report
    prepared: PreparedConversion | None = None
    tracks: Tracks | None = None
    dialog: int = 0
    written: int = 0  # files, for a run that breaks off


class Conversion(Part):
    _run: _Run | None = None

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self._statuses: dict[str, RowStatus] = {}

    def sections(self) -> dict[str, Callable[[], Any]]:
        return {"run": self._run_section, "statuses": lambda: self._statuses}

    @property
    def busy(self) -> bool:
        """From the click on Convert until the report, the preview included.

        Also read on the window's own thread, so it must only read a flag.
        """
        return self._run is not None

    def _run_section(self) -> RunSection | None:
        run = self._run
        if run is None:
            return None
        cancelling = run.stop.is_set()
        if cancelling:
            hint = CANCELLING if run.stage == "writing" else NOTHING_YET
        else:
            hint = KEEPS_FILES if run.stage == "writing" else NOTHING_YET
        return {
            "percent": round(run.progress.percent, 1),
            "title": "Cancelling…" if cancelling else run.progress.title,
            "detail": run.progress.detail,
            "left": "" if cancelling else run.progress.left,
            "hint": hint,
            "cancelling": cancelling,
        }

    # --- prepare ------------------------------------------------------------------

    @action("startConvert")
    def start_convert(self) -> None:
        app = self.app
        chosen = app.settings.chosen()
        # The button is off with the reason above it; this is for a late click.
        if app.locked or app.manage.active or app.dialogs.any_open or not isinstance(chosen, Selection):
            return
        library, settings = app.library, app.settings
        if library.path is None or library.root is None:
            return
        order = _Order(
            library.path, library.root, chosen, settings.output_dir, settings.import_file,
            settings.output_format, settings.max_bit_depth, settings.max_sample_rate,
            settings.opened,
        )
        run = _Run(
            order,
            Progress(len(chosen.playlists)),
            Feed(app.loop, lambda: self._told(run)),
        )
        self._run = run
        self._statuses = {}
        library.look_again()  # the preview does, and the lists should agree
        self._changed()
        app.work(
            lambda: _prepare(run.order, run.progress, run.feed, run.stop),
            lambda made: self._guarded(run, lambda: self._prepared(run, *made)),
            lambda exc: self._broke(run, exc),
        )

    def _guarded(self, run: _Run, step: Callable[[], object]) -> None:
        """A fault in what follows a job must not leave the window locked."""
        try:
            step()
        except Exception as exc:  # noqa: BLE001
            self._broke(run, exc)

    def _changed(self) -> None:
        """A run started or ended: it locks or frees the whole window."""
        self.app.touch("app", "convert", "run", "statuses")

    def _told(self, run: _Run) -> None:
        if run is self._run:
            self.app.touch("run", "statuses")

    def _prepared(
        self,
        run: _Run,
        prepared: PreparedConversion | None,
        tracks: Tracks | None,
        props: dict[str, Any],
        errors: list[str],
    ) -> None:
        run.feed.drain()
        if run.stop.is_set():
            self._cancelled(run)
        elif prepared is None or tracks is None:
            self._broken(run, errors, "config")
        else:
            run.stage, run.prepared, run.tracks = "preview", prepared, tracks
            run.progress.wait_for_answer()
            run.dialog = self.app.dialogs.open(
                "preview", "Check before converting", props,
                lambda answer, data: self._preview_answered(run, answer, data),
                stays_for=("keep", "overwrite", "convert"),
            )
            self.app.touch("run")

    # --- preview ------------------------------------------------------------------

    def _preview_answered(self, run: _Run, answer: str, data: dict[str, Any]) -> None:
        if run is not self._run or run.stage != "preview":
            return
        assert run.prepared is not None and run.tracks is not None
        if answer in ("keep", "overwrite"):
            resolve_conflicts(run.prepared, answer, data.get("rows"))
            self.app.dialogs.update(run.dialog, preview_props(run.prepared, run.tracks))
        elif answer == "convert":
            # The disk may have filled up while the preview was open.
            if block := block_reason(run.prepared):
                self.app.dialogs.update(run.dialog, {"block": block})
                return
            self.app.dialogs.close(run.dialog)
            # Only now is the folder the user's choice; it may stand in for the
            # saved one, which is on a drive that is not connected.
            order = run.order
            self.app.settings.instead_of = None
            self.app.prefs.save(
                library_dir=order.folder, output_format=order.output_format,
                bit_depth=order.bit_depth, sample_rate=order.sample_rate,
            )
            self._write(run, run.prepared, run.tracks)
        else:
            self._end()

    # --- write --------------------------------------------------------------------

    def _write(self, run: _Run, prepared: PreparedConversion, tracks: Tracks) -> None:
        run.stage = "writing"
        run.progress.start_writing(
            [tracks.name(item.source_path) for item in prepared.items],
            [
                (planned.size_bytes or 0) if files_to_write([planned]) else None
                for planned in prepared.preview.items[: len(prepared.items)]
            ],
        )
        for places in tracks.items:
            self._mark(places, "waiting")
        self._mark(tracks.missing, "missing")
        self._mark(tracks.unreadable, "failed")
        self.app.touch("run", "statuses")

        numbers = {id(item): number for number, item in enumerate(prepared.items)}

        def on_item(item: PlannedTrack, result: ItemResult | None) -> None:
            number = numbers[id(item)]
            if result is None:
                run.feed.put(lambda: self._item_started(run, tracks, number))
            else:
                run.feed.put(lambda: self._item_finished(run, tracks, number, result))

        def on_progress(_done: int, _total: int, step: str, _name: str) -> None:
            if step == "import_xml":
                run.feed.put(run.progress.write_import_file)

        self.app.work(
            lambda: execute_prepared(
                prepared, on_progress=on_progress, cancel_event=run.stop, on_item=on_item
            ),
            lambda stats: self._guarded(run, lambda: self._written(run, prepared, tracks, stats)),
            lambda exc: self._broke(run, exc),
        )

    def _mark(self, places: Sequence[Place], status: RowStatus) -> None:
        for pair, key in places:
            if row := self.app.library.row_id(pair, key):
                self._statuses[row] = status

    def _item_started(self, run: _Run, tracks: Tracks, number: int) -> None:
        if run.progress.started(number):
            self._mark(tracks.items[number], "converting")

    def _item_finished(
        self, run: _Run, tracks: Tracks, number: int, result: ItemResult
    ) -> None:
        run.progress.finished(number, counts=result.outcome != "cancelled")
        self._mark(tracks.items[number], _status(result))
        if result.outcome == "succeeded" and result.write:
            run.written += 1

    def _written(
        self, run: _Run, prepared: PreparedConversion, tracks: Tracks, stats: ConvertStats
    ) -> None:
        run.feed.drain()
        report = finish_report(prepared, stats, tracks, cancelled=run.stop.is_set())
        if run.then is None:
            self._send_statistics(run, prepared, stats, report)
        if report.verdict == "Cancelled" and not report.trouble:
            self._cancelled(run, report)
            return
        self._end(keep_marks=True)
        self._show(run, report.title, report.props)

    # --- the ways to end -------------------------------------------------------------

    def _end(self, *, keep_marks: bool = False) -> None:
        run, self._run = self._run, None
        if run is None:
            return
        self.app.dialogs.close_kind("close")  # it asked about this run
        if not keep_marks:
            self._statuses = {}
        if run.stage == "writing":
            self.app.settings.recheck()
        self.app.library.look_again()
        self._changed()
        if run.then is not None:
            run.then()

    def _cancelled(self, run: _Run, report: Report | None = None) -> None:
        self._end()
        if run.then is not None:
            return
        if report is None or not report.done:
            text = "Cancelled. Nothing was converted."
        elif report.done == report.total:
            text = f"Cancelled, but {count(report.total, 'track')} had already been converted."
        else:
            text = (
                f"Cancelled. {report.done:,} of {count(report.total, 'track')} "
                f"{'is' if report.done == 1 else 'are'} converted, the files are kept."
            )
        self.app.say(text, seconds=CANCELLED_S)

    def _broke(self, run: _Run, exc: Exception) -> None:
        """Preparing or writing raised."""
        run.feed.drain()
        writing = run.stage == "writing"
        if isinstance(exc, CancelledError) or (run.stop.is_set() and not writing):
            self._cancelled(run)
        elif isinstance(exc, ManifestPersistError):
            self._broken(run, [f"Could not save the list of converted files: {exc}"], "encode")
        elif isinstance(exc, CliError):
            self._broken(run, [str(exc)], "encode" if writing else "config")
        elif isinstance(exc, OSError) and writing:
            self._broken(run, [f"Could not write to the output folder: {exc}"], "config")
        else:
            log.error("a conversion failed", exc_info=exc)
            self._broken(run, [str(exc) or type(exc).__name__], "unknown")

    def _broken(self, run: _Run, errors: list[str], reason: str) -> None:
        self._end(keep_marks=True)
        if run.then is None:
            self._report_failure(reason)
        self._show(run, *broken_report(errors, written=run.written))

    def _show(self, run: _Run, title: str, props: dict[str, Any]) -> None:
        if run.then is None:
            self.app.dialogs.open(
                "done", title, props, self._report_answered, stays_for=("copy", "reveal")
            )

    def _report_answered(self, answer: str, _data: dict[str, Any]) -> None:
        if answer == "copy":
            self.app.act("copyImportPath", {})
        elif answer == "reveal":
            self.app.act("revealImport", {})
        else:
            self._statuses = {}
            self.app.touch("statuses")
            if answer == "guide":
                self.app.act("openGuide", {})

    # --- cancel ----------------------------------------------------------------------

    @action("cancelConversion")
    def cancel_clicked(self) -> None:
        self.cancel()

    def cancel(self, then: Callable[[], object] | None = None) -> None:
        """Stop after the files in progress; *then* runs once it has stopped."""
        run = self._run
        if run is None:
            if then is not None:
                then()
            return
        run.then = then or run.then
        if run.stage == "preview":  # nothing runs, so it stops at once
            self.app.dialogs.close(run.dialog)
            self._end()
            return
        run.stop.set()
        self.app.touch("run")

    # --- anonymous statistics, only sent when they are on ------------------------------

    def _send_statistics(
        self, run: _Run, prepared: PreparedConversion, stats: ConvertStats, report: Report
    ) -> None:
        order = run.order
        if report.verdict == "Failed":
            self._report_failure("encode")
        elif report.verdict == "Done":
            self._in_background(
                lambda: analytics.report_conversion(
                    surface="gui",
                    source_root=order.root,
                    output_format=order.output_format,
                    bit_depth=order.bit_depth,
                    sample_rate=order.sample_rate,
                    stats=stats,
                    source_paths=[item.source_path for item in prepared.items],
                )
            )

    def _report_failure(self, reason: str) -> None:
        self._in_background(lambda: analytics.report_failure(surface="gui", reason=reason))

    def _in_background(self, job: Callable[[], object]) -> None:
        self.app.work(
            job, lambda _: None, lambda exc: log.warning("statistics failed: %s", exc)
        )


def _status(result: ItemResult) -> RowStatus:
    if result.outcome == "succeeded":
        changed = result.write or result.action == "update_metadata"
        return "done" if changed else "same"
    return "waiting" if result.outcome == "cancelled" else "failed"


def _prepare(
    order: _Order, progress: Progress, feed: Feed, stop: threading.Event
) -> tuple[PreparedConversion | None, Tracks | None, dict[str, Any], list[str]]:
    """Look at all files. On a worker: *progress* only changes through *feed*."""

    def on_progress(current: int, total: int, step: str, name: str) -> None:
        tell = progress.prepared if step == "prepare" else progress.checked
        feed.put(lambda: tell(current, total, name))

    cached = order.opened
    opened = converter_manifest.manifest_for_prepare(
        order.folder,
        cached_manifest=cached.manifest if cached else None,
        cached_fingerprint=cached.fingerprint if cached else None,
    )
    if opened.error is not None:
        return None, None, {}, [opened.error]
    prepared, errors = prepare_batch(
        order.xml,
        list(order.selection.playlists),
        order.folder,
        order.import_file,
        output_format=order.output_format,
        max_bit_depth=order.bit_depth,
        max_sample_rate=order.sample_rate,
        track_keys_by_playlist={pair: keys for pair, keys in order.selection.keys.items()},
        on_progress=on_progress,
        cancel_event=stop,
        source_root=order.root,
        on_playlist_preparing=lambda name, index, total: feed.put(
            lambda: progress.start_playlist(name, index, total)
        ),
        manifest=opened.manifest,
        fingerprint=opened.fingerprint,
    )
    if errors or prepared is None:
        return None, None, {}, errors
    tracks = match_tracks(prepared, order.selection)
    return prepared, tracks, preview_props(prepared, tracks), []
