#!/usr/bin/env python3
"""Damaged sources, pipe handling, naming and path fixes shipped in 2.0.1."""

from __future__ import annotations

import os
import shutil
import subprocess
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

import convert.plan
import converter_manifest
import ffmpeg_tools
from cdj_wav import pcm_extent
from cli_error import CliError
from convert.paths import (
    parse_duration_seconds,
    preferred_relative_dest,
    source_key,
    target_from_stream,
)
from convert.prepare import prepare
from convert_fixtures import XmlFixtureTests as XmlFixtureBase
from convert_fixtures import flac_probe, write_pcm_wav
from rekordbox_xml import decode_location
from xml_output import apply_xml, playlist_keys



def _is_truncated(path: Path) -> bool:
    extent = pcm_extent(path)
    return extent is not None and extent.is_truncated


_HAS_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


@unittest.skipUnless(_HAS_FFMPEG, "ffmpeg not installed")
class DamagedSourceTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.flac = self._noise("good.flac")

    def _noise(self, name: str, *, seed: int = 1, rate: int = 44100) -> Path:
        path = self.root / name
        self._ffmpeg(
            "-f", "lavfi", "-i", f"anoisesrc=d=6:a=0.3:r={rate}:seed={seed}",
            "-ac", "2", str(path),
        )
        return path

    def _ffmpeg(self, *args: str) -> None:
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", *args], check=True
        )

    def _convert(self, source: Path, output_format: str = "wav") -> Path:
        probe = ffmpeg_tools.run_ffprobe(source)
        dest = self.root / f"out.{output_format}"
        convert.plan.run_ffmpeg(
            source,
            dest,
            "pcm_s16le" if output_format == "wav" else "pcm_s16be",
            force=True,
            sample_rate=48000,
            bit_depth=16,
            output_format=output_format,
            expected_duration=parse_duration_seconds(probe),
        )
        return dest

    def _assert_rejected(self, source: Path, output_format: str = "wav") -> None:
        with self.assertRaises(CliError) as ctx:
            self._convert(source, output_format)
        self.assertIn("damaged", str(ctx.exception))
        self.assertFalse((self.root / f"out.{output_format}").exists())
        self.assertEqual(list(self.root.glob(".*tmp*")), [])

    def test_intact_source_converts(self) -> None:
        for fmt in ("wav", "aiff"):
            self.assertTrue(self._convert(self.flac, fmt).is_file())

    def test_truncated_flac_is_rejected(self) -> None:
        data = self.flac.read_bytes()
        cut = self.root / "cut.flac"
        cut.write_bytes(data[: len(data) // 2])
        for fmt in ("wav", "aiff"):
            self._assert_rejected(cut, fmt)

    def test_flac_with_flipped_bytes_is_rejected(self) -> None:
        """Both kinds of damage: checksum errors, and frames ffmpeg drops
        without one (a few ms at high sample rates)."""
        hi_res = self._noise("hires.flac", rate=96000)
        bad = self.root / "bad.flac"
        for source in (self.flac, hi_res):
            good = source.read_bytes()
            for i in range(12):
                data = bytearray(good)
                data[len(good) // 4 + i * 4999] ^= 0xFF
                bad.write_bytes(data)
                with self.subTest(source=source.name, i=i):
                    self._assert_rejected(bad)

    def test_truncated_flac_of_unknown_length_is_rejected(self) -> None:
        piped = self.root / "piped.flac"
        # Written through a pipe, so ffmpeg cannot go back and store the length.
        piped.write_bytes(
            subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-i", str(self.flac),
                 "-f", "flac", "pipe:1"],
                check=True,
                stdout=subprocess.PIPE,
            ).stdout
        )
        self.assertIsNone(parse_duration_seconds(ffmpeg_tools.run_ffprobe(piped)))
        self.assertTrue(self._convert(piped).is_file())
        (self.root / "out.wav").unlink()
        data = piped.read_bytes()
        piped.write_bytes(data[: len(data) // 2])
        self._assert_rejected(piped)

    def test_pcm_containers_missing_under_a_second_are_rejected(self) -> None:
        for name, extra in (("a.aiff", ()), ("a.wav", ("-rf64", "always"))):
            whole = self.root / name
            self._ffmpeg("-i", str(self.flac), *extra, str(whole))
            self.assertTrue(self._convert(whole).is_file())
            (self.root / "out.wav").unlink()
            whole.write_bytes(whole.read_bytes()[: -44100 * 2])
            with self.subTest(name=name):
                self._assert_rejected(whole)

    def test_slightly_overstated_wav_size_converts(self) -> None:
        path = self.root / "over.wav"
        write_pcm_wav(path, frames=44100)
        data = bytearray(path.read_bytes())
        size = int.from_bytes(data[40:44], "little")
        for extra in (1, 8, 44):
            data[40:44] = (size + extra).to_bytes(4, "little")
            path.write_bytes(data)
            self.assertTrue(self._convert(path).is_file())

    def test_streamed_aiff_header_converts(self) -> None:
        path = self.root / "stream.aiff"
        self._ffmpeg("-i", str(self.flac), str(path))
        data = bytearray(path.read_bytes())
        comm, ssnd = data.index(b"COMM"), data.index(b"SSND")
        data[comm + 10 : comm + 14] = (0x7F000000 // 4).to_bytes(4, "big")
        data[ssnd + 4 : ssnd + 8] = (0x7F000008).to_bytes(4, "big")
        path.write_bytes(data)
        self.assertTrue(self._convert(path).is_file())

    def test_alac_with_longer_video_track_converts(self) -> None:
        path = self.root / "video.m4a"
        self._ffmpeg(
            "-i", str(self.flac), "-f", "lavfi", "-i", "color=s=64x64:d=10:r=5",
            "-c:a", "alac", "-c:v", "mpeg4", "-f", "mp4", str(path),
        )
        self.assertTrue(self._convert(path).is_file())

    def test_flac_with_trailing_id3v1_tag_still_converts(self) -> None:
        """ffmpeg logs a decode error for the tag, but no audio is lost."""
        tagged = self.root / "tagged.flac"
        tagged.write_bytes(self.flac.read_bytes() + b"TAG" + b"a" * 125)
        self.assertTrue(self._convert(tagged).is_file())

    def test_truncated_wav_is_rejected(self) -> None:
        whole = self.root / "whole.wav"
        write_pcm_wav(whole, frames=44100)
        cut = self.root / "cut.wav"
        cut.write_bytes(whole.read_bytes()[:90000])
        self.assertFalse(_is_truncated(whole))
        self._assert_rejected(cut)


class WaitProcTests(unittest.TestCase):
    def test_wait_proc_drains_heavy_stderr(self) -> None:
        """More stderr than a pipe holds must not block until the timeout."""
        proc = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stderr.write('x' * 1_000_000)"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        _out, err = ffmpeg_tools.wait_proc(
            proc, cancel_event=None, timeout_s=20, cancel_message="cancelled"
        )
        self.assertEqual(len(err), 1_000_000)


class FfmpegStdinTests(unittest.TestCase):
    def test_no_ffmpeg_process_can_read_the_terminal(self) -> None:
        """A stray "q" on an inherited stdin ends ffmpeg early with exit 0."""
        import cdj_aiff
        from convert import encode

        seen: list[object] = []

        def record(_cmd, *_args, **kwargs):
            seen.append(kwargs.get("stdin"))
            raise FileNotFoundError

        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "a.flac"
            src.write_bytes(b"fLaC")
            with patch.object(ffmpeg_tools, "tool_path", return_value="/bin/x"), (
                patch.object(ffmpeg_tools, "ffmpeg_supports_soxr", return_value=False)
            ):
                for module, call in (
                    (ffmpeg_tools, lambda: ffmpeg_tools.run_ffprobe(src)),
                    (cdj_aiff, lambda: cdj_aiff.extract_cover_jpeg(src)),
                    (
                        encode,
                        lambda: encode.run_ffmpeg(
                            src, Path(tmp) / "o.wav", "pcm_s16le", True
                        ),
                    ),
                ):
                    with patch.object(module.subprocess, "Popen", side_effect=record):
                        try:
                            call()
                        except CliError:
                            pass
        self.assertEqual(seen, [subprocess.DEVNULL] * 3)


class NamingAndPathTests(unittest.TestCase):
    def test_streamed_wav_header_is_not_truncation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "stream.wav"
            write_pcm_wav(path)
            data = bytearray(path.read_bytes())
            data[40:44] = b"\xff\xff\xff\xff"
            path.write_bytes(data)
            self.assertFalse(_is_truncated(path))

    def test_float_sources_count_as_24_bit(self) -> None:
        for fmt in ("flt", "fltp", "dbl", "dblp"):
            stream = {
                "codec_name": "pcm_f32le",
                "sample_fmt": fmt,
                "sample_rate": "48000",
                "bits_per_raw_sample": "N/A",
            }
            self.assertEqual(target_from_stream(stream), (24, 48000))
            self.assertEqual(target_from_stream(stream, max_bit_depth=16), (16, 48000))

    def test_long_names_are_capped_on_a_character_boundary(self) -> None:
        track = ET.Element("TRACK", {"Artist": "Ж" * 100, "Name": "曲" * 100})
        name = preferred_relative_dest(track, output_format="aiff").split("/", 1)[1]
        self.assertTrue(name.endswith(".aiff"))
        self.assertLessEqual(len(f"{name[:-5]} (9999).aiff~".encode("utf-8")), 255)
        short = ET.Element("TRACK", {"Artist": "A", "Name": "B"})
        self.assertEqual(preferred_relative_dest(short), "WAV/A - B.wav")

    def _reserve(self, manifest, wav_dir: Path) -> str:
        return converter_manifest.reserve_relative_dest(
            manifest,
            source_key="/m/a.flac",
            output_format="wav",
            preferred="WAV/short.wav",
            wav_dir=wav_dir,
        )

    def test_long_reservation_that_was_never_written_is_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            manifest = converter_manifest.empty_manifest()
            manifest.set_dest("/m/a.flac", "wav", f"WAV/{'a' * 300}.wav")
            self.assertEqual(self._reserve(manifest, Path(tmp)), "WAV/short.wav")
            self.assertEqual(manifest.get_dest("/m/a.flac", "wav"), "WAV/short.wav")

    def test_long_dest_written_by_an_older_version_is_kept(self) -> None:
        """APFS takes 255 characters, so 2.0.0 could write names over 255 bytes."""
        dest = f"WAV/{'Ж' * 200}.wav"
        with tempfile.TemporaryDirectory() as tmp:
            manifest = converter_manifest.empty_manifest()
            manifest.set_dest("/m/a.flac", "wav", dest)
            with patch.object(
                converter_manifest.os.path, "exists", return_value=True
            ):
                self.assertEqual(self._reserve(manifest, Path(tmp)), dest)
            manifest.tracks["/m/a.flac"]["wav"]["state"] = "complete"
            self.assertEqual(self._reserve(manifest, Path(tmp)), dest)

    def test_relative_output_folder_can_be_created(self) -> None:
        before = os.getcwd()
        with tempfile.TemporaryDirectory() as tmp:
            os.chdir(tmp)
            try:
                self.assertTrue(
                    converter_manifest._parent_writable_for_create(Path("output"))
                )
            finally:
                os.chdir(before)

    def test_decode_location_windows_paths(self) -> None:
        drive = "file://localhost/C:/Music/a%20b.flac"
        unc = "file://nas/share/a.flac"
        self.assertEqual(decode_location(drive, windows=True), Path("C:/Music/a b.flac"))
        self.assertEqual(
            decode_location(drive, windows=False), Path("/C:/Music/a b.flac")
        )
        self.assertEqual(decode_location(unc, windows=True), Path("//nas/share/a.flac"))
        self.assertIsNone(decode_location(unc, windows=False))


class RetainedPlaylistEntryTests(XmlFixtureBase):
    def _prepare(self):
        with patch.object(
            ffmpeg_tools, "run_ffprobe", side_effect=lambda *_a, **_k: flac_probe()
        ):
            plan, errors = prepare(
                self.xml_path,
                "Untitled Intelligent List",
                self.wav_dir,
                self.output,
                manifest=self.manifest,
            )
        self.assertEqual(errors, [])
        return plan

    def test_missing_source_keeps_converted_playlist_entry(self) -> None:
        """Given a converted playlist: When one source goes missing on a rerun:
        Then its entry keeps its place, unless the converted file is gone too."""
        self.manifest = converter_manifest.empty_manifest()
        plan = self._prepare()
        for item in plan.unique:
            item.dest_path.parent.mkdir(parents=True, exist_ok=True)
            write_pcm_wav(item.dest_path)
        success = {(source_key(i.source_path), "wav") for i in plan.unique}
        apply_xml(plan, success)
        output_root = plan.output_root

        def rerun_keys(*, run: bool = True) -> list[str]:
            if run:
                again = self._prepare()
                again.output_root = output_root
                apply_xml(again, success)
            return playlist_keys(
                output_root.find(".//NODE[@Name='Untitled Intelligent List [WAV]']")
            )

        full = rerun_keys(run=False)
        self.assertEqual(len(full), 3)

        self.b.unlink()
        self.assertEqual(rerun_keys(), full)

        # Same when the import XML was deleted and is rebuilt from scratch.
        again = self._prepare()
        with patch(
            "xml_output.probe_dest_tech", return_value=("1", "1411", "44100")
        ):
            apply_xml(again, success)
        rebuilt = again.output_root.find(
            ".//NODE[@Name='Untitled Intelligent List [WAV]']"
        )
        tracks = {
            t.get("TrackID"): t.get("Location")
            for t in again.output_root.findall("COLLECTION/TRACK")
        }
        self.assertEqual(
            [tracks[key] for key in playlist_keys(rebuilt)],
            [item.dest_location for item in plan.tracks],
        )

        plan.tracks[1].dest_path.unlink()
        self.assertEqual(rerun_keys(), [full[0], full[2]])


if __name__ == "__main__":
    unittest.main()
