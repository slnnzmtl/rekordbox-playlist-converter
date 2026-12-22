"""Conversion preview and output disk-space checks."""

from __future__ import annotations

import shutil
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterable

from cli_error import CancelledError
from convert import plan as plan_module
from convert.models import (
    ConversionPreview,
    ConversionPreviewItem,
    MISSING_SOURCE_FILE_PREFIX,
    Plan,
    PlannedTrack,
    PreparedConversion,
    unique_unreadable,
)
from convert.rerun import (
    ACTION_WRITE_KIND,
    CONFLICT_ACTIONS,
    WRITE_KIND_LABELS,
    Decision,
    classify_item,
    preview_action_label,
    preview_reason,
    resolved_decision,
)
from convert.paths import _format_size_mb, source_key
from convert.quality import coerce_output_format

_BIT_DEPTH_LABELS = {"16": "16-bit", "24": "24-bit"}
_SAMPLE_RATE_LABELS = {"44100": "44.1 kHz", "48000": "48 kHz"}


@dataclass(frozen=True)
class PreviewRow:
    """User-facing fields for one unique-output preview line (GUI + CLI)."""

    source_display: str
    relative_dest: str
    output_format: str
    action_label: str
    reason: str
    write_kind_label: str
    quality: str
    size_display: str


def format_preview_summary(preview: ConversionPreview) -> str:
    """Shared summary line for GUI preview dialog and CLI --dry-run."""
    unreadable = (
        f" · {preview.unreadable} cannot be converted" if preview.unreadable else ""
    )
    return (
        f"{preview.unique_outputs} unique output file(s) · "
        f"{preview.selected} selected · "
        f"{preview.resolved} resolved · "
        f"{preview.duplicates} duplicate(s) · "
        f"{preview.missing} missing{unreadable}"
    )


def format_size_short(nbytes: int) -> str:
    """"144 MB", "1.4 GB", "192 GB": whole units unless under 10 GB."""
    mib = nbytes / (1024 * 1024)
    if mib < 1024:
        return f"{max(1, round(mib))} MB"
    gib = mib / 1024
    return f"{gib:.1f} GB" if gib < 10 else f"{round(gib)} GB"


def _plural(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else (many or one + 's')}"


def files_to_write(items: Iterable[ConversionPreviewItem]) -> int:
    """How many outputs the write pass spends time on; the rest finish at once."""
    return sum(
        1
        for item in items
        if item.action != "refresh_xml"
        and (item.write_kind or ACTION_WRITE_KIND.get(item.action, "none")) != "none"
    )


def format_preview_plain_summary(
    preview: ConversionPreview,
    path: Path,
    *,
    disk_usage: Callable[[str | Path], object] | None = None,
) -> str:
    """"2 files to convert, 1 missing; about 144 MB needed, 192 GB free"."""
    writes = updates = done = kept = changed = missing = unreadable = 0
    for item in preview.items:
        if item.action == "missing_source":
            missing += 1
        elif item.action == "unreadable_source":
            unreadable += 1
        elif item.action == "external_modification_conflict":
            changed += 1
        elif item.action == "keep_modified":
            kept += 1
        elif item.action == "refresh_xml":
            done += 1  # only its entry in the Import XML changes
        else:
            kind = item.write_kind or ACTION_WRITE_KIND.get(item.action, "none")
            if kind == "audio":
                writes += 1
            elif kind == "metadata":
                updates += 1
            else:
                done += 1
    parts = [_plural(writes, "file") + " to convert" if writes else "Nothing to convert"]
    if updates:
        parts.append(_plural(updates, "tag update"))
    if done:
        parts.append(f"{done} already converted")
    if kept:
        parts.append(f"{kept} kept as you changed it")
    if changed:
        parts.append(f"{changed} changed outside this app")
    if missing:
        parts.append(f"{missing} missing")
    if unreadable:
        parts.append(f"{unreadable} can’t be read")
    text = ", ".join(parts)
    required = preview_write_bytes(preview)
    if required > 0:
        probe = disk_usage if disk_usage is not None else shutil.disk_usage
        try:
            free = int(getattr(probe(_disk_usage_path(path)), "free"))
        except (OSError, TypeError, ValueError, AttributeError):
            free = None
        text += f"; about {format_size_short(required)} needed"
        if free is not None:
            text += f", {format_size_short(free)} free"
    return text


def format_preview_row(item: ConversionPreviewItem) -> PreviewRow:
    """User-facing labels for one ConversionPreviewItem."""
    if item.action in {"missing_source", "unreadable_source"}:
        return PreviewRow(
            source_display=item.source_display,
            relative_dest="—",
            output_format="—",
            action_label=preview_action_label(item.action, item.reason_code),
            reason=item.reason,
            write_kind_label="—",
            quality="—",
            size_display="—",
        )
    fmt = coerce_output_format(item.output_format or "wav")
    depth = _BIT_DEPTH_LABELS.get(str(item.bit_depth), f"{item.bit_depth}-bit")
    rate = _SAMPLE_RATE_LABELS.get(
        str(item.sample_rate), f"{item.sample_rate} Hz"
    )
    write_kind = item.write_kind or ACTION_WRITE_KIND.get(item.action, "none")
    return PreviewRow(
        source_display=item.source_display,
        relative_dest=item.relative_dest,
        output_format=fmt.upper(),
        action_label=preview_action_label(item.action, item.reason_code),
        reason=item.reason,
        write_kind_label=WRITE_KIND_LABELS.get(write_kind, write_kind),
        quality=f"{depth} / {rate}",
        size_display=item.size_display,
    )


def _temp_copies(item: PlannedTrack, action: str) -> int:
    """ffmpeg's AIFF and 24-bit WAV are rewritten in a second file to fix headers."""
    encodes = action == "transcode" or (
        action in {"recreate_missing", "overwrite_modified"} and not item.passthrough
    )
    is_aiff = coerce_output_format(item.output_format) == "aiff"
    return 2 if encodes and (is_aiff or item.bit_depth == 24) else 1


def _replaced_bytes(item: PlannedTrack, write_kind: str) -> int:
    if write_kind != "audio":
        return 0
    try:
        return item.dest_path.stat().st_size
    except OSError:
        return 0


def preview_size(item: PlannedTrack, write_kind: str) -> tuple[int | None, str]:
    """Return (bytes, display). Audio estimates PCM; other kinds use dest size or —."""
    if write_kind != "audio":
        try:
            if item.dest_path.is_file():
                size = item.dest_path.stat().st_size
                return size, _format_size_mb(size)
        except OSError:
            pass
        return None, "—"
    estimated = plan_module.estimated_pcm_bytes(item)
    if estimated is None:
        return None, "—"
    return estimated, _format_size_mb(estimated, approximate=True)


def _missing_paths_from_plans(plans: list[Plan]) -> list[Path]:
    seen: set[str] = set()
    paths: list[Path] = []
    for plan in plans:
        for warning in plan.warnings:
            if not warning.startswith(MISSING_SOURCE_FILE_PREFIX):
                continue
            path = Path(warning[len(MISSING_SOURCE_FILE_PREFIX) :])
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            paths.append(path)
    return paths


def _missing_source_preview_items(plans: list[Plan]) -> list[ConversionPreviewItem]:
    items: list[ConversionPreviewItem] = []
    for path in _missing_paths_from_plans(plans):
        items.append(
            ConversionPreviewItem(
                relative_dest="—",
                action="missing_source",
                bit_depth=0,
                sample_rate=0,
                size_display="—",
                source_display=path.name,
                reason=preview_reason("missing_source", "source_missing"),
                write_kind="none",
                reason_code="source_missing",
                output_format="",
            )
        )
    return items


def short_reason(reason: str, path: Path) -> str:
    """One line without the path, which the Input file column already names."""
    for text in (f" for {path}", f"{path}: ", f": {path}", f" {path}"):
        reason = reason.replace(text, "")
    return " ".join(reason.split())


def _unreadable_preview_items(plans: list[Plan]) -> list[ConversionPreviewItem]:
    return [
        ConversionPreviewItem(
            relative_dest="—",
            action="unreadable_source",
            bit_depth=0,
            sample_rate=0,
            source_display=track.source_path.name,
            reason=short_reason(track.reason, track.source_path),
            output_format="",
        )
        for track in unique_unreadable(plans)
    ]


def build_conversion_preview(
    plans: list[Plan],
    items: list[PlannedTrack],
    force: bool,
    *,
    cancel_event: threading.Event | None = None,
    on_progress: Callable[[int, int, str, str], None] | None = None,
    workers: int | None = None,
) -> ConversionPreview:
    """Build a read-only conversion preview from prepared plans and unique items."""
    if not plans:
        return ConversionPreview(
            selected=0,
            resolved=0,
            unique_outputs=0,
            duplicates=0,
            missing=0,
            items=[],
        )
    resolved = sum(len(plan.tracks) for plan in plans)
    missing = sum(len(plan.warnings) for plan in plans)
    unreadable = sum(len(plan.unreadable) for plan in plans)
    selected = resolved + missing + unreadable
    unique_outputs = len(items)
    duplicates = resolved - unique_outputs
    library_dir = plans[0].library_dir
    missing_items = [
        *_missing_source_preview_items(plans),
        *_unreadable_preview_items(plans),
    ]
    total = len(items)
    if total == 0:
        return ConversionPreview(
            selected=selected,
            resolved=resolved,
            unique_outputs=unique_outputs,
            duplicates=duplicates,
            missing=missing,
            items=missing_items,
            unreadable=unreadable,
        )

    plan_by_item: dict[int, Plan] = {}
    for plan in plans:
        for item in plan.unique:
            plan_by_item.setdefault(id(item), plan)

    results: list[ConversionPreviewItem | None] = [None] * total
    progress_lock = threading.Lock()
    completed = 0
    decisions: dict[tuple[str, str], Decision] = {}

    def classify_one(index: int, item: PlannedTrack) -> ConversionPreviewItem:
        if cancel_event is not None and cancel_event.is_set():
            raise CancelledError("conversion cancelled during preview")
        plan = plan_by_item.get(id(item), plans[0])
        decision = classify_item(plan, item, force)
        fmt = coerce_output_format(item.output_format)
        key = (source_key(item.source_path), fmt)
        with progress_lock:
            decisions[key] = decision
        try:
            relative_dest = item.dest_path.relative_to(library_dir).as_posix()
        except ValueError:
            relative_dest = item.dest_path.name
        size_bytes, size_display = preview_size(item, decision.write_kind)
        return ConversionPreviewItem(
            relative_dest=relative_dest,
            action=decision.action,
            bit_depth=item.bit_depth,
            sample_rate=item.sample_rate,
            size_bytes=size_bytes,
            size_display=size_display,
            source_display=item.source_path.name,
            reason=preview_reason(decision.action, decision.reason),
            write_kind=decision.write_kind,
            reason_code=decision.reason,
            source_stat=decision.source_stat,
            dest_stat=decision.dest_stat,
            output_format=fmt,
            replaces_bytes=_replaced_bytes(item, decision.write_kind),
            temp_copies=_temp_copies(item, decision.action),
        )

    workers = plan_module.convert_worker_count(total, workers=workers)
    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        futures = {
            pool.submit(classify_one, index, item): index
            for index, item in enumerate(items)
        }
        for fut in as_completed(futures):
            if cancel_event is not None and cancel_event.is_set():
                break
            index = futures[fut]
            try:
                results[index] = fut.result()
            except CancelledError:
                if cancel_event is not None:
                    cancel_event.set()
                break
            with progress_lock:
                completed += 1
                done = completed
            if on_progress is not None:
                on_progress(done, total, "preview", items[index].dest_name)
    finally:
        plan_module._shutdown_cancelable_pool(pool, cancel_event)
    if cancel_event is not None and cancel_event.is_set():
        raise CancelledError("conversion cancelled during preview")

    preview_items = [item for item in results if item is not None]
    if len(preview_items) != total:
        raise CancelledError("conversion cancelled during preview")
    preview_items.extend(missing_items)
    return ConversionPreview(
        selected=selected,
        resolved=resolved,
        unique_outputs=unique_outputs,
        duplicates=duplicates,
        missing=missing,
        items=preview_items,
        decisions=decisions,
        unreadable=unreadable,
    )


def conflict_indexes(preview: ConversionPreview) -> list[int]:
    """Rows changed outside this app, whether or not a choice was made."""
    return [
        i for i, item in enumerate(preview.items) if item.action in CONFLICT_ACTIONS
    ]


def resolve_conflicts(
    prepared: PreparedConversion,
    choice: str,
    indexes: Iterable[int] | None = None,
) -> None:
    """Set "keep" or "overwrite" on conflict rows (all of them by default)."""
    preview = prepared.preview
    rows = set(conflict_indexes(preview))
    if indexes is not None:
        rows &= set(indexes)
    for i in rows:
        item = prepared.items[i]  # preview rows start with the planned items
        key = (source_key(item.source_path), coerce_output_format(item.output_format))
        decision = resolved_decision(prepared.decisions[key], choice)
        prepared.decisions[key] = preview.decisions[key] = decision
        size_bytes, size_display = preview_size(item, decision.write_kind)
        preview.items[i] = replace(
            preview.items[i],
            action=decision.action,
            write_kind=decision.write_kind,
            size_bytes=size_bytes,
            size_display=size_display,
            replaces_bytes=_replaced_bytes(item, decision.write_kind),
            temp_copies=_temp_copies(item, decision.action),
        )


def preview_write_bytes(preview: ConversionPreview) -> int:
    """Most extra space audio writes can need; metadata/none need none.

    Finished files take the space they grew by. On top of that, each worker can
    hold the old file and one or two temporary copies of the new one.
    """
    growth = 0
    in_progress: list[int] = []
    for item in preview.items:
        write_kind = item.write_kind or ACTION_WRITE_KIND.get(item.action, "none")
        if write_kind != "audio" or item.size_bytes is None:
            continue
        grows_by = max(item.size_bytes - item.replaces_bytes, 0)
        growth += grows_by
        in_progress.append(item.size_bytes * item.temp_copies - grows_by)
    in_progress.sort(reverse=True)
    return growth + sum(in_progress[: plan_module.CONVERT_WORKERS_MAX])


def _disk_usage_path(path: Path) -> Path:
    """Nearest existing ancestor suitable for shutil.disk_usage."""
    candidate = path.expanduser()
    try:
        candidate = candidate.resolve(strict=False)
    except OSError:
        pass
    while True:
        try:
            if candidate.exists():
                return candidate
        except OSError:
            pass
        parent = candidate.parent
        if parent == candidate:
            return candidate
        candidate = parent


def _disk_space_needed_available(
    path: Path,
    required_bytes: int,
    *,
    disk_usage: Callable[[str | Path], object] | None = None,
) -> tuple[str, str, int] | None:
    """Return (needed_display, available_display, free_bytes) or None if probe fails."""
    if required_bytes <= 0:
        return None
    probe = disk_usage if disk_usage is not None else shutil.disk_usage
    try:
        usage = probe(_disk_usage_path(path))
        free = int(getattr(usage, "free"))
    except (OSError, TypeError, ValueError, AttributeError):
        return None
    needed = _format_size_mb(required_bytes, approximate=True)
    available = _format_size_mb(free)
    return needed, available, free


def insufficient_output_space_message(
    path: Path,
    required_bytes: int,
    *,
    disk_usage: Callable[[str | Path], object] | None = None,
) -> str | None:
    """Return an issue message when free space on path is below required_bytes."""
    summary = _disk_space_needed_available(
        path, required_bytes, disk_usage=disk_usage
    )
    if summary is None:
        return None
    needed, available, free = summary
    if free >= required_bytes:
        return None
    return (
        "Not enough free space in the output folder. "
        f"About {needed.removeprefix('≈ ')} needed, {available} available."
    )


def _preview_block_message_impl(
    preview: ConversionPreview,
    path: Path,
    *,
    disk_usage: Callable[[str | Path], object] | None = None,
) -> str | None:
    n = sum(
        1
        for item in preview.items
        if item.action == "external_modification_conflict"
    )
    if n:
        noun = "conflict" if n == 1 else "conflicts"
        return (
            f"{n} unresolved {noun}. "
            "Destination files were changed outside this app. "
            "Keep or overwrite them."
        )
    if preview.unique_outputs == 0:
        return "Nothing to convert."
    return insufficient_output_space_message(
        path,
        preview_write_bytes(preview),
        disk_usage=disk_usage,
    )


def preview_block_message(
    preview: ConversionPreview,
    path: Path,
    *,
    disk_usage: Callable[[str | Path], object] | None = None,
) -> str | None:
    """Block confirm when conflicts remain or the output volume is too small."""
    return _preview_block_message_impl(preview, path, disk_usage=disk_usage)


def preview_dialog_footer(
    preview: ConversionPreview,
    path: Path,
    *,
    disk_usage: Callable[[str | Path], object] | None = None,
) -> tuple[str | None, str | None]:
    """Return (info_message, block_message) for the conversion preview footer."""
    block = _preview_block_message_impl(preview, path, disk_usage=disk_usage)
    if block is not None:
        return None, block
    required = preview_write_bytes(preview)
    summary = _disk_space_needed_available(path, required, disk_usage=disk_usage)
    if summary is None or required <= 0:
        return None, None
    needed, available, free = summary
    if free < required:
        return None, None
    return (
        f"About {needed.removeprefix('≈ ')} needed after conversion, "
        f"{available} available.",
        None,
    )
