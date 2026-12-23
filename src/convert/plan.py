"""Build conversion plans, cover cache, batch unique sharing, encode wrappers."""

from __future__ import annotations

import math
import os
import threading
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path, PurePosixPath
from typing import Callable

import converter_manifest
import ffmpeg_tools
from cdj_aiff import extract_cover_jpeg
from cli_error import CancelledError, CliError
from convert.encode import (
    run_ffmpeg as _encode_run_ffmpeg,
    write_aiff_output as _encode_write_aiff_output,
)
from convert.format_policy import classify_source, inplace_noop_and_error
from convert.models import (
    MISSING_SOURCE_FILE_PREFIX,
    Plan,
    PlannedTrack,
    RetainedTrack,
    UnreadableTrack,
)
from convert.paths import (
    abs_path,
    format_media_dir,
    parse_duration_seconds,
    preferred_relative_dest,
    resolve_existing_file,
    same_file,
    source_key,
)
from convert.quality import (
    coerce_bit_depth,
    coerce_output_format,
    coerce_sample_rate,
)
from rekordbox_xml import decode_location, encode_location, resolve_playlist_tracks

DEFAULT_WAV_DIR = Path("output")
DEFAULT_OUTPUT = Path("output") / "rekordbox-import.xml"
WAV_SUFFIX = " [WAV]"
AIFF_SUFFIX = " [AIFF]"

CONVERT_WORKERS_MIN = 2
CONVERT_WORKERS_MAX = 4


# WAV and AIFF store sizes in 32 bits, and FAT32 drives stop at the same size.
# Leave room for the container, tags and artwork.
MAX_PCM_BYTES = 2**32 - 16 * 1024 * 1024


def _int_or_none(value: object) -> int | None:
    try:
        return int(str(value))
    except ValueError:
        return None


def estimated_pcm_bytes(item: PlannedTrack) -> int | None:
    """Audio bytes the converted stereo file will hold; None if unknown."""
    duration = item.duration_seconds
    if duration is None or not math.isfinite(duration) or duration < 0:
        return None
    return int(duration * item.sample_rate * (2 if item.bit_depth == 16 else 3) * 2)


def default_convert_workers() -> int:
    """Worker count from cpu_count, at least CONVERT_WORKERS_MIN, at most 4."""
    n = os.cpu_count() or 4
    return max(CONVERT_WORKERS_MIN, min(n, CONVERT_WORKERS_MAX))


def convert_worker_count(n_items: int, *, workers: int | None = None) -> int:
    """Clamp workers to 1..CONVERT_WORKERS_MAX and to the number of items.

    An omitted ``workers`` uses ``default_convert_workers()`` (floor
    ``CONVERT_WORKERS_MIN``). An explicit count is not raised to that floor,
    so tests and single-track runs can pass ``workers=1``.
    """
    base = default_convert_workers() if workers is None else int(workers)
    capped = max(1, min(base, CONVERT_WORKERS_MAX))
    if n_items <= 0:
        return 1
    return max(1, min(capped, n_items))


def cached_cover_jpeg(
    source: Path,
    cache: dict[Path, bytes | None],
    *,
    lock: threading.Lock | None = None,
    cancel_event: threading.Event | None = None,
) -> bytes | None:
    """Extract cover once per source path for the duration of a convert run."""
    if lock is None:
        if source not in cache:
            cache[source] = extract_cover_jpeg(source, cancel_event=cancel_event)
        return cache[source]
    with lock:
        if source not in cache:
            cache[source] = extract_cover_jpeg(source, cancel_event=cancel_event)
        return cache[source]


def run_ffmpeg(*args, **kwargs):
    """Encode via convert.encode; inject default workers for timeout scaling."""
    kwargs.setdefault("convert_workers", default_convert_workers())
    return _encode_run_ffmpeg(*args, **kwargs)


def write_aiff_output(*args, **kwargs):
    """Write AIFF via convert.encode; inject cover cache + worker defaults."""
    kwargs.setdefault("cover_lookup", cached_cover_jpeg)
    kwargs.setdefault("convert_workers", default_convert_workers())
    return _encode_write_aiff_output(*args, **kwargs)


def _shutdown_cancelable_pool(
    pool: ThreadPoolExecutor,
    cancel_event: threading.Event | None,
) -> None:
    """Shut down a probe/preview pool; cancel pending work if cancelled.

    Encode pools (convert_unique) wait in-flight and must not use this helper.
    """
    cancelled = cancel_event is not None and cancel_event.is_set()
    pool.shutdown(wait=not cancelled, cancel_futures=cancelled)


def collect_batch_unique(plans: list[Plan]) -> list[PlannedTrack]:
    """One PlannedTrack per (source_key, format) across plans; first wins."""
    seen: set[tuple[str, str]] = set()
    out: list[PlannedTrack] = []
    for plan in plans:
        fmt = plan.output_format
        for item in plan.unique:
            key = (source_key(item.source_path), fmt)
            if key in seen:
                continue
            seen.add(key)
            out.append(item)
    return out


def share_cover_caches(plans: list[Plan]) -> None:
    """Point every plan at the first plan's cover_cache (merged)."""
    if len(plans) < 2:
        return
    host = plans[0]
    for plan in plans[1:]:
        host.cover_cache.update(plan.cover_cache)
        plan.cover_cache = host.cover_cache


def build_plan(
    source_root: ET.Element,
    playlist_el: ET.Element,
    playlist_name: str,
    wav_dir: Path,
    output: Path,
    output_root: ET.Element,
    output_existed: bool,
    *,
    output_format: str = "wav",
    max_bit_depth: int = 24,
    max_sample_rate: int = 48000,
    on_progress: Callable[[int, int, str, str], None] | None = None,
    cancel_event: threading.Event | None = None,
    manifest: converter_manifest.ConverterManifest | None = None,
    workers: int | None = None,
    reservation: converter_manifest.ReservationContext | None = None,
    probe_cache: dict[str, dict | CliError] | None = None,
) -> tuple[Plan | None, list[str]]:
    output_format = coerce_output_format(output_format)
    max_bit_depth = coerce_bit_depth(max_bit_depth)
    max_sample_rate = coerce_sample_rate(max_sample_rate)
    errors: list[str] = []
    tracks_el, resolve_errors = resolve_playlist_tracks(source_root, playlist_el)
    errors.extend(resolve_errors)

    wav_dir_abs = abs_path(wav_dir)
    if manifest is None:
        manifest = converter_manifest.empty_manifest()

    planned: list[PlannedTrack] = []
    warnings: list[str] = []
    retained: list[RetainedTrack] = []
    unreadable: list[UnreadableTrack] = []

    def retain_converted(el: ET.Element, key: str, index: int) -> None:
        """Keep the playlist entry of a track converted before, if still on disk."""
        kept = manifest.get_dest(key, output_format)
        if kept is None:
            return
        kept_path = wav_dir_abs.joinpath(*PurePosixPath(kept).parts)
        if kept_path.is_file():
            retained.append(
                RetainedTrack(
                    index=index,
                    source_el=el,
                    dest_path=kept_path,
                    dest_location=encode_location(kept_path),
                )
            )

    def reserve_dest(item: PlannedTrack) -> None:
        rel = converter_manifest.reserve_relative_dest(
            manifest,
            source_key=source_key(item.source_path),
            output_format=output_format,
            preferred=item.dest_path.relative_to(wav_dir_abs).as_posix(),
            wav_dir=wav_dir_abs,
            source_path=item.source_path,
            reservation=reservation,
        )
        item.dest_path = wav_dir_abs.joinpath(*PurePosixPath(rel).parts)
        item.dest_name = item.dest_path.name
        item.dest_location = encode_location(item.dest_path)

    # In playlist order; None marks where a retained entry belongs.
    entries: list[tuple[ET.Element, str, PlannedTrack | None]] = []
    for el in tracks_el:
        loc = el.get("Location", "")
        source_path = decode_location(loc)
        if source_path is None:
            title = (el.get("Name") or "").replace("/", "_") or "(untitled)"
            unreadable.append(
                UnreadableTrack(
                    source_path=Path(title),
                    dest_path=None,
                    reason=f"invalid Rekordbox file URL: {loc or '(empty)'}",
                )
            )
            continue
        resolved = resolve_existing_file(source_path)
        if resolved is None:
            warnings.append(f"{MISSING_SOURCE_FILE_PREFIX}{source_path}")
            entries.append((el, source_key(source_path), None))
            continue
        source_path = resolved
        preferred = preferred_relative_dest(
            el,
            output_format=output_format,
            stem_fallback=source_path.stem,
        )
        # The name it would like; reserve_dest() settles it once the source has
        # proved readable, so an unreadable track never takes a name.
        dest_path = wav_dir_abs.joinpath(*PurePosixPath(preferred).parts)
        item = PlannedTrack(
            source_el=el,
            source_path=source_path,
            dest_path=dest_path,
            dest_location="",
            dest_name=dest_path.name,
            codec=None,
            passthrough=False,
            noop=False,
            output_format=output_format,
        )
        planned.append(item)
        entries.append((el, source_key(source_path), item))

    unique: list[PlannedTrack] = []
    unique_sources: dict[str, PlannedTrack] = {}
    for item in planned:
        sk = source_key(item.source_path)
        if sk in unique_sources:
            continue
        unique_sources[sk] = item
        unique.append(item)

    total = len(unique)
    cover_cache: dict[Path, bytes | None] = {}
    cover_lock = threading.Lock()
    state_lock = threading.Lock()
    completed = 0
    rejected: dict[str, str] = {}  # source key -> why it cannot be converted

    def _reject(item: PlannedTrack, reason: str) -> None:
        with state_lock:
            rejected[source_key(item.source_path)] = reason

    def _finish_progress(item: PlannedTrack) -> None:
        nonlocal completed
        if on_progress is None:
            return
        with state_lock:
            completed += 1
            on_progress(completed, total, "prepare", item.dest_name)

    def _probe(path: Path) -> dict:
        """ffprobe once per source, however many playlists share it."""
        key = source_key(path)
        found = probe_cache.get(key) if probe_cache is not None else None
        if found is None:
            try:
                found = ffmpeg_tools.run_ffprobe(path, cancel_event=cancel_event)
            except CancelledError:
                raise
            except CliError as exc:
                found = exc
            if probe_cache is not None:
                probe_cache[key] = found
        if isinstance(found, CliError):
            raise found
        return found

    def probe_one(item: PlannedTrack) -> None:
        if cancel_event is not None and cancel_event.is_set():
            return
        try:
            probe = _probe(item.source_path)
        except CancelledError:
            return
        except CliError as exc:
            _reject(item, str(exc))
            _finish_progress(item)
            return
        if cancel_event is not None and cancel_event.is_set():
            return
        stream = ffmpeg_tools.first_stream(probe)
        if stream is None:
            _reject(
                item, f"unsupported format: {item.source_path} (no audio stream)"
            )
            _finish_progress(item)
            return
        if "0" in (str(stream.get("sample_rate")), str(stream.get("channels"))):
            # ffprobe takes any file named .flac and reports 0 Hz, 0 channels.
            _reject(item, f"not a readable audio file: {item.source_path}")
            _finish_progress(item)
            return
        try:
            codec, is_copy, bits, rate = classify_source(
                item.source_path,
                stream,
                output_format=output_format,
                max_bit_depth=max_bit_depth,
                max_sample_rate=max_sample_rate,
            )
        except CliError as exc:
            _reject(item, str(exc))
            _finish_progress(item)
            return
        item.passthrough = is_copy
        item.codec = None if is_copy else codec
        item.bit_depth = bits
        item.sample_rate = rate
        item.duration_seconds = parse_duration_seconds(probe)
        item.source_rate = _int_or_none(stream.get("sample_rate"))
        item.source_bits = ffmpeg_tools.bits_from_raw_sample(stream)
        item.source_channels = _int_or_none(stream.get("channels"))
        size = estimated_pcm_bytes(item)
        if size is not None and size > MAX_PCM_BYTES:
            _reject(
                item,
                f"too long: about {size / 1e9:.1f} GB at {bits}-bit / "
                f"{rate / 1000:g} kHz, but {output_format.upper()} files stop at "
                f"4 GB. Choose a lower quality or split it: {item.source_path}",
            )
            _finish_progress(item)
            return
        _finish_progress(item)

    if unique:
        probe_workers = convert_worker_count(len(unique), workers=workers)
        pool = ThreadPoolExecutor(max_workers=probe_workers)
        try:
            futures = [pool.submit(probe_one, track) for track in unique]
            for fut in as_completed(futures):
                fut.result()
                if cancel_event is not None and cancel_event.is_set():
                    break
        finally:
            _shutdown_cancelable_pool(pool, cancel_event)
        if cancel_event is not None and cancel_event.is_set():
            return None, []

    def check_in_place(item: PlannedTrack) -> None:
        cover: bytes | None = None
        if output_format == "aiff" and same_file(item.source_path, item.dest_path):
            cover = cached_cover_jpeg(
                item.source_path,
                cover_cache,
                lock=cover_lock,
                cancel_event=cancel_event,
            )
        item.noop, inplace_error = inplace_noop_and_error(
            item,
            output_format=output_format,
            is_copy=item.passthrough,
            cover=cover,
            bit_depth=item.bit_depth,
            sample_rate=item.sample_rate,
        )
        if inplace_error is not None:
            errors.append(inplace_error)

    planned = []
    for el, key, track in entries:
        reason = rejected.get(key)
        if track is None or reason is not None:
            retain_converted(el, key, len(planned))
        else:
            reserve_dest(track)
            planned.append(track)
        if track is not None and reason is not None:
            known = manifest.get_dest(key, output_format)
            unreadable.append(
                UnreadableTrack(
                    source_path=track.source_path,
                    dest_path=(
                        wav_dir_abs.joinpath(*PurePosixPath(known).parts)
                        if known is not None
                        else None
                    ),
                    reason=reason,
                )
            )
    unique = [
        track for track in unique if source_key(track.source_path) not in rejected
    ]
    for item in unique:
        try:
            check_in_place(item)
        except CancelledError:
            return None, []

    suffix = AIFF_SUFFIX if output_format == "aiff" else WAV_SUFFIX
    wav_playlist_name = f"{playlist_name}{suffix}"
    plan = Plan(
        playlist_name=playlist_name,
        wav_playlist_name=wav_playlist_name,
        library_dir=wav_dir_abs,
        media_dir=format_media_dir(wav_dir_abs, output_format),
        output=output,
        tracks=planned,
        unique=unique,
        source_root=source_root,
        output_root=output_root,
        output_existed=output_existed,
        warnings=warnings,
        output_format=output_format,
        max_bit_depth=max_bit_depth,
        max_sample_rate=max_sample_rate,
        cover_cache=cover_cache,
        manifest=manifest,
        retained=retained,
        unreadable=unreadable,
    )
    if errors:
        return plan, errors
    return plan, []
