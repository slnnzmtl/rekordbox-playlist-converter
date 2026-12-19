#!/usr/bin/env python3
from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import struct
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

_SRC = Path(__file__).resolve().parents[1]
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from cli_error import CliError
from convert.paths import format_dir_name, format_media_dir, preferred_relative_dest, source_key
from convert.format_policy import classify_source
import convert.plan
from convert import encode
import cdj_aiff
import xml_output
import ffmpeg_tools
from convert.freshness import bind_complete_assignment
from convert.models import Plan, PlannedTrack
import converter_manifest
from convert.prepare import prepare
from convert.write import convert_unique
from rekordbox_xml import encode_location
from xml_output import apply_xml, clone_track, probe_dest_tech

# IEEE 80-bit extended floats for common rates (big-endian).
RATE_44100 = bytes.fromhex("400eac44000000000000")
RATE_48000 = bytes.fromhex("400ebb80000000000000")
RATE_22050 = bytes.fromhex("400dac44000000000000")
RATE_96000 = bytes.fromhex("400fbb80000000000000")


def _pack_extended_rate(rate_bytes: bytes) -> bytes:
    assert len(rate_bytes) == 10
    return rate_bytes


def write_pcm_aiff(
    path: Path,
    *,
    sample_rate_bytes: bytes = RATE_44100,
    channels: int = 2,
    bits: int = 16,
    frames: int = 8,
    form_type: bytes = b"AIFF",
    extra_chunks: list[tuple[bytes, bytes]] | None = None,
    include_id3: bytes | None = None,
    ssnd_offset: int = 0,
    ssnd_block_size: int = 0,
    comm_size_override: int | None = None,
    num_sample_frames: int | None = None,
) -> None:
    """Write a minimal uncompressed AIFF (or AIFC) for header tests."""
    sample_frames = frames if num_sample_frames is None else num_sample_frames
    pcm = b"\x00" * (frames * channels * (bits // 8))
    comm_payload = struct.pack(">hIh", channels, sample_frames, bits) + _pack_extended_rate(
        sample_rate_bytes
    )
    if form_type == b"AIFC":
        # Compression type + name (empty pstring)
        comm_payload += b"NONE" + b"\x00"
    chunks: list[tuple[bytes, bytes]] = []
    if form_type == b"AIFC":
        chunks.append((b"FVER", struct.pack(">I", 0xA2805140)))
    if extra_chunks:
        for cid, payload in extra_chunks:
            if cid == b"COMM":
                continue
            chunks.append((cid, payload))
    comm_size = len(comm_payload) if comm_size_override is None else comm_size_override
    chunks.append((b"COMM", comm_payload if comm_size_override is None else comm_payload[:comm_size].ljust(comm_size, b"\x00")))
    ssnd_payload = (
        struct.pack(">II", ssnd_offset, ssnd_block_size)
        + (b"\x00" * ssnd_offset)
        + pcm
    )
    chunks.append((b"SSND", ssnd_payload))
    if include_id3 is not None:
        chunks.append((b"ID3 ", include_id3))
    body = b""
    for cid, payload in chunks:
        body += cid + struct.pack(">I", len(payload)) + payload
        if len(payload) % 2:
            body += b"\x00"
    form = form_type + body
    path.write_bytes(b"FORM" + struct.pack(">I", len(form)) + form)


class CdjSafeAiffTests(unittest.TestCase):
    def test_ssnd_pcm_bytes_skips_offset_padding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "offset.aiff"
            frames = 4
            channels = 2
            bits = 16
            pcm = bytes(range(frames * channels * (bits // 8)))
            pad = b"PAD!"
            # Build by hand so pad bytes are distinct from PCM.
            comm = struct.pack(">hIh", channels, frames, bits) + RATE_44100
            ssnd = struct.pack(">II", len(pad), 0) + pad + pcm
            body = b"COMM" + struct.pack(">I", len(comm)) + comm
            body += b"SSND" + struct.pack(">I", len(ssnd)) + ssnd
            form = b"AIFF" + body
            path.write_bytes(b"FORM" + struct.pack(">I", len(form)) + form)
            self.assertEqual(cdj_aiff.ssnd_pcm_bytes(path), pcm)

    def test_parse_rejects_ssnd_shorter_than_frames_after_offset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "short.aiff"
            # COMM claims 8 frames * 2ch * 2bytes = 32 PCM bytes, but after
            # a 16-byte offset only 16 bytes of sound data remain.
            channels, bits, frames = 2, 16, 8
            pad = b"\x00" * 16
            short_pcm = b"\x00" * 16
            comm = struct.pack(">hIh", channels, frames, bits) + RATE_44100
            ssnd = struct.pack(">II", 16, 0) + pad + short_pcm
            body = b"COMM" + struct.pack(">I", len(comm)) + comm
            body += b"SSND" + struct.pack(">I", len(ssnd)) + ssnd
            form = b"AIFF" + body
            path.write_bytes(b"FORM" + struct.pack(">I", len(form)) + form)
            with self.assertRaises(CliError) as ctx:
                cdj_aiff.parse_aiff_audio(path)
            self.assertIn("SSND payload shorter", str(ctx.exception))

    def test_safe_16_44100_and_24_48000_stereo(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            a16 = root / "a16.aiff"
            write_pcm_aiff(a16, sample_rate_bytes=RATE_44100, bits=16)
            self.assertTrue(cdj_aiff.is_cdj_safe_aiff(a16, bit_depth=16, sample_rate=44100))
            a24 = root / "a24.aiff"
            write_pcm_aiff(a24, sample_rate_bytes=RATE_48000, bits=24)
            self.assertTrue(
                cdj_aiff.is_cdj_safe_aiff(a24, bit_depth=24, sample_rate=48000)
            )
            a16_48 = root / "a16_48.aiff"
            write_pcm_aiff(a16_48, sample_rate_bytes=RATE_48000, bits=16)
            self.assertTrue(
                cdj_aiff.is_cdj_safe_aiff(a16_48, bit_depth=16, sample_rate=48000)
            )
            a24_44 = root / "a24_44.aiff"
            write_pcm_aiff(a24_44, sample_rate_bytes=RATE_44100, bits=24)
            self.assertTrue(
                cdj_aiff.is_cdj_safe_aiff(a24_44, bit_depth=24, sample_rate=44100)
            )

    def test_name_chunk_still_audio_safe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "named.aiff"
            write_pcm_aiff(path, extra_chunks=[(b"NAME", b"t\x00")])
            self.assertTrue(cdj_aiff.is_cdj_safe_aiff(path, bit_depth=16, sample_rate=44100))

    def test_rejects_aifc_wrong_rate_depth_and_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases: list[tuple[str, dict]] = [
                ("aifc.aiff", dict(form_type=b"AIFC")),
                ("rate22.aiff", dict(sample_rate_bytes=RATE_22050)),
                ("rate96.aiff", dict(sample_rate_bytes=RATE_96000)),
                ("bits32.aiff", dict(bits=32)),
                ("mono.aiff", dict(channels=1)),
            ]
            for name, kwargs in cases:
                path = root / name
                write_pcm_aiff(path, **kwargs)
                self.assertFalse(cdj_aiff.is_cdj_safe_aiff(path), msg=name)
            self.assertFalse(cdj_aiff.is_cdj_safe_aiff(Path("/no/such/file.aiff")))


class DestNameAndClassifyAiffTests(unittest.TestCase):
    def test_preferred_relative_dest_from_track_metadata(self) -> None:
        """Given Artist/Album/Name on a TRACK: When preferred_relative_dest
        runs: Then the relative path is FORMAT/Artist - Name.ext (Album ignored)."""
        el = ET.Element(
            "TRACK",
            {
                "Name": "Bestial",
                "Artist": "ABSL",
                "Album": "It's just a bad dream",
            },
        )
        self.assertEqual(
            preferred_relative_dest(el),
            "WAV/ABSL - Bestial.wav",
        )
        self.assertEqual(
            preferred_relative_dest(el, output_format="wav"),
            "WAV/ABSL - Bestial.wav",
        )
        self.assertEqual(
            preferred_relative_dest(el, output_format="aiff"),
            "AIFF/ABSL - Bestial.aiff",
        )

    def test_preferred_relative_dest_fallbacks(self) -> None:
        """Given empty/whitespace Artist or Name: When preferred_relative_dest
        runs: Then Unknown Artist or stem_fallback is used (Album ignored)."""
        el = ET.Element(
            "TRACK",
            {"Name": "  ", "Artist": "", "Album": "\t"},
        )
        self.assertEqual(
            preferred_relative_dest(el, stem_fallback="07 - Bestial"),
            "WAV/Unknown Artist - 07 - Bestial.wav",
        )
        el_dot = ET.Element(
            "TRACK",
            {"Name": "Track", "Artist": ".", "Album": ".."},
        )
        self.assertEqual(
            preferred_relative_dest(el_dot),
            "WAV/Unknown Artist - Track.wav",
        )

    def test_preferred_relative_dest_sanitizes_components(self) -> None:
        """Given path separators and reserved filename chars: When preferred_relative_dest
        runs: Then Artist and Name are sanitized (Album excluded from path)."""
        el = ET.Element(
            "TRACK",
            {
                "Name": "A:B*C?",
                "Artist": "X/Y\\Z",
                "Album": 'Foo<>|"Bar"',
            },
        )
        self.assertEqual(
            preferred_relative_dest(el),
            "WAV/X_Y_Z - A_B_C_.wav",
        )

    def test_format_dir_name_and_media_dir(self) -> None:
        """Given wav/aiff/other: When format_dir_name / format_media_dir run:
        Then WAV/AIFF dirs or CliError for unsupported formats."""
        self.assertEqual(format_dir_name("wav"), "WAV")
        self.assertEqual(format_dir_name("aiff"), "AIFF")
        with self.assertRaises(CliError):
            format_dir_name("flac")
        root = Path("/tmp/out")
        self.assertEqual(format_media_dir(root, "wav"), root / "WAV")
        self.assertEqual(format_media_dir(root, "aiff"), root / "AIFF")

    def test_classify_aiff_passthrough_and_transcode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            safe = root / "safe.aiff"
            write_pcm_aiff(safe, extra_chunks=[(b"NAME", b"x\x00")])
            flac = root / "t.flac"
            flac.write_bytes(b"fLaC")
            wav = root / "safe.wav"
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            from test_cdj_safe_wav import write_pcm_wav

            write_pcm_wav(wav)

            codec, is_copy, bits, rate = classify_source(
                safe,
                {"codec_name": "pcm_s16be", "sample_fmt": "s16"},
                output_format="aiff",
            )
            self.assertTrue(is_copy)
            self.assertEqual(codec, "copy")
            self.assertEqual((bits, rate), (16, 44100))

            codec, is_copy, bits, rate = classify_source(
                flac,
                {
                    "codec_name": "flac",
                    "sample_fmt": "s16",
                    "bits_per_raw_sample": "16",
                    "sample_rate": "44100",
                    "channels": "2",
                },
                output_format="aiff",
            )
            self.assertFalse(is_copy)
            self.assertEqual(codec, "pcm_s16be")

            # CDJ-safe WAV must not be copied when outputting AIFF.
            codec, is_copy, bits, rate = classify_source(
                wav,
                {"codec_name": "pcm_s16le", "sample_fmt": "s16"},
                output_format="aiff",
            )
            self.assertFalse(is_copy)
            self.assertEqual(codec, "pcm_s16be")

            # WAV output still copies only CDJ-safe WAV.
            codec, is_copy, bits, rate = classify_source(
                wav, {"codec_name": "pcm_s16le", "sample_fmt": "s16"}
            )
            self.assertTrue(is_copy)


class InPlaceAiffTests(unittest.TestCase):
    def test_prepare_refuses_in_place_safe_aiff_with_mismatched_title(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_dir = root / "out"
            # Dest is AIFF/Artist - Name.aiff — put the source at that path.
            src = wav_dir / "AIFF" / "A - Expected Title.aiff"
            src.parent.mkdir(parents=True)
            write_pcm_aiff(src)
            playlist = "Set"
            xml_path = root / "c.xml"
            xml_path.write_text(
                f"""\
<?xml version="1.0" encoding="UTF-8"?>
<DJ_PLAYLISTS Version="1.0.0">
  <PRODUCT Name="rekordbox" Version="6.8.5" Company="AlphaTheta"/>
  <COLLECTION Entries="1">
    <TRACK TrackID="1" Name="Expected Title" Artist="A"
           Location="{encode_location(src)}" Kind="AIFF File"/>
  </COLLECTION>
  <PLAYLISTS>
    <NODE Type="0" Name="ROOT" Count="1">
      <NODE Name="{playlist}" Type="1" KeyType="0" Entries="1">
        <TRACK Key="1"/>
      </NODE>
    </NODE>
  </PLAYLISTS>
</DJ_PLAYLISTS>
""",
                encoding="utf-8",
            )
            with mock.patch.object(ffmpeg_tools, "require_tools", return_value=[]):
                _, errors = prepare(
                    xml_path,
                    playlist,
                    wav_dir,
                    root / "import.xml",
                    output_format="aiff",
                )
            self.assertTrue(
                any("refusing to convert in place" in e for e in errors),
                errors,
            )


class Id3AndConvertAiffTests(unittest.TestCase):
    def test_canonical_aiff_output_parses_dest_once(self) -> None:
        """Given a canonical AIFF dest: When is_canonical_aiff_output runs:
        Then parse_aiff_audio is invoked once (no separate is_cdj_safe + ID3 walk)."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "out.aiff"
            write_pcm_aiff(dest)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            cdj_aiff.write_aiff_id3(
                dest, el, None, bit_depth=16, sample_rate=44100
            )
            real_parse = cdj_aiff.parse_aiff_audio
            calls = {"n": 0}

            def counting_parse(path: Path):
                calls["n"] += 1
                return real_parse(path)

            with mock.patch.object(
                cdj_aiff, "parse_aiff_audio", side_effect=counting_parse
            ):
                self.assertTrue(
                    cdj_aiff.is_canonical_aiff_output(
                        dest, el, None, bit_depth=16, sample_rate=44100
                    )
                )
            self.assertEqual(calls["n"], 1)

    def test_write_aiff_id3_rejects_invalid_sidecar_and_leaves_dest(self) -> None:
        """Given write_aiff_id3 builds a sidecar that fails canonical check:
        When it runs: Then dest is unchanged and the sidecar is deleted."""
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "out.aiff"
            write_pcm_aiff(dest)
            prior = dest.read_bytes()
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            sidecar = dest.with_name(dest.name + "~")
            with mock.patch.object(
                cdj_aiff, "is_canonical_aiff_output", return_value=False
            ):
                with self.assertRaises(CliError):
                    cdj_aiff.write_aiff_id3(dest, el, None)
            self.assertEqual(dest.read_bytes(), prior)
            self.assertFalse(sidecar.exists())

    def test_extract_id3_chunk_does_not_read_ssnd_payload(self) -> None:
        """Given a large AIFF with ID3: When _extract_id3_chunk runs: Then it
        does not load the whole file / SSND PCM via read_bytes."""
        from counting_open import patch_counting_open

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "large.aiff"
            # ~2 MiB SSND; ID3 is a small trailing chunk.
            id3 = cdj_aiff.build_id3v23_tag({"TIT2": "Song", "TPE1": "DJ"}, None)
            write_pcm_aiff(
                path,
                frames=512 * 1024,
                include_id3=id3,
            )
            self.assertGreater(path.stat().st_size, 1_000_000)

            bytes_read = {"n": 0}
            open_patch, read_bytes_patch = patch_counting_open(path, bytes_read)
            with open_patch, read_bytes_patch:
                tag = cdj_aiff._extract_id3_chunk(path)

            self.assertIsNotNone(tag)
            assert tag is not None
            text, cover = cdj_aiff._read_id3_frames(tag)
            self.assertEqual(text.get("TIT2"), "Song")
            self.assertIsNone(cover)
            # Headers + COMM + ID3 tag only; far below SSND size.
            self.assertLess(bytes_read["n"], 8_192)

    def test_id3_utf16_ukrainian_title_and_canonical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src.aiff"
            write_pcm_aiff(src)
            dest = root / "out.aiff"
            el = ET.Element(
                "TRACK",
                {
                    "Name": "Пісня",
                    "Artist": "Артист",
                    "Album": "Альбом",
                },
            )
            shutil_copy = __import__("shutil").copy2
            shutil_copy(src, dest)
            cdj_aiff.write_aiff_id3(
                dest, el, None, bit_depth=16, sample_rate=44100
            )
            self.assertTrue(
                cdj_aiff.is_cdj_safe_aiff(dest, bit_depth=16, sample_rate=44100)
            )
            self.assertTrue(
                cdj_aiff.is_canonical_aiff_output(
                    dest, el, None, bit_depth=16, sample_rate=44100
                )
            )
            tag = cdj_aiff._extract_id3_chunk(dest)
            assert tag is not None
            text, cover = cdj_aiff._read_id3_frames(tag)
            self.assertEqual(text.get("TIT2"), "Пісня")
            self.assertEqual(text.get("TPE1"), "Артист")
            self.assertIsNone(cover)
            # version byte 3
            self.assertEqual(tag[3], 3)

    def test_passthrough_preserves_ssnd_and_skips_when_canonical(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "safe.aiff"
            write_pcm_aiff(src, extra_chunks=[(b"NAME", b"x\x00")])
            before = cdj_aiff.ssnd_pcm_bytes(src)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            dest = root / "out.aiff"
            convert.plan.write_aiff_output(
                src, dest, el, passthrough=True, codec=None,
                bit_depth=16, sample_rate=44100,
            )
            self.assertEqual(cdj_aiff.ssnd_pcm_bytes(dest), before)
            self.assertTrue(
                cdj_aiff.is_canonical_aiff_output(
                    dest, el, None, bit_depth=16, sample_rate=44100
                )
            )
            plan_item = PlannedTrack(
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
                output_format="aiff",
            )
            plan = Plan(
                playlist_name="P",
                wav_playlist_name="P [AIFF]",
                library_dir=root,
                media_dir=root,
                output=root / "o.xml",
                tracks=[plan_item],
                unique=[plan_item],
                source_root=ET.Element("DJ_PLAYLISTS"),
                output_root=ET.Element("DJ_PLAYLISTS"),
                output_existed=False,
                output_format="aiff",
            )
            plan.manifest = converter_manifest.empty_manifest()
            bind_complete_assignment(plan.manifest, plan_item, "AIFF/out.aiff")
            stats = convert_unique(plan, force=False)
            self.assertEqual(stats.skipped, 1)

    def test_update_metadata_rewrites_id3_without_changing_ssnd(self) -> None:
        """Given a complete AIFF dest and metadata-only change: When convert:
        Then ID3 title updates, SSND PCM is unchanged, and ffmpeg is not called."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "a.flac"
            src.write_bytes(b"fLaC")
            dest = root / "AIFF" / "out.aiff"
            dest.parent.mkdir()
            write_pcm_aiff(dest)
            old_el = ET.Element("TRACK", {"Name": "Old", "Artist": "DJ"})
            cdj_aiff.write_aiff_id3(dest, old_el, None, bit_depth=16, sample_rate=44100)
            before_ssnd = cdj_aiff.ssnd_pcm_bytes(dest)
            el = ET.Element("TRACK", {"Name": "Old", "Artist": "DJ"})
            item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=dest,
                dest_location=encode_location(dest),
                dest_name=dest.name,
                codec="pcm_s16be",
                passthrough=False,
                noop=False,
                bit_depth=16,
                sample_rate=44100,
                output_format="aiff",
            )
            plan = Plan(
                playlist_name="P",
                wav_playlist_name="P [AIFF]",
                library_dir=root,
                media_dir=dest.parent,
                output=root / "o.xml",
                tracks=[item],
                unique=[item],
                source_root=ET.Element("DJ_PLAYLISTS"),
                output_root=ET.Element("DJ_PLAYLISTS"),
                output_existed=False,
                output_format="aiff",
                manifest=converter_manifest.empty_manifest(),
            )
            bind_complete_assignment(plan.manifest, item, "AIFF/out.aiff")
            el.set("Name", "New")
            encoded: list[Path] = []

            def fake_ffmpeg(
                source: Path, dest_path: Path, codec: str, force: bool, **_kwargs
            ) -> None:
                encoded.append(dest_path)
                dest_path.write_bytes(b"NOT-AIFF")

            with mock.patch.object(convert.plan, "run_ffmpeg", side_effect=fake_ffmpeg):
                stats = convert_unique(plan, force=False)
            self.assertEqual(encoded, [])
            self.assertEqual(stats.converted, 0)
            self.assertEqual(cdj_aiff.ssnd_pcm_bytes(dest), before_ssnd)
            tag = cdj_aiff._extract_id3_chunk(dest)
            assert tag is not None
            text, _cover = cdj_aiff._read_id3_frames(tag)
            self.assertEqual(text.get("TIT2"), "New")

    def test_update_metadata_failed_validation_leaves_dest(self) -> None:
        """Given update_metadata sidecar fails canonical check: When convert:
        Then dest ID3 and PCM stay unchanged, ffmpeg is not called, and an
        error is recorded."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "a.flac"
            src.write_bytes(b"fLaC")
            dest = root / "AIFF" / "out.aiff"
            dest.parent.mkdir()
            write_pcm_aiff(dest)
            old_el = ET.Element("TRACK", {"Name": "Old", "Artist": "DJ"})
            cdj_aiff.write_aiff_id3(dest, old_el, None, bit_depth=16, sample_rate=44100)
            prior = dest.read_bytes()
            el = ET.Element("TRACK", {"Name": "Old", "Artist": "DJ"})
            item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=dest,
                dest_location=encode_location(dest),
                dest_name=dest.name,
                codec="pcm_s16be",
                passthrough=False,
                noop=False,
                bit_depth=16,
                sample_rate=44100,
                output_format="aiff",
            )
            plan = Plan(
                playlist_name="P",
                wav_playlist_name="P [AIFF]",
                library_dir=root,
                media_dir=dest.parent,
                output=root / "o.xml",
                tracks=[item],
                unique=[item],
                source_root=ET.Element("DJ_PLAYLISTS"),
                output_root=ET.Element("DJ_PLAYLISTS"),
                output_existed=False,
                output_format="aiff",
                manifest=converter_manifest.empty_manifest(),
            )
            bind_complete_assignment(plan.manifest, item, "AIFF/out.aiff")
            el.set("Name", "New")
            encoded: list[Path] = []

            def fake_ffmpeg(
                source: Path, dest_path: Path, codec: str, force: bool, **_kwargs
            ) -> None:
                encoded.append(dest_path)
                dest_path.write_bytes(b"NOT-AIFF")

            with mock.patch.object(
                convert.plan, "run_ffmpeg", side_effect=fake_ffmpeg
            ), mock.patch.object(
                cdj_aiff, "is_canonical_aiff_output", return_value=False
            ):
                stats = convert_unique(plan, force=False)
            self.assertEqual(encoded, [])
            self.assertEqual(dest.read_bytes(), prior)
            self.assertFalse(dest.with_name(dest.name + "~").exists())
            self.assertTrue(stats.errors)

    def test_rewrite_container_keeps_aiff_ssnd_without_ffmpeg(self) -> None:
        """Given a complete AIFF dest whose recipe revision differs: When convert:
        Then SSND PCM is unchanged, extra chunks are dropped, and ffmpeg is not
        called."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "a.flac"
            src.write_bytes(b"fLaC")
            dest = root / "AIFF" / "out.aiff"
            dest.parent.mkdir()
            write_pcm_aiff(dest, extra_chunks=[(b"NAME", b"x\x00")])
            before_ssnd = cdj_aiff.ssnd_pcm_bytes(dest)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=dest,
                dest_location=encode_location(dest),
                dest_name=dest.name,
                codec="pcm_s16be",
                passthrough=False,
                noop=False,
                bit_depth=16,
                sample_rate=44100,
                output_format="aiff",
            )
            plan = Plan(
                playlist_name="P",
                wav_playlist_name="P [AIFF]",
                library_dir=root,
                media_dir=dest.parent,
                output=root / "o.xml",
                tracks=[item],
                unique=[item],
                source_root=ET.Element("DJ_PLAYLISTS"),
                output_root=ET.Element("DJ_PLAYLISTS"),
                output_existed=False,
                output_format="aiff",
                manifest=converter_manifest.empty_manifest(),
            )
            bind_complete_assignment(plan.manifest, item, "AIFF/out.aiff")
            plan.manifest.tracks[source_key(src)]["aiff"]["recipe"]["revision"] = 2
            encoded: list[Path] = []

            def fake_ffmpeg(
                source: Path, dest_path: Path, codec: str, force: bool, **_kwargs
            ) -> None:
                encoded.append(dest_path)
                dest_path.write_bytes(b"NOT-AIFF")

            with mock.patch.object(convert.plan, "run_ffmpeg", side_effect=fake_ffmpeg):
                stats = convert_unique(plan, force=False)
            self.assertEqual(encoded, [])
            self.assertEqual(stats.errors, [])
            self.assertEqual(cdj_aiff.ssnd_pcm_bytes(dest), before_ssnd)
            info = cdj_aiff.parse_aiff_audio(dest)
            self.assertEqual(set(info.chunk_ids), {"COMM", "SSND", "ID3 "})

    def test_convert_unique_extracts_cover_once_per_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "safe.aiff"
            write_pcm_aiff(src)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            dest = root / "out.aiff"
            plan_item = PlannedTrack(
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
                output_format="aiff",
            )
            plan = Plan(
                playlist_name="P",
                wav_playlist_name="P [AIFF]",
                library_dir=root,
                media_dir=root,
                output=root / "o.xml",
                tracks=[plan_item],
                unique=[plan_item],
                source_root=ET.Element("DJ_PLAYLISTS"),
                output_root=ET.Element("DJ_PLAYLISTS"),
                output_existed=False,
                output_format="aiff",
            )
            with mock.patch.object(
                convert.plan, "extract_cover_jpeg", return_value=None
            ) as cover:
                stats = convert_unique(plan, force=False)
            self.assertEqual(stats.copied, 1)
            self.assertEqual(stats.recreated, 0)
            self.assertEqual(cover.call_count, 1)
            cover.assert_called_with(src, cancel_event=mock.ANY)
            self.assertIsInstance(
                cover.call_args.kwargs["cancel_event"], threading.Event
            )

    def test_aiff_24_48_dest_does_not_skip_when_effective_is_16_44100(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src.aiff"
            write_pcm_aiff(src, sample_rate_bytes=RATE_44100, bits=16)
            dest = root / "out.aiff"
            write_pcm_aiff(dest, sample_rate_bytes=RATE_48000, bits=24)
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            cdj_aiff.write_aiff_id3(dest, el, None)
            self.assertTrue(
                cdj_aiff.is_canonical_aiff_output(
                    dest, el, None, bit_depth=24, sample_rate=48000
                )
            )
            self.assertFalse(
                cdj_aiff.is_canonical_aiff_output(
                    dest, el, None, bit_depth=16, sample_rate=44100
                )
            )
            plan_item = PlannedTrack(
                source_el=el,
                source_path=src,
                dest_path=dest,
                dest_location=encode_location(dest),
                dest_name=dest.name,
                codec="pcm_s16be",
                passthrough=False,
                noop=False,
                bit_depth=16,
                sample_rate=44100,
                output_format="aiff",
            )
            plan = Plan(
                playlist_name="P",
                wav_playlist_name="P [AIFF]",
                library_dir=root,
                media_dir=root,
                output=root / "o.xml",
                tracks=[plan_item],
                unique=[plan_item],
                source_root=ET.Element("DJ_PLAYLISTS"),
                output_root=ET.Element("DJ_PLAYLISTS"),
                output_existed=False,
                output_format="aiff",
            )
            wrote: list[Path] = []

            def fake_write(*_a, **_k):
                wrote.append(dest)

            with mock.patch.object(convert.plan, "write_aiff_output", side_effect=fake_write):
                stats = convert_unique(plan, force=False)
            self.assertEqual(stats.skipped, 0)
            self.assertEqual(stats.converted, 1)
            self.assertEqual(wrote, [dest])

    def test_classify_aiff_default_ceiling_is_24_48000(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "hi.aiff"
            write_pcm_aiff(src, sample_rate_bytes=RATE_48000, bits=24)
            codec, is_copy, bits, rate = classify_source(
                src,
                {
                    "codec_name": "pcm_s24be",
                    "sample_fmt": "s24",
                    "bits_per_raw_sample": "24",
                    "sample_rate": "48000",
                    "channels": "2",
                },
                output_format="aiff",
            )
            self.assertTrue(is_copy)
            self.assertEqual(codec, "copy")
            self.assertEqual((bits, rate), (24, 48000))

            low = root / "lo.aiff"
            write_pcm_aiff(low, sample_rate_bytes=RATE_44100, bits=16)
            codec, is_copy, bits, rate = classify_source(
                low,
                {
                    "codec_name": "pcm_s16be",
                    "sample_fmt": "s16",
                    "bits_per_raw_sample": "16",
                    "sample_rate": "44100",
                    "channels": "2",
                },
                output_format="aiff",
            )
            self.assertTrue(is_copy)
            self.assertEqual((bits, rate), (16, 44100))

            codec, is_copy, bits, rate = classify_source(
                src,
                {
                    "codec_name": "pcm_s24be",
                    "sample_fmt": "s24",
                    "bits_per_raw_sample": "24",
                    "sample_rate": "48000",
                    "channels": "2",
                },
                output_format="aiff",
                max_bit_depth=16,
                max_sample_rate=44100,
            )
            self.assertFalse(is_copy)
            self.assertEqual(codec, "pcm_s16be")
            self.assertEqual((bits, rate), (16, 44100))

    def test_write_aiff_output_skips_renormalize_when_ffmpeg_already_safe(self) -> None:
        """After run_ffmpeg leaves CDJ-safe PCM, do not normalize again before ID3."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src.flac"
            dest = root / "out.aiff"
            src.write_bytes(b"flac")
            el = ET.Element("TRACK", {"Name": "Song", "Artist": "DJ"})
            normalize_calls: list[tuple[Path, Path]] = []
            real_norm = encode.normalize_aiff_audio_chunks

            def tracking_norm(source: Path, out: Path) -> None:
                normalize_calls.append((source, out))
                real_norm(source, out)

            def fake_ffmpeg(
                source: Path,
                out: Path,
                codec: str,
                force: bool,
                **_kwargs: object,
            ) -> None:
                write_pcm_aiff(out, bits=16, sample_rate_bytes=RATE_44100)

            with mock.patch.object(
                encode, "run_ffmpeg", side_effect=fake_ffmpeg
            ), mock.patch.object(
                encode, "extract_cover_jpeg", return_value=None
            ), mock.patch.object(
                encode, "normalize_aiff_audio_chunks", side_effect=tracking_norm
            ):
                convert.plan.write_aiff_output(
                    src,
                    dest,
                    el,
                    passthrough=False,
                    codec="pcm_s16be",
                    bit_depth=16,
                    sample_rate=44100,
                )
            self.assertEqual(normalize_calls, [])
            self.assertTrue(
                cdj_aiff.is_canonical_aiff_output(
                    dest, el, None, bit_depth=16, sample_rate=44100
                )
            )

    def test_ffmpeg_16_44100_flac_stays_16_44100_aiff(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src.flac"
            dest = root / "out.aiff"
            proc = __import__("subprocess").run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=f=440:d=0.2",
                    "-ar",
                    "44100",
                    "-ac",
                    "2",
                    "-sample_fmt",
                    "s16",
                    str(src),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            el = ET.Element("TRACK", {"Name": "Tone", "Artist": "Test"})
            convert.plan.write_aiff_output(
                src, dest, el, passthrough=False, codec="pcm_s16be",
                bit_depth=16, sample_rate=44100,
            )
            info = cdj_aiff.parse_aiff_audio(dest)
            self.assertEqual(info.bits_per_sample, 16)
            self.assertEqual(info.sample_rate_bytes, RATE_44100)
            self.assertTrue(
                cdj_aiff.is_canonical_aiff_output(
                    dest, el, None, bit_depth=16, sample_rate=44100
                )
            )

    def test_ffmpeg_96k_24bit_flac_to_aiff_24_48000(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src.flac"
            dest = root / "out.aiff"
            proc = __import__("subprocess").run(
                [
                    "ffmpeg",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=f=440:d=0.2",
                    "-ar",
                    "96000",
                    "-ac",
                    "2",
                    "-sample_fmt",
                    "s32",
                    str(src),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            el = ET.Element("TRACK", {"Name": "HiRes", "Artist": "Test"})
            convert.plan.write_aiff_output(
                src,
                dest,
                el,
                passthrough=False,
                codec="pcm_s24be",
                bit_depth=24,
                sample_rate=48000,
            )
            info = cdj_aiff.parse_aiff_audio(dest)
            self.assertEqual(info.bits_per_sample, 24)
            self.assertEqual(info.sample_rate_bytes, RATE_48000)
            self.assertTrue(
                cdj_aiff.is_canonical_aiff_output(
                    dest, el, None, bit_depth=24, sample_rate=48000
                )
            )
            size, bitrate, sample_rate = probe_dest_tech(dest)
            self.assertEqual(sample_rate, "48000")
            clone = clone_track(
                el, "1", dest, encode_location(dest), output_format="aiff"
            )
            self.assertEqual(clone.get("Kind"), "AIFF File")
            self.assertEqual(clone.get("SampleRate"), "48000")


class ApplyXmlRefreshTests(unittest.TestCase):
    def test_apply_xml_refreshes_name_keeps_track_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "t.aiff"
            write_pcm_aiff(dest)
            cdj_aiff.write_aiff_id3(
                dest,
                ET.Element("TRACK", {"Name": "Old"}),
                None,
                bit_depth=16,
                sample_rate=44100,
            )
            source_old = ET.Element(
                "TRACK",
                {
                    "TrackID": "9",
                    "Name": "Old",
                    "Location": encode_location(dest),
                },
            )
            source_new = ET.Element(
                "TRACK",
                {
                    "TrackID": "9",
                    "Name": "New Title",
                    "Artist": "X",
                    "Location": encode_location(Path("/orig/t.flac")),
                },
            )
            output_root = ET.Element("DJ_PLAYLISTS", {"Version": "1.0.0"})
            collection = ET.SubElement(output_root, "COLLECTION", {"Entries": "1"})
            existing = clone_track(
                source_old,
                "42",
                dest,
                encode_location(dest),
                output_format="aiff",
            )
            collection.append(existing)
            item = PlannedTrack(
                source_el=source_new,
                source_path=Path("/orig/t.flac"),
                dest_path=dest,
                dest_location=encode_location(dest),
                dest_name=dest.name,
                codec=None,
                passthrough=True,
                noop=False,
                output_format="aiff",
            )
            plan = Plan(
                playlist_name="P",
                wav_playlist_name="P [AIFF]",
                library_dir=root,
                media_dir=root,
                output=root / "import.xml",
                tracks=[item],
                unique=[item],
                source_root=ET.Element("DJ_PLAYLISTS"),
                output_root=output_root,
                output_existed=True,
                output_format="aiff",
            )
            with mock.patch.object(xml_output, "probe_dest_tech", return_value=("1", "1411", "44100")):
                success = {(source_key(item.source_path), "aiff")}
                apply_xml(plan, success)
            tracks = output_root.findall("COLLECTION/TRACK")
            self.assertEqual(len(tracks), 1)
            self.assertEqual(tracks[0].get("TrackID"), "42")
            self.assertEqual(tracks[0].get("Name"), "New Title")
            self.assertEqual(tracks[0].get("Artist"), "X")
            self.assertEqual(tracks[0].get("Kind"), "AIFF File")


if __name__ == "__main__":
    unittest.main()
