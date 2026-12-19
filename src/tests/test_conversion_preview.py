#!/usr/bin/env python3
from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

_SRC = Path(__file__).resolve().parents[1]
_TESTS = Path(__file__).resolve().parent
for _p in (_SRC, _TESTS):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import cdj_aiff
import convert.format_policy
import convert.plan
from cli_error import CancelledError
from convert.preview import (
    build_conversion_preview,
    format_preview_row,
    format_preview_summary,
    insufficient_output_space_message,
    preview_block_message,
    preview_dialog_footer,
    preview_write_bytes,
)
import converter_manifest
import ffmpeg_tools
from convert_fixtures import write_flac, write_pcm_wav
from test_cdj_safe_aiff import write_pcm_aiff
from convert.freshness import bind_complete_assignment
from convert.format_policy import planned_action
from convert.models import ConversionPreview, ConversionPreviewItem, Plan, PlannedTrack
from convert.plan import collect_batch_unique
from convert.prepare import prepare
from rekordbox_xml import encode_location
from xml_output import share_output_root


class ConversionPreviewTests(unittest.TestCase):
    def _plan_with(
        self,
        item: PlannedTrack,
        *,
        output_format: str = "wav",
        cover_cache: dict | None = None,
    ) -> Plan:
        item.output_format = output_format
        return Plan(
            playlist_name="P",
            wav_playlist_name="P [WAV]" if output_format == "wav" else "P [AIFF]",
            library_dir=item.dest_path.parent.parent
            if item.dest_path.parent.name in ("WAV", "AIFF")
            else item.dest_path.parent,
            media_dir=item.dest_path.parent,
            output=item.dest_path.parent / "o.xml",
            tracks=[item],
            unique=[item],
            source_root=ET.Element("DJ_PLAYLISTS"),
            output_root=ET.Element("DJ_PLAYLISTS"),
            output_existed=False,
            output_format=output_format,
            cover_cache=cover_cache if cover_cache is not None else {},
        )

    def test_planned_action_classifies_noop_reuse_copy_transcode_and_force(
        self,
    ) -> None:
        """Given noop/canonical/passthrough/transcode items: When planned_action
        runs with and without force: Then actions follow the shared rules."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            src = root / "src.flac"
            src.write_bytes(b"fLaC")

            # noop → reuse even under force
            noop_dest = root / "WAV" / "noop.wav"
            noop_dest.parent.mkdir(parents=True)
            noop = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=noop_dest,
                dest_location=encode_location(noop_dest),
                dest_name=noop_dest.name,
                codec=None,
                passthrough=True,
                noop=True,
                bit_depth=16,
                sample_rate=44100,
            )
            plan = self._plan_with(noop)
            self.assertEqual(planned_action(plan, noop, force=False), "in_place_noop")
            self.assertEqual(planned_action(plan, noop, force=True), "in_place_noop")

            # canonical WAV dest + not force → reuse; force → rebuild
            wav_dest = root / "WAV" / "safe.wav"
            write_pcm_wav(wav_dest, bits=16, sample_rate=44100)
            wav_item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=wav_dest,
                dest_location=encode_location(wav_dest),
                dest_name=wav_dest.name,
                codec="pcm_s16le",
                passthrough=False,
                noop=False,
                bit_depth=16,
                sample_rate=44100,
            )
            plan = self._plan_with(wav_item)
            plan.manifest = converter_manifest.empty_manifest()
            bind_complete_assignment(plan.manifest, wav_item, "WAV/safe.wav")
            self.assertEqual(planned_action(plan, wav_item, force=False), "reuse")
            self.assertEqual(
                planned_action(plan, wav_item, force=True), "transcode"
            )

            # canonical AIFF dest + not force → reuse
            aiff_src = root / "safe.aiff"
            write_pcm_aiff(aiff_src)
            aiff_dest = root / "AIFF" / "out.aiff"
            aiff_dest.parent.mkdir(parents=True)
            __import__("shutil").copy2(aiff_src, aiff_dest)
            cdj_aiff.write_aiff_id3(
                aiff_dest, el, None, bit_depth=16, sample_rate=44100
            )
            aiff_item = PlannedTrack(
                source_el=el,
                source_path=aiff_src,
                dest_path=aiff_dest,
                dest_location=encode_location(aiff_dest),
                dest_name=aiff_dest.name,
                codec=None,
                passthrough=True,
                noop=False,
                bit_depth=16,
                sample_rate=44100,
            )
            plan = self._plan_with(aiff_item, output_format="aiff")
            plan.manifest = converter_manifest.empty_manifest()
            bind_complete_assignment(plan.manifest, aiff_item, "AIFF/out.aiff")
            self.assertEqual(
                planned_action(plan, aiff_item, force=False), "reuse"
            )

            # passthrough → copy (no existing dest)
            copy_dest = root / "WAV" / "copy.wav"
            copy_item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=copy_dest,
                dest_location=encode_location(copy_dest),
                dest_name=copy_dest.name,
                codec=None,
                passthrough=True,
                noop=False,
                bit_depth=16,
                sample_rate=44100,
            )
            plan = self._plan_with(copy_item)
            self.assertEqual(planned_action(plan, copy_item, force=False), "recreate_missing")

            # else → transcode
            tx_dest = root / "WAV" / "tx.wav"
            tx_item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=tx_dest,
                dest_location=encode_location(tx_dest),
                dest_name=tx_dest.name,
                codec="pcm_s24le",
                passthrough=False,
                noop=False,
                bit_depth=24,
                sample_rate=48000,
            )
            plan = self._plan_with(tx_item)
            self.assertEqual(
                planned_action(plan, tx_item, force=False), "recreate_missing"
            )

    def test_planned_action_aiff_missing_dest_skips_cover_extract(self) -> None:
        """Given AIFF item with missing dest: When planned_action runs:
        Then extract_cover_jpeg is not called and action is copy/transcode."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            src = root / "src.flac"
            src.write_bytes(b"fLaC")
            dest = root / "AIFF" / "out.aiff"
            dest.parent.mkdir(parents=True)
            item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=dest,
                dest_location=encode_location(dest),
                dest_name=dest.name,
                codec=None,
                passthrough=True,
                noop=False,
                bit_depth=16,
                sample_rate=44100,
            )
            plan = self._plan_with(item, output_format="aiff")
            with patch.object(
                cdj_aiff, "extract_cover_jpeg", return_value=None
            ) as extract:
                action = planned_action(plan, item, force=False)
            self.assertEqual(action, "recreate_missing")
            extract.assert_not_called()

            tx_item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=dest,
                dest_location=encode_location(dest),
                dest_name=dest.name,
                codec="pcm_s24le",
                passthrough=False,
                noop=False,
                bit_depth=24,
                sample_rate=48000,
            )
            plan = self._plan_with(tx_item, output_format="aiff")
            with patch.object(
                cdj_aiff, "extract_cover_jpeg", return_value=None
            ) as extract:
                action = planned_action(plan, tx_item, force=False)
            self.assertEqual(action, "recreate_missing")
            extract.assert_not_called()

    def test_build_conversion_preview_stops_when_cancel_event_set(self) -> None:
        """Given cancel_event set after the first item: When
        build_conversion_preview runs: Then CancelledError is raised and later
        items are not classified."""
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            items: list[PlannedTrack] = []
            for i in range(3):
                src = root / f"src{i}.flac"
                src.write_bytes(b"fLaC")
                dest = root / "AIFF" / f"out{i}.aiff"
                dest.parent.mkdir(parents=True, exist_ok=True)
                items.append(
                    PlannedTrack(
                        source_el=el,
                        source_path=src,
                        dest_path=dest,
                        dest_location=encode_location(dest),
                        dest_name=dest.name,
                        codec="pcm_s24le",
                        passthrough=False,
                        noop=False,
                        bit_depth=24,
                        sample_rate=48000,
                    )
                )
            plan = Plan(
                playlist_name="P",
                wav_playlist_name="P [AIFF]",
                library_dir=root,
                media_dir=root / "AIFF",
                output=root / "o.xml",
                tracks=items,
                unique=items,
                source_root=ET.Element("DJ_PLAYLISTS"),
                output_root=ET.Element("DJ_PLAYLISTS"),
                output_existed=False,
                output_format="aiff",
            )
            cancel = threading.Event()
            calls: list[str] = []

            def classify_side_effect(plan_arg, item, force):
                from convert.rerun import Decision

                calls.append(item.dest_name)
                if len(calls) == 1:
                    cancel.set()
                return Decision(
                    action="transcode",
                    reason="dest_missing",
                    write_kind="audio",
                )

            with patch(
                "convert.preview.classify_item", side_effect=classify_side_effect
            ), patch.object(convert.plan, "default_convert_workers", return_value=1):
                with self.assertRaises(CancelledError):
                    build_conversion_preview(
                        [plan], items, force=False, cancel_event=cancel
                    )
            self.assertEqual(calls, ["out0.aiff"])

    def test_build_conversion_preview_classifies_concurrently(self) -> None:
        """Given CONVERT_WORKERS>1: When build_conversion_preview runs:
        Then at least two planned_action calls overlap."""
        import threading

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            items: list[PlannedTrack] = []
            for i in range(3):
                src = root / f"src{i}.flac"
                src.write_bytes(b"fLaC")
                dest = root / "WAV" / f"out{i}.wav"
                dest.parent.mkdir(parents=True, exist_ok=True)
                items.append(
                    PlannedTrack(
                        source_el=el,
                        source_path=src,
                        dest_path=dest,
                        dest_location=encode_location(dest),
                        dest_name=dest.name,
                        codec="pcm_s24le",
                        passthrough=False,
                        noop=False,
                        bit_depth=24,
                        sample_rate=48000,
                    )
                )
            plan = self._plan_with(items[0])
            plan.tracks = items
            plan.unique = items

            barrier = threading.Barrier(2)
            lock = threading.Lock()
            barrier_slots = 0
            overlapped = threading.Event()

            def classify_with_overlap(plan_arg, item, force):
                from convert.rerun import Decision

                nonlocal barrier_slots
                join = False
                with lock:
                    if barrier_slots < 2:
                        barrier_slots += 1
                        join = True
                if join:
                    try:
                        barrier.wait(timeout=1.0)
                        overlapped.set()
                    except threading.BrokenBarrierError:
                        pass
                return Decision(
                    action="transcode",
                    reason="dest_missing",
                    write_kind="audio",
                )

            with patch(
                "convert.preview.classify_item", side_effect=classify_with_overlap
            ), patch.object(convert.plan, "default_convert_workers", return_value=2):
                preview = build_conversion_preview([plan], items, force=False)
            self.assertTrue(
                overlapped.is_set(),
                "expected at least two planned_action calls to overlap "
                "under CONVERT_WORKERS>1",
            )
            self.assertEqual(len(preview.items), 3)
            self.assertEqual(
                [p.relative_dest for p in preview.items],
                [item.dest_path.relative_to(root).as_posix() for item in items],
            )

    def test_build_conversion_preview_reports_progress(self) -> None:
        """Given unique items: When build_conversion_preview runs with
        on_progress: Then each item emits preview progress."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            items: list[PlannedTrack] = []
            for i in range(2):
                src = root / f"src{i}.flac"
                src.write_bytes(b"fLaC")
                dest = root / "WAV" / f"out{i}.wav"
                dest.parent.mkdir(parents=True, exist_ok=True)
                items.append(
                    PlannedTrack(
                        source_el=el,
                        source_path=src,
                        dest_path=dest,
                        dest_location=encode_location(dest),
                        dest_name=dest.name,
                        codec="pcm_s24le",
                        passthrough=False,
                        noop=False,
                        bit_depth=24,
                        sample_rate=48000,
                    )
                )
            plan = self._plan_with(items[0])
            plan.tracks = items
            plan.unique = items
            progress_calls: list[tuple[int, int, str, str]] = []

            def on_progress(current: int, total: int, action: str, name: str) -> None:
                progress_calls.append((current, total, action, name))

            with patch.object(convert.plan, "default_convert_workers", return_value=1):
                preview = build_conversion_preview(
                    [plan], items, force=False, on_progress=on_progress
                )
            self.assertEqual(len(preview.items), 2)
            self.assertEqual(
                progress_calls,
                [
                    (1, 2, "preview", "out0.wav"),
                    (2, 2, "preview", "out1.wav"),
                ],
            )

    def test_preview_counts_and_item_fields_use_effective_quality(self) -> None:
        """Given two playlists sharing one source plus a missing track and a
        collision suffix: When build_conversion_preview runs: Then counts and
        per-item fields use relative dest, action, and effective quality."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            music = root / "music"
            a = music / "A.flac"
            b = music / "B.flac"
            for p in (a, b):
                write_flac(p)
            missing = music / "Missing.flac"
            xml_path = root / "c.xml"
            xml_path.write_text(
                f"""\
<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>
  <COLLECTION Entries="3">
    <TRACK TrackID="1" Name="Song" Artist="Same"
           Location="{encode_location(a)}" Kind="FLAC File"/>
    <TRACK TrackID="2" Name="Song" Artist="Same"
           Location="{encode_location(b)}" Kind="FLAC File"/>
    <TRACK TrackID="3" Name="Gone" Artist="X"
           Location="{encode_location(missing)}" Kind="FLAC File"/>
  </COLLECTION>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="2">
      <NODE Name="P1" Type="1" KeyType="0" Entries="3">
        <TRACK Key="1"/><TRACK Key="2"/><TRACK Key="3"/>
      </NODE>
      <NODE Name="P2" Type="1" KeyType="0" Entries="1">
        <TRACK Key="1"/>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
""",
                encoding="utf-8",
            )
            wav_dir = root / "out"
            output = root / "import.xml"

            def probe(path: Path, **_kwargs: object) -> dict:
                return {
                    "format": {"format_name": "flac", "duration": "10.0"},
                    "streams": [
                        {
                            "codec_name": "flac",
                            "sample_fmt": "s16",
                            "sample_rate": "44100",
                            "channels": 2,
                            "bits_per_raw_sample": "16",
                        }
                    ],
                }

            with patch.object(ffmpeg_tools, "require_tools", return_value=[]), patch.object(
                ffmpeg_tools, "run_ffprobe", side_effect=probe
            ):
                manifest = converter_manifest.empty_manifest()
                plan1, err1 = prepare(
                    xml_path,
                    "P1",
                    wav_dir,
                    output,
                    max_bit_depth=24,
                    max_sample_rate=48000,
                    manifest=manifest,
                )
                plan2, err2 = prepare(
                    xml_path,
                    "P2",
                    wav_dir,
                    output,
                    max_bit_depth=24,
                    max_sample_rate=48000,
                    manifest=manifest,
                )
            self.assertEqual(err1, [])
            self.assertEqual(err2, [])
            assert plan1 is not None and plan2 is not None
            plans = [plan1, plan2]
            share_output_root(plans)
            items = collect_batch_unique(plans)
            preview = build_conversion_preview(plans, items, force=False)

            # P1: 2 resolved + 1 missing; P2: 1 resolved (shared source)
            self.assertEqual(preview.resolved, 3)
            self.assertEqual(preview.missing, 1)
            self.assertEqual(preview.selected, 4)
            self.assertEqual(preview.unique_outputs, 2)
            self.assertEqual(preview.duplicates, 1)

            by_dest = {it.relative_dest: it for it in preview.items}
            self.assertIn("WAV/Same - Song.wav", by_dest)
            self.assertIn("WAV/Same - Song (2).wav", by_dest)
            missing_rows = [
                it for it in preview.items if it.action == "missing_source"
            ]
            self.assertEqual(len(missing_rows), 1)
            self.assertEqual(missing_rows[0].source_display, missing.name)
            for it in preview.items:
                if it.action == "missing_source":
                    continue
                self.assertEqual(it.action, "recreate_missing")
                self.assertEqual(it.reason_code, "not_converted")
                self.assertEqual(it.reason, "Not converted yet")
                self.assertEqual(it.bit_depth, 16)
                self.assertEqual(it.sample_rate, 44100)
                self.assertTrue(it.size_display.startswith("≈ "))
                self.assertTrue(it.size_display.endswith(" MB"))

    def test_preview_write_bytes_sums_copy_and_transcode_ignores_reuse_and_unknown(
        self,
    ) -> None:
        """Given preview rows: When summing write bytes: Then only copy/transcode
        with known sizes count."""
        preview = ConversionPreview(
            selected=6,
            resolved=6,
            unique_outputs=6,
            duplicates=0,
            missing=0,
            items=[
                ConversionPreviewItem(
                    relative_dest="a.wav",
                    action="reuse",
                    bit_depth=16,
                    sample_rate=44100,
                    size_bytes=9_000_000,
                    size_display="8.6 MB",
                    write_kind="none",
                ),
                ConversionPreviewItem(
                    relative_dest="b.wav",
                    action="copy",
                    bit_depth=16,
                    sample_rate=44100,
                    size_bytes=1000,
                    size_display="≈ 0.0 MB",
                    write_kind="audio",
                ),
                ConversionPreviewItem(
                    relative_dest="c.wav",
                    action="transcode",
                    bit_depth=24,
                    sample_rate=48000,
                    size_bytes=2500,
                    size_display="≈ 0.0 MB",
                    write_kind="audio",
                ),
                ConversionPreviewItem(
                    relative_dest="d.wav",
                    action="transcode",
                    bit_depth=24,
                    sample_rate=48000,
                    size_bytes=None,
                    size_display="—",
                    write_kind="audio",
                ),
                ConversionPreviewItem(
                    relative_dest="e.wav",
                    action="refresh_xml",
                    bit_depth=16,
                    sample_rate=44100,
                    size_bytes=5_000_000,
                    size_display="4.8 MB",
                    write_kind="metadata",
                ),
                ConversionPreviewItem(
                    relative_dest="f.wav",
                    action="external_modification_conflict",
                    bit_depth=16,
                    sample_rate=44100,
                    size_bytes=5_000_000,
                    size_display="4.8 MB",
                    write_kind="none",
                ),
            ],
        )
        self.assertEqual(preview_write_bytes(preview), 3500)

    def test_preview_size_for_xml_refresh_uses_existing_dest(self) -> None:
        """Given refresh_xml (metadata write_kind): When sizing: Then dest
        bytes are shown, not an estimated PCM payload."""
        from convert.preview import preview_size

        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "A.wav"
            dest.write_bytes(b"x" * 2048)
            item = PlannedTrack(
                source_el=ET.Element("TRACK"),
                source_path=Path(tmp) / "a.flac",
                dest_path=dest,
                dest_location="file://localhost/A.wav",
                dest_name="A.wav",
                codec="pcm_s16le",
                passthrough=False,
                noop=False,
                bit_depth=24,
                sample_rate=48000,
                duration_seconds=180.0,
            )
            size, display = preview_size(item, "metadata")
            self.assertEqual(size, 2048)
            self.assertFalse(display.startswith("≈"))
            audio_size, audio_display = preview_size(item, "audio")
            self.assertGreater(audio_size or 0, 2048)
            self.assertTrue(audio_display.startswith("≈"))

    def test_insufficient_output_space_message_when_free_below_required(
        self,
    ) -> None:
        """Given required bytes above free space: When checking: Then a clear
        message; enough free or probe failure: Then None."""
        from types import SimpleNamespace

        path = Path("/tmp")
        msg = insufficient_output_space_message(
            path,
            5_000_000,
            disk_usage=lambda _p: SimpleNamespace(free=1_000_000),
        )
        self.assertIsNotNone(msg)
        assert msg is not None
        self.assertIn("Not enough free space in the output folder", msg)
        self.assertIn("needed", msg)
        self.assertIn("available", msg)
        self.assertIn("MB", msg)

        self.assertIsNone(
            insufficient_output_space_message(
                path,
                5_000_000,
                disk_usage=lambda _p: SimpleNamespace(free=10_000_000),
            )
        )
        self.assertIsNone(
            insufficient_output_space_message(path, 0, disk_usage=lambda _p: None)
        )
        self.assertIsNone(
            insufficient_output_space_message(
                path,
                5_000_000,
                disk_usage=lambda _p: (_ for _ in ()).throw(OSError("boom")),
            )
        )

    def test_format_preview_summary_and_row_include_action_reason(
        self,
    ) -> None:
        """Given a preview item: When formatting: Then summary counts and row
        expose input, format, action label, reason, quality labels, and size."""
        preview = ConversionPreview(
            selected=3,
            resolved=2,
            unique_outputs=2,
            duplicates=0,
            missing=1,
            items=[
                ConversionPreviewItem(
                    relative_dest="WAV/ABSL - Bestial.wav",
                    action="recreate_missing",
                    bit_depth=24,
                    sample_rate=44100,
                    size_bytes=2_646_000,
                    size_display="≈ 2.5 MB",
                    source_display="Bestial.flac",
                    reason="Destination file is missing",
                    write_kind="audio",
                    output_format="wav",
                ),
            ],
        )
        self.assertEqual(
            format_preview_summary(preview),
            "2 unique output file(s) · 3 selected · 2 resolved · "
            "0 duplicate(s) · 1 missing",
        )
        row = format_preview_row(preview.items[0])
        self.assertEqual(row.source_display, "Bestial.flac")
        self.assertEqual(row.output_format, "WAV")
        self.assertEqual(row.action_label, "Recreate missing")
        self.assertEqual(row.reason, "Destination file is missing")
        self.assertEqual(row.quality, "24-bit / 44.1 kHz")
        self.assertEqual(row.size_display, "≈ 2.5 MB")

    def test_preview_reason_omits_write_kind_suffix(self) -> None:
        """Given classifier reasons: When preview_reason runs: Then only the why
        string is returned (write kind is a separate column)."""
        from convert.rerun import preview_reason

        self.assertEqual(
            preview_reason("recreate_missing", "dest_missing"),
            "Destination file is missing",
        )
        self.assertNotIn(
            "writes audio",
            preview_reason("recreate_missing", "dest_missing"),
        )
        self.assertEqual(
            preview_reason("reuse", "unchanged"),
            "Output is already current",
        )
        self.assertEqual(
            preview_reason("recreate_missing", "not_converted"),
            "Not converted yet",
        )

    def test_preview_action_label_convert_for_not_converted(self) -> None:
        """Given recreate_missing: When preview_action_label runs: Then
        not_converted is Convert; dest_missing stays Recreate missing."""
        from convert.rerun import preview_action_label

        self.assertEqual(
            preview_action_label("recreate_missing", "not_converted"),
            "Convert",
        )
        self.assertEqual(
            preview_action_label("recreate_missing", "dest_missing"),
            "Recreate missing",
        )
        self.assertEqual(preview_action_label("transcode", "force"), "Transcode")

    def test_format_preview_row_first_run_says_convert(self) -> None:
        """Given recreate_missing with not_converted: When format_preview_row:
        Then Action is Convert and Reason is Not converted yet."""
        row = format_preview_row(
            ConversionPreviewItem(
                relative_dest="WAV/A.wav",
                action="recreate_missing",
                bit_depth=24,
                sample_rate=44100,
                size_bytes=1_000_000,
                size_display="≈ 1.0 MB",
                source_display="A.flac",
                reason="Not converted yet",
                write_kind="audio",
                reason_code="not_converted",
                output_format="wav",
            )
        )
        self.assertEqual(row.action_label, "Convert")
        self.assertEqual(row.reason, "Not converted yet")

    def test_preview_dialog_footer_info_when_space_ok(self) -> None:
        """Given audio write bytes and enough free space: When footer runs:
        Then info is set and block is None."""
        from types import SimpleNamespace

        preview = ConversionPreview(
            selected=1,
            resolved=1,
            unique_outputs=1,
            duplicates=0,
            missing=0,
            items=[
                ConversionPreviewItem(
                    relative_dest="WAV/A.wav",
                    action="transcode",
                    bit_depth=16,
                    sample_rate=44100,
                    size_bytes=5_000_000,
                    size_display="≈ 4.8 MB",
                    write_kind="audio",
                ),
            ],
        )
        info, block = preview_dialog_footer(
            preview,
            Path("/tmp"),
            disk_usage=lambda _p: SimpleNamespace(free=10_000_000),
        )
        self.assertIsNone(block)
        self.assertIsNotNone(info)
        assert info is not None
        self.assertIn("needed after conversion", info)
        self.assertIn("available", info)

    def test_preview_dialog_footer_no_info_when_nothing_to_write(self) -> None:
        """Given no audio write bytes: When footer runs: Then no info line."""
        preview = ConversionPreview(
            selected=1,
            resolved=1,
            unique_outputs=1,
            duplicates=0,
            missing=0,
            items=[
                ConversionPreviewItem(
                    relative_dest="WAV/A.wav",
                    action="reuse",
                    bit_depth=16,
                    sample_rate=44100,
                    size_bytes=1000,
                    size_display="0.0 MB",
                    write_kind="none",
                ),
            ],
        )
        info, block = preview_dialog_footer(preview, Path("/tmp"))
        self.assertIsNone(info)
        self.assertIsNone(block)

    def test_preview_dialog_footer_blocks_when_unique_outputs_zero(self) -> None:
        """Given no unique dest outputs: When footer runs: Then block says
        nothing to convert and no info."""
        preview = ConversionPreview(
            selected=45,
            resolved=0,
            unique_outputs=0,
            duplicates=0,
            missing=45,
            items=[],
        )
        info, block = preview_dialog_footer(preview, Path("/tmp"))
        self.assertIsNone(info)
        self.assertEqual(block, "Nothing to convert.")

    def test_preview_block_message_reports_conflicts_before_space(self) -> None:
        """Given unresolved conflicts: When preview_block_message runs: Then
        it reports conflicts and does not check disk space."""
        from types import SimpleNamespace

        preview = ConversionPreview(
            selected=1,
            resolved=1,
            unique_outputs=1,
            duplicates=0,
            missing=0,
            items=[
                ConversionPreviewItem(
                    relative_dest="WAV/A.wav",
                    action="external_modification_conflict",
                    bit_depth=16,
                    sample_rate=44100,
                    size_bytes=50_000_000,
                    size_display="≈ 47.7 MB",
                    write_kind="none",
                ),
            ],
        )
        msg = preview_block_message(
            preview,
            Path("/tmp"),
            disk_usage=lambda _p: SimpleNamespace(free=1),
        )
        self.assertIsNotNone(msg)
        assert msg is not None
        self.assertIn("unresolved conflict", msg)
        self.assertIn("changed outside this app", msg)
        self.assertNotIn("free space", msg)


if __name__ == "__main__":
    unittest.main()

