#!/usr/bin/env python3
"""Measure converted audio: resampling, dither, mono level and bit-exact copies."""

from __future__ import annotations

import isolated_home  # noqa: F401  (must come first)

import math
import subprocess
import sys
import unittest
import wave
from pathlib import Path

_TESTS = Path(__file__).resolve().parent
for _path in (_TESTS.parent, _TESTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

import convert.write as convert_write
from convert.prepare import prepare_batch
from rekordbox_xml import encode_location
from test_batch_resilience import _HAS_FFMPEG, LibraryCase


def _samples(path: Path) -> list[tuple[int, int]]:
    """(left, right) as 24-bit integers, whatever the file's own depth."""
    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-f", "s32le", "-"],
        check=True, capture_output=True,
    ).stdout
    values = [v >> 8 for v in memoryview(raw).cast("i")]
    return list(zip(values[::2], values[1::2]))


def _level_db(samples: list[int], freq: int, rate: int) -> float:
    """dBFS of one tone, over the middle second with a Hann window."""
    start = (len(samples) - rate) // 2
    re = im = 0.0
    for n, value in enumerate(samples[start : start + rate]):
        angle = 2 * math.pi * n / rate
        weighted = value * (1 - math.cos(angle))
        re += weighted * math.cos(angle * freq)
        im += weighted * math.sin(angle * freq)
    return 20 * math.log10(max(2 * math.hypot(re, im) / rate / 2**23, 1e-12))


@unittest.skipUnless(_HAS_FFMPEG, "ffmpeg not available")
class AudioQualityTests(LibraryCase):
    def _source(
        self, expr: str, *, rate: int, bits: int, channels: int = 2, seconds: int = 2
    ) -> Path:
        path = self.root / "tone.flac"
        fmt = ["-sample_fmt", "s16" if bits == 16 else "s32"]
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i",
             "aevalsrc=" + "|".join([expr] * channels) + f":s={rate}:d={seconds}",
             *fmt, str(path)],
            check=True,
        )
        self.locations["Tone"] = encode_location(path)
        return path

    def _convert(self, *, bits: int, rate: int, fmt: str = "wav") -> Path:
        prepared, errors = prepare_batch(
            self._xml({"P": ["Tone"]}), [(None, "P")], self.library, self.output,
            output_format=fmt, max_bit_depth=bits, max_sample_rate=rate,
        )
        self.assertEqual(errors, [])
        stats = convert_write.execute_prepared(prepared)
        self.assertEqual((stats.converted, stats.errors), (1, []))
        return prepared.items[0].dest_path

    def test_tones_above_the_new_limit_do_not_fold_back(self) -> None:
        # 23.5 kHz cannot exist at 44.1 kHz; badly filtered it appears at 20.6 kHz.
        for source_rate, bits in ((96000, 24), (48000, 16)):
            with self.subTest(source_rate=source_rate):
                self._source("0.5*sin(2*PI*23500*t)+0.25*sin(2*PI*1000*t)",
                             rate=source_rate, bits=bits)
                left = [s[0] for s in _samples(self._convert(bits=24, rate=44100))]
                self.assertLess(_level_db(left, 20600, 44100), -100)
                self.assertAlmostEqual(_level_db(left, 1000, 44100), -12.04, delta=0.1)

    def test_the_first_audio_stream_is_converted_whole(self) -> None:
        # ffmpeg alone would pick the second stream, which is marked default.
        path = self.root / "two.m4a"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y",
             "-f", "lavfi", "-i", "aevalsrc=0.25*sin(2*PI*440*t):d=1:s=44100",
             "-f", "lavfi", "-i", "aevalsrc=0|0.5*sin(2*PI*880*t):d=1:s=44100",
             "-map", "0:a", "-map", "1:a", "-c:a", "alac",
             "-disposition:a:0", "0", "-disposition:a:1", "default", str(path)],
            check=True,
        )
        self.locations["Tone"] = encode_location(path)
        pairs = _samples(self._convert(bits=24, rate=44100))
        for side in (0, 1):
            self.assertAlmostEqual(
                max(p[side] for p in pairs) / 2**23, 0.25, delta=0.01
            )

    def test_a_very_short_source_still_gives_audio(self) -> None:
        self._source("0.5*sin(2*PI*1000*t)", rate=96000, bits=24)
        short = self.root / "short.flac"
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i",
             str(self.root / "tone.flac"), "-af", "atrim=end_sample=200", str(short)],
            check=True,
        )
        self.locations["Tone"] = encode_location(short)
        self.assertAlmostEqual(
            len(_samples(self._convert(bits=24, rate=44100))), 92, delta=2
        )

    def test_resampling_keeps_length_and_position(self) -> None:
        self._source("0.9*eq(n\\,96000)", rate=96000, bits=24)
        left = [s[0] for s in _samples(self._convert(bits=24, rate=44100))]
        self.assertEqual(len(left), 88200)
        self.assertEqual(max(range(len(left)), key=lambda i: abs(left[i])), 44100)

    def test_lowering_to_16_bits_does_not_distort_quiet_tones(self) -> None:
        for fmt in ("wav", "aiff"):
            with self.subTest(fmt=fmt):
                self._source("0.0000158*sin(2*PI*1000*t)", rate=44100, bits=24)
                left = [
                    s[0] for s in _samples(self._convert(bits=16, rate=44100, fmt=fmt))
                ]
                self.assertAlmostEqual(_level_db(left, 1000, 44100), -96, delta=1)
                worst = max(_level_db(left, 1000 * h, 44100) for h in range(2, 8))
                self.assertLess(worst, -115)

    def test_16_bit_audio_at_its_own_rate_is_copied_exactly(self) -> None:
        for channels in (1, 2):
            for max_bits in (16, 24):
                with self.subTest(channels=channels, max_bits=max_bits):
                    source = self._source(
                        "0.9*sin(2*PI*440*t)*random(0)", rate=44100, bits=16,
                        channels=channels, seconds=1,
                    )
                    with wave.open(str(dest := self._convert(bits=max_bits, rate=48000))) as w:
                        self.assertEqual((w.getnchannels(), w.getsampwidth()), (2, 2))
                    raw = subprocess.run(
                        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(source),
                         "-f", "s16le", "-"],
                        check=True, capture_output=True,
                    ).stdout
                    want = [v << 8 for v in memoryview(raw).cast("h")]
                    pairs = (
                        [(v, v) for v in want]
                        if channels == 1
                        else list(zip(want[::2], want[1::2]))
                    )
                    self.assertEqual(_samples(dest), pairs)


if __name__ == "__main__":
    unittest.main()
