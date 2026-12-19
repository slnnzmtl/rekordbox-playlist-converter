#!/usr/bin/env python3
"""Convert a Rekordbox playlist's lossless tracks to WAV and write import XML."""

from __future__ import annotations

import argparse
import sys
import xml.etree.ElementTree as ET
from collections.abc import Iterable
from pathlib import Path

import convert.write as convert_write
import converter_manifest
from cli_error import CliError
from convert import (
    ConvertStats,
    Plan,
    PreparedConversion,
    execute_prepared,
    prepare,
    prepare_batch,
)
from convert.models import (
    conversion_exit_code,
    conversion_report_title,
    format_conversion_counts,
    format_import_guidance,
    format_playlist_report,
    stats_for_playlist,
    unique_unreadable,
)
from convert.plan import DEFAULT_OUTPUT, DEFAULT_WAV_DIR
from convert.preview import (
    build_conversion_preview,
    format_preview_row,
    format_preview_summary,
    insufficient_output_space_message,
    preview_dialog_footer,
    preview_write_bytes,
    resolve_conflicts,
)
from gui_prefs import import_xml_path
from analytics import (
    analytics_enabled,
    disable_analytics,
    enable_analytics,
    flush_pending,
    report_conversion,
    report_failure,
)
from rekordbox_xml import (
    discover_xml_candidates,
    iter_playlists,
    load_dj_playlists,
    parse_playlist_selection,
    playlist_label,
    playlist_track_count,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Convert a Rekordbox playlist to stereo PCM WAV or AIFF "
            "(selectable max bit depth / sample rate; never upconvert) "
            "and write import XML. "
            "Omit --xml/--playlist in a terminal for an interactive wizard."
        )
    )
    parser.add_argument(
        "--xml",
        type=Path,
        default=None,
        help="Source Rekordbox XML export (prompted if omitted)",
    )
    parser.add_argument(
        "--playlist",
        default=None,
        help="Playlist name, or 'folder / name' if the name is used more than once",
    )
    parser.add_argument(
        "--wav-dir",
        type=Path,
        default=DEFAULT_WAV_DIR,
        help="Directory for audio output files (default: ./output)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help=(
            "Advanced override for the import XML path "
            "(default: <wav-dir>/rekordbox-import.xml)"
        ),
    )
    parser.add_argument(
        "--format",
        choices=("wav", "aiff"),
        default="wav",
        help=(
            "Output format: wav or aiff "
            "(quality ceiling from --bit-depth / --sample-rate; never upconvert)"
        ),
    )
    parser.add_argument(
        "--bit-depth",
        type=int,
        choices=(16, 24),
        default=24,
        help=(
            "Maximum bit depth (16 or 24). Default 24. "
            "16-bit tracks are not upconverted to 24-bit."
        ),
    )
    parser.add_argument(
        "--sample-rate",
        type=int,
        choices=(44100, 48000),
        default=48000,
        help=(
            "Maximum sample rate (44100 or 48000). Default 48000. "
            "44.1 kHz tracks are not upconverted to 48 kHz. "
            "Other rates are snapped to 44100 when allowed by the ceiling."
        ),
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reconvert even if a valid dest file already exists",
    )
    parser.add_argument(
        "--on-conflict",
        choices=("keep", "overwrite"),
        default=None,
        help=(
            "What to do with converted files changed outside this app: keep "
            "your version or overwrite it. Default: stop without converting"
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate and print the plan without converting or writing",
    )
    parser.add_argument(
        "--analytics",
        choices=("on", "off"),
        default=None,
        help=(
            "Opt in or out of anonymous usage analytics "
            "(persisted; alone exits after saving)"
        ),
    )
    return parser.parse_args(argv)


def prompt_line(message: str, default: str | None = None) -> str:
    if default is not None:
        shown = f"{message} [{default}]: "
    else:
        shown = f"{message}: "
    try:
        value = input(shown).strip()
    except EOFError as exc:
        raise CliError("input cancelled") from exc
    if not value and default is not None:
        return default
    return value


def prompt_xml_path(existing: Path | None) -> Path:
    if existing is not None:
        return existing.expanduser()
    candidates = discover_xml_candidates()
    print("Rekordbox XML export")
    if candidates:
        for i, path in enumerate(candidates, 1):
            print(f"  {i}) {path}")
        print("  Or type a path")
        choice = prompt_line("Select XML", "1" if len(candidates) == 1 else None)
        if choice.isdigit():
            n = int(choice)
            if 1 <= n <= len(candidates):
                return candidates[n - 1]
            raise CliError(f"selection out of range: {n}")
        path = Path(choice).expanduser()
    else:
        print("  No common export paths found.")
        path = Path(prompt_line("Path to Rekordbox XML")).expanduser()
    if not path.is_file():
        raise CliError(f"source XML not found: {path}")
    return path


def prompt_playlists(
    root: ET.Element, playlist_arg: str | None
) -> list[tuple[str | None, str]]:
    if playlist_arg is not None:
        return [(None, playlist_arg)]
    entries = iter_playlists(root)
    if not entries:
        raise CliError("no playlists found in XML")
    print()
    print("Playlists")
    for i, (folder, name, node) in enumerate(entries, 1):
        count = playlist_track_count(node)
        print(f"  {i}) {playlist_label(folder, name)} ({count} tracks)")
    print("  Select: 1  or  1,4,7  or  all")
    while True:
        text = prompt_line("Playlists")
        chosen, errors = parse_playlist_selection(text, entries)
        if errors:
            for err in errors:
                print(f"  {err}", file=sys.stderr)
            continue
        return [(folder, name) for folder, name, _n in chosen]


def resolve_cli_output(wav_dir: Path, output: Path | None) -> Path:
    """Return explicit --output, or <wav-dir>/rekordbox-import.xml when omitted."""
    if output is not None:
        return output
    return import_xml_path(wav_dir)


def prompt_paths(wav_dir: Path, output: Path | None) -> tuple[Path, Path]:
    print()
    wav_s = prompt_line("Audio directory", str(wav_dir))
    chosen_wav = Path(wav_s).expanduser()
    if output is not None:
        out_s = prompt_line("Output XML", str(output))
        return chosen_wav, Path(out_s).expanduser()
    return chosen_wav, resolve_cli_output(chosen_wav, None)


def print_import_hints(
    output: Path,
    *,
    output_format: str = "wav",
    playlists: list[tuple[str, object]] | None = None,
) -> None:
    print()
    print(
        format_import_guidance(
            output, output_format=output_format, playlists=playlists
        )
    )


def prompt_wizard(
    args: argparse.Namespace,
) -> tuple[
    Path, list[tuple[str | None, str]], Path, Path, str, int, int, ET.Element
]:
    xml_path = prompt_xml_path(args.xml)
    root = load_dj_playlists(xml_path)
    names = prompt_playlists(root, args.playlist)
    wav_dir, output = prompt_paths(args.wav_dir, args.output)
    output_format = prompt_line("Format (wav/aiff)", getattr(args, "format", "wav"))
    output_format = output_format.strip().lower()
    while output_format not in ("wav", "aiff"):
        print("  choose wav or aiff", file=sys.stderr)
        output_format = prompt_line("Format (wav/aiff)", "wav").strip().lower()
    bit_s = prompt_line(
        "Max bit depth (16/24)", str(getattr(args, "bit_depth", 24))
    )
    while bit_s.strip() not in ("16", "24"):
        print("  choose 16 or 24", file=sys.stderr)
        bit_s = prompt_line("Max bit depth (16/24)", "24")
    rate_s = prompt_line(
        "Max sample rate (44100/48000)", str(getattr(args, "sample_rate", 48000))
    )
    while rate_s.strip() not in ("44100", "48000"):
        print("  choose 44100 or 48000", file=sys.stderr)
        rate_s = prompt_line("Max sample rate (44100/48000)", "48000")
    return (
        xml_path,
        names,
        wav_dir,
        output,
        output_format,
        int(bit_s.strip()),
        int(rate_s.strip()),
        root,
    )


def run_convert_batch(
    xml_path: Path,
    playlist_refs: list[tuple[str | None, str]],
    wav_dir: Path,
    output: Path,
    *,
    force: bool,
    dry_run: bool,
    output_format: str = "wav",
    max_bit_depth: int = 24,
    max_sample_rate: int = 48000,
    source_root: ET.Element | None = None,
    on_conflict: str | None = None,
) -> int:
    """Prepare all playlists, convert unique (source_key, format) once, apply XML."""
    if not playlist_refs:
        report_failure(surface="cli", reason="config")
        return 1
    opened = converter_manifest.open_library(wav_dir)
    if opened.error is not None:
        print(opened.error, file=sys.stderr)
        report_failure(surface="cli", reason="config")
        return 1
    if source_root is None:
        try:
            source_root = load_dj_playlists(xml_path)
        except CliError as exc:
            print(str(exc), file=sys.stderr)
            report_failure(surface="cli", reason="xml_parse")
            return 1

    prepared, errors = prepare_batch(
        xml_path,
        playlist_refs,
        wav_dir,
        output,
        output_format=output_format,
        max_bit_depth=max_bit_depth,
        max_sample_rate=max_sample_rate,
        force=force,
        source_root=source_root,
        manifest=opened.manifest,
        fingerprint=opened.fingerprint,
    )
    if errors:
        print_errors(errors)
        report_failure(surface="cli", reason="config")
        return 1
    assert prepared is not None
    if prepared.skipped:
        print_warnings(prepared.skipped)
    print_warnings(
        f"skipping {track.source_path.name}: {track.reason}"
        for track in unique_unreadable(prepared.plans)
    )

    plans = prepared.plans
    preview = prepared.preview
    if on_conflict is not None:
        resolve_conflicts(prepared, on_conflict)

    if dry_run:
        print_conversion_preview(plans, preview)
        info, block = preview_dialog_footer(preview, wav_dir)
        if info:
            print(info)
        if block is not None:
            print(_block_text(preview, block), file=sys.stderr)
            return 1
        return 0

    _info, block = preview_dialog_footer(preview, wav_dir)
    if block is not None:
        print(_block_text(preview, block), file=sys.stderr)
        report_failure(surface="cli", reason="config")
        return 1

    try:
        stats = convert_write.execute_prepared(
            prepared,
            force=force,
            progress=sys.stderr.isatty(),
        )
        title = conversion_report_title(
            stats,
            missing=sum(len(plan.warnings) for plan in plans),
        )
        print(title)
        print()
        playlist_pairs: list[tuple[str, object]] = []
        for i, plan in enumerate(plans):
            if len(plans) > 1:
                print()
                folder, name = playlist_refs[i]
                label = playlist_label(folder, name) if folder else name
                print(f"=== {label} ({i + 1}/{len(plans)}) ===")
            appended = (
                stats.appended_by_plan[i] if i < len(stats.appended_by_plan) else 0
            )
            playlist_result = (
                stats.playlist_results[i] if i < len(stats.playlist_results) else None
            )
            playlist_pairs.append((plan.wav_playlist_name, playlist_result))
            plan_stats = stats_for_playlist(
                stats,
                plan.wav_playlist_name,
                appended=appended,
            )
            print_summary(
                plan, plan_stats, dry_run=False, playlist_result=playlist_result
            )
        print_import_hints(
            plans[0].output,
            output_format=output_format,
            playlists=playlist_pairs,
        )
    except OSError as exc:
        print(f"cannot write converter manifest: {exc}", file=sys.stderr)
        report_failure(surface="cli", reason="config")
        return 1
    except CliError as exc:
        print(str(exc), file=sys.stderr)
        report_failure(surface="cli", reason="encode")
        return 1
    code = conversion_exit_code(stats)
    if code == 0:
        report_conversion(
            surface="cli",
            source_root=source_root,
            output_format=output_format,
            bit_depth=max_bit_depth,
            sample_rate=max_sample_rate,
            stats=stats,
            source_paths=[t.source_path for t in prepared.items],
        )
    elif title == "Failed":
        report_failure(surface="cli", reason="encode")
    return code


def _block_text(preview, block: str) -> str:
    if any(i.action == "external_modification_conflict" for i in preview.items):
        return f"{block} Use --on-conflict keep or --on-conflict overwrite."
    return block


def print_errors(errors: list[str]) -> None:
    for err in errors:
        print(err, file=sys.stderr)


def print_warnings(warnings: Iterable[str]) -> None:
    for warning in warnings:
        print(f"warning: {warning}", file=sys.stderr)


def print_conversion_preview(plans: list[Plan], preview) -> None:
    """Print shared ConversionPreview for CLI --dry-run (read-only)."""
    print(format_preview_summary(preview))
    print()
    print("Format directory:")
    print(plans[0].media_dir)
    print()
    if preview.items:
        print("Inputs:")
        for item in preview.items:
            row = format_preview_row(item)
            print(
                f"{row.source_display}  {row.output_format}  "
                f"{row.action_label}  {row.reason}  "
                f"{row.quality}  {row.size_display}"
            )
        print()
    print("Generated playlist:")
    for plan in plans:
        print(plan.wav_playlist_name)
    print()
    print("Import XML:")
    print(plans[0].output)


def print_summary(
    plan: Plan,
    stats: ConvertStats | None,
    dry_run: bool,
    *,
    playlist_result: object | None = None,
) -> None:
    unique_n = len(plan.unique)
    print("Source playlist:")
    print(plan.playlist_name)
    print()
    if dry_run:
        print("Converted:")
        missing = f" ({len(plan.warnings)} missing skipped)" if plan.warnings else ""
        print(f"{unique_n} audio files → {plan.media_dir}{missing}")
        print()
        print("Output:")
        print(plan.output)
        print()
        print("Generated playlist:")
        print(plan.wav_playlist_name)
        return
    assert stats is not None
    print("Converted:")
    parts = format_conversion_counts(stats, missing=len(plan.warnings))
    if not parts:
        parts.append(f"{unique_n} audio files")
    print(f"{', '.join(parts)} → {plan.media_dir}")
    print()
    print("Output:")
    print(plan.output)
    print()
    print("Generated playlist:")
    for line in format_playlist_report(
        plan.wav_playlist_name,
        playlist_result,
        count_parts=[],
        missing=list(plan.warnings) if plan.warnings else None,
    ):
        print(line)
    if stats.conflicts:
        print()
        print("Conflicts:")
        for name in stats.conflicts:
            print(name)
    if stats.state_changed:
        print()
        print("State changed (refresh preview):")
        for name in stats.state_changed:
            print(name)
    if stats.errors:
        print()
        print("Failed:")
        for err in stats.errors:
            print(err)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.analytics is not None:
        try:
            if args.analytics == "on":
                enable_analytics(surface="cli")
            else:
                disable_analytics()
        except OSError as exc:
            print(f"error: analytics setting not saved: {exc}", file=sys.stderr)
            return 1
    elif analytics_enabled():
        flush_pending()
    if args.analytics is not None and args.xml is None and args.playlist is None:
        return 0
    need_wizard = args.xml is None or args.playlist is None
    output_format = args.format
    max_bit_depth = args.bit_depth
    max_sample_rate = args.sample_rate
    if need_wizard:
        if not sys.stdin.isatty():
            print(
                "error: --xml and --playlist are required when not running interactively",
                file=sys.stderr,
            )
            return 2
        try:
            (
                xml_path,
                playlist_refs,
                wav_dir,
                output,
                output_format,
                max_bit_depth,
                max_sample_rate,
                shared_root,
            ) = prompt_wizard(args)
        except CliError as exc:
            print(str(exc), file=sys.stderr)
            report_failure(surface="cli", reason="config")
            return 1
    else:
        assert args.xml is not None and args.playlist is not None
        xml_path = args.xml
        playlist_refs = [(None, args.playlist)]
        wav_dir = args.wav_dir
        output = resolve_cli_output(wav_dir, args.output)
        try:
            shared_root = load_dj_playlists(xml_path)
        except CliError as exc:
            print(str(exc), file=sys.stderr)
            report_failure(surface="cli", reason="xml_parse")
            return 1

    return run_convert_batch(
        xml_path,
        playlist_refs,
        wav_dir,
        output,
        force=args.force,
        dry_run=args.dry_run,
        output_format=output_format,
        max_bit_depth=max_bit_depth,
        max_sample_rate=max_sample_rate,
        source_root=shared_root,
        on_conflict=args.on_conflict,
    )


__all__ = [
    "CliError",
    "ConvertStats",
    "DEFAULT_OUTPUT",
    "DEFAULT_WAV_DIR",
    "Plan",
    "PreparedConversion",
    "build_conversion_preview",
    "execute_prepared",
    "insufficient_output_space_message",
    "iter_playlists",
    "load_dj_playlists",
    "main",
    "parse_args",
    "prepare",
    "prepare_batch",
    "preview_write_bytes",
    "prompt_paths",
    "prompt_wizard",
    "run_convert_batch",
]


if __name__ == "__main__":
    raise SystemExit(main())
